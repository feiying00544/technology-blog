"""Read-only, fail-closed groundwork for reviewing history exits.

This module grants no disposition authority. Historical references require a
closure verifier which is not implemented here; they are always rejected.
"""
from contextlib import ExitStack, contextmanager
import ctypes
import hashlib
import json
import ntpath
import os
import re
import stat

from . import formal_review, formal_successor, history_guard, history_v14_review
from .history_index import _path
from .history_registry import HistoryRegistryGuard
from .independent_registry import Index, _ancestors
from .independent_windows import pinned_directory_chain
from .legacy.manual_cleanup_retirement import read_decision_bytes
from .ordinary_windows import WindowsHandles

_SHA = re.compile(r"[0-9a-f]{64}\Z")
_EMPTY = Index(frozenset(), frozenset(), frozenset())
_FIELDS = frozenset(("path", "volume", "file_id", "size", "sha256", "loss",
                     "legacy_refs", "history_refs"))
_MAX_RECORD = 512 * 1024 * 1024


class _ReviewLease(dict):
    """Dictionary-compatible evidence with an explicit guarded checkpoint."""
    def __init__(self, value, check):
        super().__init__(value)
        self._check = check

    def recheck(self):
        if self._check is None:
            raise ValueError("history_review_not_held")
        self._check()

    def close(self):
        self._check = None


def _decision(raw, independent_pin):
    """Reparse exact pinned bytes and enforce the stricter history boundary."""
    decision = read_decision_bytes(raw, independent_pin)
    paths, identities = set(), set()
    for item in decision["targets"]:
        if not isinstance(item, dict) or set(item) != _FIELDS:
            raise ValueError("invalid_exit_target")
        path = item["path"]
        if (not isinstance(path, str) or _path(path) != path or path in paths
                or type(item["volume"]) is not int or not 0 < item["volume"] <= 0xffffffff
                or type(item["file_id"]) is not int or item["file_id"] <= 0
                or type(item["size"]) is not int or item["size"] < 0
                or not isinstance(item["sha256"], str) or not _SHA.fullmatch(item["sha256"])
                or not isinstance(item["loss"], str) or not item["loss"].strip()
                or any(ord(c) < 32 or ord(c) == 127 for c in item["loss"])
                or not isinstance(item["legacy_refs"], list)
                or not isinstance(item["history_refs"], list)):
            raise ValueError("invalid_exit_target")
        identity = (item["volume"], item["file_id"])
        if identity in identities:
            raise ValueError("duplicate_exit_identity")
        identities.add(identity)
        paths.add(path)
    return decision["targets"]


def _historical_index(held):
    """Reuse the complete index and aliases pinned by the original guard."""
    return held.history


