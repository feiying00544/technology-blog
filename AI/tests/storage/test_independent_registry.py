"""Pure conflict-index tests using synthetic Windows paths."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.storage.independent_registry import conflicts, index_manifest


def manifest(source=r"F:\build", destination=r"F:\archive", src="cache/a", dst="cache/a"):
    return {"schemaVersion": 1, "profileId": "x", "batchId": "y", "batchMode": "archive",
            "sourceRoot": {"canonicalPath": source, "volumeId": "windows-volume-12345678"},
            "destinationRoot": {"canonicalPath": destination, "volumeId": "windows-volume-12345678"},
            "entries": [{"sourceRelativePath": src, "destinationRelativePath": dst, "bytes": 3}]}


class IndexTests(unittest.TestCase):
    def test_exact_mapping_conflicts_case_insensitively(self):
        self.assertTrue(conflicts(index_manifest(manifest()), index_manifest(manifest(src="CACHE/A"))))
        self.assertFalse(conflicts(index_manifest(manifest()), index_manifest(manifest(src="cache/b", dst="cache/b"))))

    def test_retained_ancestor_conflicts_both_directions(self):
        protected = manifest(src="other/a", dst="other/a")
        protected["retainedPaths"] = ["cache"]
        a, b = index_manifest(manifest()), index_manifest(protected)
        self.assertTrue(conflicts(a, b))
        self.assertTrue(conflicts(b, a))

    def test_invalid_or_overlapping_manifests_refuse(self):
        original = manifest()
        cases = []
        duplicate = deepcopy(original)
        duplicate["entries"].append(deepcopy(duplicate["entries"][0]))
        cases.append(duplicate)
        traversal = deepcopy(original)
        traversal["entries"][0]["sourceRelativePath"] = "../escape"
        cases.append(traversal)
        overlap = manifest(source=r"F:\same", destination=r"F:\same")
        overlap["destinationRoot"]["volumeId"] = "windows-volume-87654321"
        cases.append(overlap)
        retained = deepcopy(original)
        retained["retainedPaths"] = ["cache"]
        cases.append(retained)
        bad_volume = deepcopy(original)
        bad_volume["sourceRoot"]["volumeId"] = ""
        cases.append(bad_volume)
        for value in cases:
            with self.subTest(value=value), self.assertRaises(ValueError):
                index_manifest(value)


if __name__ == "__main__":
    unittest.main()
