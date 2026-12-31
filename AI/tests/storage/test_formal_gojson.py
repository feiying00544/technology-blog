"""In-memory compatibility vectors for archive Go JSON field layouts."""
import copy
import hashlib
import json
import unittest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from AI.tools.storage import formal_gojson as gojson
from AI.tools.storage import formal_review as review
from AI.tools.storage import formal_successor
from test_formal_review import fixture


class GoJsonTest(unittest.TestCase):
    def test_field_order_omission_null_and_go_escapes(self):
        root = {"fileId": "", "volumeId": "v&<>", "canonicalPath": "F:\\中\u2028"}
        expected = b'{"canonicalPath":"F:\\\\' + "中".encode() + b'\\u2028","volumeId":"v\\u0026\\u003c\\u003e"}'
        self.assertEqual(gojson.encode(root, gojson.ROOT), expected)
        self.assertEqual(gojson.encode(None, ("list", "str")), b"null")
        self.assertEqual(gojson.encode([], ("list", "str")), b"[]")
        self.assertEqual(gojson.encode({"z": 0, "a": 1}, ("map", "int")), b'{"a":1,"z":0}')
        with self.assertRaises(ValueError):
            gojson.encode({**root, "unexpected": 1}, gojson.ROOT)
        with self.assertRaises(ValueError):
            gojson.encode({**root, "fileId": False}, gojson.ROOT)

    def test_consumption_requires_digest_and_local_issued_consumed(self):
        m = fixture()
        m["toolVersion"] = "1.7.1"
        m["sourceManifest"].update(importedAt="2026-01-01T00:00:00Z", inputPath="F:\\source.csv")
        entry = m["entries"][0]
        missing = {"path": "x", "kind": "missing", "bytes": 0}
        result = {"entry": entry, "state": "archived", "source": missing, "destination": missing}
        snapshot = {"root": m["sourceRoot"], "digest": "", "files": None, "bytes": 0,
                    "excludedFiles": 0, "excludedBytes": 0, "deniedCount": 0, "reparseCount": 0}
        state = "F:\\state"
        receipt = {"schemaVersion": 2, "profileId": "p", "batchId": "b", "operation": "restore",
                   "manifestDigest": gojson.digest(m, gojson.MANIFEST), "issuerStateDigest": gojson.digest("f:\\state", "str"),
                   "approvalDigest": "", "createdAt": "2026-01-01T00:00:00Z", "expiresAt": "2026-01-01T00:15:00Z",
                   "entries": [result], "counts": {"archived": 1}, "conflictCount": 0, "totalBytes": 3,
                   "canExecute": True, "sourceSnapshot": snapshot, "destinationSnapshot": snapshot,
                   "retainedBaseline": None, "baselineDigest": "a" * 64}
        receipt["approvalDigest"] = gojson.approval_digest(receipt)
        proof = {"schemaVersion": 1, "approvalDigest": receipt["approvalDigest"], "issuerStateDigest": receipt["issuerStateDigest"],
                 "manifestDigest": receipt["manifestDigest"], "operation": "restore", "receiptDigest": gojson.digest(receipt, gojson.RECEIPT)}
        result = review.review_consumption(m, receipt, proof, state, copy.deepcopy(receipt), copy.deepcopy(receipt))
        self.assertTrue(result["same_state_root"])
        self.assertFalse(result["canExecute"])
        with self.assertRaises(ValueError):
            review.review_consumption(m, receipt, proof, state)
        bad = {**proof, "receiptDigest": "0" * 64}
        with self.assertRaises(ValueError):
            review.review_consumption(m, receipt, bad, state, receipt, receipt)
        cross = review.review_consumption(m, receipt, proof, "F:\\other")
        self.assertFalse(cross["same_state_root"])
        self.assertFalse(cross["active_root_verified"])

    def test_canonical_history_with_proofs_and_interrupted_tail(self):
        m = fixture(); m["toolVersion"] = "1.7.1"
        m["sourceManifest"].update(importedAt="2026-01-01T00:00:00Z", inputPath="F:\\source.csv")
        entry = m["entries"][0]
        source = {"path": "dir/a.txt", "kind": "file", "bytes": 3, "sha256": "a" * 64, "identity": "id"}
        src_missing = {"path": "dir/a.txt", "kind": "missing", "bytes": 0}
        dst_missing = {"path": "saved/a.txt", "kind": "missing", "bytes": 0}
        destination = {"path": "saved/a.txt", "kind": "file", "bytes": 3, "sha256": "a" * 64, "identity": "id"}
        prior = {"entry": entry, "state": "pending", "source": source, "destination": dst_missing}
        after = {"entry": entry, "state": "archived", "source": src_missing, "destination": destination}
        snapshot = {"root": m["sourceRoot"], "digest": "", "files": None, "bytes": 0,
                    "excludedFiles": 0, "excludedBytes": 0, "deniedCount": 0, "reparseCount": 0}
        receipt = {"schemaVersion": 2, "profileId": "p", "batchId": "b", "operation": "archive",
                   "manifestDigest": gojson.digest(m, gojson.MANIFEST), "issuerStateDigest": gojson.digest("f:\\state", "str"),
                   "approvalDigest": "", "createdAt": "2026-01-01T00:00:00Z", "expiresAt": "2026-01-01T00:15:00Z",
                   "entries": [prior], "counts": {"pending": 1}, "conflictCount": 0, "totalBytes": 3,
                   "canExecute": True, "sourceSnapshot": snapshot, "destinationSnapshot": snapshot,
                   "retainedBaseline": None, "baselineDigest": "a" * 64}
        aid = receipt["approvalDigest"] = gojson.approval_digest(receipt)
        proof = {"schemaVersion": 1, "approvalDigest": aid, "issuerStateDigest": receipt["issuerStateDigest"],
                 "manifestDigest": receipt["manifestDigest"], "operation": "archive", "receiptDigest": gojson.digest(receipt, gojson.RECEIPT)}
        intent = {"schemaVersion": 2, "time": "2026-01-01T00:01:00Z", "approval": aid,
                  "operation": "archive", "phase": "intent", "result": prior}
        done = {**intent, "time": "2026-01-01T00:01:01Z", "phase": "result", "result": after}
        line = gojson.encode(done, gojson.JOURNAL)
        journal = gojson.encode(intent, gojson.JOURNAL) + b"\n" + line + b"\n"
        index = {"schemaVersion": 2, "index": 0, "operation": "archive", "identity": "id", "bytes": 3,
                 "sha256": "a" * 64, "resultDigest": hashlib.sha256(line).hexdigest()}
        indexes = {aid: json.dumps(index, separators=(",", ":")).encode() + b"\n"}
        args = (m, copy.deepcopy(m), b"a,b\n", copy.deepcopy(m["entries"]), journal, {aid: journal},
                {aid: receipt}, {aid: proof}, indexes, "F:\\state", {aid: receipt}, {aid: receipt})
        result = review.review_verified_history(*args)
        self.assertEqual(result["archived_evidence"], 1)
        self.assertFalse(result["active_root_verified"])
        altered = dict(receipt, totalBytes=4)
        with self.assertRaises(ValueError):
            review.review_verified_history(*args[:6], {aid: altered}, *args[7:])
        truncated = gojson.encode(intent, gojson.JOURNAL) + b"\n"
        result = review.review_verified_history(m, m, b"a,b\n", m["entries"], truncated, {aid: truncated},
                                                {aid: receipt}, {aid: proof}, {}, "F:\\state", {aid: receipt}, {aid: receipt})
        self.assertEqual(result["status"], "interrupted")

    def test_closure_bound_to_interrupted_history_and_observation(self):
        m = fixture(); m["toolVersion"] = "1.7.1"
        m["sourceManifest"].update(importedAt="2026-01-01T00:00:00Z", inputPath="F:\\source.csv")
        m["sourceRoot"]["fileId"] = "source-root"; m["destinationRoot"]["fileId"] = "dest-root"
        e = m["entries"][0]; e["identicalRetainedPath"] = "keeper/a.txt"
        src = {"path": "dir/a.txt", "kind": "file", "bytes": 3, "sha256": "a" * 64, "identity": "source", "modifiedNs": 5}
        keeper = {"path": "keeper/a.txt", "kind": "file", "bytes": 3, "sha256": "a" * 64, "identity": "keeper", "modifiedNs": 7}
        missing = {"path": "saved/a.txt", "kind": "missing", "bytes": 0}
        prior = {"entry": e, "state": "pending", "source": src, "destination": missing, "retained": keeper}
        snap = {"root": m["sourceRoot"], "digest": "", "files": None, "bytes": 0,
                "excludedFiles": 0, "excludedBytes": 0, "deniedCount": 0, "reparseCount": 0}
        acl = "f" * 64
        move = {"sourceIdentity": "source", "sourceDacl": acl, "sourceParentIdentity": "parent", "sourceParentDacl": acl,
                "destinationAncestor": "F:\\archive", "destinationIdentity": "dest-parent", "destinationDacl": acl}
        receipt = {"schemaVersion": 2, "recoveryVersion": 1, "profileId": "p", "batchId": "b", "operation": "archive",
                   "manifestDigest": gojson.digest(m, gojson.MANIFEST), "issuerStateDigest": gojson.digest("f:\\state", "str"),
                   "approvalDigest": "", "createdAt": "2026-01-01T00:00:00Z", "expiresAt": "2026-01-01T00:15:00Z",
                   "entries": [prior], "counts": {"pending": 1}, "conflictCount": 0, "totalBytes": 3,
                   "canExecute": True, "sourceSnapshot": snap, "destinationSnapshot": snap, "retainedBaseline": None,
                   "baselineDigest": "a" * 64, "snapshotMode": "manifest-files", "moveEvidence": [json.dumps(move)]}
        aid = receipt["approvalDigest"] = gojson.approval_digest(receipt)
        proof = {"schemaVersion": 1, "approvalDigest": aid, "issuerStateDigest": receipt["issuerStateDigest"],
                 "manifestDigest": receipt["manifestDigest"], "operation": "archive", "receiptDigest": gojson.digest(receipt, gojson.RECEIPT)}
        tail = {"schemaVersion": 2, "time": "2026-01-01T00:01:00Z", "approval": aid,
                "operation": "archive", "phase": "intent", "result": prior}
        journal = gojson.encode(tail, gojson.JOURNAL) + b"\n"
        history = dict(manifest=m, saved_manifest=m, original=b"a,b\n", restore_map=m["entries"], journal=journal,
                       mirrors={aid: journal}, approvals={aid: receipt}, proofs={aid: proof}, indexes={},
                       state_root="F:\\state", issued={aid: receipt}, consumed={aid: receipt})
        obs = {"Source": src, "Destination": missing, "Retained": keeper, "SourceRootIdentity": "source-root",
               "DestinationRootIdentity": "dest-root", "FileDACL": acl, "KeeperDACL": acl, "SourceParentIdentity": "parent",
               "SourceParentDACL": acl, "DestinationAncestorIdentity": "dest-parent", "DestinationAncestorDACL": acl,
               "DestinationParentDACL": acl, "CandidateSingleLink": True, "KeeperSingleLink": True, "SafeParents": True}
        plan = {"schemaVersion": 1, "manifestDigest": receipt["manifestDigest"], "issuerStateDigest": receipt["issuerStateDigest"],
                "oldApprovalDigest": aid, "recoveryDirectoryId": "dir-id", "recoveryDirectorySecurity": acl, "recoveryChainDigest": acl,
                "journalSha256": hashlib.sha256(journal).hexdigest(), "journalBytes": len(journal),
                "tailDigest": gojson.digest(tail, gojson.JOURNAL), "evidenceDigest": gojson.digest({}, ("map", gojson.FILE)),
                "index": 0, "status": "not-moved", "observation": obs, "createdAt": "2026-01-01T00:02:00Z",
                "expiresAt": "2026-01-01T00:12:00Z", "approvalDigest": ""}
        plan["approvalDigest"] = gojson.digest(plan, gojson.CLOSURE_PLAN)
        closure = {"schemaVersion": 1, "plan": plan, "consumedAt": "2026-01-01T00:03:00Z"}
        issued, closed = gojson.encode_indent(plan, gojson.CLOSURE_PLAN), gojson.encode_indent(closure, gojson.CLOSURE)
        result = review.review_closure(history, issued, closed)
        self.assertFalse(result["directory_binding_verified"])
        self.assertFalse(result["canExecute"])
        with self.assertRaises(ValueError):
            review.review_closure(history, issued, closed + b" ")
        closure_digest = result["closure_digest"]
        successor = copy.deepcopy(receipt)
        successor["operation"] = "restore"
        successor["recoveryDigest"] = gojson.digest({"closure": closure_digest, "head": closure_digest}, gojson.SUCCESSOR_BINDING)
        successor["baselineDigest"] = gojson.digest(None, ("list", gojson.FILE))
        successor["approvalDigest"] = ""
        sid = successor["approvalDigest"] = gojson.approval_digest(successor)
        successor_proof = {"schemaVersion": 1, "approvalDigest": sid, "issuerStateDigest": successor["issuerStateDigest"],
                           "manifestDigest": successor["manifestDigest"], "operation": "restore", "receiptDigest": gojson.digest(successor, gojson.RECEIPT)}
        final = copy.deepcopy(successor)
        final["canExecute"] = False; final["executionStates"] = ["already-complete"]
        final["counts"] = {"pending": 1}
        for key, record in (("sourceSnapshot", src), ("destinationSnapshot", missing)):
            snapshot = final[key] = copy.deepcopy(final[key])
            snapshot["files"] = [record]
            snapshot["bytes"] = record["bytes"] if record["kind"] == "file" else 0
            snapshot["digest"] = gojson.digest({"Root": snapshot["root"], "Files": snapshot["files"]}, gojson.SNAPSHOT_DIGEST)
        begin = {"version": 1, "sequence": 0, "previous": closure_digest, "kind": "begin", "approval": sid}
        first = gojson.encode(begin, gojson.SUCCESSOR) + b"\n"
        complete = {"version": 1, "sequence": 1, "previous": hashlib.sha256(first[:-1]).hexdigest(), "kind": "complete",
                    "approval": sid, "finalDigest": gojson.digest(final, gojson.RECEIPT)}
        successor_log = first + gojson.encode(complete, gojson.SUCCESSOR) + b"\n"
        successor_args = (history, issued, closed, successor_log, {sid: successor_log}, {sid: successor},
                          {sid: successor_proof}, {sid: successor}, {sid: successor}, {sid: final}, {sid: final}, {})
        verified = formal_successor.review_successor(*successor_args)
        self.assertEqual(verified["events"], 2)
        self.assertFalse(verified["control_inventory_complete"])
        with self.assertRaises(ValueError):
            formal_successor.review_successor(*successor_args[:-2], {sid: dict(final, totalBytes=10)}, {})
        moving = copy.deepcopy(receipt)
        moving["recoveryDigest"] = gojson.digest({"closure": closure_digest, "head": closure_digest}, gojson.SUCCESSOR_BINDING)
        moving["baselineDigest"] = gojson.digest(None, ("list", gojson.FILE)); moving["approvalDigest"] = ""
        mid = moving["approvalDigest"] = gojson.approval_digest(moving)
        move_proof = {"schemaVersion": 1, "approvalDigest": mid, "issuerStateDigest": moving["issuerStateDigest"],
                      "manifestDigest": moving["manifestDigest"], "operation": "archive", "receiptDigest": gojson.digest(moving, gojson.RECEIPT)}
        moved_src = {"path": "dir/a.txt", "kind": "missing", "bytes": 0}
        moved_dst = dict(src, path="saved/a.txt")
        moved_result = {"entry": e, "state": "archived", "source": moved_src, "destination": moved_dst, "retained": keeper}
        move_final = copy.deepcopy(moving)
        move_final.update(canExecute=False, executionStates=["completed"], counts={"archived": 1}, entries=[moved_result])
        for key, record in (("sourceSnapshot", moved_src), ("destinationSnapshot", moved_dst)):
            snapshot = move_final[key] = copy.deepcopy(move_final[key])
            snapshot["files"] = [record]
            snapshot["bytes"] = record["bytes"] if record["kind"] == "file" else 0
            snapshot["digest"] = gojson.digest({"Root": snapshot["root"], "Files": snapshot["files"]}, gojson.SNAPSHOT_DIGEST)
        intent = {"schemaVersion": 2, "time": "2026-01-01T00:04:00Z", "approval": mid,
                  "operation": "archive", "phase": "intent", "result": prior}
        done = {**intent, "time": "2026-01-01T00:04:01Z", "phase": "result", "result": moved_result}
        events = []
        head = closure_digest
        for kind, record in (("begin", None), ("intent", intent), ("result", done), ("complete", None)):
            event = {"version": 1, "sequence": len(events), "previous": head, "kind": kind, "approval": mid}
            if record is not None:
                event["record"] = record
            if kind == "complete":
                event["finalDigest"] = gojson.digest(move_final, gojson.RECEIPT)
            line = gojson.encode(event, gojson.SUCCESSOR)
            events.append(line + b"\n"); head = hashlib.sha256(line).hexdigest()
        log = b"".join(events)
        idx = {"schemaVersion": 2, "index": 0, "operation": "archive", "identity": "source", "bytes": 3,
               "sha256": "a" * 64, "resultDigest": gojson.digest(done, gojson.JOURNAL)}
        index_bytes = gojson.encode(idx, gojson.SUCCESS) + b"\n"
        move_args = (history, issued, closed, log, {mid: log}, {mid: moving}, {mid: move_proof}, {mid: moving},
                     {mid: moving}, {mid: move_final}, {mid: move_final}, {mid: index_bytes})
        self.assertEqual(formal_successor.review_successor(*move_args)["archived_evidence"], 1)
        with self.assertRaises(ValueError):
            formal_successor.review_successor(*move_args[:-1], {})


if __name__ == "__main__":
    unittest.main()
