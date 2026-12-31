"""In-memory approval sequencing; no filesystem or coordination lock."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from AI.tools.storage import formal_approval
from test_formal_engine import fixture, observations


class Guard:
    def __init__(self):
        self.policy = {"state": "synthetic", "index": "pinned"}
        self.checks = 0
        self.fail_after = None

    def check(self):
        self.checks += 1
        if self.fail_after is not None and self.checks >= self.fail_after:
            raise ValueError("synthetic_guard_failure")

    def binding(self):
        return self.policy


class Store:
    def __init__(self):
        self.issued = {}
        self.consumed = {}

    def create_issued(self, key, value):
        if key in self.issued:
            raise FileExistsError(key)
        self.issued[key] = value

    def read_issued(self, key):
        return self.issued[key]

    def consume_new(self, key, value):
        if key in self.consumed:
            raise FileExistsError(key)
        self.consumed[key] = value


class ApprovalTest(unittest.TestCase):
    @patch("AI.tools.storage.formal_approval.time.time", return_value=1000)
    def test_issue_consume_and_replay_refusal(self, _clock):
        guard, store = Guard(), Store()
        digest = formal_approval.issue(guard, store, fixture(), observations(), "archive", 60)
        claim = formal_approval.consume(guard, store, fixture(), observations(), "archive", digest)
        self.assertEqual(claim["operation"], "archive")
        self.assertEqual(len(store.consumed), 1)
        with self.assertRaises(FileExistsError):
            formal_approval.consume(guard, store, fixture(), observations(), "archive", digest)

    @patch("AI.tools.storage.formal_approval.time.time")
    def test_changed_bindings_and_expiry_cannot_consume(self, clock):
        clock.return_value = 1000
        guard, store = Guard(), Store()
        digest = formal_approval.issue(guard, store, fixture(), observations(), "archive", 60)
        changed = fixture()
        changed["entries"][0]["destinationRelativePath"] = "other/a.txt"
        with self.assertRaises(ValueError):
            formal_approval.consume(guard, store, changed, observations(), "archive", digest)
        guard.policy["index"] = "changed"
        with self.assertRaises(ValueError):
            formal_approval.consume(guard, store, fixture(), observations(), "archive", digest)
        guard.policy["index"] = "pinned"
        clock.return_value = 1060
        with self.assertRaises(ValueError):
            formal_approval.consume(guard, store, fixture(), observations(), "archive", digest)
        self.assertEqual(store.consumed, {})

    @patch("AI.tools.storage.formal_approval.time.time", return_value=1000)
    def test_guard_failure_before_consumption_and_after_consumption(self, _clock):
        guard, store = Guard(), Store()
        digest = formal_approval.issue(guard, store, fixture(), observations(), "archive", 60)
        guard.fail_after = guard.checks + 2
        with self.assertRaises(ValueError):
            formal_approval.consume(guard, store, fixture(), observations(), "archive", digest)
        self.assertEqual(store.consumed, {})
        guard.fail_after = guard.checks + 3
        with self.assertRaises(ValueError):
            formal_approval.consume(guard, store, fixture(), observations(), "archive", digest)
        self.assertEqual(len(store.consumed), 1)


if __name__ == "__main__":
    unittest.main()
