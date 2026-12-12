import json
from pathlib import Path
import subprocess
import sys
import unittest


HOOK = Path(__file__).resolve().parents[2] / "ClaudeCode" / "skills" / "commit" / "hooks" / "validate-commit-msg.py"


class CommitHookTests(unittest.TestCase):
    def decision(self, command):
        run = subprocess.run([sys.executable, str(HOOK)], input=json.dumps({"tool_input": {"command": command}}).encode(),
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
        return json.loads(run.stdout)["hookSpecificOutput"]["permissionDecision"] if run.stdout else "allow"

    def test_common_direct_message_forms(self):
        for command in ["git -C 'some path' commit -m'bad'", "git commit --message=bad",
                        'git commit --message "bad"', 'git commit -m"bad"']:
            with self.subTest(command=command):
                self.assertEqual(self.decision(command), "deny")
        for command in ['git commit -m"[Fix][UI]Adjust layout"',
                        "git -C folder commit --message='[Add][Core]New feature'"]:
            with self.subTest(command=command):
                self.assertEqual(self.decision(command), "allow")

    def test_unrelated_commands_and_message_files_are_not_read(self):
        for command in ["echo git commit -m bad", "git commit -F no-such-file", "git status"]:
            with self.subTest(command=command):
                self.assertEqual(self.decision(command), "allow")
        self.assertEqual(self.decision('git commit -m "[Fix][UI]x Co-Authored-By: X"'), "deny")


if __name__ == "__main__":
    unittest.main()
