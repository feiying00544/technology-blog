"""Approval binding and one-use consumption for a trusted control backend.

The backend must implement exclusive, durable, non-overwriting control writes
and authenticated reads under the one coordination lock.  This module does
not provide that backend, establish an active root, observe endpoints, or
authenticate a human confirmation.  It is not a standalone execution API.
"""
import hashlib
import json
import re
import secrets
import time

from . import formal_engine


_HEX = re.compile(r"[0-9a-f]{64}\Z")
_NONCE = re.compile(r"[0-9a-f]{32}\Z")
_TTL = 15 * 60


class ApprovalConsumedUnconfirmed(ValueError):
    """Consumption happened but subsequent control validation failed."""


def _encoded(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode("ascii")


def _hash(value):
    return hashlib.sha256(_encoded(value)).hexdigest()


def _binding(guard):
    guard.check()
    binding = guard.binding()
    if not isinstance(binding, dict) or not binding:
        raise ValueError("invalid_control_binding")
    # Return a canonical immutable copy, not a reference into the guard.
    return json.loads(_encoded(binding))


def make_claim(manifest, observations, operation, binding, created, expires, nonce):
    """Construct an exact, time-limited claim; it is not an authorization."""
    if (type(created) is not int or type(expires) is not int or created < 0
            or not 0 < expires - created <= _TTL or not isinstance(nonce, str)
            or not _NONCE.fullmatch(nonce) or not isinstance(binding, dict) or not binding):
        raise ValueError("invalid_approval_claim")
    preview = formal_engine.plan(manifest, observations, operation)
    if not preview["allObservedInExpectedState"]:
        raise ValueError("observation_conflict")
    return {"protocol": formal_engine.PROTOCOL, "kind": "formal-approval-claim-v1",
            "operation": operation, "manifestDigest": preview["manifestDigest"],
            "previewDigest": preview["previewDigest"], "observationsDigest": preview["observationsDigest"],
            "controlBindingDigest": _hash(binding), "created": created, "expires": expires, "nonce": nonce}


def _validate_claim(claim, manifest, observations, operation, binding, confirmation, now):
    if not isinstance(claim, dict) or not isinstance(confirmation, str) or not _HEX.fullmatch(confirmation):
        raise ValueError("approval_mismatch")
    try:
        expected = make_claim(manifest, observations, operation, binding,
                              claim["created"], claim["expires"], claim["nonce"])
    except (KeyError, TypeError, ValueError):
        raise ValueError("approval_mismatch") from None
    if claim != expected or _hash(claim) != confirmation or not claim["created"] <= now < claim["expires"]:
        raise ValueError("approval_mismatch_or_expired")


def issue(guard, store, manifest, observations, operation, ttl_seconds):
    """Persist a claim under the held guard; return the digest for confirmation.

    ``store.create_issued`` must exclusively create and durably flush bytes;
    a failed or uncertain write must raise and must never permit execution.
    """
    if type(ttl_seconds) is not int or not 0 < ttl_seconds <= _TTL:
        raise ValueError("invalid_approval_ttl")
    binding = _binding(guard)
    now = int(time.time())
    claim = make_claim(manifest, observations, operation, binding, now, now + ttl_seconds,
                       secrets.token_hex(16))
    digest = _hash(claim)
    if _binding(guard) != binding:
        raise ValueError("control_binding_changed")
    store.create_issued(digest, _encoded(claim))
    if _binding(guard) != binding:
        raise ValueError("control_binding_changed_after_issue")
    return digest


def consume(guard, store, manifest, observations, operation, confirmation):
    """Consume exactly one issued claim under the still-held guard.

    ``read_issued`` must verify the exact pinned control record and
    ``consume_new`` must exclusively create and durably flush a consumption
    record; existing or uncertain consumption must raise.  Current endpoints
    and any same-batch move evidence must be revalidated by the caller while
    holding the guard.  A returned claim is not sufficient authority to move.
    """
    if not isinstance(confirmation, str) or not _HEX.fullmatch(confirmation):
        raise ValueError("approval_mismatch")
    binding = _binding(guard)
    raw = store.read_issued(confirmation)
    if not isinstance(raw, bytes) or len(raw) > 16384:
        raise ValueError("invalid_issued_control")
    try:
        claim = json.loads(raw.decode("ascii"))
    except (UnicodeError, ValueError):
        raise ValueError("invalid_issued_control") from None
    if _encoded(claim) != raw:
        raise ValueError("invalid_issued_control")
    _validate_claim(claim, manifest, observations, operation, binding, confirmation, int(time.time()))
    if _binding(guard) != binding:
        raise ValueError("control_binding_changed")
    _validate_claim(claim, manifest, observations, operation, binding, confirmation, int(time.time()))
    store.consume_new(confirmation, raw)
    try:
        if _binding(guard) != binding:
            raise ValueError("control_binding_changed_after_consume")
    except Exception as error:
        raise ApprovalConsumedUnconfirmed("consumption_requires_review") from error
    return claim
