"""Synthetic tests for review-only Python formal protocol primitives."""
import copy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from AI.tools.storage import formal_engine


def fixture():
    volume = "windows-volume-1234abcd"
    return {"protocol": formal_engine.PROTOCOL, "schemaVersion": 1,
            "profileId": "test", "batchId": "batch", "batchMode": "archive",
            "sourceManifest": {"format": "python-formal-selection-v1", "sha256": "a" * 64},
            "sourceRoot": {"canonicalPath": "F:\\source", "volumeId": volume,
                           "fileId": volume + ":0000000000000001"},
            "destinationRoot": {"canonicalPath": "F:\\archive", "volumeId": volume,
                                "fileId": volume + ":0000000000000002"},
            "entries": [{"sourceRelativePath": "files/a.txt", "destinationRelativePath": "saved/a.txt",
                         "bytes": 3, "bytesKnown": True, "sha256": "b" * 64,
                         "state": "pending", "inputIndex": 1, "identicalRetainedPath": "keeper/a.txt"}],
            "retainedPaths": ["keep"]}


def observations(source="file", destination="missing", keeper="file"):
    def record(kind):
        return {"kind": kind, "bytes": 3, "sha256": "b" * 64} if kind == "file" else {"kind": kind}
    return [{"source": record(source), "destination": record(destination), "retained": record(keeper)}]


class FormalEngineTest(unittest.TestCase):
    def test_preview_is_review_only_and_digest_changes_with_observations(self):
        manifest = fixture()
        first = formal_engine.plan(manifest, observations(), "archive")
        second = formal_engine.plan(manifest, observations("missing", "file"), "archive")
        self.assertEqual(first["counts"], {"pending": 1})
        self.assertTrue(first["allObservedInExpectedState"])
        self.assertEqual(second["counts"], {"archived": 1})
        self.assertNotEqual(first["previewDigest"], second["previewDigest"])
        self.assertEqual(first["authorization"], "none")
        self.assertFalse(first["canExecute"])
        restored = formal_engine.plan(manifest, observations("missing", "file"), "restore")
        self.assertTrue(restored["allObservedInExpectedState"])
        self.assertFalse(restored["canExecute"])

    def test_missing_keeper_and_partial_observations_fail_closed(self):
        result = formal_engine.reconcile(fixture(), observations(keeper="missing"))
        self.assertEqual(result["counts"], {"keeper_conflict": 1})
        self.assertFalse(result["canExecute"])
        with self.assertRaises(ValueError):
            formal_engine.reconcile(fixture(), [])

    def test_requires_new_protocol_and_distinct_same_volume_roots(self):
        for change in (lambda m: m.pop("protocol"),
                       lambda m: m["sourceManifest"].update(format="go-tool-legacy-json-v1"),
                       lambda m: m["destinationRoot"].update(volumeId="windows-volume-00000000"),
                       lambda m: m["destinationRoot"].update(canonicalPath="F:\\source\\archive")):
            manifest = fixture()
            change(manifest)
            with self.assertRaises(ValueError):
                formal_engine.normalize_manifest(manifest)

    def test_candidate_ancestor_and_retained_descendant_are_rejected(self):
        manifest = fixture()
        manifest["entries"][0]["sourceRelativePath"] = "tree"
        manifest["retainedPaths"] = ["tree/child"]
        with self.assertRaises(ValueError):
            formal_engine.normalize_manifest(manifest)
        manifest = fixture()
        original = manifest["entries"][0]
        original["sourceRelativePath"] = "tree"
        extra = copy.deepcopy(original)
        extra.update(sourceRelativePath="tree/child", destinationRelativePath="saved/b.txt", inputIndex=2)
        manifest["entries"].append(extra)
        with self.assertRaises(ValueError):
            formal_engine.normalize_manifest(manifest)

    def test_copy_and_content_binding(self):
        manifest = fixture()
        normalized = formal_engine.normalize_manifest(manifest)
        normalized["entries"][0]["bytes"] = 4
        self.assertEqual(manifest["entries"][0]["bytes"], 3)
        first = formal_engine.plan(manifest, observations(), "archive")
        manifest["entries"][0]["sha256"] = "c" * 64
        second = formal_engine.plan(manifest, observations(), "archive")
        self.assertNotEqual(first["manifestDigest"], second["manifestDigest"])
        self.assertNotEqual(second["counts"], {"pending": 1})


if __name__ == "__main__":
    unittest.main()
