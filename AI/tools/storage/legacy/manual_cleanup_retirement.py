"""Read-only attribution of legacy keeper obligations.

These records are evidence only. They do not approve retirement or authorize
registration or deletion. Callers must independently validate the complete
registry, signed controls, receipts and live identities under the operation lock.
"""

import contextlib
import csv
import hashlib
import io
import json
import ntpath
import os
from pathlib import Path
import re
import sys
import threading


_SHA = re.compile(r"[0-9a-f]{64}\Z")
_TARGET_FIELDS = frozenset(("path", "volume", "file_id", "size", "sha256", "loss",
                            "legacy_refs", "history_refs"))
_CONFIRMATION = threading.local()


def _review_notice(message):
    try:
        print(message, file=sys.stderr, flush=True)
    except Exception:
        pass


def read_decision_bytes(raw, independent_digest):
    """Decode exact independently pinned canonical bytes; grants no authority.

    The caller supplies the digest from its independent trusted control and must
    pin and re-read the same bytes across the complete guarded operation.
    """
    if (not isinstance(raw, bytes) or not 0 < len(raw) <= 32 * 1024 * 1024 or
            not isinstance(independent_digest, str) or not _SHA.fullmatch(independent_digest) or
            hashlib.sha256(raw).hexdigest() != independent_digest):
        raise ValueError("retirement_decision_pin_mismatch")

    def unique_pairs(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate_retirement_decision_key")
            result[key] = value
        return result

    def reject_constant(value):
        raise ValueError("invalid_retirement_json_constant")

    try:
        decision = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_pairs,
                              parse_constant=reject_constant)
        canonical = json.dumps(decision, ensure_ascii=True, sort_keys=True,
                               separators=(",", ":"), allow_nan=False).encode("utf-8")
    except (UnicodeError, TypeError, ValueError, RecursionError) as exc:
        raise ValueError("invalid_retirement_decision") from exc
    if raw != canonical:
        raise ValueError("noncanonical_retirement_decision")
    if (not isinstance(decision, dict) or set(decision) != {"version", "targets"} or
            type(decision["version"]) is not int or decision["version"] != 1 or
            not isinstance(decision["targets"], list) or not 0 < len(decision["targets"]) <= 50000):
        raise ValueError("invalid_retirement_decision")
    paths, identities = set(), set()
    references = 0
    for target in decision["targets"]:
        if not isinstance(target, dict) or set(target) != _TARGET_FIELDS:
            raise ValueError("invalid_retirement_target")
        path, sha, loss = target["path"], target["sha256"], target["loss"]
        numbers = (target["volume"], target["file_id"], target["size"])
        if (not isinstance(path, str) or not re.match(r"^[a-z]:\\", path) or
                ntpath.normcase(ntpath.normpath(path)) != path or len(path) > 32000 or
                any(ord(char) < 32 or ord(char) == 127 or char in '<>"|?*' for char in path) or
                ':' in path[2:] or any(part.endswith((' ', '.')) for part in path[3:].split('\\')) or
                any(type(value) is not int or value < 0 for value in numbers) or
                not isinstance(sha, str) or not _SHA.fullmatch(sha) or
                not isinstance(loss, str) or not loss.strip() or len(loss) > 4096 or
                any(ord(char) < 32 or ord(char) == 127 for char in loss) or
                not isinstance(target["legacy_refs"], list) or not isinstance(target["history_refs"], list) or
                any(not isinstance(ref, dict) for ref in target["legacy_refs"] + target["history_refs"])):
            raise ValueError("invalid_retirement_target")
        identity = numbers[:2]
        if path in paths or identity in identities:
            raise ValueError("duplicate_retirement_target")
        paths.add(path)
        identities.add(identity)
        references += len(target["legacy_refs"]) + len(target["history_refs"])
        if references > 500000:
            raise ValueError("too_many_retirement_references")
    return decision


def manual_v1_draft(decision_bytes, decision_digest):
    """Create deterministic file-only proposal bytes, without registering them.

    The retirement marker is a reference, never proof of approval. Any future
    consumer must separately authenticate the decision and apply all guards.
    """
    decision = read_decision_bytes(decision_bytes, decision_digest)
    stream = io.StringIO(newline="")
    fields = ("archive_path", "root", "bytes", "sha256", "keepers_json",
              "purpose", "rebuild_basis", "loss_description")
    writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    for item in decision["targets"]:
        writer.writerow({"archive_path": item["path"], "root": ntpath.dirname(item["path"]),
                         "bytes": item["size"], "sha256": item["sha256"],
                         "keepers_json": "[]", "purpose": "historical-retirement",
                         "rebuild_basis": "retirement:" + decision_digest,
                         "loss_description": item["loss"]})
    return stream.getvalue().encode("utf-8")


def check_manual_v1_draft(core, csv_bytes, decision_bytes, decision_digest):
    """Check the exact decision-derived file list without registering it.

    This verifies content and existing path rules only. It is not a trusted
    decision pin, completed-source proof, history guard, or execution permit.
    """
    if not isinstance(csv_bytes, bytes) or csv_bytes != manual_v1_draft(decision_bytes, decision_digest):
        raise ValueError("retirement_manifest_mismatch")
    decision = read_decision_bytes(decision_bytes, decision_digest)
    parsed = core.parse_manifest(csv_bytes)
    if parsed.get("schema") != "manual-v1" or len(parsed.get("rows", [])) != len(decision["targets"]):
        raise ValueError("retirement_manifest_invalid")
    return {"manifest_sha256": hashlib.sha256(csv_bytes).hexdigest(),
            "decision_sha256": decision_digest, "file_count": len(decision["targets"]),
            "canExecute": False}


class _FixedControlLease(dict):
    """Held controls tied to one manual-lock identity; no execution authority."""

    def __init__(self, values, core, token, chain, records):
        super().__init__(values)
        self._core, self._token, self._chain, self._records = core, token, chain, records
        self._active = True

    def recheck(self):
        core = self._core
        if (not self._active or not core.operation_lock_held() or
                core.operation_lock_token() is not self._token):
            raise ValueError("retirement_control_lease_inactive")
        api, _, chain = self._chain
        for handle, identity in chain:
            if api.ancestor_identity(handle) != identity:
                raise ValueError("retirement_control_parent_changed")
        for handle, metadata, expected in self._records:
            if core.get_info(handle, False) != metadata:
                raise ValueError("retirement_control_changed")
            digest, raw = core.read_handle(handle, len(expected))
            if raw != expected or digest != hashlib.sha256(expected).hexdigest() or core.get_info(handle, False) != metadata:
                raise ValueError("retirement_control_changed")


