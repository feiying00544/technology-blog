"""Strict read-only comparison of completed Go 1.4 archive evidence.

Inputs must already be independently authenticated and pinned by the caller.
This module never opens files or grants exit or disposition authority.
"""
import ntpath
import re

from . import formal_gojson as gojson, formal_review, formal_successor
from .history_index import _path


_JOURNAL = [item for item in gojson.JOURNAL if item[0] != "schemaVersion"]


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _clean_observation(value):
    if not isinstance(value, dict) or value.get("error"):
        return False
    if value.get("kind") == "missing":
        return (type(value.get("bytes")) is int and value["bytes"] == 0
                and not value.get("sha256") and not value.get("identity")
                and not value.get("modifiedNs"))
    return value.get("kind") in ("file", "directory")


def review(manifest, saved_manifest, original, restore_map, approval, issued,
           consumed, journal, mirror, final, final_mirror, target):
    """Compare one historical destination with a complete v1.4 transaction."""
    formal_review.review_sidecar(manifest, saved_manifest, original, restore_map)
    _require(manifest.get("toolVersion") == "1.4.0" and manifest.get("batchMode") == "archive",
             "unsupported_legacy_history")
    _require(isinstance(approval, dict) and type(approval.get("schemaVersion")) is int
             and approval["schemaVersion"] == 1 and approval == issued == consumed
             and not any(key in approval for key in ("issuerStateDigest", "recoveryVersion", "recoveryDigest",
                                                        "moveEvidence", "executionStates", "preflightControlDigest"))
             and approval.get("canExecute") is True and approval.get("operation") == "archive"
             and approval.get("profileId") == manifest["profileId"]
             and approval.get("batchId") == manifest["batchId"]
             and approval.get("manifestDigest") == gojson.digest(manifest, gojson.MANIFEST)
             and approval.get("approvalDigest") == gojson.approval_digest(approval),
             "legacy_approval_mismatch")
    entries = manifest["entries"]
    _require(not manifest.get("retainedPaths")
             and all(not entry.get("identicalRetainedPath") for entry in entries),
             "legacy_keepers_not_supported")
    planned = approval.get("entries")
    _require(isinstance(planned, list) and len(planned) == len(entries)
             and all(isinstance(row, dict) and row.get("entry") == entry
                     and row.get("state") == "pending" for row, entry in zip(planned, entries))
             and approval.get("conflictCount") == 0 and approval.get("counts") == {"pending": len(entries)}
             and approval.get("totalBytes") == sum(entry["bytes"] for entry in entries)
             and approval.get("snapshotMode") == "manifest-files"
             and _path(approval.get("sidecar")) == _path(ntpath.join(manifest["destinationRoot"]["canonicalPath"],
                                                                      ".workspace-archive-" + manifest["batchId"])),
             "legacy_approval_entries_mismatch")
    _require(gojson.encode(approval["sourceSnapshot"]["root"], gojson.ROOT)
             == gojson.encode(manifest["sourceRoot"], gojson.ROOT)
             and gojson.encode(approval["destinationSnapshot"]["root"], gojson.ROOT)
             == gojson.encode(manifest["destinationRoot"], gojson.ROOT),
             "legacy_approval_root_mismatch")
    formal_successor._snapshot(approval["sourceSnapshot"], manifest["sourceRoot"], [row["source"] for row in planned])
    formal_successor._snapshot(approval["destinationSnapshot"], manifest["destinationRoot"],
                               [row["destination"] for row in planned])
    _require(all(_clean_observation(row) for name in ("sourceSnapshot", "destinationSnapshot")
                 for row in (approval[name]["files"] or [])), "legacy_snapshot_observation_error")
    _require(isinstance(journal, bytes) and journal and journal.endswith(b"\n")
             and len(journal) <= 512 * 1024 * 1024 and journal == mirror,
             "legacy_journal_incomplete")
    lines = journal.splitlines(keepends=True)
    _require(len(lines) == 2 * len(entries), "legacy_journal_incomplete")
    aid = approval["approvalDigest"]
    created, expiry = formal_review._instant(approval["createdAt"]), formal_review._instant(approval["expiresAt"])
    _require(created < expiry, "legacy_approval_time_mismatch")
    moved = {}
    for index, entry in enumerate(entries):
        a, b = (formal_review.decode_json(line) for line in lines[index * 2:index * 2 + 2])
        _require(gojson.encode(a, _JOURNAL) + b"\n" == lines[index * 2]
                 and gojson.encode(b, _JOURNAL) + b"\n" == lines[index * 2 + 1]
                 and a.get("approval") == aid == b.get("approval")
                 and a.get("operation") == "archive" == b.get("operation")
                 and a.get("phase") == "intent" and b.get("phase") == "result"
                 and a.get("result") == planned[index]
                 and isinstance(b.get("result"), dict) and b["result"].get("entry") == entry,
                 "legacy_journal_mismatch")
        started, finished = formal_review._instant(a["time"]), formal_review._instant(b["time"])
        _require(created <= started < expiry and started <= finished, "legacy_journal_time_mismatch")
        before, result = planned[index], b["result"]
        source, destination = before.get("source"), result.get("destination")
        _require(all(_clean_observation(row) for row in (source, before.get("destination"),
                                                          result.get("source"), destination))
                 and source.get("kind") == "file" and destination.get("kind") == "file"
                 and before.get("destination", {}).get("kind") == "missing"
                 and result.get("source", {}).get("kind") == "missing"
                 and source.get("path") == result.get("source", {}).get("path") == entry["sourceRelativePath"]
                 and destination.get("path") == before.get("destination", {}).get("path") == entry["destinationRelativePath"]
                 and result.get("state") == "archived" and source.get("identity")
                 and re.fullmatch(r"windows-volume-[0-9a-f]{8}:[0-9a-f]{16}", source["identity"])
                 and all(source.get(k) == destination.get(k) for k in ("identity", "bytes", "sha256"))
                 and entry.get("bytesKnown") is True and source.get("bytes") == entry.get("bytes")
                 and source.get("sha256") == entry.get("sha256"), "legacy_move_mismatch")
        moved[index] = result
    _require(isinstance(final, dict) and final == final_mirror
             and not any(key in final for key in ("issuerStateDigest", "recoveryVersion", "recoveryDigest",
                                                   "moveEvidence", "executionStates", "preflightControlDigest")),
             "legacy_final_mirror_mismatch")
    gojson.encode(final, gojson.RECEIPT)
    for key in ("schemaVersion", "profileId", "batchId", "operation", "manifestDigest", "approvalDigest",
                "createdAt", "expiresAt", "baselineDigest", "totalBytes", "sidecar", "snapshotMode"):
        _require(final.get(key) == approval.get(key), "legacy_final_binding_mismatch")
    _require(final.get("canExecute") is False and not final.get("error") and final.get("conflictCount") == 0
             and final.get("counts") == {"archived": len(entries)}
             and isinstance(final.get("entries"), list) and len(final["entries"]) == len(entries)
             and all(gojson.encode(row, gojson.RESULT) == gojson.encode(moved[i], gojson.RESULT)
                     for i, row in enumerate(final["entries"]))
             and gojson.digest(final.get("retainedBaseline"), ("list", gojson.FILE)) == approval["baselineDigest"],
             "legacy_final_entries_mismatch")
    formal_successor._snapshot(final["sourceSnapshot"], approval["sourceSnapshot"]["root"],
                               [row["source"] for row in final["entries"]])
    formal_successor._snapshot(final["destinationSnapshot"], approval["destinationSnapshot"]["root"],
                               [row["destination"] for row in final["entries"]])
    _require(all(_clean_observation(row) for name in ("sourceSnapshot", "destinationSnapshot")
                 for row in (final[name]["files"] or [])), "legacy_snapshot_observation_error")
    matches = [(i, e) for i, e in enumerate(entries)
               if _path(ntpath.join(manifest["destinationRoot"]["canonicalPath"],
                                    formal_review.relative(e["destinationRelativePath"]))) == target["path"]]
    _require(len(matches) == 1, "legacy_target_mapping_mismatch")
    number, entry = matches[0]
    dest = moved[number]["destination"]
    identity = "windows-volume-%08x:%016x" % (target["volume"], target["file_id"])
    _require(dest.get("identity") == identity and dest.get("bytes") == target["size"]
             and dest.get("sha256") == target["sha256"], "legacy_target_identity_mismatch")
    return {"entry_index": number,
            "source_path": _path(ntpath.join(manifest["sourceRoot"]["canonicalPath"],
                                              formal_review.relative(entry["sourceRelativePath"]))),
            "destination_path": target["path"], "canExecute": False}
