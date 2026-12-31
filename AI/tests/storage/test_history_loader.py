"""The fixed history anchor never supplies its own authority."""
from contextlib import nullcontext
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from AI.tools.storage import history_loader as subject
from AI.tools.storage.history_guard import HistoryPolicy, HistoryRoot, _policy


class HistoryLoaderTest(unittest.TestCase):
    def setUp(self):
        identity = (1, 2, "a" * 64)
        self.root = r"F:\code\go-tool"
        self.state = self.root + r"\.local\archive\state"
        policy = HistoryPolicy(self.root, identity,
            (HistoryRoot(self.root + r"\.local\archive\history\old", identity),
             HistoryRoot(r"F:\tmp\mini-game-archive\_workspace-archive-state", identity)),
            "b" * 64, (), "c" * 64,
            ((r"F:\old", r"F:\new", "d" * 64),), "e" * 64)
        document, self.pin = _policy(policy, self.state)
        self.anchor = {"schemaVersion": 1, "policyDigest": self.pin,
                       "policy": json.loads(json.dumps(document))}

    def load(self, pin):
        with patch.object(subject, "pinned_directory_chain", return_value=nullcontext()), \
             patch.object(subject, "pinned_json", return_value=nullcontext(self.anchor)):
            return subject.load(self.root, pin)

    def test_valid_independent_pin_round_trips_policy(self):
        policy = self.load(self.pin)
        self.assertEqual(_policy(policy, self.state)[1], self.pin)

    def test_absent_or_changed_pin_never_grants_authority(self):
        for pin in ("", "0" * 64):
            with self.subTest(pin=pin), self.assertRaises(ValueError):
                self.load(pin)
        self.anchor["policy"]["historyDigest"] = "f" * 64
        with self.assertRaisesRegex(ValueError, "anchor_mismatch"):
            self.load(self.pin)

    def test_missing_record_policy_rejected(self):
        self.anchor["policy"].pop("recordPolicyDigest")
        policy = HistoryPolicy(self.root, (1, 2, "a" * 64),
            (HistoryRoot(self.root + r"\.local\archive\history\old", (1, 2, "a" * 64)),
             HistoryRoot(r"F:\tmp\mini-game-archive\_workspace-archive-state", (1, 2, "a" * 64))),
            "b" * 64, (), "c" * 64, ((r"F:\old", r"F:\new", "d" * 64),))
        self.pin = _policy(policy, self.state)[1]
        self.anchor["policyDigest"] = self.pin
        with self.assertRaisesRegex(ValueError, "record_policy_pin_required"):
            self.load(self.pin)


if __name__ == "__main__":
    unittest.main()
