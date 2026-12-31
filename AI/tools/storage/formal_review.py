"""Read-only review primitives for historical workspace-archive evidence.

These functions deliberately issue no approval and never establish an active
control root. A structurally consistent history is not authorization to move.
"""
import hashlib
import json
import ntpath
import re
from collections import Counter
from datetime import datetime, timezone
from . import formal_gojson as gojson


_SHA = re.compile(r"[0-9a-fA-F]{64}\Z")
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*\Z")
_RESERVED = re.compile(r"(?i)(CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9])(?:\..*)?\Z")
MAX_ENTRIES = 100_000


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _unique(pairs):
    result = {}
    for key, value in pairs:
        _require(key not in result, "duplicate_json_field")
        result[key] = value
    return result


def decode_json(data):
    _require(isinstance(data, bytes) and len(data) <= 512 * 1024 * 1024, "invalid_json_input")
    def reject_constant(_):
        raise ValueError("invalid_json_constant")
    return json.loads(data.decode("utf-8"), object_pairs_hook=_unique, parse_constant=reject_constant)


def relative(value):
    _require(isinstance(value, str) and value and not value.startswith(("/", "\\")), "invalid_relative_path")
    parts = value.replace("\\", "/").split("/")
    for part in parts:
        _require(part not in ("", ".", "..") and not part.endswith((".", " "))
                 and not _RESERVED.fullmatch(part)
                 and not any(ord(c) < 32 or c in ':<>"|?*' for c in part), "invalid_relative_path")
    return "/".join(parts)


def _key(value):
    return ntpath.normcase(ntpath.normpath(value.replace("/", "\\")))


def _root(value):
    _require(isinstance(value, dict), "invalid_root")
    path = value.get("canonicalPath")
    _require(isinstance(path, str) and re.fullmatch(r"[A-Za-z]:\\.*", path) is not None
             and ntpath.normpath(path) == path and not any(ord(c) < 32 for c in path), "invalid_root")
    _require(isinstance(value.get("volumeId"), str) and value["volumeId"], "missing_volume_identity")
    _require(isinstance(value.get("fileId", ""), str), "invalid_root_identity")
    return path


def validate_manifest(manifest):
    """Check normalized mappings without opening roots or conferring authority."""
    _require(isinstance(manifest, dict) and type(manifest.get("schemaVersion")) is int
             and manifest["schemaVersion"] == 1, "unsupported_manifest")
    for name in ("profileId", "batchId"):
        _require(isinstance(manifest.get(name), str) and _ID.fullmatch(manifest[name]), "invalid_batch_identity")
    mode = manifest.get("batchMode")
    source_manifest = manifest.get("sourceManifest")
    _require(mode in ("archive", "reconcile-only") and isinstance(source_manifest, dict), "invalid_manifest_mode")
    _require(not (mode == "archive" and source_manifest.get("format") == "go-tool-legacy-json-v1"), "legacy_reconcile_only")
    source_root, destination_root = _root(manifest.get("sourceRoot")), _root(manifest.get("destinationRoot"))
    entries = manifest.get("entries")
    _require(isinstance(entries, list) and 0 < len(entries) <= MAX_ENTRIES, "invalid_entries")
    source_keys, destination_keys, candidates, retained = set(), set(), set(), set()
    for item in entries:
        _require(isinstance(item, dict), "invalid_entry")
        src, dst = relative(item.get("sourceRelativePath")), relative(item.get("destinationRelativePath"))
        _require(not dst.split("/")[0].lower().startswith(".workspace-archive-"), "reserved_sidecar_path")
        sk, dk = _key(src), _key(dst)
        _require(sk not in source_keys and dk not in destination_keys, "duplicate_mapping")
        source_keys.add(sk); destination_keys.add(dk)
        _require(type(item.get("bytes")) is int and item["bytes"] >= 0
                 and type(item.get("bytesKnown")) is bool, "invalid_size")
        sha = item.get("sha256")
        _require(isinstance(sha, str) and (not sha or _SHA.fullmatch(sha)), "invalid_sha256")
        _require(isinstance(item.get("state"), str) and not (mode == "archive" and item["state"] == "retained"), "invalid_entry_state")
        _require(type(item.get("inputIndex")) is int and item["inputIndex"] >= 0, "invalid_input_index")
        candidates.add(_key(ntpath.join(source_root, src)))
        candidates.add(_key(ntpath.join(destination_root, dst)))
        if item.get("identicalRetainedPath"):
            retained.add(_key(ntpath.join(source_root, relative(item["identicalRetainedPath"]))))
    paths = manifest.get("retainedPaths", [])
    _require(isinstance(paths, list), "invalid_retained_paths")
    retained.update(_key(ntpath.join(source_root, relative(path))) for path in paths)
    sources = {_key(ntpath.join(source_root, relative(e["sourceRelativePath"]))) for e in entries}
    destinations = {_key(ntpath.join(destination_root, relative(e["destinationRelativePath"]))) for e in entries}
    _require(not sources.intersection(destinations), "overlapping_mapping")
    for candidate in candidates:
        current = candidate
        while True:
            _require(current not in retained, "retained_path_overlap")
            parent = ntpath.dirname(current)
            if parent == current:
                break
            current = parent
    return {"entries": len(entries), "mode": mode, "source_root": source_root,
            "destination_root": destination_root, "authorization": "none"}


