"""Synthetic capability and dispatch checks."""
import contextlib
import io
import json
from pathlib import Path
import sys
import unittest
from unittest import mock
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from storage import cli


class CliTests(unittest.TestCase):
    def run_cli(self, args):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = cli.main(args)
        return code, json.loads(output.getvalue())

    def test_capability_reports_unavailable_when_probe_fails(self):
        with mock.patch.object(cli, "capability_available", return_value=False):
            code, result = self.run_cli(["capabilities"])
        self.assertEqual(code, 0)
        self.assertFalse(result["ordinary_sessions"])

    def test_actual_capability_returns_boolean(self):
        code, result = self.run_cli(["capabilities"])
        self.assertEqual(code, 0)
        self.assertIs(type(result["ordinary_sessions"]), bool)

    def test_list_and_manual_fail_closed(self):
        root = r"F:\code\go-tool"
        for args in (["list", "--project-root", root],
                     ["manual", "--project-root", root, "--batch", "verify--session-a",
                      "--selection-sha256", "a" * 64],
                     ["list", "--project-root", r"F:\code\other"]):
            with self.subTest(args=args):
                with mock.patch.object(cli, "capability_available", return_value=False):
                    code, result = self.run_cli(args)
                self.assertEqual(code, 2)
                self.assertEqual(result["state"], "blocked")

    def test_enabled_routes_dispatch_exact_synthetic_scopes(self):
        with mock.patch.object(cli, "capability_available", return_value=True), \
             mock.patch("storage.ordinary_windows.WindowsHandles") as handles, \
             mock.patch("storage.ordinary_producer.produce", return_value={"state": "archived"}) as produce:
            code, result = self.run_cli(["run", "--project-root", r"F:\code\go-tool", "--area", "verify",
                                         "--task", "session-a", "--owned-rebuildable", "--wait-seconds", "3600",
                                         "--", r"F:\tool.exe"])
        self.assertEqual((code, result["state"]), (0, "archived"))
        self.assertEqual(produce.call_args.args[0].task, "session-a")
        self.assertEqual(produce.call_args.args[1], [r"F:\tool.exe"])
        self.assertEqual(produce.call_args.kwargs["wait_seconds"], 3600)
        handles.assert_called_once()

    def test_invalid_wait_never_starts_producer(self):
        for wait in ("0", "86401", "-1", "invalid"):
            with self.subTest(wait=wait), mock.patch.object(cli, "capability_available", return_value=True), \
                 mock.patch("storage.ordinary_windows.WindowsHandles") as handles, \
                 mock.patch("storage.ordinary_producer.produce") as produce:
                code, result = self.run_cli(["run", "--project-root", r"F:\code\go-tool", "--area", "verify",
                                             "--task", "session-a", "--owned-rebuildable", "--wait-seconds", wait,
                                             "--", r"F:\tool.exe"])
                self.assertEqual((code, result["state"]), (2, "blocked"))
                handles.assert_not_called()
                produce.assert_not_called()

    def test_manual_route_propagates_synthetic_partial(self):
        class Tty(io.StringIO):
            def isatty(self):
                return True
        sha = "a" * 64
        backend = mock.Mock()
        backend.prepare.return_value = contextlib.nullcontext(SimpleNamespace(
            summary={"state": "ready", "files": 1, "dirs": 1, "logical_bytes": 3, "selection_sha256": sha}))
        backend.execute.return_value = {"state": "partial", "confirmed_removed": 0,
                                        "reason": "endpoint_unconfirmed"}
        output = Tty()
        with mock.patch.object(cli, "capability_available", return_value=True), \
             mock.patch("storage.ordinary_backend.Backend", return_value=backend), \
             mock.patch.object(sys, "stdin", Tty("DELETE\n")), mock.patch.object(sys, "stdout", output):
            code = cli.main(["manual", "--project-root", r"F:\code\go-tool",
                             "--batch", "verify--session-a", "--selection-sha256", sha])
        self.assertEqual(code, 3)
        self.assertIn("endpoint_unconfirmed", output.getvalue())
        backend.execute.assert_called_once()


if __name__ == "__main__":
    unittest.main()
