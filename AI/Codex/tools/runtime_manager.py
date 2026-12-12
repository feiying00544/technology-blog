#!/usr/bin/env python3
"""Manage one explicitly started Windows process through an owned local broker."""

import argparse
import base64
import ctypes
from ctypes import wintypes
import hmac
import http.client
import json
import os
from pathlib import Path
import queue
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
from urllib.parse import urlsplit


class RuntimeErrorSafe(Exception):
    pass


class DataBlob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_ubyte))]


def protect(data, decrypt=False):
    crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    raw = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
    source = DataBlob(len(data), raw)
    target = DataBlob()
    func = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    func.argtypes = [ctypes.POINTER(DataBlob), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                     ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(DataBlob)]
    func.restype = wintypes.BOOL
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    if not func(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(target)):
        raise RuntimeErrorSafe("Record protection could not be verified")
    try:
        return ctypes.string_at(target.data, target.size)
    finally:
        kernel.LocalFree(target.data)


class Tcp4Row(ctypes.Structure):
    _fields_ = [(x, wintypes.DWORD) for x in ("state", "local_addr", "local_port", "remote_addr", "remote_port", "pid")]


class Tcp6Row(ctypes.Structure):
    _fields_ = [("local_addr", ctypes.c_ubyte * 16), ("local_scope", wintypes.DWORD),
                ("local_port", wintypes.DWORD), ("remote_addr", ctypes.c_ubyte * 16),
                ("remote_scope", wintypes.DWORD), ("remote_port", wintypes.DWORD),
                ("state", wintypes.DWORD), ("pid", wintypes.DWORD)]


def tcp_rows(family):
    helper = ctypes.WinDLL("iphlpapi", use_last_error=True)
    function = helper.GetExtendedTcpTable
    function.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD), wintypes.BOOL,
                         wintypes.ULONG, ctypes.c_int, wintypes.ULONG]
    function.restype = wintypes.DWORD
    size = wintypes.DWORD(0)
    result = function(None, ctypes.byref(size), False, family, 5, 0)
    if result != 122 or size.value > 64 * 1024 * 1024:
        raise RuntimeErrorSafe("TCP ownership information is unavailable")
    for _ in range(3):
        buffer = ctypes.create_string_buffer(size.value)
        result = function(buffer, ctypes.byref(size), False, family, 5, 0)
        if result == 0:
            count = ctypes.cast(buffer, ctypes.POINTER(wintypes.DWORD)).contents.value
            row_type = Tcp4Row if family == socket.AF_INET else Tcp6Row
            offset = (ctypes.sizeof(wintypes.DWORD) + ctypes.alignment(row_type) - 1) // ctypes.alignment(row_type) * ctypes.alignment(row_type)
            if count > (len(buffer) - offset) // ctypes.sizeof(row_type):
                raise RuntimeErrorSafe("TCP ownership information is invalid")
            return [(row.state, socket.ntohs(row.local_port & 0xffff), socket.ntohs(row.remote_port & 0xffff),
                     row.pid, row.local_addr if family == socket.AF_INET else None,
                     row.remote_addr if family == socket.AF_INET else None)
                    for row in (row_type.from_buffer_copy(buffer, offset + i * ctypes.sizeof(row_type)) for i in range(count))]
        if result != 122 or size.value > 64 * 1024 * 1024:
            break
    raise RuntimeErrorSafe("TCP ownership information is unavailable")


def port_owners(port):
    owners = set()
    for family in (socket.AF_INET, socket.AF_INET6):
        for state, local, _, pid, _, _ in tcp_rows(family):
            if state == 2 and local == port:
                owners.add(pid)
    return sorted(owners)


def port_available(port):
    owners = port_owners(port)
    if owners:
        return False, owners
    for family, host in ((socket.AF_INET, "0.0.0.0"), (socket.AF_INET6, "::")):
        try:
            with socket.socket(family, socket.SOCK_STREAM) as probe:
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                if family == socket.AF_INET6:
                    probe.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
                probe.bind((host, port))
        except OSError as exc:
            if getattr(exc, "winerror", None) in (10013, 10048):
                return False, []
            raise RuntimeErrorSafe("Port availability could not be verified") from exc
    return True, []