def review_sidecar(manifest, saved_manifest, original, restore_map):
    """Compare explicitly supplied sidecar members; does not validate a journal."""
    validate_manifest(manifest)
    validate_manifest(saved_manifest)
    _require(manifest == saved_manifest, "sidecar_manifest_mismatch")
    source = manifest["sourceManifest"]
    text = source.get("originalText")
    _require(isinstance(text, str) and text and isinstance(original, bytes)
             and original == text.encode("utf-8"), "original_manifest_mismatch")
    _require(isinstance(source.get("sha256"), str) and _SHA.fullmatch(source["sha256"])
             and hashlib.sha256(original).hexdigest() == source["sha256"].lower(), "original_digest_mismatch")
    _require(restore_map == manifest["entries"], "restore_map_mismatch")
    return {"status": "consistent", "scope": "manifest_original_and_restore_map_only",
            "journal_validated": False, "authorization": "none"}


def review_consumption(manifest, approval, proof, state_root, issued=None, consumed=None):
    """Check the Go v1 consumption proof; cross-root evidence is never approval."""
    validate_manifest(manifest)
    _require(isinstance(state_root, str) and re.fullmatch(r"[A-Za-z]:\\.*", state_root)
             and ntpath.normpath(state_root) == state_root, "invalid_state_root")
    _require(isinstance(approval, dict) and isinstance(proof, dict)
             and type(approval.get("schemaVersion")) is int and approval["schemaVersion"] == 2
             and approval.get("canExecute") is True and approval.get("operation") in ("archive", "restore")
             and approval.get("profileId") == manifest["profileId"] and approval.get("batchId") == manifest["batchId"]
             and approval.get("manifestDigest") == gojson.digest(manifest, gojson.MANIFEST)
             and isinstance(approval.get("approvalDigest"), str) and _SHA.fullmatch(approval["approvalDigest"])
             and isinstance(approval.get("issuerStateDigest"), str) and _SHA.fullmatch(approval["issuerStateDigest"]), "invalid_approval_binding")
    _require(isinstance(approval.get("entries"), list) and len(approval["entries"]) == len(manifest["entries"])
             and all(isinstance(item, dict) and item.get("entry") == entry
                     for item, entry in zip(approval["entries"], manifest["entries"])), "approval_mapping_mismatch")
    _require(gojson.approval_digest(approval) == approval["approvalDigest"], "approval_digest_mismatch")
    expected = {"schemaVersion": 1, "approvalDigest": approval["approvalDigest"],
                "issuerStateDigest": approval["issuerStateDigest"], "manifestDigest": approval["manifestDigest"],
                "operation": approval["operation"], "receiptDigest": gojson.digest(approval, gojson.RECEIPT)}
    _require(gojson.encode(proof, gojson.PROOF) == gojson.encode(expected, gojson.PROOF), "consumption_proof_mismatch")
    local = approval["issuerStateDigest"] == gojson.digest(_key(state_root), "str")
    if local:
        _require(isinstance(issued, dict) and isinstance(consumed, dict)
                 and gojson.encode(issued, gojson.RECEIPT) == gojson.encode(approval, gojson.RECEIPT)
                 and gojson.encode(consumed, gojson.RECEIPT) == gojson.encode(approval, gojson.RECEIPT), "local_consumption_mismatch")
    else:
        _require(issued is None and consumed is None, "cross_root_control_mismatch")
    return {"status": "matching_integrity_evidence", "same_state_root": local,
            "forgery_resistant": False, "active_root_verified": False, "authorization": "none", "canExecute": False}