@contextlib.contextmanager
def hold_fixed_retirement_controls(core):
    """Hold the one fixed decision, manual list and independent pin as read-only.

    This helper never creates controls or approves them. The pin must be written
    by a separate explicitly authorized review process. It is not itself a
    cryptographic signature or permission to execute.
    """
    from AI.tools.storage.independent_windows import pinned_directory_chain, pinned_json
    from AI.tools.storage.ordinary_windows import WindowsHandles

    if not core.operation_lock_held():
        raise ValueError("manual_cleanup_lock_required")
    token = core.operation_lock_token()
    if token is None:
        raise ValueError("manual_cleanup_lock_required")
    base = core.PROJECT / ".local" / "preserved" / "manual-retirement"
    decision_path = str(base / "decision.json")
    pin_path = str(base / "independent-pin.json")
    manifest_path = str(base / "manual-v1.csv")
    with contextlib.ExitStack() as stack:
        chain = stack.enter_context(pinned_directory_chain(str(base)))
        pin, pin_identity = stack.enter_context(pinned_json(pin_path, 65536, with_identity=True))
        if (not isinstance(pin, dict) or set(pin) != {"version", "decision_sha256", "manifest_sha256"} or
                type(pin["version"]) is not int or pin["version"] != 1 or
                not isinstance(pin["decision_sha256"], str) or not _SHA.fullmatch(pin["decision_sha256"]) or
                not isinstance(pin["manifest_sha256"], str) or not _SHA.fullmatch(pin["manifest_sha256"])):
            raise ValueError("invalid_retirement_pin")
        pinned_decision, decision_identity = stack.enter_context(
            pinned_json(decision_path, 16 * 1024 * 1024, with_identity=True))
        with open(decision_path, "rb") as stream:
            decision_bytes = stream.read(16 * 1024 * 1024 + 1)
        parsed = read_decision_bytes(decision_bytes, pin["decision_sha256"])
        if parsed != pinned_decision:
            raise ValueError("retirement_decision_changed")
        api = WindowsHandles()
        manifest_handle = api.open_index_readonly(manifest_path)
        stack.callback(api.close, manifest_handle)
        with open(manifest_path, "rb") as stream:
            manifest_bytes = stream.read(16 * 1024 * 1024 + 1)
        if hashlib.sha256(manifest_bytes).hexdigest() != pin["manifest_sha256"]:
            raise ValueError("retirement_manifest_pin_mismatch")
        summary = check_manual_v1_draft(core, manifest_bytes, decision_bytes, pin["decision_sha256"])
        with open(pin_path, "rb") as stream:
            pin_bytes = stream.read(65537)
        if len(pin_bytes) > 65536:
            raise ValueError("invalid_retirement_pin")
        decision_handle = api.open_index_readonly(decision_path)
        stack.callback(api.close, decision_handle)
        pin_handle = api.open_index_readonly(pin_path)
        stack.callback(api.close, pin_handle)
        records = [(handle, core.get_info(handle, False), raw) for handle, raw in (
            (decision_handle, decision_bytes), (manifest_handle, manifest_bytes), (pin_handle, pin_bytes))]
        if records[0][1][:2] != decision_identity or records[2][1][:2] != pin_identity:
            raise ValueError("retirement_control_changed")
        lease = _FixedControlLease(
            {"decision_bytes": decision_bytes, "decision_sha256": pin["decision_sha256"],
             "manifest_bytes": manifest_bytes, "manifest_sha256": pin["manifest_sha256"],
             "manifest_path": manifest_path, "summary": summary}, core, token, chain, records)
        try:
            lease.recheck()
            yield lease
            lease.recheck()
        finally:
            lease._active = False


def keeper_references(core, binding_path, binding, parsed):
    """Attribute every signed keeper path to its exact binding and source row."""
    if not core.operation_lock_held():
        raise ValueError("manual_cleanup_lock_required")
    if (not isinstance(binding, dict) or
            binding.get("binding_sha256") != core.binding_digest(binding) or
            not _SHA.fullmatch(binding.get("binding_sha256", "")) or
            not _SHA.fullmatch(binding.get("manifest_sha256", ""))):
        raise ValueError("invalid_legacy_binding")
    binding_path = core.key(core.valid_path(str(binding_path)))
    snapshot = binding.get("snapshot")
    if not isinstance(snapshot, dict):
        raise ValueError("missing_legacy_snapshot")
    files, extras = snapshot.get("files"), snapshot.get("extra_keeper_sha256")
    if not isinstance(files, dict) or not isinstance(extras, dict):
        raise ValueError("invalid_legacy_snapshot")
    if not isinstance(parsed, dict) or not isinstance(parsed.get("rows"), list):
        raise ValueError("invalid_legacy_manifest")
    result, keeper_evidence = [], {}

    def add(path, size, digest, role, candidate):
        path = core.key(core.valid_path(path))
        metadata = files.get(path)
        if (not isinstance(metadata, (tuple, list)) or len(metadata) != 7 or
                any(type(value) is not int or value < 0 for value in metadata) or
                type(size) is not int or size < 0 or metadata[2] != size or
                not isinstance(digest, str) or not _SHA.fullmatch(digest)):
            raise ValueError("legacy_keeper_evidence_invalid")
        proof = (tuple(metadata), digest)
        if path in keeper_evidence and keeper_evidence[path] != proof:
            raise ValueError("legacy_keeper_evidence_conflict")
        keeper_evidence[path] = proof
        result.append({"domain": "legacy", "binding_path": binding_path,
                       "binding_sha256": binding["binding_sha256"],
                       "manifest_sha256": binding["manifest_sha256"],
                       "keeper_path": path, "volume": metadata[0],
                       "file_id": metadata[1], "size": size, "sha256": digest,
                       "role": role, "candidate_path": candidate})

    for row in parsed["rows"]:
        if not isinstance(row, dict) or not isinstance(row.get("keepers"), list):
            raise ValueError("invalid_legacy_manifest_row")
        candidate = core.key(core.valid_path(row["path"]))
        for keeper in row["keepers"]:
            add(keeper, row["size"], row["sha256"], "row_keeper", candidate)
    for path, digest in extras.items():
        normalized = core.key(core.valid_path(path))
        metadata = files.get(normalized)
        if not isinstance(metadata, (tuple, list)) or len(metadata) != 7:
            raise ValueError("legacy_extra_keeper_missing")
        add(normalized, metadata[2], digest, "extra_keeper", None)
    expected = binding.get("keeper_paths")
    if (not isinstance(expected, list) or
            len(expected) != len({core.key(core.valid_path(path)) for path in expected}) or
            set(keeper_evidence) != {core.key(core.valid_path(path)) for path in expected}):
        raise ValueError("legacy_keeper_set_mismatch")
    identities = [(row["keeper_path"], row["role"], row["candidate_path"]) for row in result]
    if len(set(identities)) != len(identities):
        raise ValueError("duplicate_legacy_keeper_reference")
    return sorted(result, key=lambda row: (row["keeper_path"], row["role"],
                                           row["candidate_path"] or ""))


