"""Single-request bridge for a pinned independent-storage deployment.

The launcher, not this module, authenticates the interpreter and import tree.
"""
import json
from pathlib import Path
import re
import sys

sys.dont_write_bytecode = True
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from storage import independent_direct as shared
else:
    from . import independent_direct as shared


def main(stdin=None, stdout=None, stderr=None):
    stdin = sys.stdin.buffer if stdin is None else stdin
    stdout = sys.stdout if stdout is None else stdout
    stderr = sys.stderr if stderr is None else stderr
    try:
        line = stdin.readline(shared.MAX_INPUT + 1)
        if len(line) > shared.MAX_INPUT:
            raise ValueError("direct_input_limit")
        value = shared.main(shared.decode_request(line))
        if value is not None:
            print(json.dumps(value, ensure_ascii=True, separators=(",", ":")), file=stdout, flush=True)
        return 0
    except Exception as error:
        message = str(error)
        code = message if isinstance(error, ValueError) and re.fullmatch(r"[a-z][a-z0-9_]{0,79}", message) else "unexpected_error"
        print(json.dumps({"schema": 1, "error": code}, separators=(",", ":")), file=stderr, flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
