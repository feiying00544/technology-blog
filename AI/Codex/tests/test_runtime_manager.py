import json
import ctypes
import importlib.util
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "tools" / "runtime_manager.py"
SERVER = """import http.server,threading,os,sys
class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        with open('requests.txt', 'a', encoding='utf-8') as f: f.write(self.path + '\\n')
        if self.path == '/redirect':
            self.send_response(302)
            self.send_header('Location', 'http://127.0.0.1:9/')
            self.end_headers()
            return
        self.send_response(200)
        self.end_headers()
threading.Timer(18,lambda:os._exit(0)).start()
http.server.HTTPServer(('127.0.0.1',int(sys.argv[1])),Handler).serve_forever()
"""


@unittest.skipUnless(os.name == "nt", "Runtime manager requires Windows")
class RuntimeManagerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.record = self.root / "owned.json"
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            self.port = sock.getsockname()[1]
        code, result = self.cli("port", "--port", str(self.port))
        if code and "unavailable" in result.get("error", ""):
            self.skipTest("This environment denies the Windows TCP ownership table")
        self.assertEqual(code, 0)

    def cli(self, *args):
        run = subprocess.run([sys.executable, "-B", str(SCRIPT), *map(str, args)],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False, timeout=30)
        return run.returncode, json.loads(run.stdout.decode("utf-8"))

    def start_server(self):
        return self.cli("start", "--cwd", self.root, "--port", self.port, "--record", self.record,
                        "--", sys.executable, "-u", "-c", SERVER, self.port)

    def descriptor(self):
        spec = importlib.util.spec_from_file_location("runtime_manager_test_module", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module, module.read_record(self.record)

    def wait_owned(self):
        deadline = time.monotonic() + 6
        while time.monotonic() < deadline:
            code, result = self.cli("status", "--record", self.record)
            if code == 0 and result["listener_owned"]:
                return result
            time.sleep(.1)
        self.fail("Synthetic server did not bind its expected port")

    def test_start_status_health_tamper_and_stop(self):
        started = False
        try:
            code, result = self.start_server()
            self.assertEqual(code, 0, result)
            started = True
            self.assertEqual((result["status"], result["ready"]), ("spawned", False))
            status = self.wait_owned()
            self.assertEqual(status["port_owners"], [result["pid"]])
            code, healthy = self.cli("status", "--record", self.record,
                                     "--health-url", f"http://127.0.0.1:{self.port}/")
            self.assertEqual(code, 0, healthy)
            self.assertTrue(healthy["health"]["healthy"])
            self.assertEqual(healthy["human_acceptance"], "not_assessed")
            code, redirected = self.cli("status", "--record", self.record,
                                        "--health-url", f"http://127.0.0.1:{self.port}/redirect")
            self.assertEqual(code, 0)
            self.assertEqual(redirected["health"], {"status_code": 302, "healthy": False, "redirect_followed": False})
            code, refused = self.cli("status", "--record", self.record,
                                     "--health-url", f"http://127.0.0.1:{self.port}/?token=secret")
            self.assertNotEqual(code, 0)
            self.assertNotIn("secret", json.dumps(refused))
            self.assertNotIn("secret", (self.root / "requests.txt").read_text(encoding="utf-8"))
            original = self.record.read_bytes()
            try:
                data = json.loads(original)
                value = data["protected"]
                data["protected"] = ("A" if value[0] != "A" else "B") + value[1:]
                self.record.write_text(json.dumps(data), encoding="utf-8")
                code, _ = self.cli("stop", "--record", self.record)
                self.assertNotEqual(code, 0)
            finally:
                self.record.write_bytes(original)
            self.assertEqual(self.cli("status", "--record", self.record)[0], 0)
        finally:
            if started:
                code, stopped = self.cli("stop", "--record", self.record)
                self.assertEqual((code, stopped["status"]), (0, "stopped"))
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline and self.cli("port", "--port", self.port)[1]["pids"]:
                    time.sleep(.1)
                self.assertEqual(self.cli("port", "--port", self.port)[1]["pids"], [])

    def test_occupied_port_rejected_without_start(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", self.port))
            sock.listen()
            code, result = self.start_server()
            self.assertNotEqual(code, 0)
            self.assertIn("occupied", result["error"])
            self.assertFalse(self.record.exists())
            self.assertIn(os.getpid(), self.cli("port", "--port", self.port)[1]["pids"])

    def test_bound_but_not_listening_port_is_not_available(self):
        with socket.socket() as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            sock.bind(("127.0.0.1", self.port))
            code, state = self.cli("port", "--port", self.port)
            self.assertEqual(code, 0)
            self.assertEqual(state["status"], "occupied_or_unavailable")
            code, result = self.start_server()
            self.assertNotEqual(code, 0)
            self.assertIn("occupied", result["error"])
            self.assertFalse(self.record.exists())

    def test_failed_start_and_existing_record_leave_no_process(self):
        code, _ = self.cli("start", "--cwd", self.root, "--port", self.port, "--record", self.record,
                           "--", "codex-nonexistent-test-command.exe")
        self.assertNotEqual(code, 0)
        self.assertFalse(self.record.exists())
        self.assertEqual(self.cli("port", "--port", self.port)[1]["pids"], [])
        self.record.write_bytes(b"do-not-overwrite")
        code, _ = self.start_server()
        self.assertNotEqual(code, 0)
        self.assertEqual(self.record.read_bytes(), b"do-not-overwrite")
        self.assertEqual(self.cli("port", "--port", self.port)[1]["pids"], [])

    def test_broker_loss_cleans_up_owned_direct_process(self):
        started = False
        try:
            code, result = self.start_server()
            self.assertEqual(code, 0, result)
            started = True
            state = self.wait_owned()
            module, descriptor = self.descriptor()
            self.assertEqual(state["broker_pid"], descriptor["broker_pid"])
            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
            kernel.OpenProcess.restype = ctypes.c_void_p
            kernel.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
            kernel.WaitForSingleObject.restype = ctypes.c_ulong
            kernel.TerminateProcess.argtypes = [ctypes.c_void_p, ctypes.c_uint]
            kernel.TerminateProcess.restype = ctypes.c_int
            kernel.CloseHandle.argtypes = [ctypes.c_void_p]
            handle = kernel.OpenProcess(0x00100000 | 0x0001, False, descriptor["broker_pid"])
            self.assertTrue(handle)
            try:
                self.assertEqual(module.port_owners(descriptor["broker_port"]), [descriptor["broker_pid"]])
                self.assertEqual(kernel.WaitForSingleObject(handle, 0), 258)
                self.assertTrue(kernel.TerminateProcess(handle, 1))
                self.assertEqual(kernel.WaitForSingleObject(handle, 5000), 0)
            finally:
                kernel.CloseHandle(handle)
            deadline = time.monotonic() + 6
            while time.monotonic() < deadline and self.cli("port", "--port", self.port)[1]["pids"]:
                time.sleep(.1)
            self.assertEqual(self.cli("port", "--port", self.port)[1]["pids"], [])
            self.assertNotIn(descriptor["broker_pid"], module.port_owners(descriptor["broker_port"]))
            self.assertNotEqual(self.cli("stop", "--record", self.record)[0], 0)
            started = False
        finally:
            if started:
                self.cli("stop", "--record", self.record)

    def test_unrelated_listener_never_receives_health_request(self):
        code, result = self.cli("start", "--cwd", self.root, "--port", self.port, "--record", self.record,
                                "--", sys.executable, "-c", "import time;time.sleep(15)")
        self.assertEqual(code, 0, result)
        try:
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", self.port))
                sock.listen()
                sock.settimeout(.5)
                code, status = self.cli("status", "--record", self.record)
                self.assertEqual(code, 0)
                self.assertFalse(status["listener_owned"])
                code, status = self.cli("status", "--record", self.record,
                                        "--health-url", f"http://127.0.0.1:{self.port}/")
                self.assertNotEqual(code, 0)
                self.assertIn("ownership", status["error"])
                with self.assertRaises(socket.timeout):
                    sock.accept()
        finally:
            code, result = self.cli("stop", "--record", self.record)
            self.assertEqual((code, result["status"]), (0, "stopped"))

    def test_stop_does_not_terminate_descendant(self):
        child = ("import pathlib,time;time.sleep(2);"
                 "pathlib.Path('child-finished').write_text('done',encoding='utf-8')")
        parent = ("import pathlib,subprocess,sys,time;"
                  f"p=subprocess.Popen([sys.executable,'-c',{child!r}]);"
                  "pathlib.Path('child-started').write_text(str(p.pid),encoding='utf-8');time.sleep(15)")
        code, result = self.cli("start", "--cwd", self.root, "--record", self.record,
                                "--", sys.executable, "-c", parent)
        self.assertEqual(code, 0, result)
        running = True
        try:
            deadline = time.monotonic() + 5
            pid_text = ""
            while time.monotonic() < deadline and not pid_text.isdigit():
                try:
                    pid_text = (self.root / "child-started").read_text(encoding="utf-8")
                except FileNotFoundError:
                    pass
                if not pid_text.isdigit():
                    time.sleep(.05)
            self.assertTrue(pid_text.isdigit())
            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
            kernel.OpenProcess.restype = ctypes.c_void_p
            kernel.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
            kernel.WaitForSingleObject.restype = ctypes.c_ulong
            kernel.CloseHandle.argtypes = [ctypes.c_void_p]
            handle = kernel.OpenProcess(0x00100000, False, int(pid_text))
            self.assertTrue(handle)
            try:
                self.assertEqual(kernel.WaitForSingleObject(handle, 0), 258)
                code, stopped = self.cli("stop", "--record", self.record)
                self.assertEqual((code, stopped["status"]), (0, "stopped"))
                running = False
                self.assertEqual(kernel.WaitForSingleObject(handle, 5000), 0)
                self.assertTrue((self.root / "child-finished").exists())
            finally:
                kernel.CloseHandle(handle)
        finally:
            if running:
                self.cli("stop", "--record", self.record)


if __name__ == "__main__":
    unittest.main()