def collect_history_references(held, targets):
    """Attribute every overlapping historical mapping while the guard is held.

    This is only a reference inventory. Unsupported aliases, keepers, source
    endpoints and ancestor overlaps remain protected and cannot be retired by
    this helper. It does not validate controls or grant execution authority.
    """
    if not isinstance(held, history_guard._Guard) or not held.opened:
        raise ValueError("history_guard_required")
    held.check()
    by_path = {item["path"]: item for item in targets}
    if len(by_path) != len(targets):
        raise ValueError("duplicate_exit_path")
    found = {path: [] for path in by_path}
    if not any(held.history.mapping_conflicts(path, path) for path in by_path):
        return found

    def overlaps(left, right):
        return (left == right or left.startswith(right.rstrip("\\") + "\\")
                or right.startswith(left.rstrip("\\") + "\\"))

    for pair in held.document["protectedAliases"]:
        if any(overlaps(path, endpoint) for endpoint in pair for path in by_path):
            raise ValueError("history_alias_protected")
    ancestors = set()
    for path in by_path:
        current = path
        while True:
            ancestors.add(current)
            parent = ntpath.dirname(current)
            if parent == current:
                break
            current = parent

    def reject_overlap(path):
        if path in ancestors:
            return True
        current = path
        while True:
            if current in by_path:
                return True
            parent = ntpath.dirname(current)
            if parent == current:
                return False
            current = parent

    relocation = {current: digest for _, current, digest in held.document["relocationMappings"]}
    if set(relocation) != set(held.paths):
        raise ValueError("history_reference_inventory_mismatch")
    for manifest_path in sorted(held.paths):
        with open(manifest_path, "rb") as stream:
            raw = stream.read(_MAX_RECORD + 1)
        if len(raw) > _MAX_RECORD:
            raise ValueError("history_record_too_large")
        manifest = formal_review.decode_json(raw)
        formal_review.validate_manifest(manifest)
        source_root = manifest["sourceRoot"]["canonicalPath"]
        destination_root = manifest["destinationRoot"]["canonicalPath"]
        for retained in manifest.get("retainedPaths", []):
            if reject_overlap(_path(ntpath.join(source_root, formal_review.relative(retained)))):
                raise ValueError("history_keeper_protected")
        for number, entry in enumerate(manifest["entries"]):
            source = _path(ntpath.join(source_root, formal_review.relative(entry["sourceRelativePath"])))
            destination = _path(ntpath.join(destination_root, formal_review.relative(entry["destinationRelativePath"])))
            keeper = entry.get("identicalRetainedPath")
            if keeper and reject_overlap(_path(ntpath.join(source_root, formal_review.relative(keeper)))):
                raise ValueError("history_keeper_protected")
            if reject_overlap(source):
                raise ValueError("history_source_protected")
            if destination in by_path:
                found[destination].append({"domain": "go-tool-archive-history-v1",
                    "manifest_path": manifest_path, "manifest_sha256": relocation[manifest_path],
                    "profile_id": manifest["profileId"], "batch_id": manifest["batchId"],
                    "entry_index": number, "role": "destination", "source_path": source,
                    "destination_path": destination, "size": entry["bytes"], "sha256": entry["sha256"]})
            elif reject_overlap(destination):
                raise ValueError("history_ancestor_protected")
    for path, references in found.items():
        if held.history.mapping_conflicts(path, path) and not references:
            raise ValueError("history_reference_unattributed")
    held.check()
    return found


def _hash_handle(api, handle):
    digest = hashlib.sha256()
    buffer = ctypes.create_string_buffer(1024 * 1024)
    received = ctypes.c_ulong()
    while True:
        if not api.k.ReadFile(handle, buffer, len(buffer), ctypes.byref(received), None):
            raise ctypes.WinError(ctypes.get_last_error())
        if not received.value:
            return digest.hexdigest()
        digest.update(buffer.raw[:received.value])


def _control_inventory(raw, expected_digest):
    """Decode a separately pinned, canonical and complete control inventory."""
    if (not isinstance(raw, bytes) or not isinstance(expected_digest, str)
            or not _SHA.fullmatch(expected_digest)
            or hashlib.sha256(raw).hexdigest() != expected_digest):
        raise ValueError("control_inventory_pin_mismatch")
    value = formal_review.decode_json(raw)
    if (not isinstance(value, dict) or set(value) != {"version", "directories", "files"}
            or value["version"] != 1 or type(value["version"]) is not int
            or raw != json.dumps(value, ensure_ascii=True, sort_keys=True,
                                 separators=(",", ":"), allow_nan=False).encode("ascii")):
        raise ValueError("invalid_control_inventory")
    dirs, files = value["directories"], value["files"]
    if (not isinstance(dirs, list) or not dirs or not isinstance(files, list) or not files
            or len(dirs) > 10000 or len(files) > 100000):
        raise ValueError("invalid_control_inventory")
    if (any(not isinstance(p, str) or _path(p) != p for p in dirs)
            or dirs != sorted(set(dirs))):
        raise ValueError("invalid_control_inventory")
    names = []
    for item in files:
        if (not isinstance(item, dict) or set(item) != {"path", "size", "sha256"}
                or not isinstance(item["path"], str) or _path(item["path"]) != item["path"]
                or type(item["size"]) is not int or not 0 <= item["size"] <= _MAX_RECORD
                or not isinstance(item["sha256"], str) or not _SHA.fullmatch(item["sha256"])
                or ntpath.dirname(item["path"]) not in dirs):
            raise ValueError("invalid_control_inventory")
        names.append(item["path"])
    if names != sorted(set(names)) or set(names) & set(dirs):
        raise ValueError("invalid_control_inventory")
    return value


