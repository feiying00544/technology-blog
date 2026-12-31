"""Verify a caller-pinned, complete manifest relocation mapping in memory.

This does not create, move, delete, activate, or authorize anything. The caller
must independently retain the original snapshot digest and establish its scope.
"""
import hashlib
import re

from .history_evidence import _records, digest_records
from .history_index import _path


def verify(records, mappings, original_digest):
    if not isinstance(original_digest, str) or not re.fullmatch(r"[0-9a-f]{64}", original_digest):
        raise ValueError("original_history_pin_required")
    if not isinstance(mappings, (list, tuple)) or not mappings:
        raise ValueError("relocation_mapping_required")
    current = dict(_records(records))
    rows, destinations, originals = [], set(), set()
    for item in mappings:
        if not isinstance(item, dict) or set(item) != {"original", "current", "sha256"}:
            raise ValueError("invalid_relocation_mapping")
        old, new, digest = _path(item["original"]), _path(item["current"]), item["sha256"]
        if (old in originals or new in destinations or not isinstance(digest, str)
                or not re.fullmatch(r"[0-9a-f]{64}", digest) or new not in current
                or hashlib.sha256(current[new]).hexdigest() != digest):
            raise ValueError("relocation_evidence_mismatch")
        originals.add(old)
        destinations.add(new)
        rows.append((old, digest))
    if destinations != set(current):
        raise ValueError("relocation_set_incomplete")
    old_hash = hashlib.sha256()
    for path, digest in sorted(rows):
        old_hash.update(path.encode("utf-8"))
        old_hash.update(b"\0")
        old_hash.update(bytes.fromhex(digest))
    if old_hash.hexdigest() != original_digest:
        raise ValueError("original_history_pin_mismatch")
    return {"originalDigest": original_digest, "currentDigest": digest_records(records),
            "records": len(rows), "authorization": "none", "canExecute": False}
