"""Read-only review of a proposed first history-domain activation.

This module cannot consume an approval, create a domain, copy a file, or
activate anything. A matching confirmation is necessary but never sufficient.
"""
import hashlib
import json
import re

from . import formal_engine, history_migration
from .history_prepare import _acl_policy


def proposal(state_root, policy, policy_pin, record_policy, records):
    """Bind an exact reviewed scope, without issuing execution authority."""
    acl = _acl_policy(record_policy)
    record_digest = formal_engine._digest(acl)
    if policy.record_policy_digest != record_digest:
        raise ValueError("unbound_control_acl_policy")
    checked = history_migration.preflight(state_root, policy, policy_pin, records)
    if checked["relocation"] is None:
        raise ValueError("complete_relocation_proof_required")
    claim = {"schemaVersion": 1, "kind": "history-bootstrap-review-v1",
             "stateRoot": checked["markerProposal"]["stateRoot"], "policyDigest": policy_pin,
             "recordPolicyDigest": record_digest, "originalDigest": checked["relocation"]["originalDigest"],
             "currentDigest": checked["relocation"]["currentDigest"], "files": checked["historyRecords"],
             "bytes": sum(len(raw) for _, raw in records)}
    raw = json.dumps(claim, sort_keys=True, ensure_ascii=True, separators=(",", ":"), allow_nan=False).encode("ascii")
    return {"claim": claim, "reviewDigest": hashlib.sha256(raw).hexdigest(),
            "authorization": "none", "canExecute": False,
            "requires": ["independent_review", "single_domain_lease", "shared_project_guard",
                         "independent_one_use_approval", "complete_native_migration", "activation_last"]}


def match_independent_confirmation(review, confirmation):
    """Compare a separately supplied value; never claim approval was consumed."""
    if (not isinstance(review, dict) or not isinstance(confirmation, str)
            or not re.fullmatch(r"[0-9a-f]{64}", confirmation)
            or review.get("reviewDigest") != confirmation):
        raise ValueError("independent_confirmation_mismatch")
    return {"matched": True, "approvalConsumed": False, "canExecute": False}