def registry_keeper_references(core):
    """Read every registered manifest; this alone does not validate receipts or pins."""
    if not core.operation_lock_held():
        raise ValueError("manual_cleanup_lock_required")
    records = core.list_bindings()
    result, seen = [], set()
    for path, binding in records:
        path_key = core.key(core.valid_path(str(path)))
        if path_key in seen:
            raise ValueError("duplicate_legacy_binding")
        seen.add(path_key)
        parsed, directories, directory_sha = core.decode_manifest_control(
            binding["manifest_path"], binding["manifest_sha256"], binding["directories_sha256"])
        if (parsed["schema"] != binding["schema"] or len(parsed["rows"]) != binding["count"] or
                directories != binding["directories_path"] or directory_sha != binding["directories_sha256"]):
            raise ValueError("legacy_manifest_binding_mismatch")
        result.extend(keeper_references(core, path, binding, parsed))
    return result


def binding_root_references(core, binding_path, binding):
    """Return exact signed root identities; roots remain protected directories."""
    if not core.operation_lock_held():
        raise ValueError("manual_cleanup_lock_required")
    if binding.get("binding_sha256") != core.binding_digest(binding):
        raise ValueError("invalid_legacy_binding")
    directories = binding.get("snapshot", {}).get("directories")
    roots = binding.get("candidate_roots")
    if not isinstance(directories, dict) or not isinstance(roots, list):
        raise ValueError("invalid_legacy_roots")
    result, seen = [], set()
    for root in roots:
        normalized = core.key(core.valid_path(root))
        identity = directories.get(normalized)
        if (normalized in seen or not isinstance(identity, (list, tuple)) or len(identity) != 2 or
                any(type(value) is not int or value < 0 for value in identity)):
            raise ValueError("invalid_legacy_root_identity")
        seen.add(normalized)
        result.append({"domain": "legacy", "binding_path": core.key(core.valid_path(str(binding_path))),
                       "binding_sha256": binding["binding_sha256"],
                       "manifest_sha256": binding["manifest_sha256"], "role": "candidate_root",
                       "root_path": normalized, "volume": identity[0], "file_id": identity[1]})
    return sorted(result, key=lambda item: item["root_path"])


def registry_root_references(core):
    if not core.operation_lock_held():
        raise ValueError("manual_cleanup_lock_required")
    result = []
    for path, binding in core.list_bindings():
        result.extend(binding_root_references(core, path, binding))
    return result


def verify_completed_source(core, binding_path):
    """Reverify a completed file stage while its keepers still exist.

    The returned evidence is not an authorization or a lease. Callers must
    independently pin all controls and repeat checks inside the execution lock.
    Directory and supplement obligations are not checked by this function and
    must be independently closed or proven absent by the caller.
    """
    if not core.operation_lock_held():
        raise ValueError("manual_cleanup_lock_required")
    binding = core.load_binding(binding_path)
    if core.read_pin(binding) != binding["binding_sha256"]:
        raise ValueError("legacy_binding_pin_mismatch")
    parsed, directories, directory_sha = core.load_manifest(
        binding["manifest_path"], binding["manifest_sha256"], binding["directories_sha256"])
    if (parsed["schema"] != binding["schema"] or len(parsed["rows"]) != binding["count"] or
            directories != binding["directories_path"] or directory_sha != binding["directories_sha256"]):
        raise ValueError("legacy_manifest_binding_mismatch")
    if binding.get("legacy_script") and core.legacy_gate(
            binding["manifest_path"], binding["manifest_sha256"]) != (
                binding["legacy_script"], binding["legacy_script_sha256"], binding["legacy_receipt"]):
        raise ValueError("legacy_script_gate_changed")
    guard = core.Guard()
    try:
        observed, missing = core.snapshot(parsed, guard, partial=True)
        core.compare_snapshot(binding["snapshot"], observed, missing)
        candidates = (str(core.receipt_path(binding_path)), binding.get("legacy_receipt"))
        existing = [path for path in candidates if path and core.exists_checked(path)]
        if not existing:
            raise ValueError("legacy_receipt_not_complete")
        before = {path: core.read_control(path) for path in existing}
        if not core.inspect_receipts(binding_path, binding, parsed, missing):
            raise ValueError("legacy_receipt_not_complete")
        if ([path for path in candidates if path and core.exists_checked(path)] != existing or
                any(core.read_control(path) != before[path] for path in existing)):
            raise ValueError("legacy_receipt_changed")
        receipts = [{"path": core.key(core.valid_path(path)),
                     "sha256": hashlib.sha256(before[path]).hexdigest()} for path in existing]
        refs = keeper_references(core, binding_path, binding, parsed)
        return {"binding_path": core.key(core.valid_path(str(binding_path))),
                "binding_sha256": binding["binding_sha256"],
                "manifest_sha256": binding["manifest_sha256"],
                "receipts": receipts, "references": refs,
                "roots": binding_root_references(core, binding_path, binding)}
    finally:
        guard.close()


def verify_no_directory_obligations(core, binding):
    """Fail closed unless no v1 or v2 directory controls exist for a source.

    This is a read-only observation, not a lease or a permit. Sources with any
    directory controls need a separate, complete closure verifier instead.
    """
    if not core.operation_lock_held():
        raise ValueError("manual_cleanup_lock_required")
    _, flow, _ = core.directory_services()
    identity = flow.batch_identity(binding).casefold()
    receipts, plans = core.multi_control_inventory()
    plan = plans.get(identity, {"plan": [], "recovery": []})
    if (identity in receipts or plan.get("plan") or plan.get("recovery") or
            core.directory_pin_inventory(binding, {})):
        raise ValueError("legacy_directory_obligations_require_review")
    fingerprint = core.capture_no_supplement(binding)
    if not isinstance(fingerprint, str) or not _SHA.fullmatch(fingerprint):
        raise ValueError("legacy_supplement_state_unknown")
    return {"batch_identity": identity, "supplement_fingerprint": fingerprint,
            "directory_controls": "absent"}


def compare_target_references(core, targets, references):
    """Compare exact old-keeper references; no release decision is made here.

    The caller must supply the full, independently validated registry and hold
    its controls stable. Other protection domains remain separate requirements.
    """
    if not core.operation_lock_held():
        raise ValueError("manual_cleanup_lock_required")
    if not isinstance(targets, list) or not targets or not isinstance(references, list):
        raise ValueError("invalid_retirement_targets")
    paths, identities = set(), set()
    total = 0
    for target in targets:
        if not isinstance(target, dict):
            raise ValueError("invalid_retirement_target")
        path = core.key(core.valid_path(target.get("path")))
        volume, file_id, size = (target.get(name) for name in ("volume", "file_id", "size"))
        sha, loss, expected = target.get("sha256"), target.get("loss"), target.get("legacy_refs")
        if (any(type(value) is not int or value < 0 for value in (volume, file_id, size)) or
                not isinstance(sha, str) or not _SHA.fullmatch(sha) or
                not isinstance(loss, str) or not loss.strip() or len(loss) > 4096 or
                any(ord(char) < 32 or ord(char) == 127 for char in loss) or
                not isinstance(expected, list)):
            raise ValueError("invalid_retirement_target")
        identity = (volume, file_id)
        if path in paths or identity in identities:
            raise ValueError("duplicate_retirement_target")
        paths.add(path)
        identities.add(identity)
        found = []
        for reference in references:
            if not isinstance(reference, dict):
                raise ValueError("invalid_legacy_reference")
            same_path = reference.get("keeper_path") == path
            same_identity = (reference.get("volume"), reference.get("file_id")) == identity
            if same_path != same_identity:
                if same_path or same_identity:
                    raise ValueError("legacy_keeper_identity_or_path_conflict")
                continue
            if not same_path:
                continue
            if (reference.get("size"), reference.get("sha256")) != (size, sha):
                raise ValueError("legacy_keeper_content_conflict")
            found.append(reference)
        def encode(value):
            try:
                return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
            except (TypeError, ValueError) as exc:
                raise ValueError("invalid_legacy_reference") from exc
        observed, reviewed = sorted(map(encode, found)), sorted(map(encode, expected))
        if len(reviewed) != len(set(reviewed)) or observed != reviewed:
            raise ValueError("legacy_reference_set_mismatch")
        total += len(observed)
    return {"targets_checked": len(targets), "legacy_references_checked": total}


