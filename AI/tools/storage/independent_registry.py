"""Pure mapping conflict checks for already authenticated archive manifests.

The caller must read every applicable registry record while holding its existing
coordination lock, pin records against replacement, and reject incomplete scans.
This module does not perform any of those operations.
"""
from dataclasses import dataclass
import ntpath
import re

from .independent_windows import _component


_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*\Z")
_SHA = re.compile(r"[A-Fa-f0-9]{64}\Z")
_VOLUME = re.compile(r"windows-volume-[0-9a-f]{8}\Z")
_LIMIT = 1_000_000


@dataclass(frozen=True)
class Index:
    paths: frozenset
    ancestors: frozenset
    retained: frozenset


def _root(value):
    if not isinstance(value, dict):
        raise ValueError("invalid_manifest")
    path, volume = value.get("canonicalPath"), value.get("volumeId")
    if (not isinstance(path, str) or not re.fullmatch(r"[A-Za-z]:\\.*", path)
            or ntpath.normpath(path) != path or not isinstance(volume, str) or not _VOLUME.fullmatch(volume)):
        raise ValueError("invalid_manifest_root")
    for part in path[3:].split("\\"):
        if part:
            _component(part)
    return path, volume


def _relative(value):
    if not isinstance(value, str) or not value:
        raise ValueError("invalid_manifest_path")
    parts = value.replace("\\", "/").split("/")
    for part in parts:
        _component(part)
    return "\\".join(parts)


def _key(root, relative):
    path, volume = root
    return volume, ntpath.normcase(ntpath.join(path, relative)).casefold()


def _ancestors(paths):
    result = set()
    for volume, path in paths:
        while True:
            result.add((volume, path))
            parent = ntpath.dirname(path)
            if parent == path:
                break
            path = parent
    return result


def index_manifest(manifest):
    if not isinstance(manifest, dict) or manifest.get("schemaVersion") != 1 or type(manifest.get("schemaVersion")) is not int:
        raise ValueError("invalid_manifest")
    for name in ("profileId", "batchId"):
        value = manifest.get(name)
        if not isinstance(value, str) or not _ID.fullmatch(value):
            raise ValueError("invalid_manifest")
    mode = manifest.get("batchMode")
    if mode not in ("archive", "reconcile-only"):
        raise ValueError("invalid_manifest")
    source_info = manifest.get("sourceManifest", {})
    if not isinstance(source_info, dict) or (mode == "archive" and source_info.get("format") == "go-tool-legacy-json-v1"):
        raise ValueError("invalid_manifest")
    source, destination = _root(manifest.get("sourceRoot")), _root(manifest.get("destinationRoot"))
    entries = manifest.get("entries")
    retained_values = manifest.get("retainedPaths")
    if retained_values is None:
        retained_values = []
    if not isinstance(entries, list) or len(entries) > _LIMIT or not isinstance(retained_values, list) or len(retained_values) > _LIMIT:
        raise ValueError("invalid_manifest")
    retained = {_key(source, _relative(value)) for value in retained_values}
    paths, sources, destinations = set(), set(), set()
    for item in entries:
        if not isinstance(item, dict) or (mode == "archive" and item.get("state") == "retained"):
            raise ValueError("invalid_manifest")
        src, dst = _relative(item.get("sourceRelativePath")), _relative(item.get("destinationRelativePath"))
        if dst.split("\\", 1)[0].casefold().startswith(".workspace-archive-"):
            raise ValueError("invalid_manifest")
        size, digest = item.get("bytes", 0), item.get("sha256", "")
        if type(size) is not int or size < 0 or not isinstance(digest, str) or (digest and not _SHA.fullmatch(digest)):
            raise ValueError("invalid_manifest")
        skey, dkey = _key(source, src), _key(destination, dst)
        if skey in sources or dkey in destinations:
            raise ValueError("invalid_manifest")
        sources.add(skey)
        destinations.add(dkey)
        paths.update((skey, dkey))
        identical = item.get("identicalRetainedPath", "")
        if identical:
            retained.add(_key(source, _relative(identical)))
        elif not isinstance(identical, str):
            raise ValueError("invalid_manifest")
    if ({path for _, path in sources} & {path for _, path in destinations}
            or {path for _, path in retained} & {path for _, path in _ancestors(paths)}):
        raise ValueError("invalid_manifest")
    return Index(frozenset(paths), frozenset(_ancestors(paths)), frozenset(retained))


def conflicts(left, right):
    return bool(left.paths & right.paths or left.ancestors & right.retained or right.ancestors & left.retained)