def _matches(record, entry):
    return (record.get("kind") == "file" and bool(entry["sha256"])
            and str(record.get("sha256", "")).lower() == entry["sha256"].lower()
            and (not entry["bytesKnown"] or (type(record.get("bytes")) is int and record["bytes"] == entry["bytes"])))


def reconcile(manifest, observations):
    """Classify caller-supplied observations; caller must describe their provenance."""
    validate_manifest(manifest)
    entries = manifest["entries"]
    _require(isinstance(observations, list) and len(entries) == len(observations), "incomplete_observations")
    results = []
    for entry, obs in zip(entries, observations):
        _require(isinstance(obs, dict) and isinstance(obs.get("source"), dict)
                 and isinstance(obs.get("destination"), dict), "invalid_observation")
        src, dst = obs["source"], obs["destination"]
        keeper = obs.get("retained")
        if entry.get("identicalRetainedPath") and (not isinstance(keeper, dict) or not _matches(keeper, entry)):
            state = "keeper_conflict"
        elif not entry["sha256"]:
            state = "unknown_hash"
        elif src.get("kind") == "unknown" or dst.get("kind") == "unknown":
            state = "unreadable"
        elif src.get("kind") == "missing" and dst.get("kind") == "missing":
            state = "both_missing"
        elif _matches(src, entry) and dst.get("kind") == "missing":
            state = "pending"
        elif src.get("kind") == "missing" and _matches(dst, entry):
            state = "archived"
        elif src.get("kind") != "missing" and dst.get("kind") != "missing":
            state = "both_present"
        else:
            state = "conflict"
        results.append({"sourceRelativePath": entry["sourceRelativePath"], "state": state})
    return {"results": results, "counts": dict(Counter(row["state"] for row in results)),
            "observations": "caller_supplied_unverified", "authorization": "none"}


def restore_preview(manifest, observations):
    """Describe reverse mappings only; this is not a signed or executable plan."""
    result = reconcile(manifest, observations)
    actions = []
    for entry, row in zip(manifest["entries"], result["results"]):
        if row["state"] == "archived":
            actions.append({"from": ntpath.normpath(ntpath.join(manifest["destinationRoot"]["canonicalPath"], relative(entry["destinationRelativePath"]))),
                            "to": ntpath.normpath(ntpath.join(manifest["sourceRoot"]["canonicalPath"], relative(entry["sourceRelativePath"]))),
                            "bytes": entry["bytes"] if entry["bytesKnown"] else None, "sha256": entry["sha256"]})
    return {"operation": "restore_preview", "actions": actions, "counts": result["counts"],
            "canExecute": False, "authorization": "none", "observations": result["observations"]}