def compare_closed_legacy_refs(core, targets, keeper_refs, root_refs, completed_sources):
    """Compare keeper and root references against completed-source evidence.

    Only exact file targets whose parent equals a completed old root can share
    that root. This comparison never grants permission to delete the directory.
    Every input must be obtained and held stable by the caller under the same
    operation lock, including independently pinned controls and receipts.
    """
    if not core.operation_lock_held():
        raise ValueError("manual_cleanup_lock_required")
    if not isinstance(completed_sources, list) or not isinstance(root_refs, list):
        raise ValueError("invalid_legacy_source_evidence")
    sources = {}
    for source in completed_sources:
        if not isinstance(source, dict):
            raise ValueError("invalid_legacy_source_evidence")
        path = source.get("binding_path")
        if not isinstance(path, str) or path in sources:
            raise ValueError("duplicate_legacy_source_evidence")
        if not isinstance(source.get("receipts"), list) or not source["receipts"]:
            raise ValueError("invalid_legacy_source_evidence")
        if not isinstance(source.get("references"), list) or not isinstance(source.get("roots"), list):
            raise ValueError("invalid_legacy_source_evidence")
        raw = json.dumps(source, ensure_ascii=True, sort_keys=True, separators=(",", ":"),
                         allow_nan=False).encode("utf-8")
        sources[path] = (source, hashlib.sha256(raw).hexdigest())
    stripped = []
    for target in targets:
        item = dict(target)
        path = core.key(core.valid_path(item["path"]))
        item["legacy_refs"] = [ref for ref in keeper_refs if ref.get("keeper_path") == path]
        stripped.append(item)
    compare_target_references(core, stripped, keeper_refs)
    count = 0
    for target in targets:
        path = core.key(core.valid_path(target["path"]))
        parent = ntpath.dirname(path)
        found = [ref for ref in keeper_refs if ref.get("keeper_path") == path]
        for ref in root_refs:
            root = ref.get("root_path") if isinstance(ref, dict) else None
            if not isinstance(root, str):
                raise ValueError("invalid_legacy_root_reference")
            overlap = root == parent or root.startswith(parent + "\\") or parent.startswith(root + "\\")
            if overlap:
                if root != parent:
                    raise ValueError("legacy_candidate_root_overlap")
                found.append(ref)
        annotated = []
        for ref in found:
            entry = sources.get(ref.get("binding_path"))
            if entry is None:
                raise ValueError("legacy_source_not_verified")
            source, digest = entry
            domain = "roots" if ref.get("role") == "candidate_root" else "references"
            if ref not in source[domain] or any(source.get(key) != ref.get(key) for key in
                                                ("binding_path", "binding_sha256", "manifest_sha256")):
                raise ValueError("legacy_source_evidence_mismatch")
            annotated.append(dict(ref, source_evidence_sha256=digest))
        def canonical(value):
            return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False)
        observed = sorted(map(canonical, annotated))
        expected = sorted(map(canonical, target["legacy_refs"]))
        if len(expected) != len(set(expected)) or observed != expected:
            raise ValueError("legacy_reference_set_mismatch")
        count += len(observed)
    return {"targets_checked": len(targets), "legacy_references_checked": count}


def _review_legacy(core, targets, protection):
    keeper_refs = registry_keeper_references(core)
    root_refs = registry_root_references(core)
    needed = set()
    for item in targets:
        path = core.key(core.valid_path(item["path"]))
        identity = (item["volume"], item["file_id"])
        parent = ntpath.dirname(path)
        for ref in keeper_refs:
            if ref["keeper_path"] == path or (ref["volume"], ref["file_id"]) == identity:
                needed.add(ref["binding_path"])
        for ref in root_refs:
            root = ref["root_path"]
            if root == parent or root.startswith(parent + "\\") or parent.startswith(root + "\\"):
                needed.add(ref["binding_path"])
    sources = []
    for path in sorted(needed):
        binding_path = Path(path)
        source = verify_completed_source(core, binding_path)
        verify_no_directory_obligations(core, core.load_binding(binding_path))
        sources.append(source)
    result = compare_closed_legacy_refs(core, targets, keeper_refs, root_refs, sources)
    protection.recheck()
    return result, sources


@contextlib.contextmanager
def hold_no_history_review(disposition, decision_bytes, independent_digest, csv_bytes):
    """Hold both domains for a read-only review; never authorize disposition.

    Caller holds the existing manual operation lock. Supplied bytes and digest
    need a separately trusted, held control for any later action. A returned
    result is evidence only; no registration, confirmation or deletion occurs.
    """
    from AI.tools.storage.history_exit_review import hold_no_history_references
    from AI.tools.storage.independent_registry import Index

    core = disposition.core
    if not core.operation_lock_held():
        raise ValueError("manual_cleanup_lock_required")
    check_manual_v1_draft(core, csv_bytes, decision_bytes, independent_digest)
    decision = read_decision_bytes(decision_bytes, independent_digest)
    targets = decision["targets"]
    indexed_core, flow, _ = core.directory_services()
    protection = flow.GroupProtectionIndex(indexed_core)

    def examine():
        result, _ = _review_legacy(core, targets, protection)
        return result

    try:
        legacy_evidence = examine()
        policy_pin = disposition.history_pin()
        policy = disposition.load_history(str(disposition.PROJECT), policy_pin)
        empty = Index(frozenset(), frozenset(), frozenset())
        state = str(disposition.PROJECT / ".local" / "archive" / "state")
        with disposition.history_guard(state, disposition.HistorySelection(empty, policy, policy_pin)) as held:
            with hold_no_history_references(held, decision_bytes, independent_digest) as history:
                protection.recheck()
                if history.get("canExecute") is not False:
                    raise ValueError("history_review_cannot_authorize")
                if examine() != legacy_evidence:
                    raise ValueError("legacy_review_changed")
                yield {"legacy": legacy_evidence, "history": history, "canExecute": False,
                       "requires_target_recheck": True}
                if examine() != legacy_evidence:
                    raise ValueError("legacy_review_changed")
    finally:
        protection.close(verify=False)


