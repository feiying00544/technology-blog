"""Short-lived exact import confirmation; it does not write or authorize files."""
import hashlib
import secrets
import time

from . import formal_approval, formal_engine


def _claim(manifest, original, observations, binding, created, expires, nonce):
    if (not isinstance(original, bytes) or not original or len(original) > 16 * 1024 * 1024
            or hashlib.sha256(original).hexdigest() != manifest["sourceManifest"]["sha256"]
            or not isinstance(binding, dict) or not binding or binding.get("selfRegistration") is not None
            or type(created) is not int or type(expires) is not int or created < 0
            or not 0 < expires - created <= formal_approval._TTL
            or not isinstance(nonce, str) or not formal_approval._NONCE.fullmatch(nonce)):
        raise ValueError("invalid_import_claim")
    preview = formal_engine.plan(manifest, observations, "archive")
    if not preview["allObservedInExpectedState"]:
        raise ValueError("import_observation_conflict")
    return {"protocol": formal_engine.PROTOCOL, "kind": "formal-import-plan-v1",
            "manifestDigest": preview["manifestDigest"], "originalSha256": hashlib.sha256(original).hexdigest(),
            "observationsDigest": preview["observationsDigest"], "controlBindingDigest": formal_approval._hash(binding),
            "created": created, "expires": expires, "nonce": nonce}


def plan(manifest, original, observations, binding, ttl_seconds):
    if type(ttl_seconds) is not int or not 0 < ttl_seconds <= formal_approval._TTL:
        raise ValueError("invalid_import_ttl")
    now = int(time.time())
    claim = _claim(manifest, original, observations, binding, now, now + ttl_seconds, secrets.token_hex(16))
    return claim, formal_approval._hash(claim)


def validate(claim, confirmation, manifest, original, observations, binding):
    if not isinstance(claim, dict) or not isinstance(confirmation, str) or not formal_approval._HEX.fullmatch(confirmation):
        raise ValueError("invalid_import_confirmation")
    try:
        expected = _claim(manifest, original, observations, binding, claim["created"], claim["expires"], claim["nonce"])
    except (KeyError, TypeError, ValueError):
        raise ValueError("invalid_import_confirmation") from None
    now = int(time.time())
    if claim != expected or formal_approval._hash(claim) != confirmation or not claim["created"] <= now < claim["expires"]:
        raise ValueError("invalid_or_expired_import_confirmation")