def review_journal_structure(manifest, journal, mirrors, approvals, indexes):
    """Check explicit journal members structurally, without authenticating them.

    All dictionaries are keyed by the approval digest. This inspection does not
    reconstruct Go's struct serialization or validate issuance/consumption proofs.
    """
    validate_manifest(manifest)
    _require(isinstance(journal, bytes) and journal and journal.endswith(b"\n")
             and len(journal) <= 512 * 1024 * 1024, "incomplete_journal")
    _require(all(isinstance(x, dict) for x in (mirrors, approvals, indexes)), "invalid_evidence_set")
    groups, successes, pending, seen = {}, {}, None, set()
    uncertain = 0
    entries = {_key(e["sourceRelativePath"]): (i, e) for i, e in enumerate(manifest["entries"])}
    interrupted = False
    for line in journal.splitlines(keepends=True):
        _require(line.endswith(b"\n") and line != b"\n", "invalid_journal_line")
        rec = decode_json(line)
        _require(isinstance(rec, dict) and type(rec.get("schemaVersion")) is int and rec["schemaVersion"] == 2
                 and isinstance(rec.get("approval"), str) and _SHA.fullmatch(rec["approval"])
                 and rec.get("operation") in ("archive", "restore")
                 and rec.get("phase") in ("intent", "result") and isinstance(rec.get("time"), str), "invalid_journal_record")
        aid = rec["approval"]
        groups.setdefault(aid, bytearray()).extend(line)
        result = rec.get("result")
        _require(isinstance(result, dict) and isinstance(result.get("entry"), dict), "invalid_journal_result")
        entry = result["entry"]
        key = _key(relative(entry.get("sourceRelativePath")))
        _require(key in entries and entry == entries[key][1], "journal_mapping_mismatch")
        receipt = approvals.get(aid)
        _require(isinstance(receipt, dict) and receipt.get("schemaVersion") == 2
                 and receipt.get("approvalDigest") == aid and receipt.get("operation") == rec["operation"]
                 and receipt.get("profileId") == manifest["profileId"] and receipt.get("batchId") == manifest["batchId"]
                 and receipt.get("canExecute") is True and isinstance(receipt.get("entries"), list)
                 and len(receipt["entries"]) == len(entries), "approval_structure_mismatch")
        index = entries[key][0]
        if rec["phase"] == "intent":
            _require(pending is None and (aid, key) not in seen
                     and receipt["entries"][index] == result
                     and result.get("state") == ("pending" if rec["operation"] == "archive" else "archived"), "invalid_journal_intent")
            pending = rec
            seen.add((aid, key))
            continue
        _require(pending is not None and pending["approval"] == aid and pending["operation"] == rec["operation"]
                 and pending["result"]["entry"] == entry, "unpaired_journal_result")
        expected_state = "archived" if rec["operation"] == "archive" else "pending"
        if result.get("state") == expected_state:
            before = pending["result"].get("source" if rec["operation"] == "archive" else "destination")
            after = result.get("destination" if rec["operation"] == "archive" else "source")
            missing = result.get("source" if rec["operation"] == "archive" else "destination")
            _require(isinstance(before, dict) and isinstance(after, dict) and isinstance(missing, dict)
                     and missing.get("kind") == "missing" and bool(before.get("identity"))
                     and before.get("identity") == after.get("identity") and before.get("bytes") == after.get("bytes")
                     and before.get("sha256") == after.get("sha256") and _matches(after, entry), "journal_move_mismatch")
            successes.setdefault(aid, []).append((index, rec, line.rstrip(b"\n"), after))
        elif result.get("state") not in ("conflict", "unknown"):
            raise ValueError("invalid_result_state")
        else:
            uncertain += 1
        pending = None
    _require(set(groups) == set(mirrors) == set(approvals), "journal_members_incomplete")
    _require(all(groups[k] == mirrors[k] for k in groups), "journal_mirror_mismatch")
    _require(set(indexes) == set(successes), "success_indexes_incomplete")
    for aid, rows in successes.items():
        raw = indexes[aid]
        _require(isinstance(raw, bytes) and raw.endswith(b"\n"), "invalid_success_index")
        index_rows = [decode_json(line) for line in raw.splitlines()]
        _require(len(index_rows) == len(rows), "success_index_count_mismatch")
        for actual, (number, rec, raw_record, moved) in zip(index_rows, rows):
            _require(isinstance(actual, dict) and actual == {
                "schemaVersion": 2, "index": number, "operation": rec["operation"],
                "identity": moved.get("identity"), "bytes": moved.get("bytes"),
                "sha256": moved.get("sha256"), "resultDigest": hashlib.sha256(raw_record).hexdigest(),
            }, "success_index_mismatch")
    if pending is not None:
        interrupted = True
    return {"status": "interrupted" if interrupted else "uncertain" if uncertain else "structural_checks_passed",
            "journal_records": sum(len(v.splitlines()) for v in groups.values()),
            "success_records": sum(len(v) for v in successes.values()),
            "uncertain_records": uncertain,
            "approval_integrity_validated": False, "consumption_proofs_validated": False,
            "canonical_go_encoding_validated": False, "endpoints_rescanned": False,
            "canExecute": False, "authorization": "none"}