class BasicLimits(ctypes.Structure):
    _fields_ = [("process_time", ctypes.c_longlong), ("job_time", ctypes.c_longlong),
                ("flags", wintypes.DWORD), ("min_working", ctypes.c_size_t), ("max_working", ctypes.c_size_t),
                ("active_limit", wintypes.DWORD), ("affinity", ctypes.c_size_t),
                ("priority", wintypes.DWORD), ("scheduling", wintypes.DWORD)]


class IOCounters(ctypes.Structure):
    _fields_ = [(x, ctypes.c_ulonglong) for x in ("read_ops", "write_ops", "other_ops", "read_bytes", "write_bytes", "other_bytes")]


class ExtendedLimits(ctypes.Structure):
    _fields_ = [("basic", BasicLimits), ("io", IOCounters), ("process_memory", ctypes.c_size_t),
                ("job_memory", ctypes.c_size_t), ("peak_process", ctypes.c_size_t), ("peak_job", ctypes.c_size_t)]


class StartupInfo(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("reserved", wintypes.LPWSTR), ("desktop", wintypes.LPWSTR),
                ("title", wintypes.LPWSTR), ("x", wintypes.DWORD), ("y", wintypes.DWORD),
                ("x_size", wintypes.DWORD), ("y_size", wintypes.DWORD), ("x_chars", wintypes.DWORD),
                ("y_chars", wintypes.DWORD), ("fill", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("show", wintypes.WORD), ("reserved2_size", wintypes.WORD),
                ("reserved2", ctypes.c_void_p), ("stdin", wintypes.HANDLE),
                ("stdout", wintypes.HANDLE), ("stderr", wintypes.HANDLE)]


class StartupInfoEx(ctypes.Structure):
    _fields_ = [("startup", StartupInfo), ("attributes", ctypes.c_void_p)]


class ProcessInfo(ctypes.Structure):
    _fields_ = [("process", wintypes.HANDLE), ("thread", wintypes.HANDLE),
                ("pid", wintypes.DWORD), ("tid", wintypes.DWORD)]


def win_kernel():
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    kernel.SetInformationJobObject.restype = wintypes.BOOL
    kernel.InitializeProcThreadAttributeList.argtypes = [ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.c_size_t)]
    kernel.InitializeProcThreadAttributeList.restype = wintypes.BOOL
    kernel.UpdateProcThreadAttribute.argtypes = [ctypes.c_void_p, wintypes.DWORD, ctypes.c_size_t, ctypes.c_void_p,
                                                ctypes.c_size_t, ctypes.c_void_p, ctypes.c_void_p]
    kernel.UpdateProcThreadAttribute.restype = wintypes.BOOL
    kernel.DeleteProcThreadAttributeList.argtypes = [ctypes.c_void_p]
    kernel.CreateProcessW.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, ctypes.c_void_p, ctypes.c_void_p,
                                     wintypes.BOOL, wintypes.DWORD, ctypes.c_void_p, wintypes.LPCWSTR,
                                     ctypes.POINTER(StartupInfo), ctypes.POINTER(ProcessInfo)]
    kernel.CreateProcessW.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    kernel.TerminateProcess.restype = wintypes.BOOL
    return kernel