def prepare_retirement_binding(core, controls, session, batch):
    """Prepare an exact file-only binding without writing or authorizing it.

    The caller must hold the manual lock, the fixed controls, and both complete
    protection domains. This function cannot establish those prerequisites.
    """
    if not core.operation_lock_held():
        raise ValueError("manual_cleanup_lock_required")
    if not isinstance(controls, dict):
        raise ValueError("invalid_retirement_controls")
    path = core.binding_filename(session, batch)
    expected_manifest = str(core.PROJECT / ".local" / "preserved" / "manual-retirement" / "manual-v1.csv")
    if core.key(core.valid_path(controls.get("manifest_path"))) != core.key(core.valid_path(expected_manifest)):
        raise ValueError("retirement_manifest_path_mismatch")
    csv_bytes = controls["manifest_bytes"]
    decision_bytes, pin = controls["decision_bytes"], controls["decision_sha256"]
    check_manual_v1_draft(core, csv_bytes, decision_bytes, pin)
    if hashlib.sha256(csv_bytes).hexdigest() != controls["manifest_sha256"]:
        raise ValueError("retirement_manifest_pin_mismatch")
    parsed = core.parse_manifest(csv_bytes)
    decision = read_decision_bytes(decision_bytes, pin)
    guard = core.Guard()
    try:
        observed, missing = core.snapshot(parsed, guard)
        if missing:
            raise ValueError("retirement_target_missing")
        for target in decision["targets"]:
            key = core.key(core.valid_path(target["path"]))
            actual = observed["files"].get(key)
            if (not isinstance(actual, list) or len(actual) != 7 or
                    tuple(actual[:3]) != (target["volume"], target["file_id"], target["size"])):
                raise ValueError("retirement_target_identity_changed")
    finally:
        guard.close()
    binding = {"version": 1, "session": session, "batch": batch,
               "manifest_path": expected_manifest, "manifest_sha256": controls["manifest_sha256"],
               "directories_path": None, "directories_sha256": None,
               "legacy_script": None, "legacy_script_sha256": None, "legacy_receipt": None,
               "schema": "manual-v1", "count": len(parsed["rows"]),
               "logical_bytes": sum(row["size"] for row in parsed["rows"]),
               "candidate_paths": sorted(core.key(row["path"]) for row in parsed["rows"]),
               "candidate_roots": parsed["roots"], "without_keeper_count": len(parsed["rows"]),
               "keeper_paths": [], "snapshot": observed}
    binding["binding_sha256"] = core.binding_digest(binding)
    return path, binding


def fixed_retirement_status(core):
    """Report only fixed signed-control state; never claim execution readiness."""
    result = {"version": 1, "state": "unavailable", "canExecute": False}
    try:
        with core.operation_lock():
            with hold_fixed_retirement_controls(core) as controls:
                decision = read_decision_bytes(controls["decision_bytes"], controls["decision_sha256"])
                target_paths = {core.key(core.valid_path(item["path"])) for item in decision["targets"]}
                manifest = core.key(core.valid_path(controls["manifest_path"]))
                matches = [(path, binding) for path, binding in core.list_bindings()
                           if core.key(core.valid_path(binding["manifest_path"])) == manifest]
                if not matches:
                    result["state"] = "not_registered"
                elif len(matches) != 1:
                    result["state"] = "blocked"
                else:
                    path, binding = matches[0]
                    valid = (binding["manifest_sha256"] == controls["manifest_sha256"] and
                             binding["schema"] == "manual-v1" and binding["count"] == len(target_paths) and
                             set(binding["candidate_paths"]) == target_paths and not binding["keeper_paths"] and
                             binding["without_keeper_count"] == len(target_paths) and
                             binding["logical_bytes"] == sum(item["size"] for item in decision["targets"]) and
                             {core.key(core.valid_path(root)) for root in binding["candidate_roots"]} ==
                             {ntpath.dirname(path) for path in target_paths} and
                             binding["directories_path"] is None and binding["legacy_script"] is None and
                             binding["legacy_receipt"] is None)
                    for item in decision["targets"]:
                        metadata = binding["snapshot"]["files"].get(core.key(core.valid_path(item["path"])))
                        valid = valid and isinstance(metadata, list) and len(metadata) == 7 and (
                            tuple(metadata[:3]) == (item["volume"], item["file_id"], item["size"]))
                    if not valid:
                        result["state"] = "blocked"
                    else:
                        try:
                            pin = core.read_pin(binding)
                        except FileNotFoundError:
                            pin = None
                        if pin is None:
                            result["state"] = "awaiting_independent_seal"
                        elif pin != binding["binding_sha256"]:
                            result["state"] = "blocked"
                        elif core.receipt_exists(path, binding):
                            result["state"] = "receipt_recorded"
                        else:
                            result["state"] = "signed_pending_terminal_preflight"
                        result["batch"] = {"session": binding["session"], "batch": binding["batch"],
                                           "binding_sha256": binding["binding_sha256"],
                                           "count": binding["count"],
                                           "logical_bytes": binding["logical_bytes"]}
                controls.recheck()
    except (OSError, RuntimeError, ValueError, UnicodeError, TypeError, KeyError, AttributeError):
        return {"version": 1, "state": "unavailable", "canExecute": False}
    return result


def read_fixed_history_inventories(core, decision_bytes, independent_digest):
    """Read only digest-named inventories selected by the fixed decision.

    The history guard must independently validate and hold their contents.
    """
    if not core.operation_lock_held():
        raise ValueError("manual_cleanup_lock_required")
    decision = read_decision_bytes(decision_bytes, independent_digest)
    digests = set()
    for target in decision["targets"]:
        for reference in target["history_refs"]:
            digest = reference.get("evidence_sha256")
            if not isinstance(digest, str) or not _SHA.fullmatch(digest):
                raise ValueError("invalid_history_inventory_digest")
            digests.add(digest)
    if len(digests) > 1000:
        raise ValueError("too_many_history_inventories")
    base = core.PROJECT / ".local" / "preserved" / "manual-retirement" / "inventories"
    result = {}
    for digest in sorted(digests):
        path = str(base / (digest + ".json"))
        raw = core.read_control(path, digest)
        if hashlib.sha256(raw).hexdigest() != digest:
            raise ValueError("history_inventory_digest_mismatch")
        result[digest] = raw
    return result


