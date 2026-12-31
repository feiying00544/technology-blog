"""Synthetic admission adapter checks; no filesystem or runtime writes."""
from contextlib import nullcontext
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from AI.tools.storage import formal_engine, formal_runtime, history_admission, photo_formal
from AI.tools.storage.history_guard import HistoryPolicy, HistoryRoot, _policy
from AI.tests.storage.test_photo_formal import fixture


class AdmissionTest(unittest.TestCase):
    def setUp(self):
        self.root = r"f:\code\go-tool"
        self.state = self.root + r"\.local\archive\state"
        self.identity = (1, 2, "a" * 64)
        self.controls = {"file": "b" * 64, "directories": {k: "c" * 64 for k in ("", "issued", "consumed", "events")}}
        self.policy = HistoryPolicy(self.root, self.identity,
            (HistoryRoot(self.root + r"\.local\archive\history\old", self.identity),
             HistoryRoot(r"f:\code\mini-game\.local\archive\history\old", self.identity)),
            "d" * 64, (), "e" * 64,
            ((r"f:\old", r"f:\new", "f" * 64),), formal_engine._digest(self.controls))
        self.doc, self.pin = _policy(self.policy, self.state)
        self.binding = {"stateRoot": self.state, "stateIdentity": list(self.identity),
                        "policyDigest": self.pin, "historyDigest": self.policy.history_digest,
                        "recordPolicyDigest": self.policy.record_policy_digest}

    def build(self, binding=None):
        held = Mock()
        held.binding.return_value = self.binding if binding is None else binding
        with patch.object(history_admission, "load", return_value=self.policy), \
             patch.object(history_admission, "guard", return_value=nullcontext(held)):
            return history_admission.admission(self.root, self.pin, self.controls)

    def test_adapter_matches_both_entry_shapes_without_authority_or_registration(self):
        admission = self.build()
        self.assertEqual(set(admission), {"stateRoot", "historyPolicy", "policyPin", "recordPolicy"})
        selection, _ = fixture()
        request = photo_formal.guarded_request(selection, "import-plan", admission, {"ttlSeconds": 60})
        result = formal_runtime._selection(request, request["manifest"], registration=False)
        self.assertEqual(result.policy, self.policy)
        self.assertIsNone(result.self_registration)

    def test_bad_controls_or_binding_refuse(self):
        for key in ("stateRoot", "stateIdentity", "policyDigest", "historyDigest", "recordPolicyDigest"):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "independent_admission_mismatch"):
                self.build({**self.binding, key: "wrong"})
        self.controls["file"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "independent_admission_mismatch"):
            self.build()

    def test_inactive_or_changed_domain_fails_closed(self):
        for error in ("history_domain_not_active", "independent_history_anchor_mismatch", "history_root_changed"):
            with self.subTest(error=error), patch.object(history_admission, "load", return_value=self.policy), \
                 patch.object(history_admission, "guard", side_effect=ValueError(error)), self.assertRaisesRegex(ValueError, error):
                history_admission.admission(self.root, self.pin, self.controls)
        with patch.object(history_admission, "load", side_effect=ValueError("independent_history_anchor_mismatch")):
            with self.assertRaisesRegex(ValueError, "anchor_mismatch"):
                history_admission.admission(self.root, self.pin, self.controls)


if __name__ == "__main__":
    unittest.main()