@contextmanager
def hold_control_inventory(raw_inventory, expected_digest):
    """Pin all explicitly inventoried control directories and raw files.

    Directory contents must match exactly, including empty directories. The
    caller must select all applicable roots, independently pin the inventory and
    hold the relevant domain locks. This context grants no execution authority.
    """
    inventory = _control_inventory(raw_inventory, expected_digest)
    directories = set(inventory["directories"])
    expected = directories | {item["path"] for item in inventory["files"]}
    api = WindowsHandles()
    with ExitStack() as stack:
        for path in sorted(directories):
            stack.enter_context(pinned_directory_chain(path))
            handle = api.open(path, directory=True, lock_directory=True, ancestor=True)
            stack.callback(api.close, handle)
        actual = set()
        for directory in sorted(directories):
            with os.scandir(directory) as entries:
                for entry in entries:
                    info = entry.stat(follow_symlinks=False)
                    if entry.is_symlink() or getattr(info, "st_file_attributes", 0) & 0x400:
                        raise ValueError("control_inventory_reparse")
                    path = _path(entry.path)
                    if not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
                        raise ValueError("control_inventory_invalid_entry")
                    if path in actual:
                        raise ValueError("control_inventory_ambiguous_entry")
                    actual.add(path)
        roots = {path for path in directories if ntpath.dirname(path) not in directories}
        if actual != expected - roots:
            raise ValueError("control_inventory_contents_changed")
        contents = {}
        for item in inventory["files"]:
            handle = api.open_index_readonly(item["path"])
            stack.callback(api.close, handle)
            before = api.inspect(handle, directory=False)
            if before[2] != item["size"]:
                raise ValueError("control_inventory_file_changed")
            data, digest = bytearray(), hashlib.sha256()
            buffer = ctypes.create_string_buffer(1024 * 1024)
            count = ctypes.c_ulong()
            while True:
                if not api.k.ReadFile(handle, buffer, len(buffer), ctypes.byref(count), None):
                    raise ctypes.WinError(ctypes.get_last_error())
                if not count.value:
                    break
                data.extend(buffer.raw[:count.value])
                if len(data) > item["size"]:
                    raise ValueError("control_inventory_file_changed")
            digest.update(data)
            if (len(data) != item["size"] or digest.hexdigest() != item["sha256"]
                    or api.inspect(handle, directory=False) != before):
                raise ValueError("control_inventory_file_changed")
            contents[item["path"]] = bytes(data)
        yield contents


def review_archived_history_reference(history, target):
    """Compare one archived endpoint with an explicitly supplied evidence set.

    The caller must independently authenticate and pin every evidence input,
    check final reports, and enumerate all history references. This integrity
    result does not provide an exit, alter the guard, or establish that the
    current endpoint is unchanged.
    """
    checked, evidence = formal_review._verified_history_projection(**history)
    if checked["status"] != "matching_integrity_evidence":
        raise ValueError("history_transaction_not_closed")
    manifest = history["manifest"]
    matches = []
    for number, entry in enumerate(manifest["entries"]):
        destination = _path(ntpath.join(manifest["destinationRoot"]["canonicalPath"],
                                        formal_review.relative(entry["destinationRelativePath"])))
        if destination == target["path"]:
            matches.append((number, entry))
    if len(matches) != 1:
        raise ValueError("history_target_mapping_mismatch")
    number, entry = matches[0]
    observation = evidence.get(formal_review._key(entry["sourceRelativePath"]))
    identity = "windows-volume-%08x:%016x" % (target["volume"], target["file_id"])
    if (entry.get("bytesKnown") is not True or entry.get("bytes") != target["size"]
            or entry.get("sha256") != target["sha256"]
            or not isinstance(observation, dict) or observation.get("kind") != "file"
            or observation.get("identity") != identity or observation.get("bytes") != target["size"]
            or observation.get("sha256") != target["sha256"]):
        raise ValueError("history_archived_identity_mismatch")
    return {"status": "matching_archived_evidence", "entry_index": number,
            "profile_id": manifest["profileId"], "batch_id": manifest["batchId"],
            "source_path": _path(ntpath.join(manifest["sourceRoot"]["canonicalPath"],
                                              formal_review.relative(entry["sourceRelativePath"]))),
            "destination_path": target["path"], "canExecute": False,
            "requires_pinned_complete_evidence": True}


