"""Synthetic recovery comparisons; all controls and observations stay in memory."""
import copy
import hashlib
import io
import json
import unittest
import sys
from pathlib import Path
from contextlib import redirect_stdout
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from AI.tools.storage import formal_cli, formal_gojson as gj, recovery_review
from test_formal_review import fixture


def synthetic():
    m = fixture()
    m["toolVersion"] = "1.7.1"
    m["sourceManifest"].update(importedAt="2026-01-01T00:00:00Z", inputPath="F:\\input.csv")
    m["sourceRoot"]["fileId"], m["destinationRoot"]["fileId"] = "root-1", "root-2"
    first = m["entries"][0]
    first["identicalRetainedPath"] = "keep/a.txt"
    second = copy.deepcopy(first)
    second.update(sourceRelativePath="dir/b.txt", destinationRelativePath="saved/b.txt", inputIndex=1)
    m["entries"].append(second)
    keeper = {"path": "keep/a.txt", "kind": "file", "bytes": 3, "sha256": "a" * 64, "identity": "keeper"}
    def file(path, identity):
        return {"path": path, "kind": "file", "bytes": 3, "sha256": "a" * 64, "identity": identity}
    def missing(path):
        return {"path": path, "kind": "missing", "bytes": 0}
    prior = [{"entry": e, "state": "pending", "source": file(e["sourceRelativePath"], "id-" + str(i)),
              "destination": missing(e["destinationRelativePath"]), "retained": keeper} for i, e in enumerate(m["entries"])]
    after = {"entry": first, "state": "archived", "source": missing(first["sourceRelativePath"]),
             "destination": file(first["destinationRelativePath"], "id-0"), "retained": keeper}
    snap = {"root": m["sourceRoot"], "digest": "", "files": None, "bytes": 0, "excludedFiles": 0,
            "excludedBytes": 0, "deniedCount": 0, "reparseCount": 0}
    receipt = {"schemaVersion": 2, "profileId": "p", "batchId": "b", "operation": "archive",
               "manifestDigest": gj.digest(m, gj.MANIFEST), "issuerStateDigest": gj.digest("f:\\state", "str"),
               "approvalDigest": "", "createdAt": "2026-01-01T00:00:00Z", "expiresAt": "2026-01-01T00:15:00Z",
               "entries": prior, "counts": {"pending": 2}, "conflictCount": 0, "totalBytes": 6, "canExecute": True,
               "sourceSnapshot": snap, "destinationSnapshot": snap, "retainedBaseline": [keeper],
               "baselineDigest": gj.digest([keeper], ("list", gj.FILE)), "snapshotMode": "manifest-files"}
    aid = receipt["approvalDigest"] = gj.approval_digest(receipt)
    proof = {"schemaVersion": 1, "approvalDigest": aid, "issuerStateDigest": receipt["issuerStateDigest"],
             "manifestDigest": receipt["manifestDigest"], "operation": "archive", "receiptDigest": gj.digest(receipt, gj.RECEIPT)}
    intent = {"schemaVersion": 2, "time": "2026-01-01T00:01:00Z", "approval": aid,
              "operation": "archive", "phase": "intent", "result": prior[0]}
    done = {**intent, "time": "2026-01-01T00:01:01Z", "phase": "result", "result": after}
    line = gj.encode(done, gj.JOURNAL)
    journal = gj.encode(intent, gj.JOURNAL) + b"\n" + line + b"\n"
    index = {"schemaVersion": 2, "index": 0, "operation": "archive", "identity": "id-0", "bytes": 3,
             "sha256": "a" * 64, "resultDigest": hashlib.sha256(line).hexdigest()}
    history = dict(manifest=m, saved_manifest=copy.deepcopy(m), original=b"a,b\n", restore_map=copy.deepcopy(m["entries"]),
                   journal=journal, mirrors={aid: journal}, approvals={aid: receipt}, proofs={aid: proof},
                   indexes={aid: gj.encode(index, gj.SUCCESS) + b"\n"}, state_root="F:\\state", issued={aid: receipt}, consumed={aid: receipt})
    sample = {"sourceRoot": m["sourceRoot"], "destinationRoot": m["destinationRoot"],
              "retainedBaseline": [copy.deepcopy(keeper)],
              "entries": [{"source": after["source"], "destination": after["destination"]},
                          {"source": prior[1]["source"], "destination": prior[1]["destination"]}]}
    return history, aid, sample