def review_successor_structure(closure_digest, journal, mirrors):
    """Recognize successor chain boundaries without trusting the closure or approvals."""
    _require(isinstance(closure_digest, str) and _SHA.fullmatch(closure_digest)
             and isinstance(journal, bytes) and len(journal) <= 512 * 1024 * 1024
             and (not journal or journal.endswith(b"\n")) and isinstance(mirrors, dict), "invalid_successor_input")
    head, active, pending, seen, groups, count = closure_digest, None, None, set(), {}, 0
    for line in journal.splitlines(keepends=True):
        event = decode_json(line)
        _require(isinstance(event, dict) and event.get("version") == 1 and type(event.get("sequence")) is int
                 and event["sequence"] == count and event.get("previous") == head
                 and isinstance(event.get("approval"), str) and _SHA.fullmatch(event["approval"]), "invalid_successor_link")
        aid, kind = event["approval"], event.get("kind")
        groups.setdefault(aid, bytearray()).extend(line)
        if kind == "begin":
            _require(active is None and aid not in seen and "record" not in event and "finalDigest" not in event,
                     "invalid_successor_begin")
            active = aid; seen.add(aid)
        elif kind in ("intent", "result"):
            record = event.get("record")
            _require(active == aid and "finalDigest" not in event and isinstance(record, dict)
                     and record.get("approval") == aid and record.get("phase") == kind, "invalid_successor_record")
            if kind == "intent":
                _require(pending is None, "invalid_successor_intent")
                pending = record
            else:
                _require(pending is not None and record.get("operation") == pending.get("operation")
                         and isinstance(record.get("result"), dict) and isinstance(pending.get("result"), dict)
                         and record["result"].get("entry") == pending["result"].get("entry"), "unpaired_successor_result")
                pending = None
        elif kind == "complete":
            _require(active == aid and pending is None and "record" not in event
                     and isinstance(event.get("finalDigest"), str) and _SHA.fullmatch(event["finalDigest"]), "invalid_successor_complete")
            active = None
        else:
            raise ValueError("invalid_successor_kind")
        head = hashlib.sha256(line[:-1]).hexdigest()
        count += 1
    _require(set(groups) == set(mirrors) and all(groups[k] == mirrors[k] for k in groups), "successor_mirror_mismatch")
    return {"status": "interrupted" if active is not None else "structural_checks_passed",
            "events": count, "operations": len(seen), "head": head,
            "closure_validated": False, "approval_integrity_validated": False,
            "canonical_go_encoding_validated": False, "canExecute": False, "authorization": "none"}


