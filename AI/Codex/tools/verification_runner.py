#!/usr/bin/env python3
"""Run one explicitly supplied local command without storing or exposing its output."""

import argparse
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import subprocess
import sys
import time


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cwd", required=True, help="Existing working directory")
    parser.add_argument("--timeout", type=float, default=60.0, help="Timeout in seconds")
    parser.add_argument("--skip", action="store_true", help="Record an unexecuted check")
    parser.add_argument("--label", help="Optional non-sensitive check name")
    parser.add_argument("--output", help="Create a new UTF-8 JSON report before executing")
    parser.add_argument("command", nargs=argparse.REMAINDER, help="Command and arguments after --")
    args = parser.parse_args(argv)
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    result = {"schema_version": 1, "type": "verification_result", "status": "not_executed",
              "cwd": str(Path(args.cwd).resolve()), "exit_code": None, "duration_seconds": 0.0,
              "label": args.label, "recorded_at_utc": None,
              "timeout_scope": "direct_process_only", "product_acceptance": "not_assessed"}
    code = 2
    output = None
    if args.output:
        try:
            output = Path(args.output).open("xb")
        except OSError:
            result["reason"] = "Report could not be created; command was not executed"
    if args.output and output is None:
        pass
    elif args.skip:
        result["status"] = "skipped"
    elif not command or not math.isfinite(args.timeout) or args.timeout <= 0 or not Path(args.cwd).is_dir():
        result["reason"] = "Invalid command, timeout, or working directory"
    else:
        start = time.monotonic()
        try:
            completed = subprocess.run(command, cwd=args.cwd, timeout=args.timeout, shell=False,
                                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                       stderr=subprocess.DEVNULL, check=False)
            result["exit_code"] = completed.returncode
            result["status"] = "passed" if completed.returncode == 0 else "failed"
            code = 0 if completed.returncode == 0 else (completed.returncode if 0 < completed.returncode < 256 else 1)
        except subprocess.TimeoutExpired:
            result["status"] = "timeout"
            code = 124
        except OSError:
            result["reason"] = "Command could not be started"
            code = 127
        result["duration_seconds"] = round(time.monotonic() - start, 3)
    result["recorded_at_utc"] = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    payload = (json.dumps(result, ensure_ascii=False) + "\n").encode("utf-8")
    if output is not None:
        try:
            with output:
                output.write(payload)
        except OSError:
            result["report_write_failed"] = True
            code = 1
            payload = (json.dumps(result, ensure_ascii=False) + "\n").encode("utf-8")
    sys.stdout.buffer.write(payload)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
