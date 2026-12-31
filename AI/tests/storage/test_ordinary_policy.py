"""In-memory checks for the ordinary session path policy."""
from pathlib import Path
import json
import sys
import unittest


TOOLS = Path(__file__).resolve().parents[2] / "tools"
sys.path.insert(0, str(TOOLS))
from storage.project_policy import POLICY_VERSION, _parse_policy, batch_id, scope_from_batch, session_scope


class SessionPolicyTests(unittest.TestCase):
    def test_exact_endpoints(self):
        cases = (
            (r"F:\code\mini-game", "resource/verify", r"F:\code\mini-game\resource\verify\archived-session-a"),
            (r"F:\code\go-tool", "output", r"F:\code\go-tool\output\archived\session-a"),
            (r"H:\code\education_project", "verify", r"H:\code\education_project\verify\archived\session-a"),
        )
        for root, area, expected in cases:
            with self.subTest(root=root, area=area):
                scope = session_scope(root, area, "session-a")
                self.assertEqual(scope.archived, expected)
                self.assertEqual(scope.policy_version, POLICY_VERSION)

    def test_rejects_unapproved_roots_and_sessions(self):
        cases = (
            (r"F:\code\other", "output", "session-a"),
            (r"F:\code\go-tool\..\go-tool", "output", "session-a"),
            (r"F:\code\go-tool", "resource/verify", "session-a"),
            (r"F:\code\go-tool", "output", "session-a/../b"),
            (r"F:\code\go-tool", "output", "session-a."),
            (r"F:\code\go-tool", "output", "archived-session-a"),
        )
        for args in cases:
            with self.subTest(args=args), self.assertRaises(ValueError):
                session_scope(*args)

    def test_batch_binding(self):
        root = r"F:\code\go-tool"
        scope = session_scope(root, "verify", "session-a_b-1")
        self.assertEqual(batch_id(scope), "verify--session-a_b-1")
        self.assertEqual(scope_from_batch(root, batch_id(scope)), scope)
        self.assertEqual(scope_from_batch(root, "verify--session-a--session-b").task,
                         "session-a--session-b")
        for selector in ("verify--session-../a", "resource-verify--session-a", "verify--session-"):
            with self.subTest(selector=selector), self.assertRaises(ValueError):
                scope_from_batch(root, selector)

    def test_policy_cannot_expand_or_duplicate_fields(self):
        for raw in (b'{"schema":1,"schema":1}',
                    b'{"schema":1,"policy_version":1,"project":"go-tool","root":"F:\\\\code\\\\go-tool","areas":["other"]}',
                    b'{"schema":1,"policy_version":1,"project":"go-tool","root":"F:\\\\other","areas":["verify"]}'):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                _parse_policy(raw)
        valid = {"schema": 1, "policy_version": 1, "project": "go-tool",
                 "root": r"F:\code\go-tool", "areas": ["verify"]}
        self.assertEqual(_parse_policy(json.dumps(valid).encode())[1], ("go-tool", ("verify",)))
        for alteration in ({"areas": ["verify", "resource/verify"]}, {"extra": True}, {"policy_version": 2}):
            with self.subTest(alteration=alteration), self.assertRaises(ValueError):
                _parse_policy(json.dumps(dict(valid, **alteration)).encode())


if __name__ == "__main__":
    unittest.main()
