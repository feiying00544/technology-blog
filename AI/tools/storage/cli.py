"""Project-scoped ordinary session archive and interactive cleanup."""
import argparse
import ctypes
import json
import os
from pathlib import Path
import subprocess
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

def capability_available():
    """Probe required Windows APIs without opening project data."""
    if os.name != "nt":
        return False
    try:
        from storage import ordinary_backend, ordinary_job, ordinary_producer, project_policy
        from storage.ordinary_windows import WindowsHandles
        kernel = WindowsHandles().k
        crypt = ctypes.WinDLL("crypt32", use_last_error=True)
        for name in ("CreateJobObjectW", "AssignProcessToJobObject", "CreateProcessW",
                     "QueryInformationJobObject", "CreateMutexW", "WaitForSingleObject"):
            getattr(kernel, name)
        for name in ("CryptProtectData", "CryptUnprotectData"):
            getattr(crypt, name)
        return True
    except (OSError, AttributeError, RuntimeError, ValueError, ImportError):
        return False


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError("invalid_arguments")


def main(argv=None):
    parser = Parser(description=__doc__)
    subparsers = parser.add_subparsers(dest="operation", required=True, parser_class=Parser)
    subparsers.add_parser("capabilities")
    listing = subparsers.add_parser("list")
    listing.add_argument("--project-root", required=True)
    manual = subparsers.add_parser("manual")
    manual.add_argument("--project-root", required=True)
    manual.add_argument("--batch", action="append", default=[])
    manual.add_argument("--selection-sha256", action="append", default=[])
    producer = subparsers.add_parser(
        "run", help="Create a fresh owned session and run an explicitly selected producer.",
        description="Create a fresh owned session and wait for its producer (60 seconds by default). "
                    "Remaining processes are not stopped and block archive handoff.")
    producer.add_argument("--project-root", required=True)
    producer.add_argument("--area", required=True, choices=("verify", "output", "resource/verify"))
    producer.add_argument("--task", required=True)
    producer.add_argument("--owned-rebuildable", action="store_true", required=True,
                          help="Attest the entire new session is exclusively owned, reproducible, untracked, and has no retention obligation.")
    producer.add_argument("--wait-seconds", type=int, default=60,
                          help="Maximum wait for the new producer: 1 to 86400 seconds (default 60).")
    producer.add_argument("command", nargs=argparse.REMAINDER,
                          help="Absolute producer executable and arguments after --. The new session is cwd and TEMP/TMP. "
                               "If the producer or descendants remain active, no archive occurs and no process is stopped.")
    try:
        args = parser.parse_args(argv)
        if args.operation == "capabilities":
            available = capability_available()
            result = {"schema": 1, "state": "ready" if available else "unavailable", "ordinary_sessions": available}
            code = 0
        else:
            from storage.project_policy import project_for_root, session_scope
            project_for_root(args.project_root)
            if not capability_available():
                raise RuntimeError("backend_unavailable")
            if args.operation == "run":
                from storage.ordinary_producer import produce
                from storage.ordinary_windows import WindowsHandles
                from storage.ordinary_job import validate
                scope = session_scope(args.project_root, args.area, args.task)
                command = args.command[1:] if args.command[:1] == ["--"] else args.command
                validate(command, scope.source, args.wait_seconds)
                result = dict(schema=1, **produce(scope, command, WindowsHandles(), wait_seconds=args.wait_seconds))
                code = 0 if result["state"] == "archived" else 2
            elif args.operation == "list":
                from storage.ordinary_backend import Backend
                result = Backend().list(args.project_root)
                code = 0
            else:
                from storage.ordinary_backend import Backend
                from storage.ordinary_manual import run
                if len(args.batch) != len(args.selection_sha256):
                    raise ValueError("invalid_selection")
                result = dict(schema=1, **run(args.project_root, list(zip(args.batch, args.selection_sha256)), Backend()))
                code = 3 if result["state"] == "partial" else 2 if result["state"] == "blocked" else 0
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        result = {"schema": 1, "state": "blocked", "reason": "invalid_or_unavailable"}
        code = 2
    print(json.dumps(result, ensure_ascii=True, separators=(",", ":")))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
