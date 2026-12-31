"""Ephemeral workbench bridge for independent build ordinary archives.

Selections, confirmation digests, and progress exist only in process memory
and on the inherited pipes. This module never writes archive control records.
"""
from __future__ import annotations

from contextlib import ExitStack
import hashlib
import json
import ntpath
import os
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(r"F:\code\go-tool\build")))
import independent_archive_direct_state as lifecycle
import independent_archive_workbench as workbench
import independent_build as build
import independent_build_common as common
import independent_build_win as win
from . import independent_execute as engine

MAX_INPUT = 32 * 1024 * 1024
MAX_SELECTION = 100_000
ALLOWED = frozenset({"gocache", "tmp", "executable"})


def decode_request(data):
    if len(data) > MAX_INPUT:
        raise ValueError("direct_input_limit")
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate_json_key")
            result[key] = value
        return result
    def invalid_constant(_):
        raise ValueError("invalid_json_constant")
    return json.loads(data, object_pairs_hook=unique, parse_constant=invalid_constant)


def _canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode("ascii")


def _payload(plan):
    value = _canonical(plan) + b"\n"
    if len(value) > MAX_INPUT:
        raise ValueError("direct_input_limit")
    return value


def _selection_count(selected):
    if not isinstance(selected, list) or not selected:
        raise ValueError("invalid_selection")
    if len(selected) > MAX_SELECTION:
        raise ValueError("direct_selection_limit")


def _receipt(stack, path, session, batch):
    _, marker = build._bound_record(stack, path / "marker.dpapi", "marker", session, batch)
    receipt, _ = build._bound_record(stack, path / "build.dpapi", "build", session, batch)
    if receipt.get("state") != "success" or receipt.get("marker_sha256") != marker:
        raise ValueError("invalid_build_receipt")
    lifecycle.inventory(receipt)
    return receipt


def _source_locked(path, session, batch, selected=frozenset()):
    if any(os.path.lexists(path / name) for name in ("finish.dpapi", "inventory.json", "archive-candidates.csv")):
        raise ValueError("legacy_or_incomplete_finish")
    with ExitStack() as stack:
        receipt = _receipt(stack, path, session, batch)
        saved, directories = lifecycle.inventory(receipt)
        if not selected.issubset({item["path"] for item in saved}):
            raise ValueError("selection_not_in_inventory")
        if any(workbench.category(name) not in ALLOWED for name in selected):
            raise ValueError("protected_selection")
        actual, actual_dirs = common.snapshot(path, excluded=frozenset({"marker.dpapi", "build.dpapi"}), hash_paths=selected)
        return receipt, saved, directories, actual, actual_dirs


def _compare(saved, directories, actual, actual_dirs):
    expected = {entry["path"]: entry for entry in saved}
    observed = {entry["path"]: entry for entry in actual}
    missing = sorted(set(expected) - set(observed))
    extra = sorted(set(observed) - set(expected))
    changed = sorted(name for name in set(expected) & set(observed)
                     if expected[name]["bytes"] != observed[name]["bytes"]
                     or ("sha256" in observed[name] and expected[name]["sha256"] != observed[name]["sha256"]))
    return missing, extra, changed, directories != actual_dirs


def _target(source, session, batch, supplied=None):
    standard = lifecycle.destination_path(session, batch)
    if supplied is None:
        return standard
    if not isinstance(supplied, str) or not ntpath.isabs(supplied) or ntpath.normpath(supplied) != supplied:
        raise ValueError("invalid_destination")
    target = Path(supplied)
    same = ntpath.normcase(str(target)) == ntpath.normcase(str(standard))
    historical_standard = Path(r"F:\tmp") / "go-tool-archive" / session / batch
    historical = (ntpath.normcase(str(target)) == ntpath.normcase(str(historical_standard)) or
                  (ntpath.normcase(str(target.parent)) == ntpath.normcase(r"F:\tmp")
                  and target.name.casefold().startswith("go-tool-archive-")
                  and target.name.casefold().endswith("-" + batch.casefold())))
    if not same and not historical:
        raise ValueError("destination_not_bound_to_batch")
    if ntpath.normcase(str(target)) == ntpath.normcase(str(source)):
        raise ValueError("invalid_destination")
    for item in reversed((target, *target.parents)):
        common.checked(item, True)
    return target


def _target_file_matches(target, record):
    current = target
    try:
        for part in record["path"].split("/")[:-1]:
            current = current / part
            common.checked(current, True)
        current = current / record["path"].split("/")[-1]
        with win.locked_parent_chain(current):
            size, digest = common.file_digest(current)
        return "verified" if size == record["bytes"] and digest == record["sha256"] else "different"
    except FileNotFoundError:
        return "missing"
    except (OSError, ValueError):
        return "unreadable"


