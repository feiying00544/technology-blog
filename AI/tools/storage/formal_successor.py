"""Conservative, read-only verification of explicit successor evidence sets."""
import hashlib

from . import formal_gojson as gojson
from . import formal_review as review


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _snapshot(snapshot, root, required):
    _require(isinstance(snapshot, dict) and gojson.encode(snapshot["root"], gojson.ROOT) == gojson.encode(root, gojson.ROOT)
             and snapshot["digest"] == gojson.digest({"Root": snapshot["root"], "Files": snapshot["files"]}, gojson.SNAPSHOT_DIGEST)
             and all(snapshot[k] == 0 for k in ("deniedCount", "reparseCount", "excludedFiles", "excludedBytes")), "successor_snapshot_mismatch")
    entries = {}
    total = 0
    for record in snapshot["files"] or []:
        key = review._key(record["path"])
        _require(key not in entries and record["kind"] in ("file", "directory", "missing"), "invalid_successor_snapshot")
        entries[key] = record
        if record["kind"] == "file":
            _require(type(record["bytes"]) is int and record["bytes"] >= 0, "invalid_successor_file_size")
            total += record["bytes"]
            _require(total < 2**63, "successor_snapshot_overflow")
    _require(snapshot["bytes"] == total, "successor_snapshot_bytes_mismatch")
    for record in required:
        found = entries.get(review._key(record["path"]))
        _require(found is not None and gojson.encode(found, gojson.FILE) == gojson.encode(record, gojson.FILE), "successor_snapshot_missing_record")


def _final(plan, final, records):
    gojson.encode(final, gojson.RECEIPT)
    for key in ("schemaVersion", "profileId", "batchId", "operation", "manifestDigest", "issuerStateDigest", "approvalDigest",
                "createdAt", "expiresAt", "baselineDigest", "totalBytes"):
        _require(final.get(key) == plan.get(key), "successor_final_binding_mismatch")
    for key in ("recoveryVersion", "recoveryDigest", "snapshotMode", "sidecar"):
        _require(final.get(key, "" if key != "recoveryVersion" else 0) == plan.get(key, "" if key != "recoveryVersion" else 0), "successor_final_binding_mismatch")
    _require(not final.get("snapshotScope") and final["canExecute"] is False and not final.get("error")
             and final["conflictCount"] == 0 and len(final["entries"]) == len(plan["entries"])
             and len(final.get("executionStates", [])) == len(plan["entries"]), "invalid_successor_final")
    _require(gojson.digest(final["retainedBaseline"], ("list", gojson.FILE)) == plan["baselineDigest"]
             and gojson.encode(final.get("moveEvidence"), ("list", "str")) == gojson.encode(plan.get("moveEvidence"), ("list", "str")), "successor_baseline_mismatch")
    _snapshot(final["sourceSnapshot"], plan["sourceSnapshot"]["root"], [item["source"] for item in final["entries"]])
    _snapshot(final["destinationSnapshot"], plan["destinationSnapshot"]["root"], [item["destination"] for item in final["entries"]])
    moved = {review._key(r["result"]["entry"]["sourceRelativePath"]): r["result"] for r in records if r["phase"] == "result"}
    expected_state = "archived" if plan["operation"] == "archive" else "pending"
    for index, prior in enumerate(plan["entries"]):
        key = review._key(prior["entry"]["sourceRelativePath"])
        expected = moved.get(key, prior)
        _require(expected["state"] == expected_state and final["executionStates"][index] == ("completed" if key in moved else "already-complete")
                 and gojson.encode(expected, gojson.RESULT) == gojson.encode(final["entries"][index], gojson.RESULT), "successor_final_entry_mismatch")
    _require(final["counts"].get(expected_state, 0) == len(plan["entries"])
             and all(k == expected_state or v == 0 for k, v in final["counts"].items()), "successor_final_counts_mismatch")


