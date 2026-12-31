"""Synthetic, in-memory checks for formal historical review primitives."""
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

from AI.tools.storage import formal_review as review
from AI.tools.storage import formal_cli


def fixture():
    text = "a,b\n"
    entry = {"sourceRelativePath": "dir/a.txt", "destinationRelativePath": "saved/a.txt",
             "bytes": 3, "bytesKnown": True, "sha256": "a" * 64, "state": "pending", "inputIndex": 0}
    manifest = {"schemaVersion": 1, "profileId": "p", "batchId": "b", "batchMode": "archive",
                "sourceManifest": {"format": "workspace-archive-csv-v1", "originalText": text,
                                   "sha256": hashlib.sha256(text.encode()).hexdigest()},
                "sourceRoot": {"canonicalPath": "F:\\source", "volumeId": "vol"},
                "destinationRoot": {"canonicalPath": "F:\\archive", "volumeId": "vol"}, "entries": [entry]}
    return manifest


def encoded(obj):
    return json.dumps(obj, separators=(",", ":")).encode() + b"\n"


class FormalReviewTest(unittest.TestCase):
    def test_sidecar_requires_original_and_full_restore_map(self):
        m = fixture()
        self.assertFalse(review.review_sidecar(m, copy.deepcopy(m), b"a,b\n", copy.deepcopy(m["entries"]))["journal_validated"])
        with self.assertRaises(ValueError):
            review.review_sidecar(m, m, b"changed", m["entries"])
        with self.assertRaises(ValueError):
            review.review_sidecar(m, m, b"a,b\n", [])

    def test_unsafe_duplicate_and_keeper_rejected(self):
        for mutate in (lambda m: m["entries"][0].update(sourceRelativePath="../escape"),
                       lambda m: m["entries"][0].update(destinationRelativePath="CON.txt"),
                       lambda m: m["entries"].append(copy.deepcopy(m["entries"][0])),
                       lambda m: m.update(retainedPaths=["dir"])):
            m = fixture(); mutate(m)
            with self.assertRaises(ValueError):
                review.validate_manifest(m)

    def test_preview_never_authorizes(self):
        m = fixture()
        obs = [{"source": {"kind": "missing"}, "destination": {"kind": "file", "bytes": 3, "sha256": "a" * 64}}]
        result = review.restore_preview(m, obs)
        self.assertEqual(result["counts"], {"archived": 1})
        self.assertFalse(result["canExecute"])
        self.assertEqual(result["actions"][0]["to"], "F:\\source\\dir\\a.txt")
        obs[0]["source"] = {"kind": "file"}
        self.assertEqual(review.reconcile(m, obs)["counts"], {"both_present": 1})

    def test_journal_mirror_and_index_are_structural_only(self):
        m = fixture(); entry = m["entries"][0]; aid = "b" * 64
        before = {"kind": "file", "identity": "file-id", "bytes": 3, "sha256": "a" * 64}
        missing = {"kind": "missing"}
        prior = {"entry": entry, "state": "pending", "source": before, "destination": missing}
        after = {"entry": entry, "state": "archived", "source": missing, "destination": before}
        intent = {"schemaVersion": 2, "time": "2026-01-01T00:00:00Z", "approval": aid, "operation": "archive", "phase": "intent", "result": prior}
        done = {**intent, "phase": "result", "result": after}
        journal = encoded(intent) + encoded(done)
        receipt = {"schemaVersion": 2, "approvalDigest": aid, "operation": "archive", "profileId": "p", "batchId": "b", "canExecute": True, "entries": [prior]}
        success = {"schemaVersion": 2, "index": 0, "operation": "archive", "identity": "file-id", "bytes": 3,
                   "sha256": "a" * 64, "resultDigest": hashlib.sha256(encoded(done)[:-1]).hexdigest()}
        args = (m, journal, {aid: journal}, {aid: receipt}, {aid: encoded(success)})
        result = review.review_journal_structure(*args)
        self.assertEqual(result["success_records"], 1)
        self.assertFalse(result["approval_integrity_validated"])
        self.assertFalse(result["canExecute"])
        with self.assertRaises(ValueError):
            review.review_journal_structure(m, journal, {aid: b"bad"}, {aid: receipt}, {aid: encoded(success)})
        with self.assertRaises(ValueError):
            review.review_journal_structure(m, journal, {aid: journal}, {aid: receipt}, {})
        result = review.review_journal_structure(m, encoded(intent), {aid: encoded(intent)}, {aid: receipt}, {})
        self.assertEqual(result["status"], "interrupted")

    def test_successor_chain_and_interruption(self):
        closure, aid = "c" * 64, "d" * 64
        begin = {"version": 1, "sequence": 0, "previous": closure, "kind": "begin", "approval": aid}
        first = encoded(begin)
        done = {"version": 1, "sequence": 1, "previous": hashlib.sha256(first[:-1]).hexdigest(),
                "kind": "complete", "approval": aid, "finalDigest": "e" * 64}
        journal = first + encoded(done)
        result = review.review_successor_structure(closure, journal, {aid: journal})
        self.assertEqual(result["events"], 2)
        self.assertFalse(result["closure_validated"])
        self.assertEqual(review.review_successor_structure(closure, first, {aid: first})["status"], "interrupted")
        with self.assertRaises(ValueError):
            review.review_successor_structure(closure, journal, {aid: first})

    def test_cli_uses_only_explicit_members_and_never_authorizes(self):
        m = fixture()
        data = {"manifest": json.dumps(m).encode(), "saved": json.dumps(m).encode(),
                "original": b"a,b\n", "map": json.dumps(m["entries"]).encode()}
        output = io.StringIO()
        with patch.object(formal_cli, "safe_read", side_effect=data.__getitem__), redirect_stdout(output):
            status = formal_cli.main(["--manifest", "manifest", "--saved-manifest", "saved",
                                      "--original", "original", "--restore-map", "map"])
        self.assertEqual(status, 0)
        self.assertFalse(json.loads(output.getvalue())["canExecute"])
        output = io.StringIO()
        with patch.object(formal_cli, "safe_read", side_effect=data.__getitem__), redirect_stdout(output):
            status = formal_cli.main(["--manifest", "manifest", "--saved-manifest", "saved",
                                      "--original", "original", "--restore-map", "map", "--approval", "broken"])
        self.assertEqual(status, 2)


if __name__ == "__main__":
    unittest.main()