def review_control_bound_history(contents, raw_inventory, inventory_digest, manifest_path, target):
    """Review a single-approval Go archive from a held complete inventory.

    This narrow format rejects unknown controls, successor chains, extra
    consumed approvals and partial transactions. The caller must supply bytes
    from hold_control_inventory while holding the domain guard and still match
    every returned reference against the independently pinned decision.
    """
    inventory = _control_inventory(raw_inventory, inventory_digest)
    manifest_path = _path(manifest_path)
    files = {item["path"] for item in inventory["files"]}
    if set(contents) != files or manifest_path not in files:
        raise ValueError("history_controls_incomplete")
    manifest = formal_review.decode_json(contents[manifest_path])
    formal_review.validate_manifest(manifest)
    if ntpath.basename(manifest_path) != "manifest.json":
        raise ValueError("history_controls_invalid")
    root = ntpath.dirname(manifest_path)
    sidecar = _path(ntpath.join(manifest["destinationRoot"]["canonicalPath"],
                                ".workspace-archive-" + manifest["batchId"]))
    dirs = {root, sidecar, ntpath.join(root, "plans"), ntpath.join(root, "consumed"),
            ntpath.join(root, "results")}
    if set(inventory["directories"]) != dirs:
        raise ValueError("history_control_directories_mismatch")
    consumed = [p for p in files if ntpath.dirname(p) == ntpath.join(root, "consumed")]
    if len(consumed) != 1 or not re.fullmatch(r"[0-9a-f]{64}\.json", ntpath.basename(consumed[0])):
        raise ValueError("history_control_consumption_mismatch")
    aid = ntpath.basename(consumed[0])[:-5]
    def at(directory, name):
        return ntpath.join(directory, name)
    sidecar_names = {"manifest.json", "source-manifest.original", "restore-map.json",
                     "archive-result.jsonl", "approval-" + aid + ".json",
                     "archive-result-" + aid + ".jsonl", "final-" + aid + ".json"}
    legacy14 = manifest.get("toolVersion") == "1.4.0"
    if legacy14:
        root_names = {"manifest.json", "session-link.md"}
    else:
        root_names = {"manifest.json", "archive-plan.json", "archive-plan-host.json"}
        sidecar_names.update({"consumption-" + aid + ".json", "restore-success-" + aid + ".jsonl"})
    if ({ntpath.basename(p) for p in files if ntpath.dirname(p) == sidecar} != sidecar_names
            or {ntpath.basename(p) for p in files if ntpath.dirname(p) == root} != root_names
            or {ntpath.basename(p) for p in files if ntpath.dirname(p) == ntpath.join(root, "results")} != {aid + ".json"}):
        raise ValueError("history_control_members_mismatch")
    plans = {ntpath.basename(p) for p in files if ntpath.dirname(p) == ntpath.join(root, "plans")}
    if (aid + ".json" not in plans or (legacy14 and plans != {aid + ".json"})
            or any(not re.fullmatch(r"[0-9a-f]{64}\.json", name) for name in plans)):
        raise ValueError("history_control_plans_mismatch")
    def data(directory, name):
        return contents[at(directory, name)]
    def obj(directory, name):
        return formal_review.decode_json(data(directory, name))
    approval = obj(sidecar, "approval-" + aid + ".json")
    final = obj(sidecar, "final-" + aid + ".json")
    issued, consumed = obj(at(root, "plans"), aid + ".json"), obj(at(root, "consumed"), aid + ".json")
    result_mirror = obj(at(root, "results"), aid + ".json")
    if legacy14:
        if data(at(root, "plans"), aid + ".json") != data(at(root, "consumed"), aid + ".json"):
            raise ValueError("legacy_consumed_bytes_mismatch")
        checked = history_v14_review.review(manifest, obj(sidecar, "manifest.json"),
            data(sidecar, "source-manifest.original"), obj(sidecar, "restore-map.json"), approval,
            issued, consumed, data(sidecar, "archive-result.jsonl"),
            data(sidecar, "archive-result-" + aid + ".jsonl"), final, result_mirror, target)
        checked.update(profile_id=manifest["profileId"], batch_id=manifest["batchId"])
    else:
        # The original state root is a historical identity, never an active root.
        history = dict(manifest=manifest, saved_manifest=obj(sidecar, "manifest.json"),
            original=data(sidecar, "source-manifest.original"), restore_map=obj(sidecar, "restore-map.json"),
            journal=data(sidecar, "archive-result.jsonl"), mirrors={aid: data(sidecar, "archive-result-" + aid + ".jsonl")},
            approvals={aid: approval}, proofs={aid: obj(sidecar, "consumption-" + aid + ".json")},
            indexes={aid: data(sidecar, "restore-success-" + aid + ".jsonl")},
            state_root=r"F:\code\go-tool\verify\workspace-archive", issued={aid: issued}, consumed={aid: consumed})
        checked = review_archived_history_reference(history, target)
        if final != result_mirror:
            raise ValueError("history_result_mirror_mismatch")
        records = [formal_review.decode_json(line) for line in history["journal"].splitlines()]
        formal_successor._final(approval, final, records)
    return {"domain": "go-tool-archive-history-v1", "manifest_path": manifest_path,
            "manifest_sha256": hashlib.sha256(contents[manifest_path]).hexdigest(),
            "profile_id": checked["profile_id"], "batch_id": checked["batch_id"],
            "entry_index": checked["entry_index"], "role": "destination",
            "source_path": checked["source_path"], "destination_path": checked["destination_path"],
            "size": target["size"], "sha256": target["sha256"], "evidence_sha256": inventory_digest}


