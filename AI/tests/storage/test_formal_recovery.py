"""Explicit interrupted-run closure over synthetic in-memory adapters."""
from contextlib import contextmanager
import hashlib
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from AI.tools.storage import formal_runtime
from test_formal_approval import Guard
from test_formal_engine import fixture
from test_formal_execution import Mover
from test_formal_runtime import base_request
from test_formal_store import Backend


class RecoveryTest(unittest.TestCase):
    @patch("AI.tools.storage.formal_approval.time.time", return_value=1000)
    def test_unconfirmed_move_is_closed_only_with_independent_confirmation(self, _clock):
        manifest, guard, mover = fixture(), Guard(), Mover()
        manifest["sourceManifest"]["sha256"] = hashlib.sha256(b"synthetic input").hexdigest()
        base, backend = base_request(manifest), Backend(manifest)

        @contextmanager
        def mock_guard(state, selection):
            yield guard

        @contextmanager
        def mock_backend(held, selected_manifest, policy):
            yield backend

        with patch.object(formal_runtime, "guard", mock_guard), \
             patch.object(formal_runtime, "NativeRecordBackend", mock_backend), \
             patch.object(formal_runtime, "WindowsMover", return_value=mover):
            issued = formal_runtime.perform({**base, "action": "issue", "operation": "archive", "ttlSeconds": 60})
            mover.fail_verify = True
            partial = formal_runtime.perform({**base, "action": "archive", "approvalDigest": issued["approvalDigest"],
                                              "observations": issued["observations"]})
            self.assertTrue(partial["recoveryRequired"])
            with self.assertRaises(ValueError):
                formal_runtime.perform({**base, "action": "issue", "operation": "archive", "ttlSeconds": 60})
            recovery = formal_runtime.perform({**base, "action": "recovery-plan", "approvalDigest": issued["approvalDigest"],
                                               "issuedObservations": issued["observations"], "ttlSeconds": 60})
            self.assertEqual(recovery["recoveryPlan"]["resolution"]["outcome"], "moved")
            close = {**base, "action": "recover", "approvalDigest": issued["approvalDigest"],
                     "issuedObservations": issued["observations"], "recoveryPlan": recovery["recoveryPlan"],
                     "confirmationDigest": recovery["approvalDigest"], "observations": recovery["observations"]}
            with self.assertRaises(ValueError):
                formal_runtime.perform({**close, "confirmationDigest": "0" * 64})
            result = formal_runtime.perform(close)
            self.assertEqual(result["status"], "completed")
            self.assertTrue(result["newApprovalRequired"])
            with self.assertRaises(ValueError):
                formal_runtime.perform(close)
            mover.fail_verify = False
            restore = formal_runtime.perform({**base, "action": "issue", "operation": "restore", "ttlSeconds": 60})
            done = formal_runtime.perform({**base, "action": "restore", "approvalDigest": restore["approvalDigest"],
                                           "observations": restore["observations"]})
            self.assertEqual(done["status"], "completed")

    @patch("AI.tools.storage.formal_approval.time.time", return_value=1000)
    def test_consumed_without_intent_can_only_be_explicitly_closed(self, _clock):
        manifest, guard, mover = fixture(), Guard(), Mover()
        manifest["sourceManifest"]["sha256"] = hashlib.sha256(b"synthetic input").hexdigest()
        base, backend = base_request(manifest), Backend(manifest)

        @contextmanager
        def mock_guard(state, selection):
            yield guard

        @contextmanager
        def mock_backend(held, selected_manifest, policy):
            yield backend

        with patch.object(formal_runtime, "guard", mock_guard), \
             patch.object(formal_runtime, "NativeRecordBackend", mock_backend), \
             patch.object(formal_runtime, "WindowsMover", return_value=mover):
            issued = formal_runtime.perform({**base, "action": "issue", "operation": "archive", "ttlSeconds": 60})
            with patch.object(mover, "preflight_one", side_effect=ValueError("fault")):
                partial = formal_runtime.perform({**base, "action": "archive", "approvalDigest": issued["approvalDigest"],
                                                  "observations": issued["observations"]})
            self.assertTrue(partial["recoveryRequired"])
            plan = formal_runtime.perform({**base, "action": "recovery-plan", "approvalDigest": issued["approvalDigest"],
                                           "issuedObservations": issued["observations"], "ttlSeconds": 60})
            self.assertEqual(plan["recoveryPlan"]["resolution"]["outcome"], "no_pending")
            done = formal_runtime.perform({**base, "action": "recover", "approvalDigest": issued["approvalDigest"],
                                          "issuedObservations": issued["observations"], "recoveryPlan": plan["recoveryPlan"],
                                          "confirmationDigest": plan["approvalDigest"], "observations": plan["observations"]})
            self.assertEqual(done["status"], "completed")


if __name__ == "__main__":
    unittest.main()
