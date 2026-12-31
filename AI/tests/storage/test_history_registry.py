"""Memory-only tests for exact self-registration exclusion."""
from contextlib import contextmanager
import hashlib
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from AI.tools.storage import history_registry
from AI.tools.storage import independent_registry


class RegistryTest(unittest.TestCase):
    def test_digest_respects_protocol(self):
        value = {"protocol": "python-formal-v1", "z": "中文", "a": 1}
        raw = json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":"),
                         allow_nan=False).encode("ascii")
        self.assertEqual(history_registry._manifest_digest(value), hashlib.sha256(raw).hexdigest())
        with self.assertRaisesRegex(ValueError, "unsupported_manifest_protocol"):
            history_registry._manifest_digest({"protocol": "unrecognized"})

    def test_self_requires_path_bytes_identity_and_manifest_digest(self):
        state, path = r"F:\state", r"F:\state\project\batch\manifest.json"
        value, raw = {"profileId": "project", "batchId": "batch"}, b"exact original bytes"
        own = history_registry.SelfRegistration(r"project\batch\manifest.json", hashlib.sha256(raw).hexdigest(),
                                                "project", "batch", "a" * 64)
        selected = object()
        @contextmanager
        def directory(_path): yield
        @contextmanager
        def pinned(_path, _limit, with_identity=False): yield value, (1, 2)
        with patch.object(history_registry, "_manifests", return_value=[path]), \
             patch.object(history_registry, "pinned_directory_chain", directory), \
             patch.object(history_registry, "pinned_json", pinned), \
             patch.object(history_registry, "_identity", return_value=(1, 2)), \
             patch.object(history_registry, "index_manifest", return_value=selected), \
             patch.object(history_registry.formal_gojson, "digest", return_value="a" * 64), \
             patch("builtins.open", side_effect=lambda *_args, **_kwargs: io.BytesIO(raw)):
            registry = history_registry.HistoryRegistryGuard(state, selected, own)
            registry._formal()
            registry._formal()
            registry.close()
            bad = history_registry.SelfRegistration(own.relative_path, "b" * 64, own.profile_id,
                                                     own.batch_id, own.manifest_digest)
            registry = history_registry.HistoryRegistryGuard(state, selected, bad)
            with self.assertRaisesRegex(ValueError, "self_registration_changed"):
                registry._formal()
            registry.close()
            other = history_registry.HistoryRegistryGuard(state, selected)
            with patch.object(history_registry, "conflicts", return_value=True):
                with self.assertRaisesRegex(ValueError, "registry_conflict"):
                    other._formal()
            other.close()

    def test_reject_outside_self_path(self):
        own = history_registry.SelfRegistration(r"..\manifest.json", "a" * 64, "project", "batch", "b" * 64)
        with self.assertRaises(ValueError):
            history_registry.HistoryRegistryGuard(r"F:\state", object(), own)

    def test_new_protocol_self_is_normalized_before_indexing(self):
        volume = "windows-volume-1234abcd"
        value = {"protocol": "python-formal-v1", "schemaVersion": 1, "profileId": "p", "batchId": "b",
                 "batchMode": "archive", "sourceManifest": {"format": "python-formal-selection-v1", "sha256": "a" * 64},
                 "sourceRoot": {"canonicalPath": "F:\\source", "volumeId": volume, "fileId": volume + ":0000000000000001"},
                 "destinationRoot": {"canonicalPath": "F:\\archive", "volumeId": volume, "fileId": volume + ":0000000000000002"},
                 "entries": [{"sourceRelativePath": "x", "destinationRelativePath": "y", "bytes": 1,
                              "bytesKnown": True, "sha256": "b" * 64, "state": "pending", "inputIndex": 0}],
                 "retainedPaths": []}
        raw = json.dumps(value).encode("utf-8")
        own = history_registry.SelfRegistration(r"p\b\manifest.json", hashlib.sha256(raw).hexdigest(), "p", "b",
                                                history_registry._manifest_digest(value))
        selected = independent_registry.index_manifest(value)
        @contextmanager
        def directory(_path): yield
        @contextmanager
        def pinned(_path, _limit, with_identity=False): yield value, (1, 2)
        with patch.object(history_registry, "_manifests", return_value=[r"F:\state\p\b\manifest.json"]), \
             patch.object(history_registry, "pinned_directory_chain", directory), \
             patch.object(history_registry, "pinned_json", pinned), \
             patch.object(history_registry, "_identity", return_value=(1, 2)), \
             patch("builtins.open", side_effect=lambda *_args, **_kwargs: io.BytesIO(raw)):
            registry = history_registry.HistoryRegistryGuard(r"F:\state", selected, own)
            registry._formal()
            registry.close()
            value["entries"][0]["bytesKnown"] = False
            with self.assertRaises(ValueError):
                registry = history_registry.HistoryRegistryGuard(r"F:\state", selected, own)
                try:
                    registry._formal()
                finally:
                    registry.close()


if __name__ == "__main__":
    unittest.main()