def create_owned_process(command, cwd):
    import msvcrt
    kernel = win_kernel()
    executable = shutil.which(command[0])
    if not executable or Path(executable).suffix.lower() not in (".exe", ".com"):
        raise RuntimeErrorSafe("Explicit executable was not found or requires a shell")
    job = kernel.CreateJobObjectW(None, None)
    if not job:
        raise RuntimeErrorSafe("Process ownership guard could not be created")
    process = None
    attr_initialized = False
    null_fd = None
    try:
        limits = ExtendedLimits()
        limits.basic.flags = 0x2000 | 0x1000
        if not kernel.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
            raise RuntimeErrorSafe("Process ownership guard could not be configured")
        size = ctypes.c_size_t()
        kernel.InitializeProcThreadAttributeList(None, 2, 0, ctypes.byref(size))
        attributes = ctypes.create_string_buffer(size.value)
        if not kernel.InitializeProcThreadAttributeList(attributes, 2, 0, ctypes.byref(size)):
            raise RuntimeErrorSafe("Process creation attributes are unavailable")
        attr_initialized = True
        jobs = (wintypes.HANDLE * 1)(job)
        if not kernel.UpdateProcThreadAttribute(attributes, 0, 0x0002000D, jobs, ctypes.sizeof(jobs), None, None):
            raise RuntimeErrorSafe("Atomic process ownership is unavailable on this Windows version")
        null_fd = os.open(os.devnull, os.O_RDWR)
        null_handle = msvcrt.get_osfhandle(null_fd)
        os.set_handle_inheritable(null_handle, True)
        handles = (wintypes.HANDLE * 1)(null_handle)
        if not kernel.UpdateProcThreadAttribute(attributes, 0, 0x00020002, handles, ctypes.sizeof(handles), None, None):
            raise RuntimeErrorSafe("Process output isolation is unavailable")
        startup = StartupInfoEx()
        startup.startup.cb = ctypes.sizeof(startup)
        startup.startup.flags = 0x100
        startup.startup.stdin = startup.startup.stdout = startup.startup.stderr = null_handle
        startup.attributes = ctypes.addressof(attributes)
        info = ProcessInfo()
        command_line = ctypes.create_unicode_buffer(subprocess.list2cmdline([executable, *command[1:]]))
        if not kernel.CreateProcessW(executable, command_line, None, None, True, 0x00080000 | 0x08000000,
                                     None, str(cwd), ctypes.byref(startup.startup), ctypes.byref(info)):
            raise RuntimeErrorSafe("Process could not be started with an ownership guard")
        process = info.process
        kernel.CloseHandle(info.thread)
        return kernel, job, process, info.pid
    except Exception:
        if process:
            kernel.CloseHandle(process)
        kernel.CloseHandle(job)
        raise
    finally:
        if attr_initialized:
            kernel.DeleteProcThreadAttributeList(attributes)
        if null_fd is not None:
            os.close(null_fd)


def line_from(stream, timeout):
    result = queue.Queue(maxsize=1)
    threading.Thread(target=lambda: result.put(stream.readline()), daemon=True).start()
    try:
        return result.get(timeout=timeout)
    except queue.Empty as exc:
        raise RuntimeErrorSafe("Broker startup timed out") from exc


def socket_message(conn):
    data = bytearray()
    while b"\n" not in data and len(data) <= 4096:
        chunk = conn.recv(min(1024, 4097 - len(data)))
        if not chunk:
            break
        data.extend(chunk)
    if len(data) > 4096 or not data.endswith(b"\n"):
        raise ValueError("Invalid control message")
    return json.loads(data.decode("utf-8"))


def broker():
    listener = None
    kernel = job = process = None
    try:
        request = json.loads(line_from(sys.stdin, 10))
        command, cwd, expected_port = request["command"], request["cwd"], request.get("port")
        if expected_port and not port_available(expected_port)[0]:
            raise RuntimeErrorSafe("Port is occupied or unavailable")
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        listener.bind(("127.0.0.1", 0))
        while listener.getsockname()[1] == expected_port:
            listener.close()
            listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            listener.bind(("127.0.0.1", 0))
        listener.listen(4)
        listener.settimeout(0.5)
        token = secrets.token_urlsafe(32)
        kernel, job, process, pid = create_owned_process(command, cwd)
        descriptor = {"broker_port": listener.getsockname()[1], "token": token, "pid": pid,
                      "broker_pid": os.getpid(), "port": expected_port}
        print(json.dumps(descriptor), flush=True)
        acknowledged = json.loads(line_from(sys.stdin, 10))
        if not hmac.compare_digest(str(acknowledged.get("ack", "")), token):
            raise RuntimeErrorSafe("Broker startup was not acknowledged")
        print(json.dumps({"ready": True}), flush=True)
        while kernel.WaitForSingleObject(process, 0) == 258:
            try:
                conn, _ = listener.accept()
            except socket.timeout:
                continue
            with conn:
                conn.settimeout(2)
                try:
                    request = socket_message(conn)
                    if not hmac.compare_digest(str(request.get("token", "")), token):
                        continue
                    action = request.get("action")
                    if action == "status":
                        response = {"status": "running", "pid": pid, "broker_pid": os.getpid(), "port": expected_port}
                    elif action == "stop":
                        stopped = bool(kernel.TerminateProcess(process, 1))
                        waited = kernel.WaitForSingleObject(process, 5000) == 0 if stopped else False
                        response = {"status": "stopped" if waited else "stop_failed", "pid": pid}
                    else:
                        continue
                    conn.sendall((json.dumps(response) + "\n").encode("utf-8"))
                    if action == "stop":
                        break
                except (OSError, ValueError, TypeError):
                    continue
    except (RuntimeErrorSafe, OSError, ValueError, KeyError, TypeError):
        try:
            print(json.dumps({"error": "Broker could not safely start or continue"}), flush=True)
        except OSError:
            pass
        return 1
    finally:
        if listener:
            listener.close()
        if kernel and process:
            kernel.CloseHandle(process)
        if kernel and job:
            kernel.CloseHandle(job)
    return 0


