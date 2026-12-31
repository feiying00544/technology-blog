"""Read-only closure evidence for completed legacy directory obligations.

This is not an approval, lock lease, registration, or disposition capability.
The caller holds the existing operation lock and must repeat all checks at the
eventual operation boundary. V2 supplement records are intentionally refused.
"""

import hashlib
import ntpath
import re

from . import manual_cleanup_retirement as retirement


def _inventory(core, flow, binding):
    identity = flow.batch_identity(binding).casefold()
    receipts, plans = core.multi_control_inventory()
    item = plans.get(identity, {"plan": [], "recovery": []})
    pins = core.directory_pin_inventory(binding, {})
    receipt_names = core.control_pattern_names(
        str(core.VERIFY), "directory-receipt-" + identity + "-*")
    names, unknown, root_state = core.supplement_control_names()
    if unknown:
        raise ValueError("supplement_control_unavailable")
    indexed = core.supplement_adapter().index_control_names(names)
    supplemental = core.supplement_binding_control(binding, indexed, False, root_state, {})
    if supplemental.get("unknown"):
        raise ValueError("supplement_control_unavailable")
    if any(supplemental.get(kind, []) for kind in ("plan", "recovery", "pin", "receipt")):
        raise ValueError("supplement_closure_not_supported")
    v1 = {"plan": sorted(item.get("plan", [])),
          "recovery": sorted(item.get("recovery", [])),
          "pin": sorted(pins), "receipt": sorted(receipt_names)}
    if (identity in receipts) != bool(v1["receipt"]):
        raise ValueError("directory_receipt_inventory_changed")
    return v1, supplemental


def verify_completed_source(core, binding_path):
    """Verify the original file stage and any completed v1 directory stage.

    The operation lock must be held. Control bytes are checked before and after
    verification; exclusive control handles are held only for the final check.
    The returned evidence is a snapshot, not authority or a continuing lease.
    Any V2 plan, pin, recovery, receipt, or unknown inventory is rejected.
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
    _, flow, platform = core.directory_services()
    before = _inventory(core, flow, binding)
    v1 = before[0]
    if not any(v1.values()):
        evidence = retirement.verify_completed_source(core, binding_path)
        if _inventory(core, flow, binding) != before:
            raise ValueError("directory_control_inventory_changed")
        return dict(evidence, directory_closure={"version": 1, "mode": "none", "controls": []})
    if any(len(v1[k]) != 1 for k in v1):
        raise ValueError("directory_controls_incomplete_or_ambiguous")
    digest = v1["plan"][0]
    if (not re.fullmatch(r"[0-9a-f]{64}", digest) or
            v1["recovery"] != [digest] or v1["pin"] != [digest]):
        raise ValueError("directory_control_digest_mismatch")
    paths = flow.exact_control_paths(core, binding, digest)
    if v1["receipt"] != [ntpath.basename(str(paths["receipt"])).casefold()]:
        raise ValueError("directory_receipt_inventory_mismatch")
    candidates = (str(core.receipt_path(binding_path)), binding.get("legacy_receipt"))
    file_receipts = [p for p in candidates if p and core.exists_checked(p)]
    if not file_receipts:
        raise ValueError("legacy_receipt_not_complete")
    control_paths = [str(binding_path), binding["manifest_path"], core.pin_filename(binding)]
    control_paths += file_receipts + [str(paths[k]) for k in ("plan", "recovery", "pin", "receipt")]
    if binding.get("legacy_script"):
        control_paths.append(binding["legacy_script"])
    if len({core.key(core.valid_path(p)) for p in control_paths}) != len(control_paths):
        raise ValueError("duplicate_closure_control")
    raw_controls = {path: core.read_control(path) for path in control_paths}
    if core.load_binding(binding_path) != binding:
        raise ValueError("legacy_binding_changed")
    if core.load_manifest(binding["manifest_path"], binding["manifest_sha256"],
                          binding["directories_sha256"]) != (parsed, directories, directory_sha):
        raise ValueError("legacy_manifest_changed")
    if flow.verify_directory_result(core, platform, binding_path, binding, parsed) != 0:
        raise ValueError("directory_result_not_verified")
    guards, controls = [], []
    try:
        for path in control_paths:
            raw = raw_controls[path]
            sha = hashlib.sha256(raw).hexdigest()
            guard = core.Guard()
            guards.append(guard)
            guard.file(path, len(raw), sha, candidate=True)
            controls.append({"path": core.key(core.valid_path(path)), "sha256": sha})
        if _inventory(core, flow, binding) != before:
            raise ValueError("directory_control_inventory_changed")
        for guard, control in zip(guards, controls):
            guard.verify_file(control["path"], control["sha256"])
        receipts = [{"path": core.key(core.valid_path(p)),
                     "sha256": hashlib.sha256(raw_controls[p]).hexdigest()} for p in file_receipts]
        return {"binding_path": core.key(core.valid_path(str(binding_path))),
                "binding_sha256": binding["binding_sha256"],
                "manifest_sha256": binding["manifest_sha256"],
                "receipts": receipts,
                "references": retirement.keeper_references(core, binding_path, binding, parsed),
                "roots": retirement.binding_root_references(core, binding_path, binding),
                "directory_closure": {"version": 1, "mode": "v1", "plan_sha256": digest,
                                      "controls": sorted(controls, key=lambda row: row["path"])}}
    finally:
        for guard in reversed(guards):
            guard.close()
