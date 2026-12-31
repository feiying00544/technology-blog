"""Pure-memory snapshot binding tests."""
from dataclasses import replace
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from storage.ordinary_snapshot import Entry, summarize
from storage.project_policy import session_scope


def entry(path, directory, identity, size=0):
    return Entry(path, directory, 1, identity, size, 0, 10, 11, "a" * 64)


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        self.scope = session_scope(r"F:\code\go-tool", "verify", "session-a")
        self.items = [entry("", True, 1), entry("dir", True, 2), entry(r"dir\file", False, 3, 12)]

    def test_order_independent_and_metadata_bound(self):
        result = summarize(self.scope, self.items)
        self.assertEqual((result["files"], result["dirs"], result["logical_bytes"]), (1, 2, 12))
        self.assertEqual(result, summarize(self.scope, reversed(self.items)))
        changed = self.items[:2] + [replace(self.items[2], change_time=12)]
        self.assertNotEqual(result["selection_sha256"], summarize(self.scope, changed)["selection_sha256"])

    def test_rejects_collisions_and_missing_parent(self):
        bad = (
            self.items + [entry(r"DIR\FILE", False, 4)],
            self.items + [entry("other", False, 3)],
            [self.items[0], self.items[2]],
            [self.items[0], entry(r"..\file", False, 4)],
            self.items[:2] + [replace(self.items[2], volume=2)],
        )
        for records in bad:
            with self.subTest(records=records), self.assertRaises(ValueError):
                summarize(self.scope, records)


if __name__ == "__main__":
    unittest.main()
