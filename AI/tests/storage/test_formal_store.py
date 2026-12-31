"""Exercise journal sequencing using an exclusively in-memory record backend."""
import hashlib
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from AI.tools.storage import formal_approval, formal_execution, formal_store
from test_formal_engine import fixture
from test_formal_approval import Guard
from test_formal_execution import Mover


class Backend:
    def __init__(self, manifest):
        self.records = {"manifest.json": formal_approval._encoded(manifest), "original.bin": b"synthetic input"}

    def create(self, path, data):
        if path in self.records:
            raise FileExistsError(path)
        self.records[path] = data

    def read(self, path):
        return self.records[path]

    def list(self, area):
        prefix = area + "/"
        return [path[len(prefix):] for path in self.records if path.startswith(prefix)]


class RecordStoreTest(unittest.TestCase):
    @patch("AI.tools.storage.formal_approval.time.time", return_value=1000)
    def test_round_trip_journal_and_tampering(self, _clock):
        manifest, guard, mover = fixture(), Guard(), Mover()
        manifest["sourceManifest"]["sha256"] = hashlib.sha256(b"synthetic input").hexdigest()
        backend = Backend(manifest)
        store = formal_store.RecordStore(backend, manifest)
        original = mover.observe(manifest)
        digest = formal_approval.issue(guard, store, manifest, original, "archive", 60)
        self.assertEqual(formal_execution.execute(guard, store, mover, manifest, original, "archive", digest)["status"], "completed")
        store.assert_clean()
        self.assertEqual(store.move_evidence(manifest)["files/a.txt"]["identity"], "source-id")
        current = mover.observe(manifest)
        digest = formal_approval.issue(guard, store, manifest, current, "restore", 60)
        self.assertEqual(formal_execution.execute(guard, store, mover, manifest, current, "restore", digest)["status"], "completed")
        self.assertEqual(store.move_evidence(manifest), {})
        self.assertEqual(mover.observe(manifest), original)
        backend.records["events/000000000002.json"] = b"{}"
        with self.assertRaises(ValueError):
            store.assert_clean()

    @patch("AI.tools.storage.formal_approval.time.time", return_value=1000)
    def test_consumed_without_finished_event_is_not_clean(self, _clock):
        manifest, guard, mover = fixture(), Guard(), Mover()
        manifest["sourceManifest"]["sha256"] = hashlib.sha256(b"synthetic input").hexdigest()
        store = formal_store.RecordStore(Backend(manifest), manifest)
        current = mover.observe(manifest)
        digest = formal_approval.issue(guard, store, manifest, current, "archive", 60)
        formal_approval.consume(guard, store, manifest, current, "archive", digest)
        with self.assertRaises(ValueError):
            store.assert_clean()

    @patch("AI.tools.storage.formal_approval.time.time")
    def test_expired_claim_cannot_create_an_intent(self, clock):
        clock.return_value = 1000
        manifest, guard, mover = fixture(), Guard(), Mover()
        manifest["sourceManifest"]["sha256"] = hashlib.sha256(b"synthetic input").hexdigest()
        backend = Backend(manifest)
        store = formal_store.RecordStore(backend, manifest)
        current = mover.observe(manifest)
        digest = formal_approval.issue(guard, store, manifest, current, "archive", 60)
        formal_approval.consume(guard, store, manifest, current, "archive", digest)
        clock.return_value = 1060
        with self.assertRaisesRegex(ValueError, "approval_expired_before_intent"):
            store.append_intent(manifest, digest, "archive", 0, current[0])
        self.assertEqual(backend.list("events"), [])


if __name__ == "__main__":
    unittest.main()
