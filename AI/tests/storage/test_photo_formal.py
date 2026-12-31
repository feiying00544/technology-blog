"""In-memory photo review tests; no filesystem or production state is touched."""
import copy
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from AI.tools.storage import formal_service, photo_bridge, photo_formal


def fixture():
    volume = "windows-volume-1234abcd"
    source_id, keeper_id = volume + ":0000000000000003", volume + ":0000000000000004"
    selection = {"batchId": "photo-test", "sourceRoot": {"canonicalPath": "F:\\photos", "volumeId": volume,
                  "fileId": volume + ":0000000000000001"},
                 "destinationRoot": {"canonicalPath": "F:\\archive", "volumeId": volume,
                  "fileId": volume + ":0000000000000002"},
                 "items": [{"sourceRelativePath": "duplicates/a.jpg", "destinationRelativePath": "duplicates/a.jpg",
                            "keeperRelativePath": "keepers/a.jpg", "bytes": 3, "sha256": "a" * 64,
                            "sourceIdentity": source_id, "keeperIdentity": keeper_id}]}
    observations = [{"source": {"kind": "file", "bytes": 3, "sha256": "a" * 64, "identity": source_id},
                     "destination": {"kind": "missing"},
                     "retained": {"kind": "file", "bytes": 3, "sha256": "a" * 64, "identity": keeper_id}}]
    return selection, observations


