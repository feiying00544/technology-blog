"""Synthetic backend tests for the guarded traversal."""
import ntpath
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from storage import ordinary_scan
from storage.project_policy import session_scope


class FakeHandles:
    def __init__(self, scope):
        self.root = scope.archived
        self.opened = []
        self.closed = []
        self.nodes = {
            self.root: (1, 11, 0, 16, 1, 1, "a" * 64),
            ntpath.join(self.root, "d"): (1, 12, 0, 16, 2, 2, "a" * 64),
            ntpath.join(self.root, "d", "f"): (1, 13, 3, 0, 3, 3, "a" * 64),
        }

    def open(self, path, **kwargs):
        self.opened.append(path)
        return path

    def ancestor_identity(self, handle):
        return (1, len(handle))

    def inspect(self, handle, *, directory):
        return self.nodes[handle]

    def close(self, handle):
        self.closed.append(handle)


class ScanTests(unittest.TestCase):
    def setUp(self):
        self.scope = session_scope(r"F:\code\go-tool", "verify", "session-a")
        self.api = FakeHandles(self.scope)
        self.directories = {self.scope.archived: [("d", True)],
                            ntpath.join(self.scope.archived, "d"): [("f", False)]}

    def test_snapshot_and_handle_close(self):
        with mock.patch.object(ordinary_scan, "_entries", side_effect=lambda p: iter(self.directories[p])):
            entries, ancestors, summary = ordinary_scan.scan_tree(self.scope, self.api)
        self.assertEqual(len(entries), 3)
        self.assertTrue(ancestors)
        self.assertEqual((summary["files"], summary["dirs"], summary["logical_bytes"]), (1, 2, 3))
        self.assertCountEqual(self.api.opened, self.api.closed)

    def test_error_closes_all_handles(self):
        with mock.patch.object(ordinary_scan, "_entries", side_effect=ValueError("changed")):
            with self.assertRaises(ValueError):
                ordinary_scan.scan_tree(self.scope, self.api)
        self.assertCountEqual(self.api.opened, self.api.closed)


if __name__ == "__main__":
    unittest.main()
