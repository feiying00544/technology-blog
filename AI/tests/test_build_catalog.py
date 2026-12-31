import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "tools" / "build_catalog.py"
sys.path.insert(0, str(SCRIPT.parent))
import build_catalog
sys.path.pop(0)


class StorageEntryDiscoveryTests(unittest.TestCase):
    def discover(self, linked=(), outside=()):
        root = Path("synthetic-repo")
        ai = root / "AI"
        common = ai / "tools"
        storage = common / "storage"
        entries = [storage / name for name in ("cli.py", "disk_cli.py", "formal_cli.py")]
        files = {common / "helper.py", *entries, storage / "internal.py"}
        dirs = {ai, common, storage}
        with (patch.object(Path, "is_dir", lambda path: path in dirs),
              patch.object(Path, "is_file", lambda path: path in files),
              patch.object(Path, "glob", lambda path, pattern: sorted(p for p in files if p.parent == path)),
              patch.object(build_catalog, "is_link", lambda path: path in linked),
              patch.object(build_catalog, "within", lambda path, _: path not in outside)):
            return build_catalog.discover(root, {}, {})

    def test_only_public_storage_entries_are_discovered(self):
        sources = self.discover()
        self.assertEqual([source[1] for source in sources],
                         ["helper.py", "cli.py", "disk_cli.py", "formal_cli.py"])
        self.assertEqual([source[3].as_posix() for source in sources[1:]],
                         [f"synthetic-repo/AI/tools/storage/{name}" for name in
                          ("cli.py", "disk_cli.py", "formal_cli.py")])
        self.assertTrue(all(source[2] == ["通用"] for source in sources))

    def test_linked_or_outside_storage_paths_are_skipped(self):
        root = Path("synthetic-repo")
        ai = root / "AI"
        common = ai / "tools"
        storage = common / "storage"
        for path in (ai, common, storage):
            with self.subTest(linked=path):
                self.assertEqual([source[1] for source in self.discover(linked={path})], ["helper.py"])
        for path in (common, storage):
            with self.subTest(outside=path):
                self.assertFalse(any(source[3].parent == storage for source in self.discover(outside={path})))
        for field in ("linked", "outside"):
            for name in ("cli.py", "disk_cli.py", "formal_cli.py"):
                with self.subTest(field=field, name=name):
                    sources = self.discover(**{field: {storage / name}})
                    self.assertNotIn(name, [source[1] for source in sources])
                    self.assertEqual(len(sources), 3)


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "repo with 空格"
        self.catalog = self.root / "AI" / "catalog"
        self.catalog.mkdir(parents=True)
        self.tool = self.root / "AI" / "tools" / "build_catalog.py"
        self.tool.parent.mkdir(parents=True)
        shutil.copyfile(SCRIPT, self.tool)
        shutil.copyfile(SCRIPT.with_name("skill_manager.py"), self.tool.with_name("skill_manager.py"))
        self.write("AI/catalog/template.html", "<!doctype html>\n<!-- TOOLBOX_STYLE -->\n<!-- TOOLBOX_DATA -->\n<!-- TOOLBOX_SCRIPT -->\n")
        self.write("AI/catalog/style.css", "body { color: black; }\n")
        self.write("AI/catalog/app.js", "console.log('offline');\n")
        self.metadata("skills", {"sample": {"title": "示例工具", "category": "协作与交付", "summary": "安全描述", "related": ["helper.py"]}})
        self.metadata("tools", {})
        self.write("AI/skills/sample/SKILL.md", "---\nname: sample\ndescription: Shared description\n---\nSource.\n")
        self.write("AI/tools/helper.py", '"""Small helper."""\n')

    def write(self, relative, text):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
        return path

    def metadata(self, kind, value):
        if kind == "skills":
            for item in value.values():
                if isinstance(item, dict):
                    item.setdefault("clients", ["codex", "claude"])
                    item.setdefault("scope", "user")
        self.write(f"AI/catalog/{kind}.json", json.dumps(value, ensure_ascii=False))

    def cli(self, *args):
        return subprocess.run([sys.executable, "-B", str(self.tool), *args], cwd=self.root,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=15, check=False)

    def payload(self):
        page = (self.root / "AI/index.html").read_text(encoding="utf-8")
        content = re.search(r'<script id="catalog-data" type="application/json">(.*?)</script>', page).group(1)
        return page, json.loads(content)

    def test_merge_add_change_delete_and_related(self):
        self.assertEqual(self.cli().returncode, 0)
        _, data = self.payload()
        skills = [x for x in data["items"] if x["kind"] == "skill"]
        self.assertEqual(len(skills), 1)
        self.assertEqual(len(skills[0]["sources"]), 1)
        self.assertEqual(skills[0]["sources"][0]["clients"], ["Codex", "ClaudeCode"])
        self.assertEqual(skills[0]["sources"][0]["href"], "skills/sample/SKILL.md")
        self.assertEqual(skills[0]["related"], ["tool:helper.py"])
        self.write("AI/skills/sample/SKILL.md", "---\nname: sample\ndescription: New variant\n---\n")
        self.assertEqual(self.cli("--check").returncode, 1)
        self.assertEqual(self.cli().returncode, 0)
        _, data = self.payload()
        skills = [x for x in data["items"] if x["kind"] == "skill"]
        self.assertEqual(len(skills), 1)
        self.assertEqual(skills[0]["source_description"], "New variant")
        (self.root / "AI/tools/helper.py").unlink()
        self.assertEqual(self.cli().returncode, 0)
        _, data = self.payload()
        self.assertFalse(any(x["name"] == "helper.py" for x in data["items"]))
        self.assertTrue(all(not x["related"] for x in data["items"]))

    def test_hook_clients_can_only_narrow_skill_clients(self):
        self.write("AI/skills/sample/hooks/validator.py", '"""Validate a message."""\n')
        meta = {"title": "Hook", "category": "协作与交付", "summary": "Check", "clients": ["claude"]}
        self.metadata("tools", {"validator.py": meta})
        self.assertEqual(self.cli().returncode, 0)
        hook = next(item for item in self.payload()[1]["items"] if item["id"] == "tool:validator.py")
        self.assertEqual(hook["sources"][0]["clients"], ["ClaudeCode"])
        self.metadata("skills", {"sample": {**meta, "clients": ["codex"]}})
        self.assertNotEqual(self.cli().returncode, 0)
        self.metadata("tools", {"validator.py": {**meta, "clients": ["unknown"]}})
        self.assertNotEqual(self.cli().returncode, 0)

    def test_client_scope_and_missing_configuration(self):
        self.metadata("skills", {"sample": {"title": "Sample", "category": "协作与交付", "summary": "Example",
                                             "clients": ["claude"]}})
        self.assertEqual(self.cli().returncode, 0)
        _, data = self.payload()
        skill = next(x for x in data["items"] if x["kind"] == "skill")
        self.assertEqual(skill["sources"][0]["clients"], ["ClaudeCode"])
        self.metadata("skills", {})
        self.assertEqual(self.cli().returncode, 2)

    def test_metadata_errors_preserve_page_and_check_never_writes(self):
        self.assertEqual(self.cli().returncode, 0)
        page = (self.root / "AI/index.html").read_bytes()
        self.write("AI/catalog/skills.json", '{"bad": 12}')
        self.assertEqual(self.cli().returncode, 2)
        self.assertEqual(self.cli("--check").returncode, 2)
        self.assertEqual((self.root / "AI/index.html").read_bytes(), page)

    def test_script_injection_unicode_and_private_scope(self):
        attack = '</script><script>window.injected=1</script>'
        self.metadata("skills", {"sample": {"title": "中文", "category": "协作与交付", "summary": attack}})
        self.write("user/.agents/skills/private/SKILL.md", "private-personal-data")
        self.assertEqual(self.cli().returncode, 0)
        page, data = self.payload()
        self.assertNotIn(attack, page)
        self.assertNotIn("private-personal-data", page)
        self.assertEqual(next(x for x in data["items"] if x["name"] == "sample")["summary"], attack)

    def test_source_edits_and_newline_normalization(self):
        self.assertEqual(self.cli().returncode, 0)
        page = (self.root / "AI/index.html").read_bytes()
        for path in list((self.root / "AI").rglob("*")):
            if path.is_file() and path.name != "index.html":
                content = path.read_bytes().replace(b"\r\n", b"\n")
                path.write_bytes(content.replace(b"\n", b"\r\n"))
        self.assertEqual(self.cli("--check").returncode, 0)
        self.assertEqual((self.root / "AI/index.html").read_bytes(), page)
        with (self.root / "AI/tools/helper.py").open("a", encoding="utf-8") as stream:
            stream.write("# source changed\n")
        self.assertEqual(self.cli("--check").returncode, 1)
        self.assertEqual((self.root / "AI/index.html").read_bytes(), page)
        self.assertEqual(self.cli().returncode, 0)
        self.assertNotEqual((self.root / "AI/index.html").read_bytes(), page)

    def test_skill_reference_document_changes_are_detected(self):
        self.assertEqual(self.cli().returncode, 0)
        page = (self.root / "AI/index.html").read_bytes()
        self.write("AI/skills/sample/references/guide.md", "An updated guide.\n")
        self.assertEqual(self.cli("--check").returncode, 1)
        self.assertEqual((self.root / "AI/index.html").read_bytes(), page)
        self.assertEqual(self.cli().returncode, 0)
        self.assertEqual(self.cli("--check").returncode, 0)

    def test_watch_rebuilds_without_opening_browser(self):
        process = subprocess.Popen([sys.executable, "-B", str(self.tool), "--watch"], cwd=self.root,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            page = self.root / "AI/index.html"
            deadline = time.monotonic() + 8
            while not page.exists() and time.monotonic() < deadline:
                time.sleep(.05)
            self.assertTrue(page.exists())
            previous = page.read_bytes()
            self.write("AI/tools/new-tool.py", '"""A new tool."""\n')
            deadline = time.monotonic() + 8
            while time.monotonic() < deadline and page.read_bytes() == previous:
                time.sleep(.1)
            self.assertNotEqual(page.read_bytes(), previous)
        finally:
            process.terminate()
            process.wait(timeout=5)

    def test_same_client_tool_variants_have_distinct_stable_ids(self):
        self.write("AI/skills/sample/scripts/shared.py", '"""One."""\n')
        self.write("AI/skills/other/SKILL.md", "---\nname: other\ndescription: Other\n---\n")
        self.metadata("skills", {name: {"title": name, "category": "协作与交付", "summary": "说明"}
                                 for name in ("sample", "other")})
        second = self.write("AI/skills/other/scripts/shared.py", '"""Two."""\n')
        self.assertEqual(self.cli().returncode, 0)
        _, data = self.payload()
        variants = [item for item in data["items"] if item["name"] == "shared.py"]
        ids = {item["id"] for item in variants}
        self.assertEqual(len(ids), 2)
        self.assertTrue(all(item["variant_label"] for item in variants))
        second.write_text('"""Two changed."""\n', encoding="utf-8")
        self.assertEqual(self.cli().returncode, 0)
        _, data = self.payload()
        self.assertEqual({item["id"] for item in data["items"] if item["name"] == "shared.py"}, ids)

    def test_orphan_metadata_and_related_warn_without_retaining_cards(self):
        self.metadata("skills", {"sample": {"title": "示例", "category": "协作与交付", "summary": "说明", "related": ["gone.py"]},
                                 "deleted": {"title": "已删除", "category": "工具管理", "summary": "说明"}})
        result = self.cli()
        self.assertEqual(result.returncode, 0)
        self.assertIn("Unused metadata", result.stderr.decode("utf-8"))
        self.assertIn("Unresolved related", result.stderr.decode("utf-8"))
        _, data = self.payload()
        self.assertFalse(any(item["name"] == "deleted" for item in data["items"]))
        self.assertTrue(all("gone.py" not in item["related"] for item in data["items"]))
        self.assertEqual(self.cli("--check").returncode, 0)

    def test_different_absolute_root_cwd_and_timezone_preserve_output(self):
        self.assertEqual(self.cli().returncode, 0)
        expected = (self.root / "AI/index.html").read_bytes()
        other = self.root.parent / "second 空格 root"
        shutil.copytree(self.root, other)
        env = os.environ.copy()
        env["TZ"] = "Pacific/Honolulu"
        result = subprocess.run([sys.executable, "-B", str(other / "AI/tools/build_catalog.py"), "--check"],
                                cwd=self.root.parent, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8"))
        self.assertEqual((other / "AI/index.html").read_bytes(), expected)

    def test_generated_page_crlf_does_not_cause_false_stale_result(self):
        self.assertEqual(self.cli().returncode, 0)
        page = self.root / "AI/index.html"
        crlf = page.read_bytes().replace(b"\n", b"\r\n")
        page.write_bytes(crlf)
        self.assertEqual(self.cli("--check").returncode, 0)
        self.assertEqual(page.read_bytes(), crlf)
        self.assertEqual(self.cli().returncode, 0)
        self.assertEqual(page.read_bytes(), crlf)

    def test_outside_skill_link_is_not_followed(self):
        outside = self.root.parent / "outside-private-skill"
        outside.mkdir()
        (outside / "SKILL.md").write_text("---\nname: private\ndescription: private-secret-marker\n---\n", encoding="utf-8")
        link = self.root / "AI/skills/outside"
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
            self.assertEqual(self.cli().returncode, 0)
            page, _ = self.payload()
            self.assertNotIn("private-secret-marker", page)
        finally:
            if os.name == "nt":
                os.rmdir(link)
            else:
                link.unlink()


if __name__ == "__main__":
    unittest.main()