def check_registration_conflicts(core, binding):
    """Check non-retirable candidate and control references without mutation.

    Keeper and root references still need compare_closed_legacy_refs against
    verified, independently pinned retirement decisions.
    """
    if not core.operation_lock_held():
        raise ValueError("manual_cleanup_lock_required")
    candidates = set(binding["candidate_paths"])
    identities = {tuple(binding["snapshot"]["files"][path][:2]) for path in candidates}
    if len(identities) != len(candidates):
        raise ValueError("duplicate_retirement_target")
    descriptors = []
    for path, prior, _ in core.identity_registry_records():
        if prior["manifest_sha256"] == binding["manifest_sha256"]:
            raise ValueError("retirement_manifest_already_registered")
        old_candidates, _, old_ids, _, _, _ = core.multi_identity_sets(prior)
        controls = core.multi_controls(path, prior)
        if (candidates & old_candidates or identities & old_ids or
                any(core.roots_overlap(candidate, control) for candidate in candidates for control in controls)):
            raise ValueError("retirement_candidate_or_control_conflict")
        descriptors.append(core.physical_control_descriptor(path, prior))
    if identities & core.physical_control_identities(descriptors):
        raise ValueError("retirement_control_identity_conflict")


@contextlib.contextmanager
def hold_disposition_cross_check(disposition, binding_path, binding):
    """Keep the existing fixed disposition controls held for file-only review.

    This initial route supports only an independently pinned existing queue.
    An absent or indeterminate queue remains blocked pending separate design.
    """
    core = disposition.core
    if not core.operation_lock_held():
        raise ValueError("manual_cleanup_lock_required")
    if core.disposition_queue_status() != "present":
        raise ValueError("retirement_disposition_queue_unavailable")
    from AI.tools.storage.independent_windows import pinned_directory_chain, pinned_json
    with contextlib.ExitStack() as stack:
        stack.enter_context(pinned_directory_chain(str(disposition.BASE)))
        pinned_manifest = stack.enter_context(pinned_json(str(disposition.MANIFEST), disposition.LIMIT))
        pinned_pin = stack.enter_context(pinned_json(str(disposition.PIN), 65536))
        value, digest = disposition.load_manifest()
        if (value != pinned_manifest or pinned_pin != {"version": 1, "manifest_sha256": digest} or
                type(pinned_pin.get("version")) is not int):
            raise ValueError("retirement_disposition_controls_changed")
        entry = {"binding_path": binding_path, "binding": binding, "signed": None,
                 "v1_directory_count": 0}
        disposition.check_legacy_cross_value([entry], value)
        yield {"manifest_sha256": digest, "canExecute": False}
        disposition.check_legacy_cross_value([entry], value)


@contextlib.contextmanager
def hold_source_controls(core, sources):
    """Hold exact previously verified source controls, without opening targets."""
    from AI.tools.storage.independent_windows import pinned_directory_chain
    from AI.tools.storage.ordinary_windows import WindowsHandles

    if not core.operation_lock_held():
        raise ValueError("manual_cleanup_lock_required")
    if not isinstance(sources, list):
        raise ValueError("invalid_legacy_source_evidence")
    controls = {}
    for source in sources:
        path = Path(source["binding_path"])
        binding = core.load_binding(path)
        if binding["binding_sha256"] != source["binding_sha256"]:
            raise ValueError("legacy_binding_changed")
        values = [str(path), binding["manifest_path"], str(core.pin_filename(binding))]
        values.extend(binding.get(name) for name in ("directories_path", "legacy_script", "legacy_receipt"))
        values.extend(receipt["path"] for receipt in source["receipts"])
        for value in values:
            if value:
                value = core.valid_path(str(value))
                controls[core.key(value)] = value
    api = WindowsHandles()
    with contextlib.ExitStack() as stack:
        for parent in sorted({ntpath.dirname(value) for value in controls.values()}, key=core.key):
            stack.enter_context(pinned_directory_chain(parent))
        for value in sorted(controls.values(), key=core.key):
            handle = api.open_index_readonly(value)
            stack.callback(api.close, handle)
        yield {"control_count": len(controls), "canExecute": False}


def register_fixed_no_history(disposition, session, batch):
    """Fail closed until the held-control registration route is verified."""
    raise ValueError("retirement_registration_not_yet_enabled")


@contextlib.contextmanager
def _hold_registration_preflight(disposition, session, batch):
    """Hold exact fixed controls and both domains for one prospective binding."""
    from AI.tools.storage.legacy.manual_cleanup_retirement_combined import hold_review
    from AI.tools.storage.legacy.manual_cleanup_retirement_commit import capture_registration_baseline

    core = disposition.core
    with core.operation_lock():
        _review_notice("阶段 1/3：读取固定历史文件退出决议与清单。")
        # The first held read is provisional. hold_review holds and compares
        # those exact bytes again for the complete transaction.
        with hold_fixed_retirement_controls(core) as fixed:
            controls = dict(fixed)
            fixed.recheck()
        inventories = read_fixed_history_inventories(core, controls["decision_bytes"],
                                                      controls["decision_sha256"])
        path, binding = prepare_retirement_binding(core, controls, session, batch)
        if core.exists_checked(str(core.receipt_path(path))):
            raise ValueError("retirement_receipt_already_exists")
        verify_no_directory_obligations(core, binding)
        check_registration_conflicts(core, binding)
        baseline = capture_registration_baseline(core, binding)
        _review_notice("阶段 2/3：核对旧批次与完整历史保护域，可能需要数分钟。")
        with hold_review(disposition, controls["decision_bytes"], controls["decision_sha256"],
                         controls["manifest_bytes"], inventories) as lease:
            if lease.get("canExecute") is not False:
                raise ValueError("retirement_review_cannot_authorize")
            with hold_disposition_cross_check(disposition, path, binding):
                _review_notice("阶段 3/3：核对已签处置清单与目标身份。")
                lease.prepare_registration(baseline)
                if prepare_retirement_binding(core, controls, session, batch) != (path, binding):
                    raise ValueError("retirement_binding_changed")
                verify_no_directory_obligations(core, binding)
                if core.exists_checked(str(core.receipt_path(path))):
                    raise ValueError("retirement_receipt_already_exists")
                lease.recheck()
                yield core, controls, path, binding, lease


def preview_fixed_registration(disposition, session, batch):
    """Run the same preflight as registration, with no control writes."""
    with _hold_registration_preflight(disposition, session, batch) as (_, controls, _, binding, lease):
        lease.recheck()
        return {"status": "preflight_only", "binding_sha256": binding["binding_sha256"],
                "decision_sha256": controls["decision_sha256"], "count": binding["count"],
                "logical_bytes": binding["logical_bytes"], "canExecute": False}


def register_fixed(disposition, session, batch, independent_binding_sha256):
    """Register the fixed reviewed file-only batch without sealing or deleting.

    A caller must have explicit authorization to register. Any exception after
    the exclusive write begins requires inspection; this function never retries.
    """
    if not isinstance(independent_binding_sha256, str) or not _SHA.fullmatch(independent_binding_sha256):
        raise ValueError("independent_retirement_binding_digest_required")
    attempted = False
    try:
        with _hold_registration_preflight(disposition, session, batch) as (core, controls, path, binding, lease):
            if binding["binding_sha256"] != independent_binding_sha256:
                raise ValueError("independent_retirement_binding_digest_mismatch")
            attempted = True
            core.write_binding(path, core.canonical(binding) + b"\n")
            lease.verify_unique_added()
            if prepare_retirement_binding(core, controls, session, batch) != (path, binding):
                raise ValueError("retirement_binding_changed")
            verify_no_directory_obligations(core, binding)
            lease.recheck()
            return {"status": "registered_unsealed", "binding_sha256": binding["binding_sha256"],
                    "session": session, "batch": batch, "canExecute": False}
    except BaseException as exc:
        if attempted:
            raise RuntimeError("retirement_registration_write_attempted_review_required") from exc
        raise