def _target_presence(target, name):
    current = target
    try:
        parts = name.split("/")
        for part in parts[:-1]:
            current = current / part
            common.checked(current, True)
        common.checked(current / parts[-1], False)
        return "present"
    except FileNotFoundError:
        return "missing"
    except (OSError, ValueError):
        return "unreadable"


def _endpoints(target, saved, missing):
    original = {entry["path"]: entry for entry in saved}
    counts = {"target_verified": 0, "target_missing": 0, "target_different": 0,
              "target_unreadable": 0, "protected_missing": 0, "source_present": 0,
              "both_present": 0, "source_present_target_unreadable": 0,
              "default_total": 0, "default_target_verified": 0}
    counts["default_total"] = sum(workbench.category(item["path"]) in ("gocache", "tmp") for item in saved)
    for name in missing:
        if workbench.category(name) not in ALLOWED:
            counts["protected_missing"] += 1
            continue
        status = _target_file_matches(target, original[name])
        counts["target_" + status] += 1
        if status == "verified" and workbench.category(name) in ("gocache", "tmp"):
            counts["default_target_verified"] += 1
    missing_set = set(missing)
    for item in saved:
        name = item["path"]
        if name in missing_set or workbench.category(name) not in ALLOWED:
            continue
        status = _target_presence(target, name)
        counts[{"present": "both_present", "missing": "source_present",
                "unreadable": "source_present_target_unreadable"}[status]] += 1
    return counts


def _state(missing, extra, changed, dirs_changed, exists, explicit, endpoints):
    state = "ready" if not (missing or extra or changed or dirs_changed or exists or explicit) else "changed"
    if endpoints:
        conflict = (extra or changed or dirs_changed or endpoints["target_missing"] or endpoints["target_different"]
                    or endpoints["target_unreadable"] or endpoints["protected_missing"] or endpoints["both_present"]
                    or endpoints["source_present_target_unreadable"])
        if conflict:
            return "conflict"
        if endpoints["target_verified"]:
            return ("archived_default" if endpoints["default_total"] > 0
                    and endpoints["default_target_verified"] == endpoints["default_total"] else "partial")
    return state


def _inspect_locked(path, session, batch, destination_dir=None):
    """Inspect while the caller holds the source batch lease."""
    receipt, saved, directories, actual, actual_dirs = _source_locked(path, session, batch)
    missing, extra, changed, dirs_changed = _compare(saved, directories, actual, actual_dirs)
    exists = lifecycle.destination_exists(session, batch)
    target = _target(path, session, batch, destination_dir) if destination_dir else lifecycle.destination_path(session, batch)
    endpoints = _endpoints(target, saved, missing) if destination_dir or exists else None
    state = _state(missing, extra, changed, dirs_changed, exists, bool(destination_dir), endpoints)
    return {"schema": 1, "operation": "inspect", "state": state, "source_dir": str(path),
            "destination_dir": str(target), "missing_count": len(missing), "extra_count": len(extra),
            "changed_count": len(changed), "directories_changed": dirs_changed, "endpoints": endpoints,
            "entries": [{**item, "category": workbench.category(item["path"])} for item in saved]}


def inspect(source_dir, destination_dir=None):
    path, session, batch = build._location(source_dir)
    with win.batch_lease(path):
        return _inspect_locked(path, session, batch, destination_dir)


def _plan(request):
    source, session, batch = build._location(request.get("source_dir"))
    if ntpath.normcase(str(source.parent.parent)) != ntpath.normcase(str(build.SESSION_ROOT)):
        raise ValueError("historical_batch_read_only")
    selected = request.get("selected_paths")
    attested, important = request.get("executable_attested"), request.get("important_requested")
    if type(attested) is not bool or type(important) is not bool:
        raise ValueError("invalid_selection")
    if important:
        raise ValueError("important_requires_legacy_workflow")
    _selection_count(selected)
    names = [common.relative_name(name) for name in selected]
    if len({name.casefold() for name in names}) != len(names):
        raise ValueError("duplicate_selection")
    if any(workbench.category(name) not in ALLOWED for name in names):
        raise ValueError("protected_selection")
    if any(workbench.category(name) == "executable" for name in names) and not attested:
        raise ValueError("executable_attestation_required")
    with win.batch_lease(source):
        # Execution validates selected hashes before moving any file.
        _, saved, directories, actual, actual_dirs = _source_locked(source, session, batch)
        missing, extra, changed, dirs_changed = _compare(saved, directories, actual, actual_dirs)
        if missing or extra or changed or dirs_changed or lifecycle.destination_exists(session, batch):
            raise ValueError("batch_changed_or_archived")
        lookup = {item["path"]: item for item in saved}
        entries = [{"sourceRelativePath": name, "destinationRelativePath": name,
                    "bytes": lookup[name]["bytes"], "sha256": lookup[name]["sha256"],
                    "category": workbench.category(name)}
                   for name in sorted(names, key=lambda name: (workbench.category(name) == "executable", name))]
    pin = request.get("policy_pin", "")
    if not isinstance(pin, str) or (pin and not re.fullmatch(r"[0-9a-f]{64}", pin)):
        raise ValueError("invalid_history_policy_pin")
    return {"schemaVersion": 1, "sourceRoot": str(source), "destinationRoot": str(lifecycle.destination_path(session, batch)),
            "stateRoot": str(build.REPO / ".local" / "archive" / "state"), "policyPin": pin,
            "entries": entries, "attestExecutable": attested}


