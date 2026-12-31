"""Validate an explicit selection against newly inspected batch summaries.

This helper is not a filesystem guard and does not authorize deletion.
"""
from dataclasses import dataclass
import hmac
import re

from .project_policy import scope_from_batch


MAX_BATCHES = 128
_SHA = re.compile(r"[0-9a-f]{64}\Z")


@dataclass(frozen=True)
class SelectedBatch:
    batch: str
    selection_sha256: str
    scope: object
    files: int
    dirs: int
    logical_bytes: int


def select(root, requested, inspected):
    """Bind exact ID/SHA pairs to inspected summaries without expanding scope."""
    if not isinstance(requested, (list, tuple)) or not 1 <= len(requested) <= MAX_BATCHES:
        raise ValueError("invalid selection count")
    seen = set()
    selected = []
    for pair in requested:
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            raise ValueError("invalid selection pair")
        batch, digest = pair
        if not isinstance(batch, str) or batch in seen or not isinstance(digest, str) or not _SHA.fullmatch(digest):
            raise ValueError("invalid or duplicate selection")
        scope = scope_from_batch(root, batch)
        current = inspected.get(batch)
        if not isinstance(current, dict) or current.get("state") != "ready":
            raise ValueError("batch unavailable")
        actual = current.get("selection_sha256")
        if not isinstance(actual, str) or not _SHA.fullmatch(actual) or not hmac.compare_digest(digest, actual):
            raise ValueError("batch changed")
        counts = tuple(current.get(name) for name in ("files", "dirs", "logical_bytes"))
        if any(type(value) is not int or value < 0 for value in counts):
            raise ValueError("invalid batch summary")
        selected.append(SelectedBatch(batch, digest, scope, *counts))
        seen.add(batch)
    return tuple(selected)
