"""End-to-end request handling using only in-memory trusted adapters."""
from contextlib import contextmanager
import base64
import hashlib
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from AI.tools.storage import formal_engine, formal_runtime
from test_formal_approval import Guard
from test_formal_engine import fixture
from test_formal_execution import Mover
from test_formal_store import Backend


def base_request(manifest):
    digest = formal_engine._digest(manifest)
    return {"protocol": "python-formal-v1", "stateRoot": "F:\\demo\\.local\\archive\\state",
            "manifest": manifest,
            "historyPolicy": {"projectRoot": "F:\\demo", "stateIdentity": [1, 2, "a" * 64],
                              "historyRoots": [{"path": "F:\\demo\\history", "identity": [1, 3, "a" * 64]}],
                              "historyDigest": "b" * 64, "protectedAliases": [], "originalDigest": "",
                              "relocationMappings": [], "recordPolicyDigest": "c" * 64},
            "policyPin": "d" * 64,
            "selfRegistration": {"relativePath": "test/batch/manifest.json", "sha256": digest,
                                 "profileId": "test", "batchId": "batch", "manifestDigest": digest},
            "recordPolicy": {"file": "e" * 64, "directories": {"": "f" * 64,
                              "issued": "f" * 64, "consumed": "f" * 64, "events": "f" * 64}}}


class RuntimeTest(unittest.TestCase):
    def test_control_root_cannot_overlap_either_payload_root(self):
        manifest = fixture()
        request = base_request(manifest)
        request["stateRoot"] = "F:\\source\\control"
        with self.assertRaisesRegex(ValueError, "control_payload_overlap"):
            formal_runtime._selection(request, manifest)

    @patch("AI.tools.storage.formal_approval.time.time", return_value=1000)
    @patch("AI.tools.storage.formal_import.time.time", return_value=1000)
    def test_import_confirmation_original_and_single_use(self, _import_clock, _approval_clock):
        manifest = fixture()
        original = b"synthetic input"
        manifest["sourceManifest"]["sha256"] = hashlib.sha256(original).hexdigest()
        base, guard, mover = base_request(manifest), Guard(), Mover()
        base.pop("selfRegistration")
        backend = Backend(manifest)
        backend.records = {}
        def preflight():
            if backend.records:
                raise ValueError("not_empty")
        backend.preflight_registration = preflight
        backend.create_registration = backend.create

        @contextmanager
        def mock_guard(state, selection):
            yield guard

        @contextmanager
        def mock_backend(held, selected_manifest, policy):
            yield backend

        original64 = base64.b64encode(original).decode("ascii")
        with patch.object(formal_runtime, "guard", mock_guard), \
             patch.object(formal_runtime, "NativeRecordBackend", mock_backend), \
             patch.object(formal_runtime, "WindowsMover", return_value=mover):
            plan = formal_runtime.perform({**base, "action": "import-plan", "originalBase64": original64, "ttlSeconds": 60})
            apply = {**base, "action": "import", "originalBase64": original64, "importPlan": plan["importPlan"],
                     "confirmationDigest": plan["approvalDigest"], "observations": plan["observations"]}
            with self.assertRaises(ValueError):
                formal_runtime.perform({**apply, "confirmationDigest": "0" * 64})
            self.assertEqual(backend.records, {})
            result = formal_runtime.perform(apply)
            self.assertEqual(result["status"], "completed")
            self.assertTrue(result["independentReceiptRequired"])
            self.assertEqual(backend.records["original.bin"], original)
            with self.assertRaises(ValueError):
                formal_runtime.perform(apply)
            common = {**base, "selfRegistration": result["selfRegistration"]}
            issued = formal_runtime.perform({**common, "action": "issue", "operation": "archive", "ttlSeconds": 60})
            self.assertEqual(issued["status"], "ok")

    @patch("AI.tools.storage.formal_approval.time.time", return_value=1000)
    def test_request_round_trip_and_stale_observation_refusal(self, _clock):
        manifest = fixture()
        manifest["sourceManifest"]["sha256"] = hashlib.sha256(b"synthetic input").hexdigest()
        base, guard, mover = base_request(manifest), Guard(), Mover()
        backend = Backend(manifest)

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
            self.assertEqual(issued["authorization"], "independent_confirmation_required")
            request = {**base, "action": "archive", "approvalDigest": issued["approvalDigest"],
                       "observations": issued["observations"]}
            stale = {**request, "observations": []}
            with self.assertRaises(ValueError):
                formal_runtime.perform(stale)
            self.assertEqual(formal_runtime.perform(request)["status"], "completed")
            verify = formal_runtime.perform({**base, "action": "verify"})
            self.assertTrue(verify["sameBatchEvidenceMatched"])
            restore = formal_runtime.perform({**base, "action": "issue", "operation": "restore", "ttlSeconds": 60})
            result = formal_runtime.perform({**base, "action": "restore", "approvalDigest": restore["approvalDigest"],
                                             "observations": restore["observations"]})
            self.assertEqual(result["status"], "completed")
            with self.assertRaises((ValueError, FileExistsError)):
                formal_runtime.perform(request)


if __name__ == "__main__":
    unittest.main()