def _instant(value):
    match = re.fullmatch(r"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.(\d{1,9}))?(Z|[+-]\d{2}:\d{2})", value or "")
    _require(match is not None, "invalid_timestamp")
    try:
        timestamp = datetime.fromisoformat(match[1] + ("+00:00" if match[3] == "Z" else match[3])).astimezone(timezone.utc)
        epoch = datetime(1970, 1, 1, tzinfo=timezone.utc)
        delta = timestamp - epoch
        return delta.days * 86400 + delta.seconds, int((match[2] or "").ljust(9, "0"))
    except (ValueError, OverflowError) as error:
        raise ValueError("invalid_timestamp") from error


def _verified_history_projection(manifest, saved_manifest, original, restore_map, journal,
                                 mirrors, approvals, proofs, indexes, state_root, issued, consumed):
    """Validate the canonical non-successor history with explicit evidence sets.

    The result is an integrity comparison only. It does not verify control-file
    ACLs, current endpoints, current root binding or external approval identity.
    """
    review_sidecar(manifest, saved_manifest, original, restore_map)
    structure = review_journal_structure(manifest, journal, mirrors, approvals, indexes)
    _require(set(proofs) == set(approvals) and isinstance(issued, dict) and isinstance(consumed, dict), "consumption_evidence_incomplete")
    for aid, approval in approvals.items():
        local = approval.get("issuerStateDigest") == gojson.digest(_key(state_root), "str")
        review_consumption(manifest, approval, proofs[aid], state_root,
                           issued.get(aid) if local else None, consumed.get(aid) if local else None)
    local_ids = {aid for aid, approval in approvals.items()
                 if approval.get("issuerStateDigest") == gojson.digest(_key(state_root), "str")}
    _require(set(issued) == local_ids and set(consumed) == local_ids, "local_control_inventory_mismatch")
    evidence, started, pending = {}, set(), None
    for line in journal.splitlines(keepends=True):
        rec = decode_json(line)
        _require(gojson.encode(rec, gojson.JOURNAL) + b"\n" == line, "noncanonical_go_journal")
        aid, operation = rec["approval"], rec["operation"]
        receipt = approvals[aid]
        now, created, expiry = _instant(rec["time"]), _instant(receipt["createdAt"]), _instant(receipt["expiresAt"])
        _require(created < expiry and now >= created, "journal_time_mismatch")
        result = rec["result"]
        key = _key(result["entry"]["sourceRelativePath"])
        if rec["phase"] == "intent":
            _require(aid in started or now < expiry, "approval_expired_before_start")
            started.add(aid)
            if operation == "archive":
                _require(key not in evidence, "duplicate_archive_evidence")
            else:
                old, current = evidence.get(key), result.get("destination")
                _require(isinstance(old, dict) and isinstance(current, dict) and old.get("identity")
                         and all(old.get(field) == current.get(field) for field in ("identity", "bytes", "sha256")),
                         "restore_without_archive_evidence")
            pending = rec
        else:
            _require(pending is not None and now >= _instant(pending["time"]), "journal_time_mismatch")
            if result["state"] != "conflict":
                _require(result["state"] == ("archived" if operation == "archive" else "pending"), "uncertain_journal_result")
                if operation == "archive":
                    evidence[key] = result["destination"]
                else:
                    del evidence[key]
            pending = None
    _require(pending is None or pending["operation"] == "archive", "unsupported_interrupted_tail")
    return {"status": "interrupted" if pending else "matching_integrity_evidence",
            "records": structure["journal_records"], "archived_evidence": len(evidence),
            "canonical_go_encoding_validated": True, "approval_integrity_validated": True,
            "consumption_proofs_validated": True, "control_acl_validated": False,
            "endpoints_rescanned": False, "active_root_verified": False,
            "forgery_resistant": False, "authorization": "none", "canExecute": False}, evidence


def review_verified_history(manifest, saved_manifest, original, restore_map, journal,
                            mirrors, approvals, proofs, indexes, state_root, issued, consumed):
    """Compare supplied historical controls without establishing their trust."""
    result, _ = _verified_history_projection(manifest, saved_manifest, original, restore_map, journal,
                                            mirrors, approvals, proofs, indexes, state_root, issued, consumed)
    return result


