"""Explicit, observation-bound closure of one interrupted new-protocol run.

This module moves no payload. A closure can establish whether an outstanding
intent completed, but continuation or restore always needs a new approval.
"""
import secrets
import time

from . import formal_approval, formal_engine, formal_execution


def assess(manifest, original_claim, approval, replay, issued, current):
    preview = formal_engine.plan(manifest, issued, original_claim["operation"])
    if (formal_approval._hash(original_claim) != approval
            or preview["previewDigest"] != original_claim["previewDigest"]
            or preview["observationsDigest"] != original_claim["observationsDigest"]
            or not preview["allObservedInExpectedState"]
            or not isinstance(current, list) or len(current) != len(manifest["entries"])
            or replay["before"] != issued[:len(replay["before"])]):
        raise ValueError("recovery_evidence_mismatch")
    count = len(replay["before"])
    pending_index = count - 1 if replay["pending"] is not None else None
    completed = count - (1 if pending_index is not None else 0)
    outcome = "no_pending"
    for index, entry in enumerate(manifest["entries"]):
        if index < completed:
            formal_execution._after(entry, issued[index], current[index], original_claim["operation"])
        elif index == pending_index:
            if current[index] == issued[index]:
                outcome = "not_moved"
            else:
                formal_execution._after(entry, issued[index], current[index], original_claim["operation"])
                outcome = "moved"
        elif current[index] != issued[index]:
            raise ValueError("unprocessed_endpoint_changed")
    return {"pendingIndex": pending_index, "completedBeforeClosure": completed, "outcome": outcome}


def _claim(manifest, original_claim, approval, replay, issued, current, binding_digest,
           created, expires, nonce):
    if (not isinstance(binding_digest, str) or not formal_approval._HEX.fullmatch(binding_digest)
            or binding_digest != original_claim["controlBindingDigest"]
            or type(created) is not int or type(expires) is not int or created < 0
            or not 0 < expires - created <= formal_approval._TTL
            or not isinstance(nonce, str) or not formal_approval._NONCE.fullmatch(nonce)):
        raise ValueError("invalid_recovery_claim")
    state = assess(manifest, original_claim, approval, replay, issued, current)
    return {"protocol": formal_engine.PROTOCOL, "kind": "formal-recovery-plan-v1",
            "manifestDigest": formal_engine._digest(manifest), "originalApproval": approval,
            "operation": original_claim["operation"], "journalHead": replay["previous"],
            "controlBindingDigest": binding_digest, "issuedObservationsDigest": formal_approval._hash(issued),
            "observationsDigest": formal_approval._hash(current), "resolution": state,
            "created": created, "expires": expires, "nonce": nonce}


def plan(manifest, original_claim, approval, replay, issued, current, binding_digest, ttl_seconds):
    if type(ttl_seconds) is not int or not 0 < ttl_seconds <= formal_approval._TTL:
        raise ValueError("invalid_recovery_ttl")
    if len(formal_approval._encoded({"issued": issued, "current": current})) > 15 * 1024 * 1024:
        raise ValueError("recovery_record_too_large")
    now = int(time.time())
    claim = _claim(manifest, original_claim, approval, replay, issued, current, binding_digest,
                   now, now + ttl_seconds, secrets.token_hex(16))
    return claim, formal_approval._hash(claim)


def validate(claim, confirmation, manifest, original_claim, approval, replay, issued, current, binding_digest, now):
    if not isinstance(claim, dict) or not isinstance(confirmation, str) or not formal_approval._HEX.fullmatch(confirmation):
        raise ValueError("invalid_recovery_confirmation")
    try:
        expected = _claim(manifest, original_claim, approval, replay, issued, current, binding_digest,
                          claim["created"], claim["expires"], claim["nonce"])
    except (KeyError, TypeError, ValueError):
        raise ValueError("invalid_recovery_confirmation") from None
    if claim != expected or formal_approval._hash(claim) != confirmation or not claim["created"] <= now < claim["expires"]:
        raise ValueError("invalid_or_expired_recovery_confirmation")
    return expected["resolution"]