def _inspect_targets(held, registry, targets):
    api = WindowsHandles()
    with ExitStack() as target_stack:
        opened = []
        for item in targets:
            target_stack.enter_context(pinned_directory_chain(ntpath.dirname(item["path"])))
            handle = api.open_index_readonly(item["path"])
            target_stack.callback(api.close, handle)
            info = api.inspect(handle, directory=False)
            if (info[:3] != (item["volume"], item["file_id"], item["size"])
                    or _hash_handle(api, handle) != item["sha256"]
                    or api.inspect(handle, directory=False) != info):
                raise ValueError("exit_target_changed")
            opened.append((handle, info))
        held.check()
        registry.check()
        for handle, info in opened:
            if api.inspect(handle, directory=False) != info:
                raise ValueError("exit_target_changed")


@contextmanager
def _hold_reviewed_history(held, decision_bytes, independent_pin, inventories, require_targets):
    """Hold reviewed historical controls for preflight or postverification.

    Inventories maps each evidence digest in the pinned decision to the exact
    canonical inventory bytes. The caller must hold the legacy domain and its
    reviewed references, the decision and independent pin, and recheck the
    exclusively opened target at the operation boundary.
    """
    if (not isinstance(held, history_guard._Guard) or not held.opened
            or held.selection.index != _EMPTY or not isinstance(inventories, dict)):
        raise ValueError("history_guard_required")
    targets = _decision(decision_bytes, independent_pin)
    paths = frozenset(("windows-volume-%08x" % item["volume"], item["path"])
                      for item in targets)
    selected = Index(paths, frozenset(_ancestors(paths)), frozenset())
    with ExitStack() as stack:
        registry = HistoryRegistryGuard(held.state, selected)
        stack.callback(registry.close)
        registry.check()
        actual = collect_history_references(held, targets)
        expected_digests = set()
        held_inventories = {}
        for target in targets:
            remaining = list(actual[target["path"]])
            for reference in target["history_refs"]:
                if not isinstance(reference, dict) or set(reference) != {
                        "domain", "manifest_path", "manifest_sha256", "profile_id", "batch_id",
                        "entry_index", "role", "source_path", "destination_path", "size", "sha256", "evidence_sha256"}:
                    raise ValueError("history_reference_mismatch")
                if (type(reference["entry_index"]) is not int or reference["entry_index"] < 0
                        or type(reference["size"]) is not int or reference["size"] < 0
                        or any(not isinstance(reference[key], str) for key in (
                            "domain", "manifest_path", "manifest_sha256", "profile_id", "batch_id", "role",
                            "source_path", "destination_path", "sha256", "evidence_sha256"))):
                    raise ValueError("history_reference_mismatch")
                digest = reference["evidence_sha256"]
                if not isinstance(digest, str) or not _SHA.fullmatch(digest) or digest not in inventories:
                    raise ValueError("history_inventory_missing")
                base = {key: value for key, value in reference.items() if key != "evidence_sha256"}
                if base not in remaining:
                    raise ValueError("history_reference_mismatch")
                remaining.remove(base)
                expected_digests.add(digest)
                if digest not in held_inventories:
                    raw = inventories[digest]
                    held_inventories[digest] = (raw, stack.enter_context(hold_control_inventory(raw, digest)))
                raw, contents = held_inventories[digest]
                if review_control_bound_history(contents, raw, digest, reference["manifest_path"], target) != reference:
                    raise ValueError("history_reference_mismatch")
            if remaining:
                raise ValueError("history_reference_mismatch")
        if set(inventories) != expected_digests:
            raise ValueError("history_inventory_unreferenced")
        if require_targets:
            _inspect_targets(held, registry, targets)
        else:
            held.check()
            registry.check()
        def recheck():
            if _decision(decision_bytes, independent_pin) != targets:
                raise ValueError("exit_decision_changed")
            registry.check()
            held.check()
        lease = _ReviewLease({"status": "reviewed_history_references", "target_count": len(targets),
                              "decision_sha256": independent_pin, "canExecute": False,
                              "requires_target_recheck": True,
                              "targets_observed": require_targets,
                              "verified_history_refs": [ref for item in targets for ref in item["history_refs"]]}, recheck)
        try:
            yield lease
        finally:
            try:
                lease.recheck()
            finally:
                lease.close()


