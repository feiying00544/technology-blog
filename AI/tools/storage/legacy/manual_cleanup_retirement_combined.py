"""Held, read-only conjunction of legacy and formal retirement evidence.

This module never registers, signs, confirms or deletes. The caller supplies
independently pinned decision/manifest bytes and owns the manual lock. Final
execution must recheck an exclusively opened target and retain both domains.
"""
from contextlib import ExitStack, contextmanager
import ctypes
from dataclasses import dataclass
import hashlib
import json
import ntpath
from pathlib import Path
import re
import threading

from . import manual_cleanup_retirement as retirement
from . import manual_cleanup_retirement_directories as directories
from . import manual_cleanup_retirement_commit as registration
from ..history_exit_review import hold_reviewed_history_references
from ..history_exit_review import _hash_handle
from ..independent_registry import Index
from ..independent_windows import pinned_directory_chain
from ..ordinary_windows import WindowsHandles


_ACTIVE = threading.local()


def require_active_lease(lease):
    """Require this thread's current held lease; this grants no confirmation."""
    if getattr(_ACTIVE, "lease", None) is not lease:
        raise ValueError("retirement_review_not_held")
    lease.recheck()


@dataclass(frozen=True)
class ReviewedSelf:
    session: str
    batch: str
    binding_sha256: str
    phase: str  # "seal" or "execute", never an exclusion path


def _binding_matches(core, binding, targets, csv_bytes, manifest_path):
    selected = {item["path"] for item in targets}
    candidates = binding.get("candidate_paths", [])
    roots = binding.get("candidate_roots", [])
    snapshots = binding.get("snapshot", {}).get("files", {})
    return (binding.get("binding_sha256") == core.binding_digest(binding)
            and binding.get("schema") == "manual-v1" and binding.get("count") == len(targets)
            and binding.get("manifest_sha256") == hashlib.sha256(csv_bytes).hexdigest()
            and core.key(core.valid_path(binding.get("manifest_path"))) == core.key(core.valid_path(manifest_path))
            and binding.get("keeper_paths") == [] and isinstance(candidates, list)
            and len(candidates) == len(selected) and set(map(core.key, candidates)) == selected
            and isinstance(roots, list) and len(roots) == len({ntpath.dirname(path) for path in selected})
            and set(map(core.key, roots)) == {ntpath.dirname(path) for path in selected}
            and isinstance(snapshots, dict) and set(snapshots) == selected
            and all(snapshots[item["path"]][:3] == [item["volume"], item["file_id"], item["size"]]
                    for item in targets))


def _old_review(core, targets, self_path=None):
    keepers = retirement.registry_keeper_references(core)
    roots = retirement.registry_root_references(core)
    if self_path is not None:
        keepers = [ref for ref in keepers if ref["binding_path"] != self_path]
        roots = [ref for ref in roots if ref["binding_path"] != self_path]
    needed = set()
    for item in targets:
        path = core.key(core.valid_path(item["path"]))
        parent, identity = ntpath.dirname(path), (item["volume"], item["file_id"])
        for ref in keepers:
            if ref["keeper_path"] == path or (ref["volume"], ref["file_id"]) == identity:
                needed.add(ref["binding_path"])
        for ref in roots:
            root = ref["root_path"]
            if root == parent or root.startswith(parent + "\\") or parent.startswith(root + "\\"):
                needed.add(ref["binding_path"])
    sources = []
    for path in sorted(needed):
        evidence = directories.verify_completed_source(core, Path(path))
        if evidence["directory_closure"]["mode"] == "none":
            retirement.verify_no_directory_obligations(core, core.load_binding(Path(path)))
            evidence = dict(evidence)
            del evidence["directory_closure"]
        sources.append(evidence)
    checked = retirement.compare_closed_legacy_refs(core, targets, keepers, roots, sources)
    return checked, sources


