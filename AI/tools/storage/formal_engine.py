"""Pure review primitives for the new Python formal archive protocol.

No function in this module opens a file, issues an approval, authenticates an
observation, holds a lock, or authorizes a move.  In particular an ``archived``
observation is not evidence that this batch performed the move.
"""
from collections import Counter
import copy
import hashlib
import json
import ntpath
import re

from . import formal_review
from .independent_registry import _root as _registry_root


PROTOCOL = "python-formal-v1"
_SHA = re.compile(r"[0-9a-f]{64}\Z")
_VOLUME = re.compile(r"windows-volume-[0-9a-f]{8}\Z")
_FILE_ID = re.compile(r"windows-volume-[0-9a-f]{8}:[0-9a-f]{16}\Z")


def _digest(value):
    data = json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode("ascii")
    return hashlib.sha256(data).hexdigest()


def _path_key(root, relative):
    return ntpath.normcase(ntpath.join(root, relative.replace("/", "\\")))


def _overlap(left, right):
    try:
        common = ntpath.commonpath((left, right))
    except ValueError:
        return False
    return common == left or common == right


def normalize_manifest(manifest):
    """Validate and defensively copy a Python-protocol manifest for review.

    Root identity strings and the source input digest are supplied claims; this
    method does not independently establish either one.  The protocol marker
    deliberately prevents passing a historical Go manifest as a new manifest.
    """
    if not isinstance(manifest, dict) or manifest.get("protocol") != PROTOCOL:
        raise ValueError("unsupported_formal_protocol")
    allowed = {"protocol", "schemaVersion", "profileId", "batchId", "batchMode",
               "sourceManifest", "sourceRoot", "destinationRoot", "entries", "retainedPaths"}
    if set(manifest) != allowed or manifest.get("batchMode") != "archive":
        raise ValueError("invalid_python_manifest")
    source = manifest.get("sourceManifest")
    if (not isinstance(source, dict) or set(source) != {"format", "sha256"}
            or source.get("format") != "python-formal-selection-v1"
            or not isinstance(source.get("sha256"), str) or not _SHA.fullmatch(source["sha256"])):
        raise ValueError("invalid_source_provenance")
    formal_review.validate_manifest(manifest)
    roots = [manifest["sourceRoot"], manifest["destinationRoot"]]
    for root in roots:
        _registry_root(root)
        if (set(root) != {"canonicalPath", "volumeId", "fileId"}
                or not isinstance(root["volumeId"], str) or not _VOLUME.fullmatch(root["volumeId"])
                or not isinstance(root["fileId"], str) or not _FILE_ID.fullmatch(root["fileId"])
                or not root["fileId"].startswith(root["volumeId"] + ":")):
            raise ValueError("invalid_root_identity")
    if roots[0]["volumeId"] != roots[1]["volumeId"]:
        raise ValueError("different_volume")
    if roots[0]["fileId"] == roots[1]["fileId"]:
        raise ValueError("overlapping_roots")
    left, right = (ntpath.normcase(root["canonicalPath"]) for root in roots)
    if _overlap(left, right):
        raise ValueError("overlapping_roots")
    allowed_entry = {"sourceRelativePath", "destinationRelativePath", "bytes", "bytesKnown",
                     "sha256", "state", "inputIndex", "identicalRetainedPath"}
    paths = []
    for entry in manifest["entries"]:
        if (set(entry) - allowed_entry or entry["state"] != "pending" or entry["bytesKnown"] is not True
                or not isinstance(entry["sha256"], str) or not _SHA.fullmatch(entry["sha256"])
                or not isinstance(entry.get("identicalRetainedPath", ""), str)):
            raise ValueError("invalid_python_entry")
        for root, key in ((left, "sourceRelativePath"), (right, "destinationRelativePath")):
            relative = formal_review.relative(entry[key])
            if relative != entry[key]:
                raise ValueError("noncanonical_relative_path")
            paths.append(_path_key(root, relative))
    # Check every ancestor, including when another lexical name sorts in between.
    candidates = set(paths)
    if len(candidates) != len(paths):
        raise ValueError("overlapping_candidates")
    candidate_ancestors = set()
    for path in paths:
        current = ntpath.dirname(path)
        while current != path:
            if current in candidates:
                raise ValueError("overlapping_candidates")
            candidate_ancestors.add(current)
            path, current = current, ntpath.dirname(current)
    retained = manifest["retainedPaths"]
    if len(retained) != len(set(map(str.casefold, retained))):
        raise ValueError("duplicate_retained_path")
    retained = list(retained) + [entry["identicalRetainedPath"] for entry in manifest["entries"]
                                 if entry.get("identicalRetainedPath")]
    for path in retained:
        if formal_review.relative(path) != path:
            raise ValueError("noncanonical_relative_path")
        keeper = _path_key(left, path)
        if keeper in candidate_ancestors or keeper in candidates:
            raise ValueError("retained_path_overlap")
        current = ntpath.dirname(keeper)
        while current != keeper:
            if current in candidates:
                raise ValueError("retained_path_overlap")
            keeper, current = current, ntpath.dirname(current)
    return copy.deepcopy(manifest)


def reconcile(manifest, observations):
    """Classify caller-supplied, non-atomic observations without authorization."""
    validated = normalize_manifest(manifest)
    result = formal_review.reconcile(validated, observations)
    result["protocol"] = PROTOCOL
    result["manifestDigest"] = _digest(validated)
    result["canExecute"] = False
    return result


def plan(manifest, observations, operation):
    """Build a deterministic review preview, not an issued or executable plan."""
    if operation not in ("archive", "restore"):
        raise ValueError("invalid_operation")
    validated = normalize_manifest(manifest)
    review = reconcile(validated, observations)
    expected = "pending" if operation == "archive" else "archived"
    counts = dict(Counter(row["state"] for row in review["results"]))
    preview = {"protocol": PROTOCOL, "operation": operation,
               "manifestDigest": review["manifestDigest"],
               "observationsDigest": _digest(observations), "counts": counts,
               "allObservedInExpectedState": all(row["state"] == expected for row in review["results"]),
               "results": review["results"], "canExecute": False, "authorization": "none"}
    preview["previewDigest"] = _digest(preview)
    return preview
