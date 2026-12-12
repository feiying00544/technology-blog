import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


TOOL = Path(__file__).resolve().parents[1] / "tools" / "storage_inspector.py"


class StorageInspectorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.root = self.base / "素材 空格"
        self.root.mkdir()
        (self.root / "旧版.png").write_bytes(b"same")
        (self.root / "正式.png").write_bytes(b"same")
        self.manifest = self.base / "manifest.json"
        self.rows = [{"path": "旧版.png", "asset_id": "a", "version": "1", "status": "superseded", "original": False},
                     {"path": "正式.png", "asset_id": "a", "version": "2", "status": "official"}]
        self.write_manifest()

    def write_manifest(self):
        self.manifest.write_text(json.dumps({"complete": True, "assets": self.rows}, ensure_ascii=False), encoding="utf-8")

    def cli(self, *args):
        result = subprocess.run([sys.executable, "-B", str(TOOL), str(self.root), *map(str, args)],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30, check=False)
        return result.returncode, json.loads(result.stdout.decode("utf-8"))

    def test_candidates_metadata_and_explicit_hash(self):
        code, result = self.cli("--manifest", self.manifest)
        self.assertEqual(code, 0, result)
        self.assertEqual([r["path"] for r in result["review_candidates"]], ["旧版.png"])
        self.assertEqual(len(result["same_size_groups"]), 1)
        self.assertEqual(result["same_content_groups"], [])
        self.assertFalse(any("sha256" in item for item in result["files"]))
        code, result = self.cli("--manifest", self.manifest, "--hash-scope", "旧版.png", "--hash-scope", "正式.png")
        self.assertEqual(code, 0, result)
        self.assertEqual(len(result["same_content_groups"]), 1)
        self.assertEqual(result["authority"], "review_only_no_move_or_delete")

    def test_protection_reference_original_and_unlisted_blocker(self):
        self.rows[0]["original"] = True
        self.rows[1]["references"] = ["旧版.png"]
        self.write_manifest()
        code, result = self.cli("--manifest", self.manifest)
        self.assertEqual(code, 0, result)
        self.assertEqual(result["review_candidates"], [])
        old = next(x for x in result["files"] if x["path"] == "旧版.png")
        self.assertIn("original", old["review_blockers"])
        self.assertIn("referenced", old["review_blockers"])
        (self.root / "unlisted.txt").write_bytes(b"x")
        code, result = self.cli("--manifest", self.manifest)
        self.assertEqual(code, 2)
        self.assertIn("unlisted_files", result["candidate_blockers"])

    def test_legacy_manifest_does_not_assert_completeness_or_original(self):
        del self.rows[0]["original"]
        self.manifest.write_text(json.dumps({"assets": self.rows}, ensure_ascii=False), encoding="utf-8")
        code, result = self.cli("--manifest", self.manifest)
        self.assertEqual(code, 2)
        self.assertIn("manifest_not_declared_complete", result["candidate_blockers"])
        self.assertFalse(result["review_candidates"])
        self.write_manifest()
        code, result = self.cli("--manifest", self.manifest)
        self.assertEqual(code, 0)
        self.assertIn("original_unknown", next(x for x in result["files"] if x["path"] == "旧版.png")["review_blockers"])
        self.assertFalse(result["review_candidates"])

    def test_conflict_cycles_and_missing_block_all_candidates(self):
        self.rows[1]["version"] = "1"
        self.write_manifest()
        code, result = self.cli("--manifest", self.manifest)
        self.assertEqual(code, 1)
        self.assertEqual(result["review_candidates"], [])
        self.assertIn("invalid_superseded_version", {x["kind"] for x in result["manifest_issues"]})
        self.rows[1]["version"] = "2"
        self.rows[0]["references"] = ["正式.png"]
        self.rows[1]["references"] = ["旧版.png", "missing.png"]
        self.write_manifest()
        code, result = self.cli("--manifest", self.manifest)
        self.assertEqual(code, 1)
        self.assertTrue({"reference_cycle", "unverified_reference"}.issubset({x["kind"] for x in result["manifest_issues"]}))
        self.assertFalse(result["review_candidates"])

    def test_version_conflicts_and_ambiguous_state_never_create_candidates(self):
        third = self.root / "another.png"
        third.write_bytes(b"other")
        self.rows.append({"path": "another.png", "asset_id": "a", "version": "1", "status": "superseded", "original": False})
        self.write_manifest()
        code, result = self.cli("--manifest", self.manifest)
        self.assertEqual(code, 1)
        self.assertIn("duplicate_asset_version", {x["kind"] for x in result["manifest_issues"]})
        self.assertFalse(result["review_candidates"])
        self.rows.pop()
        third.unlink()
        for version in ("", "  ", " 1", " 2 ", "V2"):
            self.rows[0]["version"] = version
            self.rows[1]["version"] = "v2"
            self.write_manifest()
            code, result = self.cli("--manifest", self.manifest)
            self.assertNotEqual(code, 0, version)
            self.assertFalse(result["review_candidates"])
        self.rows[0]["version"] = "1"
        self.rows[0]["status"] = "unknown"
        self.write_manifest()
        code, result = self.cli("--manifest", self.manifest)
        self.assertEqual(code, 0)
        self.assertIn("status_unknown", next(x for x in result["files"] if x["path"] == "旧版.png")["review_blockers"])
        self.assertFalse(result["review_candidates"])

    def test_case_and_backslash_reference_is_protected_on_windows(self):
        folder = self.root / "Dir"
        folder.mkdir()
        (self.root / "旧版.png").rename(folder / "Version.PNG")
        self.rows[0]["path"] = "Dir/Version.PNG"
        self.rows[1]["references"] = ["dir\\version.png" if os.name == "nt" else "Dir\\Version.PNG"]
        self.write_manifest()
        code, result = self.cli("--manifest", self.manifest)
        self.assertEqual(code, 0, result)
        self.assertFalse(result["review_candidates"])
        self.assertIn("referenced", next(x for x in result["files"] if x["path"] == "Dir/Version.PNG")["review_blockers"])

    def test_duplicate_json_keys_and_false_zero_report_are_rejected(self):
        self.manifest.write_text('{"assets": [], "assets": []}', encoding="utf-8")
        self.assertEqual(self.cli("--manifest", self.manifest)[0], 2)
        self.write_manifest()
        report = self.base / "report.json"
        code, result = self.cli("--manifest", self.manifest, "--output", report)
        self.assertEqual(code, 0)
        result["manifest_declared_complete"] = 1
        report.write_text(json.dumps(result), encoding="utf-8")
        self.assertEqual(self.cli("--manifest", self.manifest, "--verify", report)[0], 4)
        result["manifest_declared_complete"] = True
        result["files"][0]["hard_link"] = 0
        report.write_text(json.dumps(result), encoding="utf-8")
        self.assertEqual(self.cli("--manifest", self.manifest, "--verify", report)[0], 4)

    def test_policy_skips_and_forbids_overlap_and_traversal(self):
        secret = self.root / "protected"
        secret.mkdir()
        (secret / "private.txt").write_bytes(b"private")
        policy = self.base / "policy.json"
        policy.write_text(json.dumps({"protect": ["protected"]}), encoding="utf-8")
        code, result = self.cli("--manifest", self.manifest, "--policy", policy)
        self.assertEqual(code, 2)
        self.assertEqual(result["skipped"], [{"path": "protected", "reason": "protected"}])
        self.assertFalse(result["review_candidates"])
        self.assertFalse(any("private" in r["path"] for r in result["files"]))
        self.assertEqual(self.cli("--policy", policy, "--hash-scope", "protected")[0], 2)
        self.assertEqual(self.cli("--hash-scope", "../outside")[0], 2)
        (secret / "private.txt").unlink()
        secret.rmdir()
        policy.write_text(json.dumps({"protect": ["missing"]}), encoding="utf-8")
        code, result = self.cli("--manifest", self.manifest, "--policy", policy)
        self.assertEqual(code, 1)
        self.assertIn("policy_conflicts", result["candidate_blockers"])
        self.assertFalse(result["review_candidates"])

    def test_manifest_and_policy_may_be_inside_root(self):
        manifest = self.root / "manifest.json"
        manifest.write_bytes(self.manifest.read_bytes())
        policy = self.root / "policy.json"
        policy.write_text('{}', encoding="utf-8")
        code, result = self.cli("--manifest", manifest, "--policy", policy)
        self.assertEqual(code, 0, result)
        self.assertEqual([x["path"] for x in result["review_candidates"]], ["旧版.png"])
        self.assertIn("control_file", next(x for x in result["files"] if x["path"] == "manifest.json")["review_blockers"])

    def test_verify_recomputes_and_report_is_exclusive(self):
        report = self.base / "report.json"
        code, result = self.cli("--manifest", self.manifest, "--output", report)
        self.assertEqual(code, 0, result)
        old = report.read_bytes()
        self.assertEqual(self.cli("--manifest", self.manifest, "--output", report)[0], 2)
        self.assertEqual(report.read_bytes(), old)
        self.assertEqual(self.cli("--manifest", self.manifest, "--verify", report)[1]["verification"], "matched")
        result["review_candidates"] = []
        report.write_text(json.dumps(result), encoding="utf-8")
        self.assertEqual(self.cli("--manifest", self.manifest, "--verify", report)[0], 4)
        report.write_bytes(old)
        (self.root / "旧版.png").write_bytes(b"new-value")
        self.assertEqual(self.cli("--manifest", self.manifest, "--verify", report)[0], 4)
        self.assertEqual(self.cli("--output", self.root / "report.json")[0], 2)

    def test_verify_detects_same_name_replacement_and_explicit_hash_change(self):
        target = self.root / "旧版.png"
        report = self.base / "report.json"
        code, result = self.cli("--manifest", self.manifest, "--hash-scope", "旧版.png", "--output", report)
        self.assertEqual(code, 0, result)
        before = target.stat()
        target.write_bytes(b"diff")
        os.utime(target, ns=(before.st_atime_ns, before.st_mtime_ns))
        self.assertEqual(self.cli("--manifest", self.manifest, "--hash-scope", "旧版.png", "--verify", report)[0], 4)
        target.write_bytes(b"same")
        os.utime(target, ns=(before.st_atime_ns, before.st_mtime_ns))
        self.assertEqual(self.cli("--manifest", self.manifest, "--hash-scope", "旧版.png", "--verify", report)[0], 0)
        replacement = self.root / "replacement.tmp"
        replacement.write_bytes(b"same")
        os.utime(replacement, ns=(before.st_atime_ns, before.st_mtime_ns))
        os.replace(replacement, target)
        self.assertEqual(self.cli("--manifest", self.manifest, "--hash-scope", "旧版.png", "--verify", report)[0], 4)

    def test_hardlink_and_invalid_original(self):
        os.link(self.root / "旧版.png", self.root / "another.png")
        self.rows.append({"path": "another.png"})
        self.write_manifest()
        code, result = self.cli("--manifest", self.manifest)
        self.assertEqual(code, 0, result)
        self.assertFalse(result["review_candidates"])
        self.assertIn("hard_link", next(x for x in result["files"] if x["path"] == "旧版.png")["review_blockers"])
        self.rows[0]["original"] = "true"
        self.write_manifest()
        self.assertEqual(self.cli("--manifest", self.manifest)[0], 2)

    def test_junction_is_not_followed(self):
        outside = self.base / "outside"
        outside.mkdir()
        (outside / "secret.txt").write_bytes(b"secret")
        link = self.root / "junction"
        try:
            try: os.symlink(outside, link, target_is_directory=True)
            except OSError:
                if os.name != "nt": raise
                import _winapi
                _winapi.CreateJunction(str(outside), str(link))
        except OSError:
            self.skipTest("Directory links are unavailable")
        try:
            code, result = self.cli("--manifest", self.manifest)
            self.assertEqual(code, 2)
            self.assertIn({"path": "junction", "reason": "link"}, result["skipped"])
            self.assertFalse(result["review_candidates"])
            self.assertEqual(self.cli("--hash-scope", "junction")[0], 2)
        finally:
            if os.name == "nt": os.rmdir(link)
            else: link.unlink()


    def test_dangling_link_is_skipped_and_cannot_be_hash_scope(self):
        outside = self.base / "empty"
        outside.mkdir()
        link = self.root / "dangling"
        try:
            try: os.symlink(outside, link, target_is_directory=True)
            except OSError:
                if os.name != "nt": raise
                import _winapi
                _winapi.CreateJunction(str(outside), str(link))
        except OSError:
            self.skipTest("Directory links are unavailable")
        outside.rmdir()
        try:
            code, result = self.cli("--manifest", self.manifest)
            self.assertEqual(code, 2)
            self.assertIn({"path": "dangling", "reason": "link"}, result["skipped"])
            self.assertEqual(self.cli("--hash-scope", "dangling")[0], 2)
        finally:
            if os.name == "nt": os.rmdir(link)
            else: link.unlink()


if __name__ == "__main__":
    unittest.main()