def prepare(request):
    plan = _plan(request)
    payload = _payload(plan)
    return {"schema": 1, "operation": "prepare", "state": "review", "source_dir": plan["sourceRoot"],
            "destination_dir": plan["destinationRoot"], "entry_count": len(plan["entries"]),
            "total_bytes": sum(item["bytes"] for item in plan["entries"]),
            "approval_digest": hashlib.sha256(payload[:-1]).hexdigest(), "authorization": "none"}


def _validate_locked(plan):
    source, session, batch = build._location(plan["sourceRoot"])
    _, saved, directories, actual, actual_dirs = _source_locked(source, session, batch)
    missing, extra, changed, dirs_changed = _compare(saved, directories, actual, actual_dirs)
    if missing or extra or changed or dirs_changed or lifecycle.destination_exists(session, batch):
        raise ValueError("batch_changed_or_archived")
    lookup = {item["path"]: item for item in saved}
    for item in plan["entries"]:
        baseline = lookup.get(item["sourceRelativePath"])
        if (baseline is None or baseline["bytes"] != item["bytes"] or baseline["sha256"] != item["sha256"]
                or workbench.category(baseline["path"]) != item["category"]):
            raise ValueError("selection_changed")
    executable = lookup.get("out/go-tool.exe")
    if executable is None:
        raise ValueError("invalid_build_inventory")
    return executable


def execute(request):
    plan = _plan(request)
    payload = _payload(plan)
    approval = request.get("approval_digest")
    if not isinstance(approval, str) or not re.fullmatch(r"[0-9a-f]{64}", approval) or approval != hashlib.sha256(payload[:-1]).hexdigest():
        raise ValueError("selection_approval_mismatch")
    def emit(event):
        print(json.dumps(event, ensure_ascii=True, separators=(",", ":")), flush=True)
    result = engine.execute(plan, lambda: win.batch_lease(Path(plan["sourceRoot"])), _validate_locked, emit)
    emit(result)
    if result["state"] != "completed":
        raise ValueError("direct_execution_stopped")
    return None


def main(request):
    if not isinstance(request, dict):
        raise ValueError("invalid_request")
    action = request.get("action")
    if action == "capabilities":
        return {"schema": 1, "operation": "capabilities", "contractRevision": 1,
                "inspect": True, "endpoints": True, "prepare": True, "execute": False,
                "executeReason": "independent_policy_pin_and_active_history_domain_required",
                "goRuntimeRequired": False, "automaticRuntimeBuild": False}
    if action == "inspect":
        return inspect(request.get("source_dir"))
    if action == "endpoints":
        result = inspect(request.get("source_dir"), request.get("destination_dir"))
        result["operation"] = "endpoints"
        return result
    if action == "prepare":
        return prepare(request)
    if action == "execute":
        return execute(request)
    raise ValueError("invalid_action")


if __name__ == "__main__":
    try:
        line = sys.stdin.buffer.readline(MAX_INPUT + 1)
        if len(line) > MAX_INPUT:
            raise ValueError("direct_input_limit")
        response = main(decode_request(line))
        if response is not None:
            print(json.dumps(response, ensure_ascii=True, separators=(",", ":")), flush=True)
    except Exception as error:
        message = str(error)
        code = message if isinstance(error, ValueError) and re.fullmatch(r"[a-z][a-z0-9_]{0,79}", message) else "unexpected_error"
        print(json.dumps({"schema": 1, "error": code}, separators=(",", ":")), file=sys.stderr, flush=True)
        raise SystemExit(1)
