"""Photo selection adapter for the non-authorizing Python formal review.

All inputs are caller claims.  This module never reads paths, issues approvals,
or converts historical Go manifests into Python control records.
"""
import hashlib
import json
import re
import base64

from . import formal_engine, formal_review


_IDENTITY = re.compile(r"windows-volume-[0-9a-f]{8}:[0-9a-f]{16}\Z")


def _identity(value, volume):
    return (isinstance(value, str) and _IDENTITY.fullmatch(value) is not None
            and value.startswith(volume + ":") and volume != "windows-volume-00000000"
            and value.rsplit(":", 1)[1] != "0000000000000000")


def selection_bytes(selection):
    return json.dumps(selection, ensure_ascii=True, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode("ascii")


def manifest_from_selection(selection):
    """Create a new review-only manifest from an explicit photo selection."""
    if not isinstance(selection, dict) or set(selection) != {
            "batchId", "sourceRoot", "destinationRoot", "items"}:
        raise ValueError("invalid_photo_selection")
    roots = (selection["sourceRoot"], selection["destinationRoot"])
    if not all(isinstance(root, dict) for root in roots):
        raise ValueError("invalid_photo_selection")
    volume = roots[0].get("volumeId")
    items = selection["items"]
    if not isinstance(volume, str) or not isinstance(items, list) or not 0 < len(items) <= 100_000:
        raise ValueError("invalid_photo_selection")
    entries = []
    source_ids = set()
    keeper_ids = set()
    keeper_by_path = {}
    path_by_keeper = {}
    for index, item in enumerate(items):
        if not isinstance(item, dict) or set(item) != {
                "sourceRelativePath", "destinationRelativePath", "keeperRelativePath",
                "bytes", "sha256", "sourceIdentity", "keeperIdentity"}:
            raise ValueError("invalid_photo_item")
        source_id, keeper_id = item["sourceIdentity"], item["keeperIdentity"]
        keeper_path = item["keeperRelativePath"]
        if (not isinstance(keeper_path, str) or not keeper_path
                or not _identity(source_id, volume) or not _identity(keeper_id, volume)
                or source_id == keeper_id or source_id in source_ids
                or type(item["bytes"]) is not int or item["bytes"] <= 0
                or item["sourceRelativePath"] != item["destinationRelativePath"]):
            raise ValueError("invalid_photo_item")
        key = keeper_path.replace("\\", "/").casefold()
        if ((key in keeper_by_path and keeper_by_path[key] != keeper_id)
                or (keeper_id in path_by_keeper and path_by_keeper[keeper_id] != key)):
            raise ValueError("invalid_photo_keeper")
        keeper_by_path[key] = keeper_id
        path_by_keeper[keeper_id] = key
        source_ids.add(source_id)
        keeper_ids.add(keeper_id)
        entries.append({"sourceRelativePath": item["sourceRelativePath"],
                        "destinationRelativePath": item["destinationRelativePath"],
                        "identicalRetainedPath": item["keeperRelativePath"],
                        "bytes": item["bytes"], "bytesKnown": True,
                        "sha256": item["sha256"], "state": "pending", "inputIndex": index + 2})
    if source_ids & keeper_ids or any(not entry["identicalRetainedPath"] for entry in entries):
        raise ValueError("invalid_photo_keeper")
    encoded = selection_bytes(selection)
    manifest = {"protocol": formal_engine.PROTOCOL, "schemaVersion": 1,
                "profileId": "photo-dedup", "batchId": selection["batchId"],
                "batchMode": "archive", "sourceManifest": {
                    "format": "python-formal-selection-v1", "sha256": hashlib.sha256(encoded).hexdigest()},
                "sourceRoot": roots[0], "destinationRoot": roots[1],
                "entries": entries, "retainedPaths": []}
    return formal_engine.normalize_manifest(manifest)


def authenticated_selection(manifest, original):
    """Bind the stored original bytes, paths and identities to this manifest."""
    if not isinstance(original, bytes) or not original or len(original) > 16 * 1024 * 1024:
        raise ValueError("invalid_photo_original")
    selection = formal_review.decode_json(original)
    if selection_bytes(selection) != original or manifest_from_selection(selection) != manifest:
        raise ValueError("photo_original_mismatch")
    return selection


def check_observations(selection, observations, operation=None):
    """Bind each observed candidate and keeper identity to the selection."""
    if operation not in (None, "archive", "restore") or not isinstance(observations, list) or len(observations) != len(selection["items"]):
        raise ValueError("invalid_photo_observations")
    for item, observed in zip(selection["items"], observations):
        if not isinstance(observed, dict):
            raise ValueError("invalid_photo_observations")
        source, destination, retained = observed.get("source"), observed.get("destination"), observed.get("retained")
        if not all(isinstance(record, dict) for record in (source, destination, retained)):
            raise ValueError("invalid_photo_observations")
        if operation == "archive":
            present, absent = source, destination
        elif operation == "restore":
            present, absent = destination, source
        elif source.get("kind") == "file" and destination.get("kind") == "missing":
            present, absent = source, destination
        else:
            present, absent = destination, source
        if (present.get("kind") != "file" or absent.get("kind") != "missing"
                or retained.get("kind") != "file" or present.get("identity") != item["sourceIdentity"]
                or retained.get("identity") != item["keeperIdentity"]):
            raise ValueError("photo_identity_mismatch")


def plan_request(selection, observations, operation):
    """Build the single formal-service request after checking claimed identities."""
    manifest = manifest_from_selection(selection)
    if operation not in ("archive", "restore"):
        raise ValueError("invalid_photo_observations")
    check_observations(selection, observations, operation)
    return {"protocol": formal_engine.PROTOCOL, "action": "plan", "manifest": manifest,
            "observations": observations, "operation": operation}


def review_selection(selection, observations, operation):
    """Review claimed endpoint identities and content; never return authority."""
    from . import formal_service
    result = formal_service.dispatch(plan_request(selection, observations, operation))
    if (result.get("protocol") != formal_engine.PROTOCOL or result.get("status") != "ok"
            or result.get("canExecute") is not False or result.get("authorization") != "none"):
        raise ValueError("unexpected_formal_response")
    return result


def guarded_request(selection, action, admission, details):
    """Construct a formal request from independently authenticated admission.

    This function checks shape and selection binding only. The caller must have
    independently authenticated admission and must obtain each confirmation.
    """
    manifest = manifest_from_selection(selection)
    required_admission = {"stateRoot", "historyPolicy", "policyPin", "recordPolicy"}
    importing = action in ("import-plan", "import")
    if not importing:
        required_admission.add("selfRegistration")
    if not isinstance(admission, dict) or set(admission) != required_admission or not isinstance(details, dict):
        raise ValueError("invalid_photo_admission")
    expected = {"import-plan": {"ttlSeconds"},
                "import": {"importPlan", "confirmationDigest", "observations"},
                "issue": {"operation", "ttlSeconds"},
                "verify": set(),
                "archive": {"approvalDigest", "observations"},
                "restore": {"approvalDigest", "observations"},
                "recovery-plan": {"approvalDigest", "issuedObservations", "ttlSeconds"},
                "recover": {"approvalDigest", "issuedObservations", "recoveryPlan", "confirmationDigest", "observations"}}
    if action not in expected or set(details) != expected[action]:
        raise ValueError("invalid_photo_action")
    if action == "issue" and details["operation"] not in ("archive", "restore"):
        raise ValueError("invalid_photo_action")
    if action in ("archive", "restore", "import"):
        check_observations(selection, details["observations"], "archive" if action == "import" else action)
    if action in ("recovery-plan", "recover"):
        check_observations(selection, details["issuedObservations"])
        if action == "recover":
            check_observations(selection, details["observations"])
    request = {"protocol": formal_engine.PROTOCOL, "action": action, "manifest": manifest,
               **admission, **details}
    if importing:
        request["originalBase64"] = base64.b64encode(selection_bytes(selection)).decode("ascii")
    return request