def read_record(path):
    try:
        raw = Path(path).read_bytes()
        if len(raw) > 16384:
            raise ValueError
        outer = json.loads(raw.decode("utf-8"))
        if outer.get("schema_version") != 1 or outer.get("type") != "runtime_record":
            raise ValueError
        descriptor = json.loads(protect(base64.b64decode(outer["protected"], validate=True), decrypt=True))
        if (not 1 <= descriptor["broker_port"] <= 65535 or not isinstance(descriptor["token"], str)
                or not 1 <= descriptor["pid"] or not 1 <= descriptor["broker_pid"]
                or (descriptor["port"] is not None and not 1 <= descriptor["port"] <= 65535)):
            raise ValueError
        return descriptor
    except (OSError, ValueError, TypeError, KeyError, UnicodeError) as exc:
        raise RuntimeErrorSafe("Record is invalid or cannot be verified") from exc


def contact(descriptor, action):
    try:
        with socket.create_connection(("127.0.0.1", descriptor["broker_port"]), timeout=3) as conn:
            conn.sendall((json.dumps({"token": descriptor["token"], "action": action}) + "\n").encode("utf-8"))
            response = socket_message(conn)
            if response.get("pid") != descriptor["pid"]:
                raise ValueError
            return response
    except (OSError, ValueError, TypeError) as exc:
        raise RuntimeErrorSafe("Owned broker is unavailable or record cannot be verified") from exc


def health(url, descriptor):
    parts = urlsplit(url)
    port = descriptor["port"]
    try:
        valid = (parts.scheme == "http" and parts.hostname == "127.0.0.1" and parts.port == port
                 and not parts.username and not parts.password and not parts.query and not parts.fragment
                 and parts.netloc == f"127.0.0.1:{port}" and port is not None)
    except ValueError:
        valid = False
    if not valid:
        raise RuntimeErrorSafe("Health URL must use the recorded 127.0.0.1 port without credentials or query")
    if port_owners(port) != [descriptor["pid"]]:
        raise RuntimeErrorSafe("Health request refused: listener ownership is not proven")
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
    try:
        conn.connect()
        local_port = conn.sock.getsockname()[1]
        loopback = int.from_bytes(socket.inet_aton("127.0.0.1"), sys.byteorder)
        deadline = time.monotonic() + 1
        verified = False
        while time.monotonic() < deadline:
            verified = any(state == 5 and local == port and remote == local_port and pid == descriptor["pid"]
                           and local_addr == loopback and remote_addr == loopback
                           for state, local, remote, pid, local_addr, remote_addr in tcp_rows(socket.AF_INET))
            if verified:
                break
            time.sleep(.05)
        if not verified:
            raise RuntimeErrorSafe("Health request refused: connected process ownership is not proven")
        conn.request("GET", parts.path or "/", headers={"Connection": "close"})
        response = conn.getresponse()
        return {"status_code": response.status, "healthy": 200 <= response.status < 300,
                "redirect_followed": False}
    except (OSError, http.client.HTTPException) as exc:
        raise RuntimeErrorSafe("Health check failed") from exc
    finally:
        conn.close()


