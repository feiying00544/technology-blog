"""Photo identity binding through formal runtime, using in-memory adapters."""
import base64
import copy
from contextlib import contextmanager
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from AI.tools.storage import formal_engine, formal_runtime, photo_bridge, photo_formal
from test_formal_approval import Guard
from test_formal_execution import Mover
from test_formal_runtime import base_request
from test_formal_store import Backend
import test_history_admission
from test_photo_formal import fixture


class PhotoRuntimeTest(unittest.TestCase):
    def setup_case(self):
        selection, observed = fixture()
        manifest = photo_formal.manifest_from_selection(selection)
        original = photo_formal.selection_bytes(selection)
        base = base_request(manifest)
        digest = formal_engine._digest(manifest)
        base["selfRegistration"] = {"relativePath": "photo-dedup/photo-test/manifest.json", "sha256": digest,
                                    "profileId": "photo-dedup", "batchId": "photo-test", "manifestDigest": digest}
        backend, mover, guard = Backend(manifest), Mover(), Guard()
        backend.records["original.bin"] = original
        mover.items = copy.deepcopy(observed)
        return selection, manifest, original, base, backend, mover, guard

    def contexts(self, backend, mover, held):
        @contextmanager
        def guard(_state, _selection):
            yield held

        @contextmanager
        def records(_held, _manifest, _policy):
            yield backend
        return (patch.object(formal_runtime, "guard", guard),
                patch.object(formal_runtime, "NativeRecordBackend", records),
                patch.object(formal_runtime, "WindowsMover", return_value=mover))

    @patch("AI.tools.storage.formal_approval.time.time", return_value=1000)
    @patch("AI.tools.storage.formal_import.time.time", return_value=1000)
    def test_bridge_admission_and_full_lifecycle_in_memory(self, _import_clock, _approval_clock):
        selection, _, _, _, backend, mover, held = self.setup_case()
        backend.records = {}
        backend.preflight_registration = lambda: None
        backend.create_registration = backend.create
        admission_fixture = test_history_admission.AdmissionTest()
        admission_fixture.setUp()
        admission = admission_fixture.build()

        def call(operation, details, selected_admission=admission):
            return photo_bridge.dispatch({"protocol": "python-formal-v1", "action": "photo-guarded",
                                          "selection": selection, "operation": operation,
                                          "admission": selected_admission, "details": details})

        contexts = self.contexts(backend, mover, held)
        with contexts[0], contexts[1], contexts[2]:
            plan = call("import-plan", {"ttlSeconds": 60})
            self.assertEqual(plan["authorization"], "independent_confirmation_required")
            imported = call("import", {"importPlan": plan["importPlan"],
                                       "confirmationDigest": plan["approvalDigest"],
                                       "observations": plan["observations"]})
            self.assertEqual(imported["status"], "completed")
            self.assertTrue(imported["independentReceiptRequired"])
            admitted = {**admission, "selfRegistration": imported["selfRegistration"]}
            for operation in ("archive", "restore"):
                issued = call("issue", {"operation": operation, "ttlSeconds": 60}, admitted)
                self.assertEqual(issued["authorization"], "independent_confirmation_required")
                details = {"approvalDigest": issued["approvalDigest"], "observations": issued["observations"]}
                before = copy.deepcopy(backend.records)
                denied = call(operation, {**details, "approvalDigest": "0" * 64}, admitted)
                self.assertEqual(denied["status"], "blocked")
                self.assertTrue(denied["recoveryRequired"])
                self.assertEqual(backend.records, before)
                result = call(operation, details, admitted)
                self.assertEqual(result["status"], "completed")
                self.assertEqual(result["verifiedMoved"], 1)
                self.assertFalse(result["canExecute"])
                self.assertTrue(call("verify", {}, admitted)["sameBatchEvidenceMatched"])
                before = copy.deepcopy(backend.records)
                replay = call(operation, details, admitted)
                self.assertEqual(replay["status"], "blocked")
                self.assertEqual(backend.records, before)
            self.assertEqual(mover.items[0]["source"]["identity"], selection["items"][0]["sourceIdentity"])
            self.assertEqual(mover.items[0]["retained"]["identity"], selection["items"][0]["keeperIdentity"])

    def test_bridge_rejects_missing_registration_and_changed_identity_before_dispatch(self):
        selection, _, _, _, _, _, _ = self.setup_case()
        admission_fixture = test_history_admission.AdmissionTest()
        admission_fixture.setUp()
        admission = admission_fixture.build()
        request = {"protocol": "python-formal-v1", "action": "photo-guarded", "selection": selection,
                   "operation": "issue", "admission": admission,
                   "details": {"operation": "archive", "ttlSeconds": 60}}
        with patch.object(photo_bridge.formal_service, "dispatch") as dispatch:
            with self.assertRaisesRegex(ValueError, "invalid_photo_admission"):
                photo_bridge.dispatch(request)
            request["admission"] = {**admission, "selfRegistration": {}}
            request["operation"] = "archive"
            _, observations = fixture()
            observations[0]["retained"]["identity"] = "windows-volume-1234abcd:000000000000000f"
            request["details"] = {"approvalDigest": "a" * 64, "observations": observations}
            with self.assertRaisesRegex(ValueError, "photo_identity_mismatch"):
                photo_bridge.dispatch(request)
            dispatch.assert_not_called()

    @patch("AI.tools.storage.formal_approval.time.time", return_value=1000)
    def test_changed_candidate_or_keeper_rejected_before_issuing(self, _clock):
        selection, _, _, base, backend, mover, held = self.setup_case()
        contexts = self.contexts(backend, mover, held)
        with contexts[0], contexts[1], contexts[2]:
            for side in ("source", "retained"):
                old = mover.items[0][side]["identity"]
                mover.items[0][side]["identity"] = "windows-volume-1234abcd:000000000000000f"
                before = copy.deepcopy(backend.records)
                with self.assertRaisesRegex(ValueError, "photo_identity_mismatch"):
                    formal_runtime.perform({**base, "action": "issue", "operation": "archive", "ttlSeconds": 60})
                self.assertEqual(backend.records, before)
                mover.items[0][side]["identity"] = old
            issued = formal_runtime.perform({**base, "action": "issue", "operation": "archive", "ttlSeconds": 60})
            self.assertEqual(issued["authorization"], "independent_confirmation_required")
            self.assertEqual(issued["observations"][0]["retained"]["identity"], selection["items"][0]["keeperIdentity"])

    def test_import_and_existing_original_must_match_selected_identities(self):
        _, _, original, base, backend, mover, held = self.setup_case()
        backend.records = {}
        backend.preflight_registration = lambda: None
        backend.create_registration = backend.create
        base.pop("selfRegistration")
        mover.items[0]["source"]["identity"] = "windows-volume-1234abcd:000000000000000f"
        contexts = self.contexts(backend, mover, held)
        with contexts[0], contexts[1], contexts[2]:
            request = {**base, "action": "import-plan", "originalBase64": base64.b64encode(original).decode(),
                       "ttlSeconds": 60}
            with self.assertRaisesRegex(ValueError, "photo_identity_mismatch"):
                formal_runtime.perform(request)
            self.assertEqual(backend.records, {})
            request["originalBase64"] = base64.b64encode(original + b" ").decode()
            with self.assertRaisesRegex(ValueError, "photo_original_mismatch"):
                formal_runtime.perform(request)
            self.assertEqual(backend.records, {})

    @patch("AI.tools.storage.formal_approval.time.time", return_value=1000)
    def test_approved_candidate_cannot_be_substituted_before_move(self, _clock):
        _, _, _, base, backend, mover, held = self.setup_case()
        contexts = self.contexts(backend, mover, held)
        with contexts[0], contexts[1], contexts[2]:
            issued = formal_runtime.perform({**base, "action": "issue", "operation": "archive", "ttlSeconds": 60})
            request = {**base, "action": "archive", "approvalDigest": issued["approvalDigest"],
                       "observations": copy.deepcopy(issued["observations"])}
            request["observations"][0]["source"]["identity"] = "windows-volume-1234abcd:000000000000000f"
            before = copy.deepcopy(backend.records)
            with self.assertRaisesRegex(ValueError, "photo_identity_mismatch"):
                formal_runtime.perform(request)
            self.assertEqual(backend.records, before)
            self.assertEqual(mover.items[0]["source"]["kind"], "file")

    @patch("AI.tools.storage.formal_approval.time.time", return_value=1000)
    def test_selected_identity_survives_in_memory_archive_and_restore(self, _clock):
        selection, _, _, base, backend, mover, held = self.setup_case()
        contexts = self.contexts(backend, mover, held)
        with contexts[0], contexts[1], contexts[2]:
            for operation in ("archive", "restore"):
                issued = formal_runtime.perform({**base, "action": "issue", "operation": operation, "ttlSeconds": 60})
                result = formal_runtime.perform({**base, "action": operation,
                                                 "approvalDigest": issued["approvalDigest"],
                                                 "observations": issued["observations"]})
                self.assertEqual(result["status"], "completed")
                self.assertEqual(result["verifiedMoved"], 1)
            self.assertEqual(mover.items[0]["source"]["identity"], selection["items"][0]["sourceIdentity"])
            self.assertEqual(mover.items[0]["retained"]["identity"], selection["items"][0]["keeperIdentity"])

    @patch("AI.tools.storage.formal_approval.time.time", return_value=1000)
    def test_replaced_original_cannot_issue_and_changed_keeper_cannot_restore(self, _clock):
        _, _, original, base, backend, mover, held = self.setup_case()
        contexts = self.contexts(backend, mover, held)
        with contexts[0], contexts[1], contexts[2]:
            backend.records["original.bin"] = original + b" "
            before = copy.deepcopy(backend.records)
            with self.assertRaisesRegex(ValueError, "registration_mismatch"):
                formal_runtime.perform({**base, "action": "issue", "operation": "archive", "ttlSeconds": 60})
            self.assertEqual(backend.records, before)
            backend.records["original.bin"] = original
            issued = formal_runtime.perform({**base, "action": "issue", "operation": "archive", "ttlSeconds": 60})
            formal_runtime.perform({**base, "action": "archive", "approvalDigest": issued["approvalDigest"],
                                    "observations": issued["observations"]})
            mover.items[0]["retained"]["identity"] = "windows-volume-1234abcd:000000000000000f"
            before = copy.deepcopy(backend.records)
            with self.assertRaisesRegex(ValueError, "photo_identity_mismatch"):
                formal_runtime.perform({**base, "action": "issue", "operation": "restore", "ttlSeconds": 60})
            self.assertEqual(backend.records, before)


if __name__ == "__main__":
    unittest.main()
