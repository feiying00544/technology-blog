#!/usr/bin/env python3
"""Compare two local CSV or JSON datasets without exposing business values."""

import argparse
import csv
import hashlib
import io
import json
import math
import os
from pathlib import Path
import sys


MAX_BYTES = 50 * 1024 * 1024
MISSING = object()


class DiffError(Exception):
    pass


def require_local(path):
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        absolute = Path(os.path.abspath(path))
        drive = absolute.drive
        if not drive or drive.startswith("\\\\"):
            raise DiffError("Network paths are not supported")
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.GetDriveTypeW.argtypes = [wintypes.LPCWSTR]
        kernel.GetDriveTypeW.restype = wintypes.UINT
        if kernel.GetDriveTypeW(drive + "\\") in (0, 1, 4):
            raise DiffError("Input or output must use a local drive")
        for component in reversed((absolute, *absolute.parents)):
            if component.is_symlink() or (hasattr(component, "is_junction") and component.is_junction()):
                raise DiffError("Linked input or output paths are not supported")


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise DiffError("JSON contains a duplicate object key")
        result[key] = value
    return result


def reject_constant(_):
    raise DiffError("JSON contains a non-standard numeric value")


def check_finite(value):
    if isinstance(value, float) and not math.isfinite(value):
        raise DiffError("JSON contains a non-finite numeric value")
    if isinstance(value, dict):
        for item in value.values():
            check_finite(item)
    elif isinstance(value, list):
        for item in value:
            check_finite(item)


def read_bytes(path):
    require_local(path)
    try:
        before = path.stat()
        if not path.is_file() or before.st_size > MAX_BYTES:
            raise DiffError("Input must be a local file no larger than 50 MiB")
        with path.open("rb") as handle:
            data = handle.read(MAX_BYTES + 1)
            opened = os.fstat(handle.fileno())
        after = path.stat()
    except OSError as exc:
        raise DiffError("Input could not be read") from exc
    first = (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns)
    middle = (opened.st_dev, opened.st_ino, opened.st_size, opened.st_mtime_ns)
    last = (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns)
    if first != middle or middle != last or len(data) != before.st_size:
        raise DiffError("Input changed during the read; retry")
    return data


def parse_file(path):
    kind = path.suffix.lower().lstrip(".")
    if kind not in ("csv", "json"):
        raise DiffError("Input format must be CSV or JSON")
    raw = read_bytes(path)
    try:
        content = raw.decode("utf-8-sig")
    except UnicodeError as exc:
        raise DiffError("Input must use UTF-8") from exc
    rows = []
    if kind == "json":
        try:
            data = json.loads(content, object_pairs_hook=unique_object, parse_constant=reject_constant)
        except (json.JSONDecodeError, RecursionError) as exc:
            raise DiffError("Invalid JSON input") from exc
        if not isinstance(data, list) or any(not isinstance(row, dict) for row in data):
            raise DiffError("JSON input must be an array of objects")
        for number, row in enumerate(data, 1):
            check_finite(row)
            rows.append((number, row))
    else:
        try:
            reader = csv.reader(io.StringIO(content, newline=""), strict=True)
            headers = next(reader, None)
            if not headers or any(not name for name in headers) or len(headers) != len(set(headers)):
                raise DiffError("CSV header must contain distinct non-empty names")
            while True:
                number = reader.line_num + 1
                try:
                    values = next(reader)
                except StopIteration:
                    break
                if len(values) > len(headers):
                    raise DiffError("CSV row contains more values than its header")
                rows.append((number, {headers[i]: value for i, value in enumerate(values)}))
        except csv.Error as exc:
            raise DiffError("Invalid CSV input") from exc
    return {"format": kind, "sha256": hashlib.sha256(raw).hexdigest(), "rows": rows}


def typed(value):
    if value is MISSING:
        return "<missing>"
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def index_rows(rows, keys, side):
    groups, problems = {}, []
    for number, row in rows:
        parts = [row.get(key, MISSING) for key in keys]
        if any(part is MISSING or part is None or (isinstance(part, str) and not part.strip()) for part in parts):
            problems.append({"side": side, "kind": "empty_key", "rows": [number]})
            continue
        if any(isinstance(part, (dict, list)) for part in parts):
            problems.append({"side": side, "kind": "invalid_key_type", "rows": [number]})
            continue
        key = tuple(typed(part) for part in parts)
        groups.setdefault(key, []).append((number, row))
    for group in groups.values():
        if len(group) > 1:
            problems.append({"side": side, "kind": "duplicate_key", "rows": [number for number, _ in group]})
    return groups, problems


