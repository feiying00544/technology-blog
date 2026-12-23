import importlib.util
from pathlib import Path
import unittest
from unittest import mock


SCRIPT = Path(__file__).resolve().parents[1] / "tools/skill_probe.py"
SPEC = importlib.util.spec_from_file_location("skill_probe", SCRIPT)
probe = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(probe)
ROOT = SCRIPT.parents[2]


class SkillProbeTests(unittest.TestCase):
    def test_codex_validates_enabled_path_and_uniqueness(self):
        path = ROOT / "AI/skills/demo/SKILL.md"
        entry = {"name": "demo", "path": str(path), "enabled": True}
        self.assertEqual(probe.summarize(ROOT, {"demo"}, [entry], "codex")["status"], "passed")
        for change in ({"enabled": False}, {"path": str(ROOT / "SKILL.md")}):
            report = probe.summarize(ROOT, {"demo", "other"}, [entry, {**entry, **change}], "codex")
            self.assertEqual(report["status"], "failed")
            self.assertEqual(report["disabled_or_wrong_source"], ["demo"])
            self.assertEqual(report["duplicates"], ["demo"])
            self.assertEqual(report["missing"], ["other"])

    def test_claude_is_names_only(self):
        entries = [{"name": "demo"}, {"name": "third-party"}]
        report = probe.summarize(ROOT, {"demo"}, entries, "claude")
        self.assertEqual(report["verification"], "command_names")
        self.assertEqual(report["status"], "passed")
        self.assertEqual(report["found"], 1)

    @mock.patch.object(probe.shutil, "which", return_value=None)
    def test_absent_clients_never_launch(self, which):
        with mock.patch.object(probe.subprocess, "Popen") as launch:
            report = probe.discover(ROOT, [ROOT], {}, "all")
        launch.assert_not_called()
        self.assertEqual(report["status"], "failed")
        self.assertEqual([r["status"] for r in report["results"]], ["unavailable"] * 2)

    def test_protocol_handshake_has_no_user_message(self):
        for client in ("codex", "claude"):
            with self.subTest(client=client), mock.patch.object(probe, "channel") as channel:
                send, receive = mock.Mock(), mock.Mock()
                channel.return_value.__enter__.return_value = (send, receive)
                items = [{"name": "demo"}]
                if client == "codex":
                    row = {"cwd": str(ROOT), "skills": items}
                    receive.side_effect = [{"result": {}}, {"result": {"data": [row]}}]
                    self.assertEqual(probe.codex_skills("codex", ROOT), items)
                    self.assertEqual([call.args[0]["method"] for call in send.call_args_list],
                                     ["initialize", "initialized", "skills/list"])
                else:
                    receive.return_value = {"response": {"subtype": "success", "response": {"commands": items}}}
                    self.assertEqual(probe.claude_skills("claude", ROOT), items)
                    send.assert_called_once()
                    self.assertEqual(send.call_args.args[0]["request"]["subtype"], "initialize")
                    self.assertIn("--no-session-persistence", channel.call_args.args[0])
