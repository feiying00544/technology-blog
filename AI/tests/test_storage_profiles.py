"""In-memory review classification cases; no fixture filesystem writes."""
import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location("storage_profiles", Path(__file__).parents[1] / "tools" / "storage_profiles.py")
profiles = importlib.util.module_from_spec(spec)
spec.loader.exec_module(profiles)


def row(path, kind="directory", **kwargs):
    return {"root_id": "r", "path": path, "kind": kind, **kwargs}


class ClassificationTests(unittest.TestCase):
    def test_retirement_controls_outlive_task_output(self):
        for path in ("verify/manual-cleanup-abc.json", "verify/manual-cleanup/receipt.jsonl",
                     "verify/task/.workspace-archive-batch/restore-map.json",
                     "verify/archived/session-t/GPUPersistentCache/DawnGraphiteCache/data_0",
                     "resource/verify/receiver-selfcheck-1/log.json"):
            for profile in ("mini-game", "go-tool", "education_project"):
                self.assertEqual(self.result(profile, [row(path, "file")], path)["tier"], "D")

    def test_only_recognized_archived_task_caches_get_retirement_review(self):
        go = "output/archived/session-a/gocache/ab/ab" + "0" * 62 + "-d"
        for profile, path in (("go-tool", go),
                              ("education_project", "verify/archived/session-1/Default/GPUCache/data_0"),
                              ("mini-game", "resource/verify/archived-session-a/ShaderCache/index")):
            result = self.result(profile, [row(path, "file")], path)
            self.assertEqual((result["tier"], result["rule"]), ("B", "archived_task_cache"))
            for other in (path.replace("archived", "active"), path + ".db", path + ".json"):
                self.assertNotEqual(self.result(profile, [row(other, "file")], other)["rule"], result["rule"])
        wrong = go.replace("/ab/", "/aa/")
        self.assertNotEqual(self.result("go-tool", [row(wrong, "file")], wrong)["rule"], "archived_task_cache")

    def test_build_aliases_do_not_turn_the_runtime_into_a_candidate(self):
        for prefix in ("F:/tmp/", "F:/code/go-tool/output/independent/"):
            for session, expected in (("task", "executable"), ("archive-runtime", None)):
                source = prefix + "go-tool-session-build-" + session + "/wb-" + "a" * 32
                item = row("out/go-tool.exe", "file")
                context = profiles.build_context("go-tool", [item], source)
                self.assertEqual(profiles.independent_build_candidate(item, context), expected)
                if expected and context["valid"]:
                    self.assertEqual(profiles.classify(item, context)["rule"], "go_private_build_product")

    def test_closeout_protects_long_lived_material_and_unknown_roots(self):
        for profile, path in (("education_project", "verify/gewu-3d/tests/README.md"),
                              ("education_project", "tests/gewu-3d/cases/history.test.mjs"),
                              ("education_project", "deliverables/history/atlas.html"),
                              ("mini-game", "code/client/MiniBattle/tests/fixture.json"),
                              ("go-tool", "output/skills/tool/bin/tool.exe"),
                              ("go-tool", ".local/archive/state/record.json"),
                              ("go-tool", "output/active/test/build.dpapi")):
            with self.subTest(path=path):
                self.assertEqual(self.result(profile, [row(path, "file")], path)["tier"], "D")
        for folder in ("active", "archived"):
            path = f"output/{folder}/session-x"
            self.assertEqual(self.result("education_project", [row(path)], path)["rule"], f"task_{folder}")
        for profile, path in (("mini-game", "resource/verify/archived-session-x"),
                              ("go-tool", "verify/archived/session-x")):
            self.assertEqual(self.result(profile, [row(path)], path)["rule"], "task_archived")
        for profile, path in (("mini-game", "resource/verify/active/session-x"),
                              ("education_project", "output/active/something")):
            self.assertNotEqual(self.result(profile, [row(path)], path)["rule"], "task_active")
        self.assertEqual(self.result("education_project", [row("verify")], "verify",
                                     "H:/tmp/education_project-archive-2026.12.30")["tier"], "E")
        self.assertEqual(self.result("education_project", [row("a.png", "file")], "a.png",
                                     "H:/code/education_project/verify")["tier"], "C")

    def result(self, profile, rows, target, source=""):
        return profiles.classify(next(r for r in rows if r["path"] == target), profiles.build_context(profile, rows, source))

    def test_go_tmp_counts_empty_direct_buckets(self):
        base = "output/test-runs/r/invocations/i/tmp/go-build123"
        for buckets, rule in (([], "go_tmp_no_bucket"), (["b001"], "go_tmp_single_bucket"), (["b001", "b002"], "go_tmp_multi_bucket")):
            rows = [row(base)] + [row(base + "/" + b) for b in buckets]
            self.assertEqual(self.result("go-tool", rows, base)["rule"], rule)
        rows = [row(base), row(base + "/b001", "file"), row(base + "/other/b002")]
        self.assertEqual(self.result("go-tool", rows, base)["rule"], "go_tmp_no_bucket")

    def test_go_pair_requires_two_markers_and_two_caches(self):
        v, o = "verify/test-runs/abc", "output/test-runs/abc"
        rows = [row(v), row(o), row(v + "/.run-tests-owned", "file"), row(o + "/.run-tests-owned", "file"), row(o + "/gocache"), row(o + "/gomodcache")]
        result = self.result("go-tool", rows, v)
        self.assertEqual(result["rule"], "go_run_paired")
        self.assertIn("未验证", result["review"])
        self.assertEqual(self.result("go-tool", rows[:-1], v)["rule"], "go_run_incomplete")
        self.assertEqual(self.result("go-tool", rows, o + "/gocache")["rule"], "go_build_cache")
        self.assertEqual(self.result("go-tool", rows, o + "/gomodcache")["rule"], "go_module_cache")

    def test_subdirectory_source_and_fake_repo(self):
        rows = [row("go-build123"), row("go-build123/b001")]
        source = "F:/code/go-tool/output/test-runs/a/invocations/i/tmp"
        self.assertEqual(self.result("go-tool", rows, "go-build123", source)["rule"], "go_tmp_single_bucket")
        self.assertEqual(self.result("go-tool", rows, "go-build123", "F:/other/project")["rule"], "unknown_source")
        self.assertEqual(self.result("go-tool", [row("misc/output/test-runs/a/gocache")], "misc/output/test-runs/a/gocache")["tier"], "E")

    def test_go_evidence(self):
        for path, rule in (("verify/workspace-archive", "go_archive_state"), ("output/dependency-audit", "go_dependency_audit"), ("output/bin/tool.exe", "go_offline_binary")):
            self.assertEqual(self.result("go-tool", [row(path)], path)["rule"], rule)

    def test_capture_real_directory_and_qa(self):
        base = "resource/verify/example/proof-capture-sessions"
        rows = [row(base), row(base + "/frame.jpg", "file"), row(base + "/manifest.jsonl", "file")]
        self.assertEqual(self.result("mini-game", rows, base + "/frame.jpg")["rule"], "mini_capture_session")
        self.assertEqual(self.result("mini-game", rows, base + "/manifest.jsonl")["tier"], "D")
        rows = [row(base, "file")]
        self.assertEqual(self.result("mini-game", rows, base)["tier"], "E")
        self.assertEqual(self.result("mini-game", [row("other/capture-sessions/x")], "other/capture-sessions/x")["tier"], "E")

    def test_mini_protected_and_cache(self):
        for path, rule in (("resource/hero/source.png", "mini_original_asset"), ("code/client/MiniBattle/build/mini-battle", "mini_canonical_build"), ("code/client/MiniBattle/library", "mini_creator_cache")):
            self.assertEqual(self.result("mini-game", [row(path)], path)["rule"], rule)

    def test_history_as_source_or_descendant(self):
        for source in ("C:/Users/u/.codex", "C:/Users/u/.codex/sessions", "C:/isolated/sessions"):
            path = "sessions/item.jsonl" if source.endswith(".codex") else "item.jsonl"
            self.assertEqual(self.result("codex", [row(path, "file")], path, source)["tier"], "D")
        for name in ("thread_history_1.sqlite", "thread_history_1.sqlite-wal", "thread_history_1.sqlite-shm", "state_1.sqlite", "turn_metadata_1.sqlite"):
            self.assertEqual(self.result("codex", [row(name, "file")], name)["tier"], "D")
        self.assertEqual(self.result("codex", [row("logs/x.log", "file")], "logs/x.log")["tier"], "C")
        self.assertEqual(self.result("codex", [row("cache/x", "file")], "cache/x")["tier"], "B")

    def test_hardlink_skipped_script_and_sensitive(self):
        for r in (row("cache/x", "file", hard_link=True), row("cache/a.py", "file"), row("cache/.env", "file")):
            self.assertEqual(self.result("codex", [r], r["path"])["tier"], "D")
        rows = [row("cache"), row("cache/x", "skipped", reason="denied")]
        self.assertEqual(self.result("codex", rows, "cache")["tier"], "E")
        self.assertEqual(self.result("codex", rows, "cache/x")["tier"], "E")

    def test_scale_buckets_and_regeneration(self):
        base = "output/test-runs/r/invocations/i/tmp/go-build42"
        rows = [row(base), row(base + "/b0001"), row(base + "/b002")]
        self.assertEqual(self.result("go-tool", rows, base)["rule"], "go_tmp_multi_bucket")
        rows = [row("x.py", "file"), row("__pycache__/x.cpython-313.pyc", "file")]
        self.assertEqual(self.result("go-tool", rows, rows[1]["path"], "F:/code/go-tool")["tier"], "A")
        self.assertEqual(self.result("generic", rows[1:], rows[1]["path"])["tier"], "E")
        path = "output/dependency-audit-20261219-0323"
        self.assertEqual(self.result("go-tool", [row(path)], path)["rule"], "go_dependency_audit")
        self.assertEqual(self.result("generic", [row("data/app.json", "file")], "data/app.json")["tier"], "D")
        self.assertEqual(self.result("codex", [row("x.db", "file")], "x.db", "C:/Users/u/AppData/Packages/OpenAI.Codex_abcd")["tier"], "D")

    def test_privacy_precedes_bytecode_and_generic(self):
        rows = [row("sessions/x.py", "file"), row("sessions/__pycache__/x.cpython-313.pyc", "file")]
        for profile, source in (("codex", "C:/u/.codex"), ("generic", "C:/u/.codex")):
            self.assertEqual(self.result(profile, rows, rows[1]["path"], source)["tier"], "D")
        for path in ("session_index.jsonl", "cache/IndexedDB/x", "cache/Cookies"):
            self.assertEqual(self.result("generic", [row(path, "file")], path)["tier"], "D")
        for path in (".run-tests-owned", ".run-tests-fingerprint.json"):
            path = "output/test-runs/abc/" + path
            self.assertEqual(self.result("go-tool", [row(path, "file")], path)["tier"], "D")

    def test_pyc_exact_filename_and_source(self):
        source = "F:/code/go-tool"
        good = "__pycache__/unit.cpython-313.opt-1.pyc"
        rows = [row("unit.py", "file"), row(good, "file")]
        self.assertEqual(self.result("go-tool", rows, good, source)["tier"], "A")
        for bad in ("__pycache__/unit.extra.cpython-313.pyc", "__pycache__/unit.cpython-31.pyc", "unit.pyc", "__pycache__/unit.cpython-313.opt-x.pyc"):
            self.assertEqual(self.result("go-tool", [row("unit.py", "file"), row(bad, "file")], bad, source)["tier"], "E")
        self.assertEqual(self.result("go-tool", rows, good)["tier"], "E")
        self.assertEqual(self.result("generic", rows, good, source)["tier"], "E")
        self.assertEqual(self.result("codex", rows, good, "C:/u/.codex")["tier"], "E")
        linked = [row("unit.py", "file", hard_link=True), row(good, "file")]
        self.assertEqual(self.result("go-tool", linked, good, source)["tier"], "E")
        rows.append(row("UNIT.py", "file"))
        self.assertEqual(self.result("go-tool", rows, good, source)["tier"], "E")

    def test_extra_minibattle_shapes(self):
        base = "resource/verify/a/MiniBattle"
        rows = [row(base), row(base + "/assets"), row(base + "/package.json", "file"), row(base + "/assets/asset.png", "file")]
        self.assertEqual(self.result("mini-game", rows, rows[-1]["path"])["rule"], "mini_project_copy")
        self.assertEqual(self.result("mini-game", rows[:-2] + rows[-1:], rows[-1]["path"])["rule"], "mini_derived_media")
        for path, rule in (("resource/verify/a/test-snapshot/x", "mini_snapshot_evidence"), ("resource/verify/proof-checkouts-a/x", "mini_snapshot_evidence"), ("resource/verify/session-commit-a/x", "mini_snapshot_evidence"), ("code/client/MiniBattle/node_modules", "mini_node_modules"), ("code/client/MiniBattle/build/web-mobile", "mini_historical_build"), ("code/client/MiniBattle/assets/x.pyc", "mini_original_asset")):
            self.assertEqual(self.result("mini-game", [row(path)], path)["rule"], rule)
        base = "resource/verify/a/capture-sessions"
        rows = [row(base), row(base + "/frames.jsonl", "file"), row(base + "/manifest.json", "file")]
        self.assertEqual(self.result("mini-game", rows, rows[1]["path"])["tier"], "C")
        self.assertEqual(self.result("mini-game", rows, rows[2]["path"])["tier"], "D")

    def test_nested_codex_cache_and_go_offline(self):
        path = "LocalCache/Roaming/Codex/web/Codex/codex-browser-app/Cache/item"
        self.assertEqual(self.result("codex", [row(path, "file")], path)["rule"], "app_cache")
        path = ".sandbox/service.log"
        self.assertEqual(self.result("codex", [row(path, "file")], path)["rule"], "app_log")
        for path, rule in (("output/old/Go-cache/x", "go_legacy_cache"), ("output/offline/gocache/x", "go_offline_dependency"), ("verify/old-evidence/x", "go_historical_evidence"), ("output/dependency-audit-2026/gocache/x", "go_dependency_audit_cache")):
            self.assertEqual(self.result("go-tool", [row(path)], path)["rule"], rule)

    def test_browser_graphics_caches_and_invalid_source_protection(self):
        for cache in ("GrShaderCache", "ShaderCache", "DawnGraphiteCache", "DawnWebGPUCache"):
            path = "LocalCache/Roaming/Codex/web/app/" + cache + "/entry"
            result = self.result("codex", [row(path, "file")], path, "C:/u/.codex")
            self.assertEqual((result["tier"], result["rule"]), ("B", "app_cache"))
            self.assertIn("确认应用已退出、权限及重建条件", result["review"])
            self.assertEqual(self.result("generic", [row(path, "file")], path)["tier"], "E")
        for name in ("MyShaderCache", "DawnWebGPUCache-old"):
            path = "LocalCache/app/" + name + "/entry"
            self.assertEqual(self.result("codex", [row(path, "file")], path, "C:/u/.codex")["tier"], "E")
        for path in ("sessions/one", "archived_sessions/one", "session_index.jsonl", "thread_history_1.sqlite-wal", "state_1.sqlite", "credentials.json", "cache/IndexedDB/one", "cache/Cookies"):
            self.assertEqual(self.result("codex", [row(path, "file")], path, "C:/unknown/app")["tier"], "D")
        self.assertEqual(self.result("codex", [row("cache/one", "file")], "cache/one", "C:/unknown/app")["tier"], "E")
        self.assertEqual(self.result("codex", [row("child", "file")], "child", "C:/unknown/.ssh")["tier"], "D")
        self.assertEqual(self.result("codex", [row("child", "file")], "child", "C:/unknown/sessions")["tier"], "D")
        self.assertEqual(self.result("codex", [row("cache/ShaderCache", "file", hard_link=True)], "cache/ShaderCache", "C:/u/.codex")["tier"], "D")

    def test_qa_compound_filename_boundaries(self):
        base = "resource/verify/capture-sessions"
        names = ("proof-jianxian-held-50.manifest.json", "candidate-manifest.json", "baseline-manifest.json", "identity-qa-probe-manifest.json", "render-config.json", "proof-manifest-sha256.csv", "qa-env.local", "qa-AppID-dev.json")
        rows = [row(base)] + [row(base + "/" + name, "file") for name in names]
        for item in rows[1:]:
            result = self.result("mini-game", rows, item["path"])
            self.assertEqual((result["tier"], result["rule"]), ("D", "mini_qa_config"))
        for name in ("frames.json", "configuration-frame.json", "manifestation.json", "environment.json"):
            items = [row(base), row(base + "/" + name, "file")]
            self.assertEqual(self.result("mini-game", items, items[1]["path"])["rule"], "mini_capture_session")

    def test_complete_result_contract_and_no_execution_authority(self):
        result = self.result("generic", [row("unknown")], "unknown")
        self.assertEqual(set(result), {"tier", "rule", "purpose", "keep_reason", "rebuild", "review"})
        self.assertEqual(result["tier"], "E")
        self.assertIn("无执行授权", result["review"])
        with self.assertRaises(ValueError):
            profiles.build_context("typo", [])


if __name__ == "__main__":
    unittest.main()
