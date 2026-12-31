"""Pure-memory checks for exact multi-batch selection."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from storage.ordinary_selection import select


class SelectionTests(unittest.TestCase):
    def setUp(self):
        self.root = r"F:\code\go-tool"
        self.sha = "a" * 64
        self.records = {"verify--session-a": {"state": "ready", "selection_sha256": self.sha,
                                                 "files": 2, "dirs": 1, "logical_bytes": 10}}

    def test_exact_selection(self):
        result = select(self.root, [("verify--session-a", self.sha)], self.records)
        self.assertEqual(result[0].scope.task, "session-a")
        self.assertEqual(result[0].logical_bytes, 10)

    def test_rejects_changed_duplicate_or_unready(self):
        cases = ([("verify--session-a", "b" * 64)],
                 [("verify--session-a", self.sha)] * 2,
                 [("output--session-other", self.sha)],
                 [("verify--session-a", self.sha.upper())])
        for requested in cases:
            with self.subTest(requested=requested), self.assertRaises(ValueError):
                select(self.root, requested, self.records)


if __name__ == "__main__":
    unittest.main()
