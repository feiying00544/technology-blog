import importlib.util
import io
import os
import re
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock


SKILL = Path(__file__).resolve().parents[1] / "skills" / "ai-video-storyboard"
TOOL = SKILL / "scripts" / "build_storyboard.py"


class StoryboardTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / "分段.md"
        self.script = self.root / "剧本.md"
        self.out = self.root / "全片.md"
        guide = (SKILL / "references/prompt-cards.md").read_text(encoding="utf-8")
        self.example = guide.split("~~~~markdown\n")[1].split("~~~~")[0]
        self.source.write_text(self.example, encoding="utf-8")
        self.script.write_text("**甲：** 进来吧。", encoding="utf-8")
        for name in re.findall(r"\]\(<([^>]+)>\)", self.example):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()

    def invoke(self, *args, success=True):
        result = subprocess.run([sys.executable, "-X", "utf8", "-B", str(TOOL), str(self.source),
                                 "--dialogue", str(self.script), *args],
                                capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0 if success else 2, result.stderr)
        return result

    def test_export_preserves_actor_notes_and_live_handoff(self):
        source = self.example.replace("甲抬眼", "甲保持自然的下颌曲线，抬眼")
        self.source.write_text(source, encoding="utf-8")
        self.invoke()
        self.assertFalse(self.out.exists())
        args = ["--output", str(self.out)]
        status = self.invoke(*args)
        self.assertIn("7–8 秒", status.stdout)
        output = self.out.read_text(encoding="utf-8").split("```text\n")[1]
        self.assertIn("自然的下颌曲线", output)
        self.assertIn("镜 01–02 在本片中的结束画面", output)
        self.assertNotIn("实际生成视频", output)
        self.assertNotIn("@镜02", output)
        self.invoke(*args, "--check")
        self.source.write_text(source.replace("停半拍", "停一拍"), encoding="utf-8")
        self.invoke(*args, "--check", success=False)
        self.invoke(*args, "--update")
        self.invoke(*args, "--check")

    def test_invalid_contracts(self):
        for before, after in [
            ("镜 01–02 实际生成", "镜 00 实际生成"),
            ("@镜01_收伞_遮脸", "@镜02_伞架"),
            ("@镜01_收伞_遮脸", "@镜01_收伞_遮脸 @镜02_伞架"),
            ("仅对照", "起拍"),
            ("沿用 @甲面部板", "沿用 @乙面部板"),
            ("约 3 秒", "约 4 秒"),
            ("甲用 @甲音色", "乙用 @甲音色"),
            ("进来吧。", "进来！"),
        ]:
            with self.subTest(after=after):
                self.assertIn(before, self.example)
                self.source.write_text(self.example.replace(before, after), encoding="utf-8")
                self.invoke(success=False)

    def test_missing_asset(self):
        (self.root / "甲服装板.png").unlink()
        self.assertIn("Missing local file", self.invoke(success=False).stderr)

    def test_protect_inputs_and_foreign_export(self):
        self.out.write_text("Handwritten", encoding="utf-8")
        for path in (self.source, self.out, self.script, self.root / "other.txt"):
            self.invoke("--output", str(path), success=False)
            self.invoke("--output", str(path), "--update", success=False)
        self.assertEqual(self.out.read_text(encoding="utf-8"), "Handwritten")
        self.assertEqual(self.source.read_text(encoding="utf-8"), self.example)

    def test_unrelated_fences_and_fenced_headings_are_ignored(self):
        extra = ("\n## 首帧复做说明\n\n```text\n## 镜 伪标题｜不属于分镜\n"
                 "仅用于静态复做。\n```\n")
        self.source.write_text(self.example + extra, encoding="utf-8")
        self.invoke("--output", str(self.out))
        output = self.out.read_text(encoding="utf-8")
        self.assertNotIn("伪标题", output)
        self.assertNotIn("静态复做", output)
        self.assertIn("storyboard-sha256:", output)

    def test_real_missing_or_extra_card_still_fails(self):
        self.source.write_text(self.example.replace("```text\n镜 03", "```other\n镜 03"), encoding="utf-8")
        self.invoke(success=False)
        changed = self.example.replace("## 镜 03｜回答", "## 镜 03｜回答\n\n```text\nextra card\n```", 1)
        self.source.write_text(changed, encoding="utf-8")
        self.invoke(success=False)

    def test_edited_export_and_legacy_hand_edits_are_preserved(self):
        self.invoke("--output", str(self.out))
        original = self.out.read_text(encoding="utf-8")
        edited = original + "\nManual note to preserve.\n"
        self.out.write_text(edited, encoding="utf-8")
        self.invoke("--output", str(self.out), "--update", success=False)
        self.assertEqual(self.out.read_text(encoding="utf-8"), edited)
        legacy = re.sub(r"^<!-- storyboard-sha256: [0-9a-f]{64} -->\n", "", original, flags=re.M)
        self.out.write_text(legacy, encoding="utf-8")
        self.invoke("--output", str(self.out), "--check")
        self.invoke("--output", str(self.out), "--update")
        self.assertEqual(self.out.read_text(encoding="utf-8"), legacy)
        self.source.write_text(self.example.replace("停半拍", "停一拍"), encoding="utf-8")
        self.invoke("--output", str(self.out), "--update", success=False)
        self.assertEqual(self.out.read_text(encoding="utf-8"), legacy)

    def test_signed_export_accepts_crlf_and_refreshes(self):
        self.invoke("--output", str(self.out))
        content = self.out.read_text(encoding="utf-8")
        self.out.write_bytes(content.replace("\n", "\r\n").encode("utf-8"))
        self.invoke("--output", str(self.out), "--check")
        self.source.write_text(self.example.replace("停半拍", "停一拍"), encoding="utf-8")
        self.invoke("--output", str(self.out), "--update")
        self.invoke("--output", str(self.out), "--check")

    def test_hardlink_to_source_is_rejected(self):
        try:
            os.link(self.source, self.out)
        except OSError:
            self.skipTest("Hard links are unavailable in this environment")
        original = self.source.read_bytes()
        self.invoke("--output", str(self.out), "--update", success=False)
        self.assertEqual(self.source.read_bytes(), original)
        self.assertEqual(self.out.read_bytes(), original)
        self.out.unlink()
        os.link(self.script, self.out)
        dialogue = self.script.read_bytes()
        self.invoke("--output", str(self.out), "--update", success=False)
        self.assertEqual(self.script.read_bytes(), dialogue)
        self.assertEqual(self.out.read_bytes(), dialogue)

    def test_concurrent_output_change_is_not_overwritten(self):
        self.invoke("--output", str(self.out))
        self.source.write_text(self.example.replace("停半拍", "停一拍"), encoding="utf-8")
        spec = importlib.util.spec_from_file_location("storyboard_test_module", TOOL)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        original_read = module.stable_read
        calls = 0

        def racing_read(path):
            nonlocal calls
            if path == self.out:
                calls += 1
                if calls == 2:
                    self.out.write_text("Concurrent human edit", encoding="utf-8")
            return original_read(path)

        argv = [str(TOOL), str(self.source), "--dialogue", str(self.script), "--output", str(self.out), "--update"]
        with mock.patch.object(module, "stable_read", side_effect=racing_read), mock.patch.object(sys, "argv", argv), redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as error:
                module.main()
        self.assertEqual(error.exception.code, 2)
        self.assertEqual(self.out.read_text(encoding="utf-8"), "Concurrent human edit")
        self.assertFalse(any(path.name.startswith("tmp") for path in self.root.iterdir()))

    def test_concurrent_source_change_does_not_replace_export(self):
        self.invoke("--output", str(self.out))
        original_output = self.out.read_bytes()
        self.source.write_text(self.example.replace("停半拍", "停一拍"), encoding="utf-8")
        spec = importlib.util.spec_from_file_location("storyboard_source_race_test", TOOL)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        original_read = module.stable_read
        calls = 0

        def racing_read(path):
            nonlocal calls
            if path == self.source:
                calls += 1
                if calls == 3:
                    self.source.write_text(self.example.replace("停半拍", "停两拍"), encoding="utf-8")
            return original_read(path)

        argv = [str(TOOL), str(self.source), "--dialogue", str(self.script), "--output", str(self.out), "--update"]
        with mock.patch.object(module, "stable_read", side_effect=racing_read), mock.patch.object(sys, "argv", argv), redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as error:
                module.main()
        self.assertEqual(error.exception.code, 2)
        self.assertEqual(self.out.read_bytes(), original_output)
        self.assertFalse(any(path.name.startswith("tmp") for path in self.root.iterdir()))


if __name__ == "__main__":
    unittest.main()