class PhotoFormalTest(unittest.TestCase):
    def test_review_is_new_protocol_and_never_approval(self):
        selection, observations = fixture()
        result = photo_formal.review_selection(selection, observations, "archive")
        self.assertEqual(result["protocol"], "python-formal-v1")
        self.assertEqual(result["counts"], {"pending": 1})
        self.assertFalse(result["canExecute"])
        self.assertEqual(result["authorization"], "none")
        observations[0]["retained"]["sha256"] = "b" * 64
        self.assertEqual(photo_formal.review_selection(selection, observations, "archive")["counts"],
                         {"keeper_conflict": 1})

    def test_rejects_alias_and_wrong_observed_identity(self):
        selection, observations = fixture()
        selection["items"][0]["keeperIdentity"] = selection["items"][0]["sourceIdentity"]
        with self.assertRaises(ValueError):
            photo_formal.manifest_from_selection(selection)
        selection, observations = fixture()
        observations[0]["retained"]["identity"] = selection["items"][0]["sourceIdentity"]
        with self.assertRaises(ValueError):
            photo_formal.review_selection(selection, observations, "archive")

    def test_rejects_keeper_that_is_another_candidate(self):
        selection, _ = fixture()
        other = copy.deepcopy(selection["items"][0])
        other.update(sourceRelativePath="duplicates/b.jpg", destinationRelativePath="duplicates/b.jpg",
                     keeperRelativePath="keepers/b.jpg", sourceIdentity=selection["items"][0]["keeperIdentity"],
                     keeperIdentity="windows-volume-1234abcd:0000000000000005")
        selection["items"].append(other)
        with self.assertRaises(ValueError):
            photo_formal.manifest_from_selection(selection)

    def test_keeper_identity_must_match_each_path_consistently(self):
        selection, _ = fixture()
        other = copy.deepcopy(selection["items"][0])
        other.update(sourceRelativePath="duplicates/b.jpg", destinationRelativePath="duplicates/b.jpg",
                     sourceIdentity="windows-volume-1234abcd:0000000000000005",
                     keeperIdentity="windows-volume-1234abcd:0000000000000006")
        selection["items"].append(other)
        with self.assertRaises(ValueError):
            photo_formal.manifest_from_selection(selection)

    def test_selection_binding_and_restore(self):
        selection, observations = fixture()
        first = photo_formal.manifest_from_selection(selection)
        selection["items"][0]["sourceIdentity"] = "windows-volume-1234abcd:0000000000000009"
        self.assertNotEqual(first["sourceManifest"]["sha256"],
                            photo_formal.manifest_from_selection(selection)["sourceManifest"]["sha256"])
        selection, observations = fixture()
        observations[0]["destination"] = observations[0]["source"]
        observations[0]["source"] = {"kind": "missing"}
        self.assertEqual(photo_formal.review_selection(selection, observations, "restore")["counts"], {"archived": 1})

    def test_historical_or_incomplete_data_cannot_be_imported(self):
        selection, observations = fixture()
        selection["protocol"] = "go-tool-legacy-json-v1"
        with self.assertRaises(ValueError):
            photo_formal.manifest_from_selection(selection)
        selection, observations = fixture()
        with self.assertRaises(ValueError):
            photo_formal.review_selection(selection, [], "archive")
        with self.assertRaises(ValueError):
            photo_formal.review_selection(selection, observations, "execute")

    def test_formal_service_single_request(self):
        selection, observations = fixture()
        request = photo_formal.plan_request(selection, observations, "archive")
        service = Path(__file__).resolve().parents[2] / "tools" / "storage" / "formal_service.py"
        result = subprocess.run([sys.executable, "-I", "-B", str(service)],
                                input=json.dumps(request).encode("utf-8"), capture_output=True,
                                timeout=10, check=True)
        response = json.loads(result.stdout)
        self.assertEqual(response["protocol"], "python-formal-v1")
        self.assertEqual(response["counts"], {"pending": 1})
        self.assertIs(response["canExecute"], False)
        self.assertEqual(response["authorization"], "none")

    def test_photo_bridge_single_request_and_rejects_mutation(self):
        selection, observations = fixture()
        bridge = Path(__file__).resolve().parents[2] / "tools" / "storage" / "photo_bridge.py"
        def invoke(request):
            return subprocess.run([sys.executable, "-I", "-B", str(bridge)],
                                  input=json.dumps(request).encode("utf-8"), capture_output=True, timeout=10)
        capabilities = invoke({"protocol": "python-formal-v1", "action": "capabilities"})
        self.assertEqual(capabilities.returncode, 0)
        self.assertFalse(json.loads(capabilities.stdout)["canExecute"])
        result = invoke({"protocol": "python-formal-v1", "action": "photo-plan", "operation": "archive",
                         "selection": selection, "observations": observations})
        self.assertEqual(result.returncode, 0)
        self.assertEqual(json.loads(result.stdout)["counts"], {"pending": 1})
        denied = invoke({"protocol": "python-formal-v1", "action": "archive"})
        self.assertEqual(denied.returncode, 2)
        self.assertEqual(json.loads(denied.stdout)["status"], "blocked")
        duplicate = subprocess.run([sys.executable, "-I", "-B", str(bridge)],
                                   input=b'{"protocol":"python-formal-v1","action":"capabilities","action":"archive"}',
                                   capture_output=True, timeout=10)
        self.assertEqual(duplicate.returncode, 2)
        self.assertEqual(json.loads(duplicate.stdout)["status"], "blocked")

    def test_guarded_import_binds_original_and_preserves_uncertainty(self):
        selection, observations = fixture()
        admission = {"stateRoot": "F:\\control", "historyPolicy": {}, "policyPin": "a" * 64,
                     "recordPolicy": {}}
        request = {"protocol": "python-formal-v1", "action": "photo-guarded", "operation": "import-plan",
                   "selection": selection, "admission": admission, "details": {"ttlSeconds": 60}}
        captured = []
        def fake_dispatch(value):
            captured.append(value)
            return {"protocol": "python-formal-v1", "status": "ok", "canExecute": False}
        with patch.object(formal_service, "dispatch", side_effect=fake_dispatch):
            self.assertEqual(photo_bridge.dispatch(request)["status"], "ok")
        import base64
        self.assertEqual(base64.b64decode(captured[0]["originalBase64"]), photo_formal.selection_bytes(selection))
        self.assertEqual(captured[0]["manifest"], photo_formal.manifest_from_selection(selection))
        with patch.object(formal_service, "dispatch", side_effect=RuntimeError("uncertain")):
            result = photo_bridge.dispatch(request)
        self.assertEqual(result["status"], "blocked")
        self.assertTrue(result["recoveryRequired"])
        request["details"]["unexpected"] = True
        with self.assertRaises(ValueError):
            photo_bridge.dispatch(request)


if __name__ == "__main__":
    unittest.main()
