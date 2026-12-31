"""Read-only disk inspection with a fixed, pinned target policy."""
import argparse
import json
import os
from pathlib import Path
import re
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from storage import disk_analysis, disk_scan, disk_windows


POLICY = Path(__file__).resolve().parents[2] / "skills" / "storage-audit-and-archive" / "assets" / "diskCleanerTargets.json"
POLICY_SHA = "951d181614b9789fbf748be0b6125183fed09f294e9085aa17286be52767f79a"
_COMMANDS = ["capabilities", "scan", "volumes", "volume-analysis", "estimate"]
_BASE = {"schemaVersion": 1, "toolVersion": "1.0.0", "readOnly": True}


def capabilities():
    return {**_BASE, "platform": "windows" if os.name == "nt" else "other", "commands": _COMMANDS[:],
            "writesFiles": False, "scanConsistency": "non-atomic", "sourceReleaseEstimate": "unknown across volumes"}


def volume(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z]:\\", value):
        raise ValueError("invalid_volume")
    return value.upper()


def number(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,19}", value) or int(value) > 2**63 - 1:
        raise ValueError("invalid_number")
    return int(value)


def estimate(source, destination, payload, records, volumes):
    source, destination = volume(source), volume(destination)
    if type(payload) is not int or type(records) is not int or not 0 <= payload <= 2**63 - 1 or not 0 <= records <= 2**63 - 1:
        raise ValueError("invalid_number")
    items = {item["root"].upper(): item for item in volumes}
    if source not in items or destination not in items:
        raise ValueError("invalid_volume")
    same = source == destination
    if not same and payload > 2**63 - 1 - records:
        raise ValueError("invalid_number")
    required = records if same else payload + records
    src_free, dst_free = items[source]["freeBytes"], items[destination]["freeBytes"]
    sufficient = None if dst_free is None else dst_free >= required
    projected = dst_free - required if sufficient else None
    return {**_BASE, "source": source, "destination": destination, "sameVolume": same,
            "payloadAllocatedBytes": payload, "recordBytes": records, "sourceFreeBefore": src_free,
            "destinationFreeBefore": dst_free, "payloadReleaseBytes": 0 if same else None,
            "projectedFreeChangeBytes": -records if same else None, "projectedSourceFree": projected if same else None,
            "projectedDestinationFree": projected, "requiredDestinationBytes": required,
            "destinationSufficient": sufficient, "assumptions": "input is an allocated-byte estimate; no filesystem changes are performed; source release across volumes and additional copy overhead are unknown"}


def execute(request, *, backend=None, cancelled=lambda: False):
    if not isinstance(request, dict):
        raise ValueError("invalid_action")
    action = request.get("action")
    if action == "capabilities":
        return capabilities()
    if action not in ("volumes", "analysis", "volume-analysis", "scan", "estimate"):
        raise ValueError("invalid_action")
    if cancelled():
        raise ValueError("cancelled")
    api = backend if backend is not None else disk_windows.WindowsDisk()
    if action == "volumes":
        return {**_BASE, "volumes": api.volumes()}
    if action == "estimate":
        source, destination = volume(request.get("volume")), volume(request.get("destination"))
        payload, records = number(request.get("bytes")), number(request.get("recordBytes"))
        if source != destination and payload > 2**63 - 1 - records:
            raise ValueError("invalid_number")
        return estimate(source, destination, payload, records, api.volumes())
    if action in ("analysis", "volume-analysis"):
        root = volume(request.get("volume"))
        limit, seconds = request.get("maxEntries", 100000), request.get("timeoutSeconds", 30)
        if type(limit) is not int or not 1 <= limit <= 100000 or type(seconds) is not int or not 1 <= seconds <= 30:
            raise ValueError("invalid_limit")
        if root not in {item["root"].upper() for item in api.volumes()}:
            raise ValueError("invalid_volume")
        if cancelled():
            raise ValueError("cancelled")
        with api.open_root(root) as handle:
            result = disk_analysis.analyze(handle, limit=limit, seconds=seconds, cancelled=cancelled)
        if cancelled():
            raise ValueError("cancelled")
        return {**_BASE, "volume": root, "sizeMeaning": "logical bytes; allocated and reclaimable bytes unknown", "result": result}
    requested = request.get("targetIds", [])
    if not isinstance(requested, list) or any(not isinstance(item, str) or not item for item in requested):
        raise ValueError("invalid_action")
    max_items, seconds = request.get("maxItems", 200000), request.get("timeoutSeconds", 30)
    if type(max_items) is not int or not 1 <= max_items <= 200000 or type(seconds) is not int or not 1 <= seconds <= 300:
        raise ValueError("invalid_limit")
    policy = json.loads(api.read_policy(POLICY, POLICY_SHA).decode("utf-8"))
    if requested:
        targets = policy.get("targets") if isinstance(policy, dict) else None
        if not isinstance(targets, list) or any(not isinstance(item, dict) for item in targets):
            raise ValueError("invalid_policy")
        known = {item.get("id") for item in targets}
        if not set(requested) <= known:
            raise ValueError("invalid_action")
        policy = dict(policy, targets=[item for item in targets if item.get("id") in requested])
    result = disk_scan.scan(policy, api, os.environ, max_items=max_items, seconds=seconds, cancelled=cancelled)
    if cancelled():
        raise ValueError("cancelled")
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    for name in _COMMANDS:
        command = sub.add_parser(name)
        command.add_argument("--json", action="store_true")
        if name == "volume-analysis":
            command.add_argument("--volume", required=True)
            command.add_argument("--max-entries", type=int, default=100000)
            command.add_argument("--timeout-seconds", type=int, default=30)
        if name == "scan":
            command.add_argument("--targets")
            command.add_argument("--target-id", action="append", default=[])
            command.add_argument("--max-items", type=int, default=200000)
            command.add_argument("--timeout-seconds", type=int, default=30)
        if name == "estimate":
            command.add_argument("--source", required=True)
            command.add_argument("--destination", required=True)
            command.add_argument("--bytes", required=True)
            command.add_argument("--record-bytes", required=True)
    args = parser.parse_args(argv)
    request = vars(args)
    if args.action == "estimate":
        request["volume"] = request.pop("source")
        request["recordBytes"] = request.pop("record_bytes")
    if args.action == "volume-analysis":
        request["maxEntries"] = request.pop("max_entries")
        request["timeoutSeconds"] = request.pop("timeout_seconds")
    if args.action == "scan":
        target_file = request.pop("targets")
        if target_file and os.path.normcase(os.path.abspath(target_file)) != os.path.normcase(str(POLICY)):
            print("invalid target policy", file=sys.stderr)
            return 2
        request["targetIds"] = request.pop("target_id")
        request["maxItems"] = request.pop("max_items")
        request["timeoutSeconds"] = request.pop("timeout_seconds")
    try:
        print(json.dumps(execute(request), ensure_ascii=True, separators=(",", ":")))
    except (OSError, ValueError, TypeError, KeyError, UnicodeError):
        print("read-only disk inspection unavailable", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