def seal_fixed(disposition, session, batch, independent_binding_sha256):
    """Store a separately approved exact binding pin; never delete files."""
    from AI.tools.storage.legacy.manual_cleanup_retirement_combined import ReviewedSelf, hold_review

    if not isinstance(independent_binding_sha256, str) or not _SHA.fullmatch(independent_binding_sha256):
        raise ValueError("independent_retirement_binding_digest_required")
    core = disposition.core
    attempted = False
    try:
        with core.operation_lock():
            with hold_fixed_retirement_controls(core) as fixed:
                controls = dict(fixed)
                fixed.recheck()
            inventories = read_fixed_history_inventories(core, controls["decision_bytes"],
                                                          controls["decision_sha256"])
            path = core.binding_filename(session, batch)
            binding = core.load_binding(path)
            if binding["binding_sha256"] != independent_binding_sha256:
                raise ValueError("independent_retirement_binding_digest_mismatch")
            record = core.pin_contents(binding, independent_binding_sha256)
            reviewed = ReviewedSelf(session, batch, independent_binding_sha256, "seal")
            with hold_review(disposition, controls["decision_bytes"], controls["decision_sha256"],
                             controls["manifest_bytes"], inventories, reviewed_self=reviewed) as lease:
                with hold_disposition_cross_check(disposition, path, binding):
                    lease.require_seal_binding(binding, independent_binding_sha256)
                    if prepare_retirement_binding(core, controls, session, batch) != (path, binding):
                        raise ValueError("retirement_binding_changed")
                    lease.recheck()
                    target = core.pin_filename(binding)
                    guard = core.Guard()
                    try:
                        guard.directory(ntpath.dirname(target))
                        attempted = True
                        flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_BINARY
                        fd = os.open(core.extended(target), flags, 0o600)
                        with os.fdopen(fd, "wb") as stream:
                            stream.write(core.canonical(record) + b"\n")
                            stream.flush()
                            os.fsync(stream.fileno())
                    finally:
                        guard.close()
                    lease.verify_sealed()
                    lease.recheck()
            return {"status": "sealed", "binding_sha256": binding["binding_sha256"],
                    "session": session, "batch": batch, "canExecute": False}
    except BaseException as exc:
        if attempted:
            raise RuntimeError("retirement_seal_write_attempted_review_required") from exc
        raise


@contextlib.contextmanager
def _terminal_confirmation(core, decision_bytes, decision_digest, binding, lease):
    """Bind one actual user terminal confirmation to exact fixed controls."""
    from AI.tools.storage.legacy.manual_cleanup_retirement_combined import require_active_lease
    if (not core.operation_lock_held() or not core.sys.stdin.isatty() or
            not core.sys.stdout.isatty()):
        raise ValueError("interactive_terminal_and_lock_required")
    if getattr(_CONFIRMATION, "selection", None) is not None:
        raise ValueError("retirement_confirmation_not_reentrant")
    require_active_lease(lease)
    lease.require_execution_binding(binding, decision_bytes, decision_digest)
    decision = read_decision_bytes(decision_bytes, decision_digest)
    targets = decision["targets"]
    if (binding["count"] != len(targets) or
            set(binding["candidate_paths"]) != {core.key(core.valid_path(item["path"])) for item in targets}):
        raise ValueError("retirement_binding_changed")
    print("历史文件退出决议:", decision_digest, "文件清单:", binding["manifest_path"], flush=True)
    print("文件:", len(targets), "逻辑字节:", sum(item["size"] for item in targets), flush=True)
    for item in targets:
        print("目标:", item["path"], "字节:", item["size"], "损失:", item["loss"], flush=True)
    phrase = "DELETE " + str(len(targets)) + " FILES PERMANENTLY"
    if input("如确认永久删除，请逐字输入 " + phrase + "；其他输入取消: ") != phrase:
        yield False
        return
    require_active_lease(lease)
    lease.require_execution_binding(binding, decision_bytes, decision_digest)
    _CONFIRMATION.selection = (binding["binding_sha256"], decision_digest,
                               tuple(item["path"] for item in targets), lease, decision_bytes,
                               core.operation_lock_token())
    try:
        yield True
    finally:
        del _CONFIRMATION.selection


def _active_terminal_selection(core, binding):
    """Require this thread's real confirmation and still-held combined lease."""
    from AI.tools.storage.legacy.manual_cleanup_retirement_combined import require_active_lease

    selection = getattr(_CONFIRMATION, "selection", None)
    if (not isinstance(selection, tuple) or len(selection) != 6 or
            not core.operation_lock_held() or core.operation_lock_token() is not selection[5] or
            binding.get("binding_sha256") != selection[0] or
            binding.get("binding_sha256") != core.binding_digest(binding)):
        raise ValueError("retirement_terminal_confirmation_required")
    decision = read_decision_bytes(selection[4], selection[1])
    if (tuple(item["path"] for item in decision["targets"]) != selection[2] or
            set(binding.get("candidate_paths", [])) != set(selection[2])):
        raise ValueError("retirement_terminal_selection_changed")
    require_active_lease(selection[3])
    return selection


def _before_retirement_receipt(core, binding, parsed, guard):
    selection = _active_terminal_selection(core, binding)
    if getattr(_CONFIRMATION, "guard", None) is not guard:
        raise ValueError("retirement_exclusive_guard_required")
    expected = core.parse_manifest(manual_v1_draft(selection[4], selection[1]))
    if parsed != expected:
        raise ValueError("retirement_manifest_changed")
    rows = {core.key(core.valid_path(row["path"])): row for row in parsed["rows"]}
    if set(guard.files) != set(rows) or set(binding["snapshot"]["files"]) != set(rows):
        raise ValueError("retirement_exclusive_guard_changed")
    for path, row in rows.items():
        handle, metadata = guard.files[path]
        if (list(metadata) != binding["snapshot"]["files"][path] or
                core.get_info(handle, False) != metadata):
            raise ValueError("retirement_target_identity_changed")
        guard.verify_file(path, row["sha256"])
    selection[3].recheck()


def _recheck_retirement_pin_after_receipt(core, binding, guard):
    # The live lease pins and rechecks the already verified independent pin.
    _active_terminal_selection(core, binding)
    if getattr(_CONFIRMATION, "guard", None) is not guard:
        raise ValueError("retirement_exclusive_guard_required")