def _interrupted_status(manifest, entry, approved, move, actual):
    _require(set(move) == {"sourceIdentity", "sourceDacl", "sourceParentIdentity", "sourceParentDacl",
                           "destinationAncestor", "destinationIdentity", "destinationDacl"}
             and all(isinstance(v, str) and v for v in move.values()), "invalid_move_evidence")
    src_root, dst_root = manifest["sourceRoot"], manifest["destinationRoot"]
    src, dst, keeper = approved["source"], approved["destination"], approved.get("retained")
    _require(src_root.get("fileId") and dst_root.get("fileId") and src_root["fileId"] != dst_root["fileId"]
             and src_root["volumeId"] == dst_root["volumeId"] and entry["bytesKnown"]
             and entry.get("identicalRetainedPath") and isinstance(keeper, dict)
             and src.get("path") == entry["sourceRelativePath"] and not src.get("error") and _matches(src, entry)
             and dst.get("path") == entry["destinationRelativePath"] and dst.get("kind") == "missing" and not dst.get("error")
             and keeper.get("path") == entry["identicalRetainedPath"] and not keeper.get("error") and _matches(keeper, entry)
             and src.get("identity") and keeper.get("identity") and src["identity"] != keeper["identity"]
             and move["sourceIdentity"] == src["identity"] and move["sourceParentDacl"] == move["destinationDacl"]
             and all(_SHA.fullmatch(move[k]) for k in ("sourceDacl", "sourceParentDacl", "destinationDacl")), "invalid_interrupted_binding")
    _require(all(actual.get(k) is True for k in ("CandidateSingleLink", "KeeperSingleLink", "SafeParents"))
             and actual.get("SourceRootIdentity") == src_root["fileId"] and actual.get("DestinationRootIdentity") == dst_root["fileId"]
             and actual.get("SourceParentIdentity") == move["sourceParentIdentity"]
             and actual.get("SourceParentDACL") == move["sourceParentDacl"]
             and actual.get("DestinationAncestorIdentity") == move["destinationIdentity"]
             and actual.get("DestinationAncestorDACL") == move["destinationDacl"]
             and actual.get("DestinationParentDACL") == move["destinationDacl"]
             and actual.get("FileDACL") == move["sourceDacl"]
             and isinstance(actual.get("KeeperDACL"), str) and _SHA.fullmatch(actual["KeeperDACL"]), "interrupted_observation_conflict")
    def same(observed, expected, path):
        return (isinstance(observed, dict) and observed.get("path") == path and observed.get("kind") == "file"
                and not observed.get("error") and observed.get("identity") and observed.get("identity") == expected.get("identity")
                and observed.get("bytes") == expected.get("bytes") and str(observed.get("sha256", "")).lower() == str(expected.get("sha256", "")).lower()
                and expected.get("modifiedNs", 0) != 0 and observed.get("modifiedNs") == expected["modifiedNs"])
    def missing(observed, path):
        return (isinstance(observed, dict) and observed.get("path") == path and observed.get("kind") == "missing"
                and not observed.get("error") and not observed.get("identity") and observed.get("bytes", 0) == 0 and not observed.get("sha256"))
    _require(same(actual.get("Retained"), keeper, entry["identicalRetainedPath"]), "keeper_observation_conflict")
    if same(actual.get("Source"), src, entry["sourceRelativePath"]) and missing(actual.get("Destination"), entry["destinationRelativePath"]):
        return "not-moved"
    if missing(actual.get("Source"), entry["sourceRelativePath"]) and same(actual.get("Destination"), src, entry["destinationRelativePath"]):
        return "moved"
    raise ValueError("interrupted_observation_conflict")


