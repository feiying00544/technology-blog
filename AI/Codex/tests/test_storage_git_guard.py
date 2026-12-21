"""Pure-memory tests for conservative inventory Git protection."""
import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("storage_git_guard", Path(__file__).parents[1] / "tools" / "storage_git_guard.py")
g = importlib.util.module_from_spec(spec)
spec.loader.exec_module(g)


def row(path, kind="file"):
    return {"root_id": "r", "path": path, "kind": kind}


class GuardTests(unittest.TestCase):
    def setUp(self):
        self.source = {"root_id": "r", "path": str(Path.cwd()), "identity": [4, 7]}
        self.rows = [row("", "directory"), row(".git", "directory"), row("src/a.py"),
                     row("local.log"), row("ignored/build"), row("nested/.git", "file"), row("nested/asset")]

    def verified(self, worktrees=b""):
        snapshot = (b"src/a.py\0staged.txt\0", b"old.txt\0", worktrees)
        with patch.object(g, "_ordinary", side_effect=lambda p: Path(p)), patch.object(g, "_identity", return_value=(4, 7)), patch.object(g, "_git_snapshot", return_value=snapshot), patch.object(g, "_git", return_value=b"ignored/build\0"):
            return g.build_guard(self.source, self.rows, self.source["path"], ["other-session/active"])

    def test_unverified_keeps_explicit_and_nested_boundaries(self):
        guard = g.build_guard(self.source, self.rows, protected=["other-session/active"])
        for path in (".git/config", "nested/asset", "nested", "other-session", "other-session/active/file"):
            self.assertEqual(g.guard_row(row(path), guard)["guard_tier"], "D", path)
        self.assertEqual(g.guard_row(row("src/a.py"), guard)["git_state"], "unverified")
        self.assertEqual(g.guard_row(row("src/a.py"), guard)["guard_tier"], "")

    def test_head_index_untracked_and_ignored_are_protected(self):
        guard = self.verified()
        for path in ("src/a.py", "staged.txt", "old.txt", "src"):
            result = g.guard_row(row(path), guard)
            self.assertEqual((result["git_state"], result["guard_tier"]), ("tracked", "D"))
        result = g.guard_row(row("local.log"), guard)
        self.assertEqual((result["git_state"], result["guard_tier"]), ("untracked", "D"))
        result = g.guard_row(row("ignored/build"), guard)
        self.assertEqual((result["git_state"], result["guard_tier"]), ("ignored", ""))

    def test_registered_worktree_is_protected(self):
        child = str(Path(self.source["path"]) / "linked")
        guard = self.verified(("worktree " + child + "\0HEAD abc\0\0").encode())
        self.assertEqual(g.guard_row(row("linked/file"), guard)["guard_tier"], "D")
        self.assertEqual(g.guard_row(row("linked/file"), guard)["guard_reason"], "Git 边界或显式受保护路径")

    def test_unverified_mismatch_and_changes_fail_closed(self):
        snapshot = (b"", b"", b"")
        with patch.object(g, "_ordinary", side_effect=lambda p: Path(p)), patch.object(g, "_identity", return_value=(4, 7)), patch.object(g, "_git_snapshot", side_effect=[snapshot, (b"changed\0", b"", b"")]):
            guard = g.build_guard(self.source, self.rows, self.source["path"])
        self.assertEqual(g.guard_row(row("src/a.py"), guard)["guard_tier"], "E")
        self.assertEqual(g.guard_row(row("nested/asset"), guard)["guard_tier"], "D")
        with patch.object(g, "_ordinary", side_effect=lambda p: Path(p)), patch.object(g, "_identity", return_value=(9, 7)):
            guard = g.build_guard(self.source, self.rows, self.source["path"])
        self.assertEqual(g.guard_row(row("src/a.py"), guard)["guard_tier"], "E")

    def test_ignore_failure_blocks_and_keeps_explicit_protection(self):
        snapshot = (b"", b"", b"")
        with patch.object(g, "_ordinary", side_effect=lambda p: Path(p)), patch.object(g, "_identity", return_value=(4, 7)), patch.object(g, "_git_snapshot", return_value=snapshot), patch.object(g, "_git", side_effect=ValueError("failure")):
            guard = g.build_guard(self.source, self.rows, self.source["path"], ["other-session/active"])
        self.assertEqual(g.guard_row(row("ignored/build"), guard)["guard_tier"], "E")
        self.assertEqual(g.guard_row(row("other-session/active"), guard)["guard_tier"], "D")

    def test_untrusted_source_mismatch_is_not_inspected(self):
        with patch.object(g, "_ordinary") as ordinary:
            guard = g.build_guard(self.source, self.rows, str(Path(self.source["path"]).parent))
        ordinary.assert_not_called()
        self.assertEqual(g.guard_row(row("src/a.py"), guard)["guard_tier"], "E")

    def test_protected_paths_never_reach_ignore_and_external_worktree_not_read(self):
        source_path = Path(self.source["path"])
        external = source_path.parent / "external-worktree"
        internal = source_path / "linked"
        worktrees = ("worktree " + str(external) + "\0worktree " + str(internal) + "\0").encode()
        snapshot = (b"submodule\0", b"", worktrees)
        rows = self.rows + [row("linked/file"), row("submodule/file"), row("other-session/active/file")]
        with patch.object(g, "_ordinary", side_effect=lambda p: Path(p)) as ordinary, patch.object(g, "_identity", return_value=(4, 7)), patch.object(g, "_git_snapshot", return_value=snapshot), patch.object(g, "_git", return_value=b"") as git:
            guard = g.build_guard(self.source, rows, self.source["path"], ["other-session/active"])
        self.assertEqual(guard["state"], "verified")
        self.assertNotIn(str(external), [str(call.args[0]) for call in ordinary.call_args_list])
        payload = b"".join(call.kwargs["input_data"] for call in git.call_args_list)
        for path in (b"linked/file", b"submodule/file", b"other-session/active/file", b"nested/asset", b".git"):
            self.assertNotIn(path + b"\0", payload)
        self.assertIn(b"local.log\0", payload)
        self.assertEqual(g.guard_row(row("linked/file"), guard)["guard_tier"], "D")

    def test_invalid_paths_and_subdirectory_fail_closed(self):
        guard = g.build_guard(self.source, self.rows, protected=["../outside"])
        self.assertEqual(g.guard_row(row("src/a.py"), guard)["guard_tier"], "E")
        self.assertEqual(g.guard_row(row("../outside"), guard)["guard_tier"], "E")
        with patch.object(g, "_ordinary", side_effect=lambda p: Path(p)), patch.object(g, "_identity", return_value=(4, 7)):
            guard = g.build_guard(self.source, self.rows, str(Path(self.source["path"]).parent))
        self.assertEqual(g.guard_row(row("src/a.py"), guard)["guard_tier"], "E")


if __name__ == "__main__":
    unittest.main()
