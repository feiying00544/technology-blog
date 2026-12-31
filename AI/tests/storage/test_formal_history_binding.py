"""Pure policy digest checks; no control root or lock is opened."""
from dataclasses import replace
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from AI.tools.storage.history_guard import HistoryPolicy, HistoryRoot, _policy


class HistoryBindingTest(unittest.TestCase):
    def test_record_acl_policy_changes_independent_anchor_digest(self):
        identity = (1, 2, "a" * 64)
        policy = HistoryPolicy(project_root="F:\\demo", state_identity=identity,
                               history_roots=(HistoryRoot("F:\\demo\\history", identity),),
                               history_digest="b" * 64, protected_aliases=())
        state = "F:\\demo\\.local\\archive\\state"
        old_document, old_digest = _policy(policy, state)
        self.assertNotIn("recordPolicyDigest", old_document)
        new_document, new_digest = _policy(replace(policy, record_policy_digest="c" * 64), state)
        self.assertEqual(new_document["recordPolicyDigest"], "c" * 64)
        self.assertNotEqual(old_digest, new_digest)
        with self.assertRaises(ValueError):
            _policy(replace(policy, record_policy_digest="not-a-digest"), state)


if __name__ == "__main__":
    unittest.main()