@contextmanager
def hold_review(disposition, decision_bytes, independent_digest, csv_bytes, inventories, *, reviewed_self=None):
    """Keep both domains and reviewed controls while the caller reviews.

    Fixed-path decision, independent pin and CSV are held internally and are
    compared with the caller's original bytes. Invoke lease.recheck() at each
    operation boundary; it does not replace exclusive target checks.
    Uncooperative creation of new registry files is not prevented by the
    manual mutex and must not be represented as impossible.
    """
    core = disposition.core
    if not core.operation_lock_held():
        raise ValueError("manual_cleanup_lock_required")
    token = core.operation_lock_token()
    if token is None:
        raise ValueError("manual_cleanup_lock_required")
    retirement.check_manual_v1_draft(core, csv_bytes, decision_bytes, independent_digest)
    parsed = core.parse_manifest(csv_bytes)
    targets = retirement.read_decision_bytes(decision_bytes, independent_digest)["targets"]
    own_path, own_binding, own_no_dirs, own_pin = None, None, None, None
    fixed_manifest = str(disposition.PROJECT / ".local" / "preserved" / "manual-retirement" / "manual-v1.csv")
    if reviewed_self is not None:
        if (not isinstance(reviewed_self, ReviewedSelf) or reviewed_self.phase not in ("seal", "execute")
                or not isinstance(reviewed_self.binding_sha256, str)
                or not re.fullmatch(r"[0-9a-f]{64}", reviewed_self.binding_sha256)):
            raise ValueError("reviewed_self_invalid")
        path = core.binding_filename(reviewed_self.session, reviewed_self.batch)
        own_binding = core.load_binding(path)
        if (own_binding.get("binding_sha256") != reviewed_self.binding_sha256
                or not _binding_matches(core, own_binding, targets, csv_bytes, fixed_manifest)
                or core.receipt_exists(path, own_binding)):
            raise ValueError("reviewed_self_binding_mismatch")
        own_pin = core.pin_filename(own_binding)
        pin_key = core.key(core.valid_path(own_pin))
        if any(pin_key == root or pin_key.startswith(root.rstrip("\\") + "\\")
               for root in (core.key(core.valid_path(p)) for p in own_binding["candidate_roots"])):
            raise ValueError("reviewed_self_pin_in_candidate_root")
        if reviewed_self.phase == "seal":
            if core.exists_checked(own_pin):
                raise ValueError("reviewed_self_already_sealed")
        elif core.read_pin(own_binding) != reviewed_self.binding_sha256:
            raise ValueError("reviewed_self_pin_mismatch")
        own_no_dirs = retirement.verify_no_directory_obligations(core, own_binding)
        target_guard = core.Guard()
        try:
            observed, missing = core.snapshot(parsed, target_guard, partial=False)
            if missing or observed != own_binding["snapshot"]:
                raise ValueError("registration_snapshot_mismatch")
        finally:
            target_guard.close()
        own_path = core.key(core.valid_path(str(path)))
    _, flow, _ = core.directory_services()
    protection = flow.GroupProtectionIndex(core)
    control_stack = ExitStack()
    try:
        checked, sources = _old_review(core, targets, own_path)
        records = core.list_bindings()
        protection.validate_records(records)
        if own_path is not None and sum(core.key(core.valid_path(str(path))) == own_path
                                        and binding == own_binding for path, binding in records) != 1:
            raise ValueError("reviewed_self_registry_mismatch")
        if reviewed_self is not None and reviewed_self.phase == "seal":
            pin_key = core.key(core.valid_path(own_pin))
            if any(pin_key == core.key(core.valid_path(root)) or
                   pin_key.startswith(core.key(core.valid_path(root)).rstrip("\\") + "\\")
                   for _, binding in records for root in binding["candidate_roots"]):
                raise ValueError("reviewed_self_pin_in_candidate_root")
        protection.recheck()
        names = core.physical_binding_names()
        if names != protection.names:
            raise ValueError("legacy_registry_changed")
        paths = {}
        def add(path, expected=None):
            if not path:
                return
            path = core.key(core.valid_path(str(path)))
            if path in paths:
                if expected is not None and paths[path][0] != expected:
                    raise ValueError("legacy_control_digest_mismatch")
                return
            raw = core.read_control(path, list_directories=True)
            digest = hashlib.sha256(raw).hexdigest()
            if expected is not None and digest != expected:
                raise ValueError("legacy_control_digest_mismatch")
            paths[path] = (digest, len(raw))
        for path, binding in records:
            expected = protection.bytes.get(str(path))
            if expected is None:
                raise ValueError("legacy_registry_changed")
            add(path, expected.hex())
            add(binding["manifest_path"], binding["manifest_sha256"])
            if binding.get("directories_path"):
                add(binding["directories_path"], binding["directories_sha256"])
        for source in sources:
            binding = core.load_binding(Path(source["binding_path"]))
            add(core.pin_filename(binding))
            add(binding.get("legacy_script"), binding.get("legacy_script_sha256") or None)
            for receipt in source["receipts"]:
                add(receipt["path"], receipt["sha256"])
            for item in source.get("directory_closure", {}).get("controls", []):
                add(item["path"], item["sha256"])
        if reviewed_self is not None and reviewed_self.phase == "execute":
            add(own_pin)
        if core.physical_binding_names() != names:
            raise ValueError("legacy_registry_changed")
        fixed = control_stack.enter_context(retirement.hold_fixed_retirement_controls(core))
        if (fixed["decision_bytes"] != decision_bytes or fixed["decision_sha256"] != independent_digest
                or fixed["manifest_bytes"] != csv_bytes
                or fixed["manifest_sha256"] != hashlib.sha256(csv_bytes).hexdigest()):
            raise ValueError("fixed_retirement_controls_mismatch")
        api = WindowsHandles()
        api.k.SetFilePointerEx.argtypes = [ctypes.c_void_p, ctypes.c_longlong,
                                           ctypes.POINTER(ctypes.c_longlong), ctypes.c_ulong]
        api.k.SetFilePointerEx.restype = ctypes.c_int
        opened, pinned_dirs = {}, set()
        def digest_handle(handle):
            if not api.k.SetFilePointerEx(handle, 0, None, 0):
                raise ctypes.WinError(ctypes.get_last_error())
            return _hash_handle(api, handle)
        for path, (digest, size) in sorted(paths.items()):
            parent = ntpath.dirname(path)
            if parent not in pinned_dirs:
                control_stack.enter_context(pinned_directory_chain(parent))
                pinned_dirs.add(parent)
            handle = api.open_index_readonly(path)
            control_stack.callback(api.close, handle)
            info = api.inspect(handle, directory=False)
            if info[2] != size or digest_handle(handle) != digest or api.inspect(handle, directory=False) != info:
                raise ValueError("legacy_control_digest_mismatch")
            opened[path] = (handle, info, digest)
        state = {"names": names, "pending": None, "registered": reviewed_self is not None,
                 "self_pin_verified": reviewed_self is not None and reviewed_self.phase == "execute",
                 "seal_ready": False}
        def old_check(allow_unverified_pin=False):
            if not core.operation_lock_held() or core.operation_lock_token() is not token:
                raise ValueError("manual_cleanup_lock_changed")
            fixed.recheck()
            if (reviewed_self is not None and reviewed_self.phase == "seal"
                    and not state["self_pin_verified"] and not allow_unverified_pin
                    and core.exists_checked(own_pin)):
                raise ValueError("reviewed_self_pin_unverified")
            if core.physical_binding_names() != state["names"]:
                raise ValueError("legacy_registry_changed")
            for handle, info, digest in opened.values():
                if api.inspect(handle, directory=False) != info or digest_handle(handle) != digest:
                    raise ValueError("legacy_control_digest_mismatch")
                if api.inspect(handle, directory=False) != info:
                    raise ValueError("legacy_control_digest_mismatch")
            if core.physical_binding_names() != state["names"]:
                raise ValueError("legacy_registry_changed")
        old_check()
        pin = disposition.history_pin()
        policy = disposition.load_history(str(disposition.PROJECT), pin)
        empty = Index(frozenset(), frozenset(), frozenset())
        state_root = str(disposition.PROJECT / ".local" / "archive" / "state")
        with disposition.history_guard(state_root, disposition.HistorySelection(empty, policy, pin)) as held:
            with hold_reviewed_history_references(held, decision_bytes, independent_digest, inventories) as history:
                def check(allow_unverified_pin=False):
                    old_check(allow_unverified_pin)
                    history.recheck()
                def prepare(baseline):
                    check()
                    if (state["pending"] is not None or state["registered"]
                            or not isinstance(baseline, registration.RegistrationBaseline)
                            or baseline.core is not core or baseline.lock_token is not token
                            or {row[0] for row in baseline.records} != set(names)
                            or baseline.expected_name in names):
                        raise ValueError("registration_baseline_invalid")
                    for name, size, digest in baseline.records:
                        path = core.key(core.valid_path(str(core.VERIFY / name)))
                        if path not in opened or opened[path][1][2] != size or opened[path][2] != digest:
                            raise ValueError("registration_baseline_mismatch")
                    try:
                        binding = json.loads(baseline.expected_bytes.decode("utf-8"))
                    except (ValueError, UnicodeError) as exc:
                        raise ValueError("registration_baseline_invalid") from exc
                    if (core.canonical(binding) + b"\n" != baseline.expected_bytes
                            or core.binding_filename(binding.get("session"), binding.get("batch")).name != baseline.expected_name
                            or not _binding_matches(core, binding, targets, csv_bytes, fixed["manifest_path"])):
                        raise ValueError("registration_binding_mismatch")
                    target_guard = core.Guard()
                    try:
                        observed, missing = core.snapshot(parsed, target_guard, partial=False)
                        if missing or observed != binding["snapshot"]:
                            raise ValueError("registration_snapshot_mismatch")
                    finally:
                        target_guard.close()
                    state["pending"] = baseline
                def verify_added():
                    baseline = state["pending"]
                    if baseline is None or state["registered"]:
                        raise ValueError("registration_baseline_invalid")
                    if (not core.operation_lock_held() or core.operation_lock_token() is not token
                            or core.physical_binding_names() != names | {baseline.expected_name}):
                        raise ValueError("binding_inventory_unexpected")
                    fixed.recheck()
                    history.recheck()
                    for handle, info, digest in opened.values():
                        if api.inspect(handle, directory=False) != info or digest_handle(handle) != digest:
                            raise ValueError("legacy_control_digest_mismatch")
                    path = core.key(core.valid_path(str(core.VERIFY / baseline.expected_name)))
                    parent = ntpath.dirname(path)
                    if parent not in pinned_dirs:
                        control_stack.enter_context(pinned_directory_chain(parent))
                        pinned_dirs.add(parent)
                    handle = api.open_index_readonly(path)
                    control_stack.callback(api.close, handle)
                    info = api.inspect(handle, directory=False)
                    digest = hashlib.sha256(baseline.expected_bytes).hexdigest()
                    if (info[2] != len(baseline.expected_bytes) or digest_handle(handle) != digest
                            or api.inspect(handle, directory=False) != info
                            or core.physical_binding_names() != names | {baseline.expected_name}):
                        raise ValueError("new_binding_bytes_mismatch")
                    opened[path] = (handle, info, digest)
                    state["names"] = names | {baseline.expected_name}
                    state["registered"] = True
                    check()
                def require_self(binding, phase):
                    if (reviewed_self is None or reviewed_self.phase != phase or binding != own_binding
                            or not core.operation_lock_held() or core.operation_lock_token() is not token):
                        raise ValueError("reviewed_self_binding_mismatch")
                    check()
                    if (core.receipt_exists(core.binding_filename(reviewed_self.session, reviewed_self.batch), own_binding)
                            or retirement.verify_no_directory_obligations(core, own_binding) != own_no_dirs):
                        raise ValueError("reviewed_self_not_ready")
                    if phase == "seal" and (state["self_pin_verified"] or core.exists_checked(own_pin)):
                        raise ValueError("reviewed_self_already_sealed")
                    if phase == "execute" and (not state["self_pin_verified"] or
                                                core.key(core.valid_path(own_pin)) not in opened):
                        raise ValueError("reviewed_self_pin_mismatch")
                    target_guard = core.Guard()
                    try:
                        observed, missing = core.snapshot(parsed, target_guard, partial=False)
                        if missing or observed != own_binding["snapshot"]:
                            raise ValueError("registration_snapshot_mismatch")
                    finally:
                        target_guard.close()
                    if phase == "seal":
                        state["seal_ready"] = True
                def verify_sealed():
                    if (reviewed_self is None or reviewed_self.phase != "seal"
                            or state["self_pin_verified"] or not state["seal_ready"]):
                        raise ValueError("reviewed_self_binding_mismatch")
                    check(allow_unverified_pin=True)
                    if (core.receipt_exists(core.binding_filename(reviewed_self.session, reviewed_self.batch), own_binding)
                            or retirement.verify_no_directory_obligations(core, own_binding) != own_no_dirs):
                        raise ValueError("reviewed_self_not_ready")
                    expected = core.canonical(core.pin_contents(own_binding, reviewed_self.binding_sha256)) + b"\n"
                    path = core.key(core.valid_path(own_pin))
                    parent = ntpath.dirname(path)
                    if parent not in pinned_dirs:
                        control_stack.enter_context(pinned_directory_chain(parent))
                        pinned_dirs.add(parent)
                    handle = api.open_index_readonly(path)
                    control_stack.callback(api.close, handle)
                    info, digest = api.inspect(handle, directory=False), hashlib.sha256(expected).hexdigest()
                    if (info[2] != len(expected) or digest_handle(handle) != digest
                            or api.inspect(handle, directory=False) != info):
                        raise ValueError("reviewed_self_pin_mismatch")
                    target_guard = core.Guard()
                    try:
                        observed, missing = core.snapshot(parsed, target_guard, partial=False)
                        if missing or observed != own_binding["snapshot"]:
                            raise ValueError("registration_snapshot_mismatch")
                    finally:
                        target_guard.close()
                    opened[path] = (handle, info, digest)
                    state["self_pin_verified"] = True
                    check()
                class Lease(dict):
                    active = True
                    def recheck(self):
                        if not self.active:
                            raise ValueError("retirement_review_not_held")
                        check()
                    def prepare_registration(self, baseline):
                        if not self.active:
                            raise ValueError("retirement_review_not_held")
                        prepare(baseline)
                    def verify_unique_added(self):
                        if not self.active:
                            raise ValueError("retirement_review_not_held")
                        verify_added()
                    def require_execution_binding(self, binding, supplied_decision, supplied_digest):
                        if not self.active:
                            raise ValueError("retirement_review_not_held")
                        if supplied_decision != decision_bytes or supplied_digest != independent_digest:
                            raise ValueError("fixed_retirement_controls_mismatch")
                        require_self(binding, "execute")
                    def require_seal_binding(self, binding, expected_sha):
                        if not self.active:
                            raise ValueError("retirement_review_not_held")
                        if reviewed_self is None or expected_sha != reviewed_self.binding_sha256:
                            raise ValueError("reviewed_self_binding_mismatch")
                        require_self(binding, "seal")
                    def verify_sealed(self):
                        if not self.active:
                            raise ValueError("retirement_review_not_held")
                        verify_sealed()
                lease = Lease(legacy=checked, history=dict(history), canExecute=False,
                              requires_target_recheck=True)
                try:
                    if getattr(_ACTIVE, "lease", None) is not None:
                        raise ValueError("retirement_review_not_reentrant")
                    lease.recheck()
                    _ACTIVE.lease = lease
                    try:
                        yield lease
                    finally:
                        del _ACTIVE.lease
                finally:
                    try:
                        lease.recheck()
                    finally:
                        lease.active = False
    finally:
        control_stack.close()
        protection.close(verify=False)
