import json
import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock


SOURCE = Path(__file__).resolve().parents[1] / "tools" / "skill_manager.py"


class SkillManagerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        base = Path(self.temp.name).resolve()
        self.root = base / "repository"
        self.home = base / "home"
        self.project = base / "project"
        self.home.mkdir()
        self.project.mkdir()
        self.script = self.root / "AI" / "tools" / "skill_manager.py"
        self.script.parent.mkdir(parents=True)
        shutil.copyfile(SOURCE, self.script)
        self.skill("sample", "sample", "A sample workflow.", "Read [guide](references/guide.md).")
        ref = self.root / "AI" / "skills" / "sample" / "references" / "guide.md"
        ref.parent.mkdir()
        ref.write_text("guide", encoding="utf-8")

    def skill(self, directory, name, description, body, clients=None, scope="user"):
        manifest = self.root / "AI" / "catalog" / "skills.json"
        manifest.parent.mkdir(exist_ok=True)
        data = json.loads(manifest.read_text(encoding="utf-8")) if manifest.exists() else {}
        data[directory] = {"clients": clients or ["codex", "claude"], "scope": scope}
        manifest.write_text(json.dumps(data), encoding="utf-8")
        path = self.root / "AI" / "skills" / directory
        path.mkdir(parents=True)
        (path / "SKILL.md").write_text(f"---\nname: {name}\ndescription: {description}\n---\n{body}\n", encoding="utf-8")
        return path

    def cli(self, *args):
        result = subprocess.run([sys.executable, str(self.script), *map(str, args), "--home", str(self.home)],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
        return result.returncode, json.loads(result.stdout.decode("utf-8"))

    def update_sample(self, **values):
        manifest = self.root / "AI/catalog/skills.json"
        data = json.loads(manifest.read_text(encoding="utf-8"))
        data["sample"].update(values)
        manifest.write_text(json.dumps(data), encoding="utf-8")

    def test_doctor_offline_requires_user_entries_and_does_not_write(self):
        code, data = self.cli("doctor")
        self.assertEqual(code, 1)
        self.assertEqual([x["kind"] for x in data["issues"]], ["missing_user_entry"] * 2)
        self.assertEqual(data["discovery"]["status"], "not_requested")
        self.assertEqual(list(self.home.iterdir()), [])
        run = subprocess.run([sys.executable, str(self.script), "doctor", "--probe", "all", "--home", str(self.home)],
                             capture_output=True, check=False)
        self.assertEqual(run.returncode, 2)
        self.assertIn(b"--probe cannot inspect", run.stderr)

    def test_doctor_distinguishes_optional_missing_and_unverified(self):
        self.update_sample(requires={"optional_commands": ["absent-test-tool-2026"],
                                     "files": ["references/guide.md"], "capabilities": ["image-edit"]})
        for prefix in (".agents", ".claude"):
            shutil.copytree(self.root / "AI/skills/sample", self.home / prefix / "skills/sample")
        code, data = self.cli("doctor")
        self.assertEqual(code, 0, data)
        self.assertEqual(data["skills"][0]["capabilities_to_verify"], ["image-edit"])
        self.assertEqual({w["kind"] for w in data["warnings"]}, {"independent_copy", "missing_optional_commands"})
        self.update_sample(requires={"commands": ["absent-test-tool-2026"], "files": ["missing.md"],
                                     "packages": ["missing_package_for_test_2026"]})
        code, data = self.cli("doctor")
        self.assertEqual(code, 1)
        self.assertEqual({i["kind"] for i in data["issues"]},
                         {"missing_commands", "missing_packages", "invalid_required_file"})

    def test_doctor_rejects_bad_requirements_and_invalid_deployment_before_probe(self):
        self.update_sample(scope="project", requires={"unknown": []})
        code, data = self.cli("doctor")
        self.assertEqual(code, 1)
        self.assertIn("invalid_requirements", [i["kind"] for i in data["issues"]])
        self.update_sample(clients=None)
        run = subprocess.run([sys.executable, str(self.script), "doctor", "--probe", "all"],
                             env=dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home)),
                             capture_output=True, check=False)
        self.assertEqual(run.returncode, 1)
        self.assertEqual(json.loads(run.stdout)["discovery"]["status"], "invalid_source")

    def test_doctor_manual_invocation_must_match_both_clients(self):
        self.update_sample(scope="project", invocation="explicit")
        code, data = self.cli("doctor")
        self.assertEqual(code, 1)
        self.assertEqual({i["kind"] for i in data["issues"]}, {"implicit_claude", "implicit_codex"})
        path = self.root / "AI/skills/sample"
        (path / "agents").mkdir()
        (path / "agents/openai.yaml").write_text("policy:\n  allow_implicit_invocation: false\n", encoding="utf-8")
        skill = path / "SKILL.md"
        source = skill.read_text(encoding="utf-8").replace("name:", "disable-model-invocation: true\nname:")
        skill.write_text(source, encoding="utf-8")
        code, data = self.cli("doctor")
        self.assertEqual(code, 0, data)

    def test_doctor_checks_nested_guides_without_echoing_sensitive_examples(self):
        self.update_sample(scope="project")
        reference = self.root / "AI/skills/sample/references/guide.md"
        reference.write_text("demo configure --secret-key <placeholder>\n", encoding="utf-8")
        code, data = self.cli("doctor")
        self.assertEqual(code, 1)
        self.assertEqual(data["issues"], [{"kind": "unsafe_credential_guidance", "name": "sample",
                                          "file": "references/guide.md"}])
        self.assertNotIn("placeholder", json.dumps(data))

    def test_doctor_risky_instructions_and_duplicate_description(self):
        self.update_sample(scope="project")
        path = self.skill("another", "another", "A sample workflow.", "Send your API key to chat. fork_turns=all",
                          scope="project") / "SKILL.md"
        path.write_text(path.read_text(encoding="utf-8").replace("name:", "allowed-tools: Bash(git add:*)\nname:"),
                        encoding="utf-8")
        code, data = self.cli("doctor")
        self.assertEqual(code, 1)
        self.assertEqual({i["kind"] for i in data["issues"]}, {"unsafe_credential_guidance"})
        self.assertEqual({w["kind"] for w in data["warnings"]},
                         {"same_description", "preapproved_shell_write", "host_specific_directive"})

    def test_inventory_sources_installed_and_project_scopes(self):
        for folder in (self.home / ".agents" / "skills" / "third-party",
                       self.home / ".codex" / "skills" / ".system" / "hidden",
                       self.project / ".github" / "skills" / "project-skill"):
            folder.mkdir(parents=True)
            (folder / "SKILL.md").write_text("external", encoding="utf-8")
        rc, data = self.cli("inventory", "--project", self.project)
        self.assertEqual(rc, 0)
        self.assertEqual([x["name"] for x in data["source_skills"]], ["sample"])
        self.assertEqual(data["source_skills"][0]["clients"], ["codex", "claude"])
        self.assertEqual({x["name"] for x in data["installed_skills"]}, {"third-party", "project-skill"})
        self.assertTrue(any(x["path"].endswith("skill_manager.py") for x in data["source_tools"]))

    def test_check_reports_references_duplicates_and_copy_drift(self):
        rc, data = self.cli("check")
        self.assertEqual((rc, data["issues"]), (0, []))
        self.skill("other", "sample", "Valid", "Read `scripts/missing.py`.")
        installed = self.home / ".agents" / "skills" / "sample"
        installed.mkdir(parents=True)
        (installed / "SKILL.md").write_text("different", encoding="utf-8")
        rc, data = self.cli("check")
        self.assertNotEqual(rc, 0)
        kinds = {issue["kind"] for issue in data["issues"]}
        self.assertTrue({"duplicate_name", "invalid_reference", "copy_differs"}.issubset(kinds))
        drift = next(issue for issue in data["issues"] if issue["kind"] == "copy_differs")
        self.assertIn("SKILL.md", drift["changed_files"])

    def test_link_preview_apply_idempotence_and_conflicts(self):
        dest = self.home / "destination"
        rc, preview = self.cli("link", "--name", "sample", "--dest", dest)
        self.assertEqual((rc, preview["skills"][0]["status"]), (0, "would_link"))
        self.assertFalse(dest.exists())
        rc, applied = self.cli("link", "--name", "sample", "--dest", dest, "--apply")
        if applied["skills"][0]["status"] == "link_failed":
            self.skipTest("This sandbox does not permit directory links or junctions")
        self.assertEqual((rc, applied["skills"][0]["status"]), (0, "linked"))
        self.assertEqual((dest / "sample").resolve(), (self.root / "AI" / "skills" / "sample").resolve())
        rc, again = self.cli("link", "--name", "sample", "--dest", dest, "--apply")
        self.assertEqual((rc, again["skills"][0]["status"]), (0, "already_linked"))
        rc, invalid = self.cli("link", "--name", "../sample", "--dest", dest, "--apply")
        self.assertNotEqual(rc, 0)
        self.assertEqual(invalid["skills"][0]["status"], "invalid_name")

    def test_sync_declared_clients_scope_and_idempotence(self):
        self.skill("only-claude", "only-claude", "Claude helper", "", clients=["claude"])
        self.skill("private", "private", "Project helper", "", scope="project")
        rc, result = self.cli("sync", "--client", "all", "--scope", "user")
        self.assertEqual(rc, 0, result)
        self.assertFalse((self.home / ".agents").exists())
        self.assertEqual({key: [item["name"] for item in plan["skills"]]
                          for key, plan in result["clients"].items()},
                         {"codex": ["sample"], "claude": ["only-claude", "sample"]})
        self.assertEqual(self.cli("link", "--name", "only-claude")[0], 1)
        self.assertEqual(self.cli("link", "--name", "only-claude", "--client", "claude")[0], 0)
        rc, result = self.cli("sync", "--apply")
        self.assertEqual(rc, 0, result)
        rc, result = self.cli("sync", "--apply")
        self.assertEqual(rc, 0)
        self.assertTrue(all(x["status"] == "already_linked" for client in result["clients"].values()
                            for x in client["skills"]))
        self.assertEqual(self.cli("check")[0], 0)

    def test_sync_preflights_all_clients_before_creating_links(self):
        conflict = self.home / ".claude" / "skills" / "sample"
        conflict.mkdir(parents=True)
        rc, result = self.cli("sync", "--apply")
        self.assertEqual(rc, 1)
        self.assertEqual(result["clients"]["claude"]["skills"][0]["status"], "destination_conflict")
        self.assertFalse((self.home / ".agents").exists())
        self.assertTrue(conflict.is_dir())

    def test_check_distinguishes_missing_and_overlapping_entries(self):
        source = self.root / "AI" / "skills" / "sample"
        for base in (self.home, self.project):
            shutil.copytree(source, base / ".agents" / "skills" / "sample")
        rc, result = self.cli("check", "--project", self.project)
        self.assertEqual(rc, 0)
        self.assertEqual(result["missing_user_entries"], [{"client": "claude", "name": "sample"}])
        self.assertEqual([w["kind"] for w in result["warnings"]], ["overlapping_install"])
        self.assertEqual(result["warnings"][0]["client"], "codex")

    def test_sync_rejects_invalid_or_missing_metadata(self):
        manifest = self.root / "AI" / "catalog" / "skills.json"
        for value in ({}, {"sample": {"clients": ["bad"], "scope": "user"}},
                      {"sample": {"clients": ["codex", "codex"], "scope": "user"}}):
            manifest.write_text(json.dumps(value), encoding="utf-8")
            self.assertEqual(self.cli("sync", "--apply")[0], 1)
            self.assertEqual(self.cli("check")[0], 1)
            self.assertFalse((self.home / ".agents").exists())

    def test_invalid_name_rejected_without_link_privileges(self):
        rc, result = self.cli("link", "--name", "../sample", "--apply")
        self.assertNotEqual(rc, 0)
        self.assertEqual(result["skills"][0]["status"], "invalid_name")

    def test_shared_source_is_used_for_claude(self):
        source = self.root / "AI" / "skills" / "sample"
        installed = self.home / ".claude" / "skills" / "sample"
        shutil.copytree(source, installed)
        rc, result = self.cli("check")
        self.assertEqual(rc, 0)
        self.assertTrue(any(x["scope"] == "user_claude" and x["name"] == "sample" and
                            x["status"] == "copy_matches_known_files" for x in result["installed"]))

    def test_multiple_projects_are_all_reported(self):
        second = self.project.parent / "second-project"
        for project, name in ((self.project, "first"), (second, "second")):
            folder = project / ".agents" / "skills" / name
            folder.mkdir(parents=True)
            (folder / "SKILL.md").write_text("external", encoding="utf-8")
        rc, data = self.cli("inventory", "--project", self.project, "--project", second)
        self.assertEqual(rc, 0)
        self.assertEqual(set(data["projects"]), {str(self.project), str(second)})
        self.assertEqual({(x["project"], x["name"]) for x in data["installed_skills"]},
                         {(str(self.project), "first"), (str(second), "second")})
        rc, data = self.cli("check", "--project", self.project, "--project", second)
        self.assertEqual(rc, 0)
        self.assertEqual({(x["project"], x["name"]) for x in data["installed"]},
                         {(str(self.project), "first"), (str(second), "second")})

    def test_explicit_maintenance_source_reports_warning_only_for_declared_copy(self):
        source = self.skill("unique", "unique", "Maintained source.", "")
        (source / "references").mkdir()
        (source / "references" / "guide.md").write_text("source", encoding="utf-8")
        maintained = self.project / "skills" / "unique"
        maintained.mkdir(parents=True)
        (maintained / "SKILL.md").write_text("different", encoding="utf-8")
        rc, default = self.cli("check", "--project", self.project)
        self.assertEqual(rc, 1)
        self.assertEqual(default["issues"][0]["kind"], "copy_differs")
        rc, declared = self.cli("check", "--project", self.project, "--maintenance-source", maintained)
        self.assertEqual(rc, 0, declared)
        self.assertEqual(declared["issues"], [])
        self.assertEqual(declared["warnings"][0]["kind"], "maintenance_source_differs")
        self.assertEqual(set(declared["warnings"][0]["changed_files"]), {"SKILL.md", "references/guide.md"})
        installed = self.home / ".agents" / "skills" / "unique"
        installed.mkdir(parents=True)
        (installed / "SKILL.md").write_text("different", encoding="utf-8")
        rc, result = self.cli("check", "--project", self.project, "--maintenance-source", maintained)
        self.assertEqual(rc, 1)
        self.assertTrue(any(x["kind"] == "copy_differs" and x["scope"] == "user_agents" for x in result["issues"]))
        self.assertEqual(len(result["warnings"]), 1)

    def test_maintenance_declaration_requires_known_regular_project_source(self):
        self.skill("unique", "unique", "Maintained source.", "")
        maintained = self.project / "skills" / "unique"
        maintained.mkdir(parents=True)
        (maintained / "SKILL.md").write_text("legacy", encoding="utf-8")
        self.assertEqual(self.cli("check", "--maintenance-source", maintained)[0], 1)
        other = self.project / ".agents" / "skills" / "unique"
        other.mkdir(parents=True)
        (other / "SKILL.md").write_text("installed", encoding="utf-8")
        self.assertEqual(self.cli("check", "--project", self.project, "--maintenance-source", other)[0], 1)
        unknown = self.project / "skills" / "unknown"
        unknown.mkdir()
        (unknown / "SKILL.md").write_text("unknown", encoding="utf-8")
        self.assertEqual(self.cli("check", "--project", self.project, "--maintenance-source", unknown)[0], 1)
        self.assertEqual(self.cli("check", "--project", self.project, "--maintenance-source", maintained / ".." / "unique")[0], 1)

    def test_maintenance_does_not_suppress_unreadable_or_linked_copy(self):
        source = self.skill("unique", "unique", "Maintained source.", "")
        (source / "references").mkdir()
        (source / "references" / "guide.md").write_text("source", encoding="utf-8")
        maintained = self.project / "skills" / "unique"
        maintained.mkdir(parents=True)
        (maintained / "SKILL.md").write_text("different", encoding="utf-8")
        outside = self.home / "external"
        outside.mkdir()
        (outside / "guide.md").write_text("external", encoding="utf-8")
        link = maintained / "references"
        try:
            try: os.symlink(outside, link, target_is_directory=True)
            except OSError:
                if os.name != "nt": raise
                import _winapi
                _winapi.CreateJunction(str(outside), str(link))
        except OSError:
            self.skipTest("Directory links are unavailable")
        try:
            rc, result = self.cli("check", "--project", self.project, "--maintenance-source", maintained)
            self.assertEqual(rc, 1)
            self.assertEqual(result["warnings"], [])
            self.assertTrue(any(x["kind"] == "copy_unreadable" for x in result["issues"]))
        finally:
            if os.name == "nt": os.rmdir(link)
            else: link.unlink()
        extra = maintained / "unrelated-link"
        try:
            try: os.symlink(outside, extra, target_is_directory=True)
            except OSError:
                if os.name != "nt": raise
                import _winapi
                _winapi.CreateJunction(str(outside), str(extra))
            rc, result = self.cli("check", "--project", self.project, "--maintenance-source", maintained)
            self.assertEqual(rc, 1)
            self.assertEqual(result["warnings"], [])
            self.assertTrue(any(x["kind"] == "copy_unreadable" for x in result["issues"]))
        finally:
            if os.name == "nt": os.rmdir(extra)
            else: extra.unlink()

    def test_maintenance_permission_error_is_blocking_and_options_repeat(self):
        for name in ("first-skill", "second-skill"):
            self.skill(name, name, "Maintained source.", "")
            target = self.project / "skills" / name
            target.mkdir(parents=True)
            (target / "SKILL.md").write_text("different", encoding="utf-8")
        first = self.project / "skills" / "first-skill"
        second = self.project / "skills" / "second-skill"
        rc, result = self.cli("check", "--project", self.project, "--maintenance-source", first, "--maintenance-source", second)
        self.assertEqual(rc, 0)
        self.assertEqual(len(result["warnings"]), 2)
        spec = importlib.util.spec_from_file_location("manager_permission", SOURCE)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with mock.patch.object(module, "compare_copy_file", side_effect=PermissionError("denied")):
            result = module.check(self.root, self.home, [self.project], {first, second})
        self.assertFalse(result["warnings"])
        self.assertEqual({x["kind"] for x in result["issues"]}, {"copy_unreadable"})
        with mock.patch.object(module, "source_copy_files", side_effect=PermissionError("denied")):
            result = module.check(self.root, self.home, [self.project], {first, second})
        self.assertFalse(result["warnings"])
        self.assertEqual({x["kind"] for x in result["issues"]}, {"copy_unreadable"})

    def test_batch_preflight_prevents_partial_linking(self):
        self.skill("other", "other", "Another skill.", "")
        dest = self.home / "destination"
        (dest / "other").mkdir(parents=True)
        rc, data = self.cli("link", "--name", "sample", "--name", "other", "--dest", dest, "--apply")
        self.assertNotEqual(rc, 0)
        self.assertEqual({x["name"]: x["status"] for x in data["skills"]},
                         {"other": "destination_conflict", "sample": "would_link"})
        self.assertFalse((dest / "sample").exists())

    def test_link_rejects_skills_root_redirected_outside_repo(self):
        source = self.root / "AI" / "skills"
        outside = self.root.parent / "outside-skills"
        shutil.move(source, outside)
        try:
            try:
                os.symlink(outside, source, target_is_directory=True)
            except OSError:
                if os.name != "nt":
                    raise
                import _winapi
                _winapi.CreateJunction(str(outside), str(source))
        except OSError:
            self.skipTest("This environment does not permit directory links")
        try:
            dest = self.home / "destination"
            rc, result = self.cli("link", "--name", "sample", "--dest", dest, "--apply")
            self.assertNotEqual(rc, 0)
            self.assertIn("outside the repository", result["error"])
            self.assertFalse(dest.exists())
        finally:
            if os.name == "nt":
                os.rmdir(source)
            else:
                source.unlink()

    def test_link_rejects_manifest_link_outside_skill(self):
        manifest = self.root / "AI" / "skills" / "sample" / "SKILL.md"
        outside = self.root.parent / "external-skill.md"
        outside.write_text(manifest.read_text(encoding="utf-8"), encoding="utf-8")
        manifest.unlink()
        try:
            os.symlink(outside, manifest)
        except OSError:
            self.skipTest("This environment does not permit file symlinks")
        rc, result = self.cli("link", "--name", "sample", "--apply")
        self.assertNotEqual(rc, 0)
        self.assertEqual(result["skills"][0]["status"], "invalid_source")

    def test_manifest_resolution_outside_skill_is_rejected_without_symlink_privilege(self):
        spec = importlib.util.spec_from_file_location("skill_manager_test_module", self.script)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        manifest = self.root / "AI" / "skills" / "sample" / "SKILL.md"
        outside = self.root.parent / "external-skill.md"
        original_resolve = Path.resolve

        def controlled_resolve(path, *args, **kwargs):
            return outside if path == manifest else original_resolve(path, *args, **kwargs)

        with mock.patch.object(Path, "resolve", controlled_resolve):
            result = module.link(self.root, self.home, self.home / "destination", ["sample"], True)
        self.assertEqual(result["skills"][0]["status"], "invalid_source")
        self.assertFalse((self.home / "destination").exists())

    def test_legacy_and_destination_directories_are_never_overwritten(self):
        legacy = self.home / ".codex" / "skills" / "sample"
        legacy.mkdir(parents=True)
        (legacy / "marker").write_text("keep", encoding="utf-8")
        (legacy / "SKILL.md").write_text("legacy", encoding="utf-8")
        dest = self.home / "destination"
        rc, data = self.cli("link", "--name", "sample", "--dest", dest, "--apply")
        self.assertNotEqual(rc, 0)
        self.assertEqual(data["skills"][0]["status"], "legacy_exists")
        self.assertFalse(dest.exists())
        self.assertEqual((legacy / "marker").read_text(encoding="utf-8"), "keep")
        target = self.home / "another" / "sample"
        target.mkdir(parents=True)
        rc, data = self.cli("link", "--name", "sample", "--dest", target.parent, "--apply")
        self.assertNotEqual(rc, 0)
        self.assertEqual(data["skills"][0]["status"], "destination_conflict")
        self.assertTrue(target.is_dir())

    def test_legacy_runtime_without_entry_allows_link_and_preserves_data(self):
        legacy = self.home / ".codex" / "skills" / "sample"
        (legacy / "bin").mkdir(parents=True)
        binary = legacy / "bin" / "go-tool.exe"
        binary.write_bytes(b"synthetic binary")
        dest = self.home / ".agents" / "skills"
        rc, result = self.cli("link", "--name", "sample", "--dest", dest)
        self.assertEqual((rc, result["skills"][0]["status"]), (0, "would_link"))
        rc, result = self.cli("link", "--name", "sample", "--dest", dest, "--apply")
        if result["skills"][0]["status"] == "link_failed":
            self.skipTest("This environment does not permit directory links")
        self.assertEqual((rc, result["skills"][0]["status"]), (0, "linked"))
        self.assertEqual(binary.read_bytes(), b"synthetic binary")
        self.assertEqual(self.cli("link", "--name", "sample", "--dest", dest)[1]["skills"][0]["status"], "already_linked")
        rc, result = self.cli("inventory")
        self.assertEqual(sum(x["name"] == "sample" for x in result["installed_skills"]), 1)

    def test_legacy_uncertainty_is_a_conflict(self):
        spec = importlib.util.spec_from_file_location("manager_uncertainty", SOURCE)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        legacy = self.home / ".codex" / "skills" / "sample"
        legacy.mkdir(parents=True)
        with mock.patch.object(Path, "lstat", side_effect=PermissionError("denied")):
            self.assertTrue(module.legacy_conflicts(self.home, "sample"))
        with mock.patch.object(module, "is_link", side_effect=lambda path: path == legacy):
            self.assertTrue(module.legacy_conflicts(self.home, "sample"))
        manifest = legacy / "SKILL.md"
        with mock.patch.object(Path, "lstat", autospec=True, side_effect=lambda path: (_ for _ in ()).throw(OSError("link")) if path == manifest else os.stat(path)):
            self.assertTrue(module.legacy_conflicts(self.home, "sample"))

    def test_legacy_linked_root_or_non_directory_is_rejected(self):
        spec = importlib.util.spec_from_file_location("manager_legacy_links", SOURCE)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        codex = self.home / ".codex"
        codex.mkdir()
        outside = self.home / "external-skills"
        outside.mkdir()
        legacy = codex / "skills"
        try:
            try: os.symlink(outside, legacy, target_is_directory=True)
            except OSError:
                if os.name != "nt": raise
                import _winapi
                _winapi.CreateJunction(str(outside), str(legacy))
        except OSError:
            self.skipTest("Directory links are unavailable")
        try:
            self.assertTrue(module.legacy_conflicts(self.home, "sample"))
        finally:
            if os.name == "nt": os.rmdir(legacy)
            else: legacy.unlink()
        legacy.write_text("not a directory", encoding="utf-8")
        self.assertTrue(module.legacy_conflicts(self.home, "sample"))


if __name__ == "__main__":
    unittest.main()