def review_successor(history, closure_issued, closure_bytes, journal, mirrors, approvals, proofs, issued, consumed, finals, results, indexes):
    """Validate supplied closure, successor chain, proofs, final records and indexes.

    The supplied sets cannot prove directory inventory completeness, ACL trust,
    current endpoints, an active control root, or approval authenticity.
    """
    closure_review = review.review_closure(history, closure_issued, closure_bytes)
    closure = review.decode_json(closure_bytes)
    closure_digest = closure_review["closure_digest"]
    structure = review.review_successor_structure(closure_digest, journal, mirrors)
    _require(structure["status"] != "interrupted", "interrupted_successor")
    ids = set(mirrors)
    _require(all(isinstance(x, dict) and set(x) == ids for x in (approvals, proofs, issued, consumed, finals, results)), "successor_control_inventory_mismatch")
    manifest, state_root = history["manifest"], history["state_root"]
    for aid in ids:
        receipt = approvals[aid]
        check = review.review_consumption(manifest, receipt, proofs[aid], state_root, issued[aid], consumed[aid])
        _require(check["same_state_root"] and receipt["approvalDigest"] == aid, "successor_issuer_mismatch")
    evidence = {}
    for raw in history["journal"].splitlines()[:-1]:
        record = review.decode_json(raw)
        if record["phase"] != "result" or record["result"]["state"] == "conflict":
            continue
        key = review._key(record["result"]["entry"]["sourceRelativePath"])
        if record["operation"] == "archive":
            evidence[key] = record["result"]["destination"]
        else:
            del evidence[key]
    if closure["plan"]["status"] == "moved":
        tail = review.decode_json(history["journal"].splitlines()[-1])
        evidence[review._key(tail["result"]["entry"]["sourceRelativePath"])] = closure["plan"]["observation"]["Destination"]
    mapping = {review._key(item["sourceRelativePath"]): (index, item) for index, item in enumerate(manifest["entries"])}
    head, active, pending, seen, records, success = closure_digest, None, None, set(), [], {}
    for line in journal.splitlines(keepends=True):
        event = review.decode_json(line)
        _require(gojson.encode(event, gojson.SUCCESSOR) + b"\n" == line, "noncanonical_successor_event")
        aid, kind = event["approval"], event["kind"]
        plan = approvals[aid]
        if kind == "begin":
            _require(active is None and aid not in seen and plan.get("recoveryVersion") == 1
                     and plan.get("snapshotMode") == "manifest-files" and not plan.get("snapshotScope")
                     and plan.get("recoveryDigest") == gojson.digest({"closure": closure_digest, "head": head}, gojson.SUCCESSOR_BINDING), "successor_binding_mismatch")
            active, records, pending = aid, [], None
            seen.add(aid)
            entry_seen = set()
            first = True
        elif kind in ("intent", "result"):
            record = event["record"]
            _require(active == aid and record["schemaVersion"] == 2 and record["operation"] == plan["operation"], "successor_record_mismatch")
            now, created, expiry = review._instant(record["time"]), review._instant(plan["createdAt"]), review._instant(plan["expiresAt"])
            _require(created < expiry and now >= created, "successor_time_mismatch")
            item = record["result"]; entry = item["entry"]
            key = review._key(entry["sourceRelativePath"])
            _require(key in mapping and mapping[key][1] == entry, "successor_entry_mismatch")
            index = mapping[key][0]
            if kind == "intent":
                _require(pending is None and key not in entry_seen and (not first or now < expiry)
                         and gojson.encode(item, gojson.RESULT) == gojson.encode(plan["entries"][index], gojson.RESULT)
                         and item["state"] == ("pending" if plan["operation"] == "archive" else "archived"), "successor_intent_mismatch")
                if plan["operation"] == "archive":
                    _require(key not in evidence, "duplicate_archive_evidence")
                else:
                    previous, current = evidence.get(key), item["destination"]
                    _require(previous is not None and previous.get("identity")
                             and all(previous.get(k) == current.get(k) for k in ("identity", "bytes", "sha256")), "restore_without_archive_evidence")
                pending = record; entry_seen.add(key); first = False
            else:
                _require(pending is not None and pending["result"]["entry"] == entry and now >= review._instant(pending["time"]), "successor_result_mismatch")
                archive = plan["operation"] == "archive"
                before = pending["result"]["source" if archive else "destination"]
                after = item["destination" if archive else "source"]
                absent = item["source" if archive else "destination"]
                _require(item["state"] == ("archived" if archive else "pending") and absent["kind"] == "missing"
                         and before.get("identity") and all(before.get(k) == after.get(k) for k in ("identity", "bytes", "sha256"))
                         and review._matches(after, entry), "successor_move_mismatch")
                if archive:
                    evidence[key] = after
                else:
                    del evidence[key]
                index_row = {"schemaVersion": 2, "index": index, "operation": plan["operation"], "identity": after["identity"],
                             "bytes": after["bytes"], "sha256": after["sha256"], "resultDigest": gojson.digest(record, gojson.JOURNAL)}
                success.setdefault(aid, bytearray()).extend(gojson.encode(index_row, gojson.SUCCESS) + b"\n")
                pending = None
            records.append(record)
        elif kind == "complete":
            _require(active == aid and pending is None, "incomplete_successor_operation")
            want = sum(item["state"] == ("pending" if plan["operation"] == "archive" else "archived") for item in plan["entries"])
            _require(len(records) == 2 * want and gojson.digest(finals[aid], gojson.RECEIPT) == event["finalDigest"]
                     and gojson.digest(results[aid], gojson.RECEIPT) == event["finalDigest"], "successor_final_digest_mismatch")
            _final(plan, finals[aid], records)
            active = None
        else:
            raise ValueError("invalid_successor_kind")
        head = hashlib.sha256(line[:-1]).hexdigest()
    _require(active is None and seen == ids and set(indexes) == set(success)
             and all(indexes[k] == success[k] for k in success), "successor_index_mismatch")
    return {"status": "matching_supplied_successor_integrity", "events": structure["events"],
            "archived_evidence": len(evidence), "head": head, "directory_binding_verified": False,
            "control_inventory_complete": False, "endpoints_rescanned": False, "forgery_resistant": False,
            "authorization": "none", "canExecute": False, "closure": closure_review}