def compare(existing, incoming, keys):
    left, left_errors = index_rows(existing["rows"], keys, "existing")
    right, right_errors = index_rows(incoming["rows"], keys, "incoming")
    conflicts = left_errors + right_errors
    added, updated, unchanged, only_existing = [], [], [], []
    for key in sorted(set(left) | set(right)):
        old, new = left.get(key, []), right.get(key, [])
        if len(old) > 1 or len(new) > 1:
            continue
        if not old:
            added.append({"incoming_row": new[0][0]})
        elif not new:
            only_existing.append({"existing_row": old[0][0]})
        else:
            old_number, old_row = old[0]
            new_number, new_row = new[0]
            columns = sorted(name for name in set(old_row) | set(new_row)
                             if typed(old_row.get(name, MISSING)) != typed(new_row.get(name, MISSING)))
            entry = {"existing_row": old_number, "incoming_row": new_number}
            if columns:
                entry["changed_fields"] = columns
                updated.append(entry)
            else:
                unchanged.append(entry)
    for entries in (added, updated, unchanged, only_existing):
        entries.sort(key=lambda item: (item.get("existing_row", 0), item.get("incoming_row", 0)))
    conflicts.sort(key=lambda item: (item["side"], item["rows"][0], item["kind"]))
    changed = bool(added or updated or only_existing)
    status = "conflict" if conflicts else "changed" if changed else "unchanged"
    return {"schema_version": 1, "type": "data_diff", "status": status, "keys": keys,
            "inputs": {"existing": {k: existing[k] for k in ("format", "sha256")},
                       "incoming": {k: incoming[k] for k in ("format", "sha256")}},
            "summary": {"added": len(added), "updated": len(updated), "unchanged": len(unchanged),
                        "only_existing": len(only_existing), "conflicts": len(conflicts)},
            "rows": {"added": added, "updated": updated, "unchanged": unchanged,
                     "only_existing": only_existing, "conflicts": conflicts},
            "action": "preview_only"}


def verified(report, expected):
    if not isinstance(report, dict) or report.get("schema_version") != 1 or report.get("type") != "data_diff":
        return False
    fields = ("schema_version", "type", "status", "keys", "inputs", "summary", "rows", "action")
    return all(typed(report.get(field, MISSING)) == typed(expected[field]) for field in fields)


def emit(result, output=None):
    data = (json.dumps(result, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8")
    if output:
        try:
            require_local(Path(output))
            with Path(output).open("xb") as handle:
                handle.write(data)
        except OSError as exc:
            raise DiffError("Report could not be created exclusively") from exc
    sys.stdout.buffer.write(data)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, epilog="Exit: 0 unchanged, 1 changed, 2 error, 3 key conflict, 4 stale verification.")
    parser.add_argument("existing", type=Path)
    parser.add_argument("incoming", type=Path)
    parser.add_argument("--key", required=True, action="append", help="Key column; repeat for a composite key")
    parser.add_argument("--verify", type=Path, help="Check the input fingerprints and keys in an earlier report")
    parser.add_argument("--output", type=Path, help="Create a new UTF-8 JSON report")
    args = parser.parse_args(argv)
    try:
        if any(not key.strip() for key in args.key) or len(set(args.key)) != len(args.key):
            raise DiffError("Keys must be non-empty and distinct")
        existing, incoming = parse_file(args.existing), parse_file(args.incoming)
        result = compare(existing, incoming, args.key)
        if args.verify:
            try:
                prior = json.loads(read_bytes(args.verify).decode("utf-8-sig"), object_pairs_hook=unique_object,
                                   parse_constant=reject_constant)
            except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
                raise DiffError("Verification report is invalid") from exc
            if not verified(prior, result):
                emit({"schema_version": 1, "type": "data_diff", "status": "stale", "action": "preview_only"}, args.output)
                return 4
            result["verification"] = "matched"
        if (hashlib.sha256(read_bytes(args.existing)).hexdigest() != existing["sha256"] or
                hashlib.sha256(read_bytes(args.incoming)).hexdigest() != incoming["sha256"]):
            raise DiffError("Input changed during comparison; retry")
        emit(result, args.output)
        return {"unchanged": 0, "changed": 1, "conflict": 3}[result["status"]]
    except (DiffError, OSError, ValueError, RecursionError) as exc:
        emit({"schema_version": 1, "type": "data_diff", "status": "error",
              "error": str(exc) if isinstance(exc, DiffError) else "Comparison failed", "action": "preview_only"})
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