@contextmanager
def hold_reviewed_history_references(held, decision_bytes, independent_pin, inventories):
    """Hold reviewed history and check targets before an operation."""
    with _hold_reviewed_history(held, decision_bytes, independent_pin, inventories, True) as lease:
        yield lease


@contextmanager
def hold_reviewed_history_postverify(held, decision_bytes, independent_pin, inventories):
    """Hold reviewed history after an operation, without observing targets.

    The caller must independently verify the completed receipt and safely
    observe every target and remaining keeper. This lease grants no authority.
    """
    with _hold_reviewed_history(held, decision_bytes, independent_pin, inventories, False) as lease:
        yield lease


@contextmanager
def hold_no_history_references(held, decision_bytes, independent_pin):
    """Hold and inspect an exact no-history-reference selection under a guard.

    The caller must separately validate legacy references and user authority.
    The original guard must already hold its domain with an empty selection;
    this function independently checks the *full* target index against the
    live registry. It never permits an existing historical reference to exit.
    Target and parent handles intentionally close before yield. The executor
    must retain both domains and the pinned decision, open each target
    exclusively, and recheck its identity and hash at the operation boundary.
    """
    if (not isinstance(held, history_guard._Guard) or not held.opened
            or held.selection.index != _EMPTY):
        raise ValueError("history_guard_required")
    targets = _decision(decision_bytes, independent_pin)
    paths = frozenset(("windows-volume-%08x" % item["volume"], item["path"])
                      for item in targets)
    selected = Index(paths, frozenset(_ancestors(paths)), frozenset())
    with ExitStack() as stack:
        held.check()
        registry = HistoryRegistryGuard(held.state, selected)
        stack.callback(registry.close)
        registry.check()
        history = _historical_index(held)
        for item in targets:
            if item["history_refs"] or history.mapping_conflicts(item["path"], item["path"]):
                raise ValueError("history_reference_closure_unavailable")
        _inspect_targets(held, registry, targets)
        try:
            yield {"status": "no_history_references", "target_count": len(targets),
                   "decision_sha256": independent_pin, "canExecute": False,
                   "requires_target_recheck": True}
        finally:
            if _decision(decision_bytes, independent_pin) != targets:
                raise ValueError("exit_decision_changed")
            registry.check()
            held.check()
