"""In-memory regression tests for storage inspector safety gates."""

import importlib.util
import os
import stat
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS))
spec = importlib.util.spec_from_file_location("storage_inspector_isolated", TOOLS / "storage_inspector.py")
inspector = importlib.util.module_from_spec(spec)
spec.loader.exec_module(inspector)


class Entry:
    def __init__(self, path, fail=False):
        self.path = str(path)
        self.name = path.name
        self.fail = fail

    def is_dir(self, follow_symlinks=False):
        if self.fail:
            raise PermissionError("synthetic denied")
        return False

    def is_file(self, follow_symlinks=False):
        return True


class Entries:
    def __init__(self, entries):
        self.entries = entries

    def __enter__(self):
        return iter(self.entries)

    def __exit__(self, *args):
        return False


class IsolatedRegression(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "Windows reparse attributes")
    def test_windows_reparse_missing_and_permission(self):
        path = Path("synthetic")
        with patch.object(inspector.asset, "is_link", return_value=False):
            with patch.object(Path, "lstat", return_value=SimpleNamespace(st_file_attributes=0x400)):
                self.assertTrue(inspector.is_link(path))
            with patch.object(Path, "lstat", side_effect=FileNotFoundError):
                self.assertFalse(inspector.is_link(path))
            with patch.object(Path, "lstat", side_effect=PermissionError):
                with self.assertRaises(PermissionError):
                    inspector.is_link(path)

    def test_entry_failure_does_not_hide_sibling_and_blocks_candidates(self):
        root = Path("synthetic-root")
        entries = [Entry(root / "a-denied", True), Entry(root / "b-visible")]
        st = SimpleNamespace(st_dev=1, st_ino=2, st_size=4, st_mtime_ns=5, st_nlink=1, st_mode=stat.S_IFREG)
        with patch.object(inspector.asset, "is_link", return_value=False), \
             patch.object(Path, "resolve", lambda self, strict=False: self), \
             patch.object(Path, "lstat", return_value=st), \
             patch.object(Path, "stat", return_value=st), \
             patch.object(inspector.os, "scandir", return_value=Entries(entries)):
            result = inspector.review(root, [], True, {"protect": [], "exclude": []}, [], {}, set())
        self.assertEqual([row["path"] for row in result["files"]], ["b-visible"])
        self.assertEqual(result["errors"][0]["path"], "a-denied")
        self.assertIn("scan_errors", result["candidate_blockers"])
        self.assertIn("unlisted_files", result["candidate_blockers"])
        self.assertEqual(result["review_candidates"], [])
        self.assertEqual(result["status"], "incomplete")


if __name__ == "__main__":
    unittest.main()
