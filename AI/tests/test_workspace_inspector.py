import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "tools" / "workspace_inspector.py"


class WorkspaceInspectorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.repo = self.base / "repo with 空格"
        self.repo.mkdir()
        self.env = os.environ.copy()
        self.env.update({"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
                         "GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.invalid",
                         "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "test@example.invalid"})
        self.git("init", "-q")
        self.contents = {"plain.txt": b"base\n", "预 览.txt": b"base\n", "delete.txt": b"base\n",
                         "rename.txt": b"rename content\n", "staged.txt": b"base\n"}
        entries = []
        for name, data in self.contents.items():
            oid = self.git("hash-object", "-w", "--stdin", data=data).strip()
            entries.append(b"100644 blob " + oid + b"\t" + name.encode("utf-8") + b"\0")
        tree = self.git("mktree", "-z", data=b"".join(entries)).strip()
        commit = self.git("commit-tree", tree.decode(), data=b"synthetic fixture\n").strip()
        self.git("update-ref", "HEAD", commit.decode())
        self.git("read-tree", "HEAD")
        for name, data in self.contents.items():
            (self.repo / name).write_bytes(data)

    def git(self, *args, data=None):
        return subprocess.run(["git", "-C", str(self.repo), *args], input=data, env=self.env,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True).stdout

    def cli(self, *args):
        result = subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], env=self.env,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
        return result.returncode, json.loads(result.stdout.decode("utf-8"))

    def stage_content(self, name, data):
        oid = self.git("hash-object", "-w", "--stdin", data=data).decode().strip()
        self.git("update-index", "--add", "--cacheinfo", f"100644,{oid},{name}")
        (self.repo / name).write_bytes(data)

    def test_snapshot_comparison_and_staging_guard(self):
        self.stage_content("staged.txt", b"already staged\n")
        (self.repo / "plain.txt").write_bytes(b"pre-existing\n")
        (self.repo / "existing.txt").write_bytes(b"untracked\n")
        baseline = self.base / "snapshot.json"
        rc, first = self.cli("snapshot", "--repo", self.repo, "--output", baseline)
        self.assertEqual(rc, 0)
        self.assertEqual(first["staged_paths"], ["staged.txt"])
        self.assertEqual(json.loads(baseline.read_text(encoding="utf-8")), first)
        (self.repo / "plain.txt").write_bytes(b"changed again\n")
        (self.repo / "预 览.txt").write_bytes(b"new change\n")
        (self.repo / "delete.txt").unlink()
        self.stage_content("staged.txt", b"staged changed\n")
        rc, result = self.cli("compare", "--repo", self.repo, "--baseline", baseline)
        self.assertEqual(rc, 0)
        self.assertEqual(result["files"]["plain.txt"]["attribution"], "mixed")
        self.assertEqual(result["files"]["existing.txt"]["attribution"], "pre_existing")
        self.assertEqual(result["files"]["预 览.txt"]["attribution"], "new_since_baseline")
        self.assertEqual(result["files"]["delete.txt"]["current"]["status"]["worktree"], "D")
        self.assertTrue(result["index_changed"])
        self.assertTrue(result["staging_review_required"])
        self.assertTrue(result["files"]["staged.txt"]["index_changed"])
        self.assertNotIn("changed again", json.dumps(result))

    def test_rename_selected_paths_and_output_safety(self):
        baseline = self.base / "baseline.json"
        self.assertEqual(self.cli("snapshot", "--repo", self.repo, "--output", baseline)[0], 0)
        (self.repo / "rename.txt").rename(self.repo / "renamed 中文.txt")
        self.git("update-index", "--remove", "rename.txt")
        self.stage_content("renamed 中文.txt", self.contents["rename.txt"])
        paths = self.base / "paths.json"
        paths.write_text(json.dumps(["renamed 中文.txt"], ensure_ascii=False), encoding="utf-8")
        rc, result = self.cli("compare", "--repo", self.repo, "--baseline", baseline, "--paths-file", paths)
        self.assertEqual(rc, 0)
        self.assertEqual(result["files"]["renamed 中文.txt"]["current"]["status"]["original_path"], "rename.txt")
        self.assertTrue(result["staging_review_required"])
        rc, _ = self.cli("snapshot", "--repo", self.repo, "--output", baseline)
        self.assertNotEqual(rc, 0)
        self.assertEqual(json.loads(baseline.read_text(encoding="utf-8"))["type"], "workspace_snapshot")

    def test_in_repo_artifact_and_incomplete_coverage(self):
        artifact = self.repo / "baseline.json"
        self.assertEqual(self.cli("snapshot", "--repo", self.repo, "--path", "plain.txt", "--output", artifact)[0], 0)
        (self.repo / "预 览.txt").write_bytes(b"different\n")
        rc, result = self.cli("compare", "--repo", self.repo, "--baseline", artifact, "--path", "预 览.txt")
        self.assertEqual(rc, 3)
        self.assertEqual(result["files"]["预 览.txt"]["attribution"], "undetermined")
        full = self.repo / "full.json"
        self.assertEqual(self.cli("snapshot", "--repo", self.repo, "--output", full)[0], 0)
        rc, result = self.cli("compare", "--repo", self.repo, "--baseline", full)
        self.assertEqual(rc, 0)
        self.assertIn("full.json", result["ignored_generated_paths"])

    def test_rejects_wrong_root_empty_repo_and_unsafe_paths(self):
        subdir = self.repo / "subdir"
        subdir.mkdir()
        self.assertNotEqual(self.cli("snapshot", "--repo", subdir)[0], 0)
        self.assertNotEqual(self.cli("snapshot", "--repo", self.repo, "--path", "../outside")[0], 0)
        empty = self.base / "empty"
        empty.mkdir()
        subprocess.run(["git", "init", "-q", str(empty)], env=self.env, check=True)
        self.assertNotEqual(self.cli("snapshot", "--repo", empty)[0], 0)

    def test_clean_files_are_not_hashed_unless_selected(self):
        baseline = self.base / "select.json"
        rc, result = self.cli("snapshot", "--repo", self.repo, "--output", baseline)
        self.assertEqual(rc, 0)
        self.assertEqual(result["files"]["plain.txt"]["worktree"]["kind"], "uninspected")
        rc, selected = self.cli("snapshot", "--repo", self.repo, "--path", "plain.txt")
        self.assertEqual(rc, 0)
        self.assertEqual(selected["files"]["plain.txt"]["worktree"]["kind"], "blob")
        rc, comparison = self.cli("compare", "--repo", self.repo, "--baseline", baseline, "--path", "plain.txt")
        self.assertEqual(rc, 0)
        self.assertEqual(comparison["files"], {})
        rc, missing = self.cli("snapshot", "--repo", self.repo, "--path", "missing.txt")
        self.assertEqual(rc, 3)
        self.assertEqual(missing["unmatched_selections"], ["missing.txt"])

    def test_directory_junction_cannot_expose_file_outside_repo(self):
        outside = self.base / "outside"
        outside.mkdir()
        (outside / "secret.txt").write_bytes(b"synthetic outside content")
        oid = self.git("hash-object", "-w", "--stdin", data=b"tracked content").decode().strip()
        self.git("update-index", "--add", "--cacheinfo", f"100644,{oid},nested/secret.txt")
        tree = self.git("write-tree").decode().strip()
        commit = self.git("commit-tree", tree, data=b"new synthetic fixture\n").decode().strip()
        self.git("update-ref", "HEAD", commit)
        self.git("read-tree", "HEAD")
        link = self.repo / "nested"
        try:
            try:
                os.symlink(outside, link, target_is_directory=True)
            except OSError:
                if os.name != "nt":
                    raise
                import _winapi
                _winapi.CreateJunction(str(outside), str(link))
        except OSError:
            self.skipTest("This environment does not permit directory links")
        try:
            rc, result = self.cli("snapshot", "--repo", self.repo, "--path", "nested/secret.txt")
            self.assertEqual(rc, 0)
            self.assertIsNone(result["files"]["nested/secret.txt"]["worktree"])
        finally:
            if os.name == "nt":
                os.rmdir(link)
            else:
                link.unlink()


if __name__ == "__main__":
    unittest.main()
