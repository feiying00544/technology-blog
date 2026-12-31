"""Check the disposable task contract without opening historical or user payloads."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

AI = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(AI / "tools"))
import archive_task as tasks


class TaskArchiveTests(unittest.TestCase):
    def test_rejects_free_paths_and_reserved_inputs(self):
        root = Path("go-tool")
        for task in ("../session-x", "session-..", "session-a/b", "session-z:", "test-runs",
                     "workspace-archive", "archived-session-old", "session-x."):
            with self.subTest(task=task), self.assertRaises(ValueError):
                tasks.endpoints(root, "output", task)
        with self.assertRaises(ValueError):
            tasks.endpoints(Path("mini-game"), "output", "session-x")
        with self.assertRaises(ValueError):
            tasks.endpoints(Path("other"), "verify", "session-x")
        src, dst = tasks.endpoints(Path("mini-game"), "resource/verify", "session-a1")
        self.assertEqual(src.parent, dst.parent)
        self.assertEqual(dst.name, "archived-session-a1")

    @unittest.skipUnless(os.name == "nt", "requires Windows non-replacing rename")
    def test_idle_task_and_conflicts(self):
        # Isolate the filesystem exercise from the real project and index.
        with tempfile.TemporaryDirectory(dir=AI / "tests") as sandbox:
            root = Path(sandbox) / "education_project"
            src, dst = tasks.endpoints(root, "verify", "session-case")
            src.mkdir(parents=True)
            (root / ".git").mkdir()
            with patch.object(tasks, "check_git") as git:
                self.assertEqual(tasks.retire(root, "verify", src.name), "archived")
                self.assertFalse(src.exists())
                self.assertTrue(dst.is_dir())
                self.assertEqual(tasks.retire(root, "verify", src.name),
                                 "source_absent_destination_present")
                src.mkdir()
                with self.assertRaisesRegex(ValueError, "occupied"):
                    tasks.retire(root, "verify", src.name)
                self.assertTrue(src.is_dir())
                guard, _ = tasks.endpoints(root, "verify", "session-guard")
                guard.mkdir()
                (guard / "marker.dpapi").touch()
                with self.assertRaisesRegex(ValueError, "protected"):
                    tasks.retire(root, "verify", guard.name)
                git.assert_called_once()

    @unittest.skipUnless((AI.parent / ".git").is_dir(), "requires the source checkout")
    def test_live_read_only_git_guard(self):
        root = AI.parent
        base = AI / ".local" / "test-temp"
        tasks.check_git(root, base / "active", base / "archived")
        with self.assertRaisesRegex(ValueError, "tracked"):
            tasks.check_git(root, AI / "AGENTS.md", base / "archived")


if __name__ == "__main__":
    unittest.main()
