"""Offline integrity review for caller-supplied historical manifests.

Inputs and the expected digest must be supplied independently. A matching pin
does not prove the set is complete, its roots are authentic, relocation really
occurred, or any lock is held. This module cannot activate or authorize moves.
"""
import hashlib
import re

from . import formal_review
from .history_index import ConflictIndex, _path


_SHA = re.compile(r"[0-9a-f]{64}\Z")


def _records(records):
    if not isinstance(records, (list, tuple)) or not records:
        raise ValueError("history_records_required")
    result = []
    seen = set()
    for pair in records:
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            raise ValueError("invalid_history_record")
        name, raw = pair
        canonical = _path(name)
        if (not isinstance(raw, bytes) or canonical != name.lower()
                or canonical in seen):
            raise ValueError("invalid_history_record")
        seen.add(canonical)
        result.append((canonical, raw))
    return sorted(result)


def digest_records(records):
    """Digest ordered absolute Windows paths and the SHA-256 of each byte string."""
    digest = hashlib.sha256()
    for name, raw in _records(records):
        digest.update(name.encode("utf-8"))
        digest.update(b"\0")
        digest.update(hashlib.sha256(raw).digest())
    return digest.hexdigest()


def review(records, expected_digest, aliases=()):
    """Review pinned supplied manifests and return a non-authorizing path index.

    The caller must independently substantiate the expected set, roots, volume
    and every alias. Historical cross-batch conflicts are counted, not erased.
    """
    if not isinstance(expected_digest, str) or not _SHA.fullmatch(expected_digest):
        raise ValueError("independent_history_pin_required")
    ordered = _records(records)
    actual = digest_records(records)
    if actual != expected_digest:
        raise ValueError("history_pin_mismatch")
    index = ConflictIndex(aliases)
    conflicts = 0
    for _, raw in ordered:
        manifest = formal_review.decode_json(raw)
        formal_review.validate_manifest(manifest)
        conflicts += int(index.manifest_conflicts(manifest))
        index.add_validated_manifest(manifest)
    return {"digest": actual, "records": len(ordered), "conflicting_records": conflicts,
            "complete": False, "root_identity_verified": False,
            "relocations_verified": False, "can_execute": False}, index
