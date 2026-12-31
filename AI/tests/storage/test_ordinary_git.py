"""Synthetic Git index change and tracked-content checks."""
from pathlib import Path
import stat
import sys
from types import SimpleNamespace
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from storage import ordinary_git
from storage.project_policy import session_scope


class GitGuardTests(unittest.TestCase):
    def setUp(self):
        self.scope = session_scope(r"F:\code\go-tool", "verify", "session-a")
        self.info = SimpleNamespace(st_mode=stat.S_IFDIR, st_file_attributes=0)

    def test_tracks_index_changes(self):
        responses = [SimpleNamespace(stdout=b"F:/code/go-tool\n"), SimpleNamespace(stdout=b".git/index\n"),
                     SimpleNamespace(stdout=b"")]
        with mock.patch.dict(ordinary_git.os.environ, {}, clear=True), \
             mock.patch.object(ordinary_git.os, "lstat", return_value=self.info), \
             mock.patch.object(ordinary_git, "_index_identity", side_effect=[(1, 2), (1, 2), (1, 3)]), \
             mock.patch.object(ordinary_git, "_parents_snapshot", return_value=()), \
             mock.patch.object(ordinary_git.subprocess, "run", side_effect=responses):
            guard = ordinary_git.GitIndexGuard(self.scope)
            with self.assertRaises(ValueError):
                guard.check()

    def test_rejects_tracked_content(self):
        responses = [SimpleNamespace(stdout=b"F:/code/go-tool\n"), SimpleNamespace(stdout=b".git/index\n"),
                     SimpleNamespace(stdout=b"file\0")]
        with mock.patch.dict(ordinary_git.os.environ, {}, clear=True), \
             mock.patch.object(ordinary_git.os, "lstat", return_value=self.info), \
             mock.patch.object(ordinary_git, "_index_identity", return_value=(1, 2)), \
             mock.patch.object(ordinary_git.subprocess, "run", side_effect=responses):
            with self.assertRaises(ValueError):
                ordinary_git.GitIndexGuard(self.scope)

    def test_segment_pins_handle_and_rejects_changed_index(self):
        api = mock.Mock()
        api.file_identity.return_value = (1, 2)
        api.ancestor_identity.return_value = (1, 10)
        guard = ordinary_git.GitIndexGuard.__new__(ordinary_git.GitIndexGuard)
        guard.api, guard.path, guard.identity = api, r"F:\code\go-tool\.git\index", (1, 2, 3)
        guard.parents = (("parent", (9, 10)),)
        with mock.patch.object(ordinary_git, "_directory_identity", return_value=(9, 10)), \
             mock.patch.object(ordinary_git, "path_is_absent", return_value=True), \
             mock.patch.object(ordinary_git, "_index_identity", side_effect=[(1, 2, 3), (1, 2, 4)]):
            with self.assertRaises(ValueError):
                with guard.segment():
                    pass
        api.open_index_readonly.assert_called_once_with(guard.path)
        self.assertEqual(api.close.call_count, 2)

    def test_existing_index_lock_blocks_before_open(self):
        guard = ordinary_git.GitIndexGuard.__new__(ordinary_git.GitIndexGuard)
        guard.api, guard.path, guard.identity = mock.Mock(), r"F:\code\go-tool\.git\index", (1, 2, 3)
        guard.api.ancestor_identity.return_value = (1, 10)
        guard.parents = (("parent", (9, 10)),)
        with mock.patch.object(ordinary_git, "_directory_identity", return_value=(9, 10)), \
             mock.patch.object(ordinary_git, "path_is_absent", return_value=False):
            with self.assertRaises(ValueError):
                with guard.segment():
                    self.fail("busy index must not be entered")
        guard.api.open_index_readonly.assert_not_called()


if __name__ == "__main__":
    unittest.main()