def review_closure(history, issued_bytes, closure_bytes):
    """Validate closure content against its original interrupted history.

    This does not verify Windows recovery directory identity/security or make a
    historical observation current. No successor or approval is activated.
    """
    checked = review_verified_history(**history)
    _require(checked["status"] == "interrupted", "interrupted_history_required")
    _require(isinstance(issued_bytes, bytes) and len(issued_bytes) < 1024 * 1024
             and isinstance(closure_bytes, bytes) and len(closure_bytes) < 1024 * 1024, "invalid_closure_bytes")
    plan, closure = decode_json(issued_bytes), decode_json(closure_bytes)
    _require(gojson.encode_indent(plan, gojson.CLOSURE_PLAN) == issued_bytes
             and gojson.encode_indent(closure, gojson.CLOSURE) == closure_bytes
             and gojson.encode(closure["plan"], gojson.CLOSURE_PLAN) == gojson.encode(plan, gojson.CLOSURE_PLAN)
             and type(closure.get("schemaVersion")) is int and closure["schemaVersion"] == 1
             and type(plan.get("schemaVersion")) is int and plan["schemaVersion"] == 1, "invalid_closure_encoding")
    clone = dict(plan); clone["approvalDigest"] = ""
    _require(plan["approvalDigest"] == gojson.digest(clone, gojson.CLOSURE_PLAN)
             and plan["recoveryDirectoryId"] and all(_SHA.fullmatch(plan[k]) for k in
                 ("recoveryDirectorySecurity", "recoveryChainDigest", "approvalDigest")), "closure_plan_digest_mismatch")
    created, expires, consumed = _instant(plan["createdAt"]), _instant(plan["expiresAt"]), _instant(closure["consumedAt"])
    duration_ns = (expires[0] - created[0]) * 1_000_000_000 + expires[1] - created[1]
    _require(0 < duration_ns <= 900 * 1_000_000_000 and created <= consumed < expires, "closure_time_invalid")
    journal = history["journal"]
    records = [decode_json(line) for line in journal.splitlines()]
    tail = records[-1]; manifest = history["manifest"]; approval = history["approvals"][tail["approval"]]
    entries = manifest["entries"]
    indices = {_key(entry["sourceRelativePath"]): i for i, entry in enumerate(entries)}
    index = indices[_key(tail["result"]["entry"]["sourceRelativePath"])]
    evidence = {}
    for record in records[:-1]:
        if record["phase"] != "result" or record["result"]["state"] == "conflict":
            continue
        key = _key(record["result"]["entry"]["sourceRelativePath"])
        if record["operation"] == "archive":
            evidence[key] = record["result"]["destination"]
        else:
            evidence.pop(key)
    _require(approval.get("recoveryVersion") == 1 and not approval.get("recoveryDigest")
             and approval.get("snapshotMode") == "manifest-files" and approval["operation"] == "archive"
             and plan["manifestDigest"] == gojson.digest(manifest, gojson.MANIFEST)
             and plan["issuerStateDigest"] == gojson.digest(_key(history["state_root"]), "str") == approval["issuerStateDigest"]
             and plan["oldApprovalDigest"] == tail["approval"] and plan["journalSha256"] == hashlib.sha256(journal).hexdigest()
             and plan["journalBytes"] == len(journal) and plan["tailDigest"] == gojson.digest(tail, gojson.JOURNAL)
             and plan["evidenceDigest"] == gojson.digest(evidence, ("map", gojson.FILE))
             and plan["index"] == index and plan["status"] in ("moved", "not-moved"), "closure_binding_mismatch")
    moves = approval.get("moveEvidence")
    _require(isinstance(moves, list) and index < len(moves), "move_evidence_missing")
    move = decode_json(moves[index].encode("utf-8"))
    _require(isinstance(move, dict) and _interrupted_status(manifest, entries[index], tail["result"], move, plan["observation"]) == plan["status"], "closure_status_mismatch")
    return {"status": "matching_historical_closure", "closure_digest": gojson.digest(closure, gojson.CLOSURE),
            "directory_binding_verified": False, "observation_current": False,
            "forgery_resistant": False, "authorization": "none", "canExecute": False, "history": checked}
