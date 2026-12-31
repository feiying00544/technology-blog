"""In-memory scope summary for a separately guarded ordinary-session scan.

This module does not scan, authorize, or delete anything. The caller must obtain
each record from guarded handles and reject unsafe streams, ACLs and file types.
"""
from dataclasses import dataclass
import hashlib
import json
import ntpath
import re

from .project_policy import batch_id


MAX_ENTRIES = 100_000
_HEX = re.compile(r"[0-9a-f]{64}\Z")


@dataclass(frozen=True)
class Entry:
    relative: str
    directory: bool
    volume: int
    file_id: int
    size: int
    attributes: int
    write_time: int
    change_time: int
    security_sha256: str


def summarize(scope, records, ancestors=()):
    """Bind an exact guarded scan to its project, batch and metadata in memory."""
    selector = batch_id(scope)
    if (not isinstance(ancestors, (tuple, list)) or
            any(not isinstance(pair, (tuple, list)) or len(pair) != 2 or
                any(type(value) is not int or value < 0 for value in pair) or not pair[1]
                for pair in ancestors)):
        raise ValueError("invalid ancestor identities")
    entries = []
    paths = set()
    identities = set()
    for item in records:
        if len(entries) >= MAX_ENTRIES or not isinstance(item, Entry):
            raise ValueError("entry limit exceeded or invalid entry")
        name = item.relative
        if not isinstance(name, str) or "/" in name or "\0" in name or ":" in name:
            raise ValueError("invalid relative path")
        parts = name.split("\\") if name else []
        if any(part in ("", ".", "..") or part.endswith((".", " ")) for part in parts):
            raise ValueError("invalid relative path")
        if (type(item.directory) is not bool or
                any(type(value) is not int or value < 0 for value in
                    (item.volume, item.file_id, item.size, item.attributes, item.write_time, item.change_time)) or
                not item.file_id or not isinstance(item.security_sha256, str) or
                not _HEX.fullmatch(item.security_sha256)):
            raise ValueError("invalid metadata")
        path_key = ntpath.normcase(name)
        identity = (item.volume, item.file_id)
        if path_key in paths or identity in identities:
            raise ValueError("duplicate path or identity")
        paths.add(path_key)
        identities.add(identity)
        entries.append(item)
    by_path = {ntpath.normcase(item.relative): item for item in entries}
    if "" not in by_path or not by_path[""].directory:
        raise ValueError("missing directory root")
    volume = by_path[""].volume
    for item in entries:
        if item.volume != volume:
            raise ValueError("entry outside root volume")
        if item.relative:
            parent = ntpath.normcase(ntpath.dirname(item.relative))
            if parent not in by_path or not by_path[parent].directory:
                raise ValueError("missing directory parent")
    entries.sort(key=lambda item: ntpath.normcase(item.relative))
    digest = hashlib.sha256()
    header = ["ordinary-session-snapshot", scope.policy_version, ntpath.normcase(scope.root), selector, ancestors]
    digest.update(json.dumps(header, ensure_ascii=True, separators=(",", ":")).encode("ascii") + b"\n")
    for item in entries:
        row = [item.relative, item.directory, item.volume, item.file_id, item.size,
               item.attributes, item.write_time, item.change_time, item.security_sha256]
        digest.update(json.dumps(row, ensure_ascii=True, separators=(",", ":")).encode("ascii") + b"\n")
    files = sum(not item.directory for item in entries)
    return {"files": files, "dirs": len(entries) - files,
            "logical_bytes": sum(item.size for item in entries if not item.directory),
            "selection_sha256": digest.hexdigest()}