def _execute_confirmed_retirement(core, binding_path, binding, parsed):
    """Use the original file receipt loop only after a real user confirmation."""
    selection = _active_terminal_selection(core, binding)
    lease = selection[3]
    lease.require_execution_binding(binding, selection[4], selection[1])
    lease.recheck()
    guard = core.Guard()
    try:
        observed, missing = core.snapshot(parsed, guard, for_delete=True)
        core.compare_snapshot(binding["snapshot"], observed, missing)
        if missing or getattr(_CONFIRMATION, "guard", None) is not None:
            raise ValueError("retirement_exclusive_guard_changed")
        _CONFIRMATION.guard = guard
        try:
            core.execute(binding_path, binding, parsed, guard, confirmed=True)
        finally:
            del _CONFIRMATION.guard
    finally:
        guard.close()


def _selected_retirement_entry(core, selection_id, *, allow_other=False):
    if not isinstance(selection_id, str) or not _SHA.fullmatch(selection_id):
        raise ValueError("invalid_retirement_selection")
    if not core.operation_lock_held():
        raise ValueError("manual_cleanup_lock_required")
    matches = [(path, binding, summary) for path, binding, summary in core.selection_records()
               if summary.get("selection_id") == selection_id]
    if len(matches) != 1:
        raise ValueError("retirement_selection_changed")
    path, binding, summary = matches[0]
    fixed = str(core.PROJECT / ".local" / "preserved" / "manual-retirement" / "manual-v1.csv")
    if core.key(core.valid_path(binding["manifest_path"])) != core.key(core.valid_path(fixed)):
        if allow_other:
            return None
        raise ValueError("not_a_retirement_selection")
    if (summary.get("pin_status") != "valid" or summary.get("file_receipt_status") != "absent" or
            summary.get("directory_receipt_status") != "absent" or
            summary.get("supplement_status") != "none" or summary.get("receipt_state") != "none"):
        raise ValueError("retirement_selection_not_ready")
    return path, binding, summary


def is_fixed_retirement_selection(core, selection_id):
    """Classify one workbench selection without authorizing a later action."""
    if not isinstance(selection_id, str) or not _SHA.fullmatch(selection_id):
        raise ValueError("invalid_retirement_selection")
    with core.operation_lock():
        fixed = core.key(core.valid_path(str(core.PROJECT / ".local" / "preserved" /
                                             "manual-retirement" / "manual-v1.csv")))
        matches = [(path, binding) for path, binding in core.list_bindings()
                   if core.key(core.valid_path(binding["manifest_path"])) == fixed]
        if not matches:
            return False
        if len(matches) != 1:
            raise ValueError("retirement_selection_changed")
        path, binding = matches[0]
        receipts, plans = core.multi_control_inventory()
        names, unknown, state = core.supplement_control_names()
        indexed = core.supplement_adapter().index_control_names(names)
        control = core.supplement_binding_control(binding, indexed, unknown, state, {})
        with core.supplement_status_service().receipt_read_lease(core, borrow_held=True) as lease:
            if lease is None:
                raise ValueError("retirement_status_unavailable")
            summary = core.selection_summary(path, binding, receipts, plans, {}, control, lease)
        if summary.get("selection_id") != selection_id:
            return False
        if (summary.get("pin_status") != "valid" or summary.get("file_receipt_status") != "absent" or
                summary.get("directory_receipt_status") != "absent" or
                summary.get("supplement_status") != "none" or summary.get("receipt_state") != "none"):
            raise ValueError("retirement_selection_not_ready")
        return True


@contextlib.contextmanager
def _hold_execution_preflight(disposition, selection_id):
    """Revalidate one signed fixed selection while holding both domains."""
    from AI.tools.storage.legacy.manual_cleanup_retirement_combined import ReviewedSelf, hold_review

    core = disposition.core
    with core.operation_lock():
        path, binding, _ = _selected_retirement_entry(core, selection_id)
        with hold_fixed_retirement_controls(core) as fixed:
            controls = dict(fixed)
            fixed.recheck()
        inventories = read_fixed_history_inventories(core, controls["decision_bytes"],
                                                      controls["decision_sha256"])
        if (binding["manifest_sha256"] != controls["manifest_sha256"] or
                core.key(core.valid_path(binding["manifest_path"])) !=
                core.key(core.valid_path(controls["manifest_path"]))):
            raise ValueError("retirement_binding_changed")
        parsed = core.parse_manifest(controls["manifest_bytes"])
        reviewed = ReviewedSelf(binding["session"], binding["batch"], binding["binding_sha256"], "execute")
        with hold_review(disposition, controls["decision_bytes"], controls["decision_sha256"],
                         controls["manifest_bytes"], inventories, reviewed_self=reviewed) as lease:
            if lease.get("canExecute") is not False:
                raise ValueError("retirement_review_cannot_authorize")
            with hold_disposition_cross_check(disposition, path, binding):
                lease.require_execution_binding(binding, controls["decision_bytes"], controls["decision_sha256"])
                lease.recheck()
                yield core, controls, path, binding, parsed, lease


def preview_signed_selection(disposition, selection_id):
    """Run terminal preflight without prompting, writing, or granting execution."""
    with _hold_execution_preflight(disposition, selection_id) as (_, controls, _, binding, _, lease):
        lease.recheck()
        return {"status": "signed_preflight_only", "selection_id": selection_id,
                "decision_sha256": controls["decision_sha256"], "binding_sha256": binding["binding_sha256"],
                "count": binding["count"], "logical_bytes": binding["logical_bytes"], "canExecute": False}


@contextlib.contextmanager
def _terminal_progress(core, stage, *, confirmed=False):
    class SilentPulse:
        def stop(self):
            pass
    try:
        heartbeat = core.supplement_adapter()._progress_heartbeat(core, stage, confirmed=confirmed)
    except Exception:
        heartbeat = contextlib.nullcontext(SilentPulse())
    with heartbeat as pulse:
        yield pulse


def _terminal_notice(message):
    try:
        print(message, flush=True)
    except Exception:
        pass


def terminal_fixed_selection(disposition, selection_id):
    """Allow only the user at the real terminal to confirm this exact batch."""
    if not disposition.core.sys.stdin.isatty() or not disposition.core.sys.stdout.isatty():
        raise ValueError("interactive_terminal_required")
    _terminal_notice("已选择 1 个历史文件退出批次；正在核验固定材料和两个保护域。")
    with _terminal_progress(disposition.core, "正在预检历史文件退出批次") as pulse:
        with _hold_execution_preflight(disposition, selection_id) as (core, controls, path, binding, parsed, lease):
            pulse.stop()
            with _terminal_confirmation(core, controls["decision_bytes"], controls["decision_sha256"], binding, lease) as approved:
                if not approved:
                    _terminal_notice("已取消，未执行本次删除。")
                    return 0
                try:
                    with _terminal_progress(core, "确认后正在处理及核验，部分项目可能已处理", confirmed=True):
                        _execute_confirmed_retirement(core, path, binding, parsed)
                        lease.recheck()
                except BaseException:
                    _terminal_notice("已停止；可能部分执行，请核对回执与实际文件，不自动续跑。")
                    raise
                _terminal_notice("文件处置阶段结束；请使用只读核验核对回执和实际文件。")
                return 0