def start(args):
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    cwd = Path(args.cwd).resolve()
    if not command or not cwd.is_dir() or (args.port is not None and not 1 <= args.port <= 65535):
        raise RuntimeErrorSafe("A valid command, working directory, and optional port are required")
    if args.port and not port_available(args.port)[0]:
        raise RuntimeErrorSafe("Port is occupied or unavailable")
    request = json.dumps({"cwd": str(cwd), "command": command, "port": args.port}, ensure_ascii=False)
    if len(request.encode("utf-8")) > 65536:
        raise RuntimeErrorSafe("Command is too large")
    record = Path(args.record)
    try:
        handle = record.open("xb")
    except OSError as exc:
        raise RuntimeErrorSafe("Record could not be created exclusively") from exc
    created_stat = os.fstat(handle.fileno())
    manager = None
    succeeded = False
    try:
        manager = subprocess.Popen([sys.executable, "-B", str(Path(__file__).resolve()), "--_broker"],
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                   text=True, encoding="utf-8", creationflags=0x08000000)
        manager.stdin.write(request + "\n")
        manager.stdin.flush()
        descriptor = json.loads(line_from(manager.stdout, 12))
        if "error" in descriptor:
            raise RuntimeErrorSafe("Broker could not start the requested process")
        protected = base64.b64encode(protect(json.dumps(descriptor).encode("utf-8"))).decode("ascii")
        outer = {"schema_version": 1, "type": "runtime_record", "protected": protected}
        handle.write((json.dumps(outer) + "\n").encode("utf-8"))
        handle.flush()
        os.fsync(handle.fileno())
        manager.stdin.write(json.dumps({"ack": descriptor["token"]}) + "\n")
        manager.stdin.flush()
        if json.loads(line_from(manager.stdout, 12)).get("ready") is not True:
            raise RuntimeErrorSafe("Broker did not confirm ownership")
        succeeded = True
        return {"status": "spawned", "pid": descriptor["pid"], "port": args.port,
                "ready": False, "record": str(record.resolve()), "human_acceptance": "not_assessed"}
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise RuntimeErrorSafe("Owned process could not be started safely") from exc
    finally:
        handle.close()
        if manager:
            if not succeeded and manager.poll() is None:
                manager.terminate()
                try:
                    manager.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    pass
            if manager.stdin:
                manager.stdin.close()
            if manager.stdout:
                manager.stdout.close()
        if not succeeded:
            try:
                current = record.lstat()
                if (not record.is_symlink() and current.st_dev == created_stat.st_dev
                        and current.st_ino == created_stat.st_ino):
                    record.unlink()
            except OSError:
                pass


def main(argv=None):
    if sys.argv[1:] == ["--_broker"]:
        return broker()
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    create = commands.add_parser("start")
    create.add_argument("--cwd", required=True)
    create.add_argument("--port", type=int)
    create.add_argument("--record", required=True)
    create.add_argument("command", nargs=argparse.REMAINDER)
    state = commands.add_parser("status")
    state.add_argument("--record", required=True)
    state.add_argument("--health-url")
    stop = commands.add_parser("stop")
    stop.add_argument("--record", required=True)
    port = commands.add_parser("port")
    port.add_argument("--port", required=True, type=int)
    args = parser.parse_args(argv)
    try:
        if os.name != "nt":
            raise RuntimeErrorSafe("Runtime management currently requires Windows")
        if args.action == "start":
            result = start(args)
        elif args.action == "port":
            if not 1 <= args.port <= 65535:
                raise RuntimeErrorSafe("Port must be between 1 and 65535")
            available, owners = port_available(args.port)
            result = {"status": "available" if available else ("occupied" if owners else "occupied_or_unavailable"),
                      "port": args.port, "pids": owners}
        else:
            descriptor = read_record(args.record)
            result = contact(descriptor, args.action)
            if args.action == "status":
                result["port_owners"] = port_owners(descriptor["port"]) if descriptor["port"] else []
                result["listener_owned"] = bool(descriptor["port"] and result["port_owners"] == [descriptor["pid"]])
                if args.health_url:
                    result["health"] = health(args.health_url, descriptor)
                result["human_acceptance"] = "not_assessed"
            elif result["status"] != "stopped":
                raise RuntimeErrorSafe("Owned process could not be confirmed stopped")
        result.update({"schema_version": 1, "type": "runtime_result"})
        code = 0
    except RuntimeErrorSafe as exc:
        result = {"schema_version": 1, "type": "runtime_result", "status": "error", "error": str(exc)}
        code = 2
    sys.stdout.buffer.write((json.dumps(result, ensure_ascii=False) + "\n").encode("utf-8"))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