class RecoveryReviewTest(unittest.TestCase):
    def test_reverse_mapping_pending_and_restrictions(self):
        history, aid, sample = synthetic()
        result = recovery_review.compare(history, aid, sample)
        self.assertEqual(result["pending_count"], 1)
        self.assertEqual(result["matching_mappings"][0]["from"], "F:\\archive\\saved\\a.txt")
        self.assertEqual(result["matching_mappings"][0]["to"], "F:\\source\\dir\\a.txt")
        self.assertFalse(result["canExecute"])
        self.assertFalse(result["active_root_verified"])
        self.assertEqual(result["observations"], "caller_supplied_unverified_non_atomic")

    def test_drift_missing_evidence_and_baseline_block_whole_result(self):
        history, aid, sample = synthetic()
        for mutate in (lambda s: s["entries"][0]["destination"].update(identity="other"),
                       lambda s: s["entries"][0]["destination"].update(bytes=4),
                       lambda s: s["entries"][0]["destination"].update(sha256="b" * 64),
                       lambda s: s["entries"][0]["source"].update(kind="file"),
                       lambda s: s["entries"][1].update(source={"path": "dir/b.txt", "kind": "missing", "bytes": 0},
                                                          destination={"path": "saved/b.txt", "kind": "file", "bytes": 3,
                                                                       "sha256": "a" * 64, "identity": "id-1"}),
                       lambda s: s["retainedBaseline"][0].update(identity="changed"),
                       lambda s: s["retainedBaseline"].clear(),
                       lambda s: s["destinationRoot"].update(fileId="changed")):
            altered = copy.deepcopy(sample)
            mutate(altered)
            with self.subTest(mutate=mutate), self.assertRaises(ValueError):
                recovery_review.compare(history, aid, altered)
        with self.assertRaises(ValueError):
            recovery_review.compare(history, "0" * 64, sample)
        broken = copy.deepcopy(history)
        broken["indexes"] = {}
        with self.assertRaises(ValueError):
            recovery_review.compare(broken, aid, sample)

    def test_interrupted_and_incomplete_history_block(self):
        history, aid, sample = synthetic()
        line = history["journal"].splitlines(keepends=True)[0]
        history["journal"] = line
        history["mirrors"][aid] = line
        history["indexes"] = {}
        with self.assertRaises(ValueError):
            recovery_review.compare(history, aid, sample)

    def test_completed_restore_removes_archive_evidence(self):
        history, aid, sample = synthetic()
        old = history["approvals"][aid]
        entry = history["manifest"]["entries"][0]
        archived = {"entry": entry, "state": "archived", **sample["entries"][0],
                    "retained": sample["retainedBaseline"][0]}
        receipt = copy.deepcopy(old)
        receipt.update(operation="restore", entries=[archived, old["entries"][1]],
                       counts={"archived": 1, "pending": 1}, approvalDigest="")
        rid = receipt["approvalDigest"] = gj.approval_digest(receipt)
        proof = {"schemaVersion": 1, "approvalDigest": rid, "issuerStateDigest": receipt["issuerStateDigest"],
                 "manifestDigest": receipt["manifestDigest"], "operation": "restore", "receiptDigest": gj.digest(receipt, gj.RECEIPT)}
        intent = {"schemaVersion": 2, "time": "2026-01-01T00:02:00Z", "approval": rid,
                  "operation": "restore", "phase": "intent", "result": archived}
        pending = copy.deepcopy(old["entries"][0])
        done = {**intent, "time": "2026-01-01T00:02:01Z", "phase": "result", "result": pending}
        line = gj.encode(done, gj.JOURNAL)
        mirror = gj.encode(intent, gj.JOURNAL) + b"\n" + line + b"\n"
        index = {"schemaVersion": 2, "index": 0, "operation": "restore", "identity": "id-0", "bytes": 3,
                 "sha256": "a" * 64, "resultDigest": hashlib.sha256(line).hexdigest()}
        history["journal"] += mirror
        history["mirrors"][rid] = mirror
        history["approvals"][rid] = receipt
        history["proofs"][rid] = proof
        history["indexes"][rid] = gj.encode(index, gj.SUCCESS) + b"\n"
        history["issued"][rid] = receipt
        history["consumed"][rid] = receipt
        sample["entries"][0] = {"source": pending["source"], "destination": pending["destination"]}
        result = recovery_review.compare(history, aid, sample)
        self.assertEqual(result["matching_mappings"], [])
        self.assertEqual(result["pending_count"], 2)
        sample["entries"][0] = {"source": archived["source"], "destination": archived["destination"]}
        with self.assertRaises(ValueError):
            recovery_review.compare(history, aid, sample)

    def test_cli_comparison_is_explicit_and_read_only(self):
        history, aid, sample = synthetic()
        data = {"m": json.dumps(history["manifest"]).encode(), "saved": json.dumps(history["saved_manifest"]).encode(),
                "original": history["original"], "map": json.dumps(history["restore_map"]).encode(),
                "journal": history["journal"], "mirror": history["mirrors"][aid],
                "approval": json.dumps(history["approvals"][aid]).encode(), "proof": json.dumps(history["proofs"][aid]).encode(),
                "issued": json.dumps(history["issued"][aid]).encode(), "consumed": json.dumps(history["consumed"][aid]).encode(),
                "index": history["indexes"][aid], "sample": json.dumps(sample).encode()}
        args = ["--manifest", "m", "--saved-manifest", "saved", "--original", "original", "--restore-map", "map",
                "--verified-history", "--state-root", "F:\\state", "--journal", "journal",
                "--mirror", aid + "=mirror", "--approval", aid + "=approval", "--proof", aid + "=proof",
                "--issued", aid + "=issued", "--consumed", aid + "=consumed", "--index", aid + "=index",
                "--recovery-observations", "sample", "--recovery-baseline-approval", aid]
        out = io.StringIO()
        with patch.object(formal_cli, "safe_read", side_effect=data.__getitem__), redirect_stdout(out):
            self.assertEqual(formal_cli.main(args), 0)
        self.assertEqual(len(json.loads(out.getvalue())["recovery_comparison"]["matching_mappings"]), 1)
        out = io.StringIO()
        with patch.object(formal_cli, "safe_read", side_effect=data.__getitem__), redirect_stdout(out):
            self.assertEqual(formal_cli.main(args + ["--successor", "ignored"]), 2)
        self.assertNotIn("recovery_comparison", json.loads(out.getvalue()))


if __name__ == "__main__":
    unittest.main()
