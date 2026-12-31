"""Lifecycle fault tests using in-memory adapters only."""
import copy
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from AI.tools.storage import formal_approval, formal_execution
from test_formal_engine import fixture, observations
from test_formal_approval import Guard, Store


class Control(Store):
    def __init__(self, manifest):
        super().__init__()
        self.manifest = copy.deepcopy(manifest)
        self.evidence = {}
        self.intent = None
        self.finishes = []

    def assert_registered(self, manifest):
        if manifest != self.manifest:
            raise ValueError("manifest_changed")

    def assert_clean(self):
        if self.intent is not None:
            raise ValueError("interrupted")

    def move_evidence(self, manifest):
        return copy.deepcopy(self.evidence)

    def append_intent(self, manifest, confirmation, operation, index, before):
        self.intent = (operation, index, copy.deepcopy(before))

    def append_result(self, manifest, confirmation, operation, index, after):
        if self.intent is None or self.intent[:2] != (operation, index):
            raise ValueError("unpaired")
        key = manifest["entries"][index]["sourceRelativePath"]
        if operation == "archive":
            self.evidence[key] = copy.deepcopy(after["destination"])
        else:
            del self.evidence[key]
        self.intent = None

    def finish(self, manifest, confirmation, operation):
        self.finishes.append(operation)


class Mover:
    def __init__(self):
        self.items = observations()
        self.items[0]["source"]["identity"] = "source-id"
        self.items[0]["retained"]["identity"] = "keeper-id"
        self.fail_verify = False
        self.retained_ok = True

    def observe(self, manifest):
        return copy.deepcopy(self.items)

    def observe_one(self, manifest, index):
        return copy.deepcopy(self.items[index])

    def preflight(self, manifest, current, operation):
        pass

    def preflight_one(self, manifest, index, before, operation):
        pass

    def move_one(self, manifest, index, before, operation):
        old, new = ("source", "destination") if operation == "archive" else ("destination", "source")
        self.items[index][new] = self.items[index][old]
        self.items[index][old] = {"kind": "missing"}

    def verify_one(self, manifest, index):
        if self.fail_verify:
            raise ValueError("synthetic_verify_failure")
        return copy.deepcopy(self.items[index])

    def verify_retained(self, manifest):
        if not self.retained_ok:
            raise ValueError("retained_changed")


class ExecutionTest(unittest.TestCase):
    @patch("AI.tools.storage.formal_approval.time.time", return_value=1000)
    def test_archive_then_explicit_restore(self, _clock):
        manifest, guard, mover = fixture(), Guard(), Mover()
        store = Control(manifest)
        initial = mover.observe(manifest)
        digest = formal_approval.issue(guard, store, manifest, initial, "archive", 60)
        result = formal_execution.execute(guard, store, mover, manifest, initial, "archive", digest)
        self.assertEqual((result["status"], result["verifiedMoved"]), ("completed", 1))
        self.assertEqual(store.finishes, ["archive"])
        archived = mover.observe(manifest)
        digest = formal_approval.issue(guard, store, manifest, archived, "restore", 60)
        result = formal_execution.execute(guard, store, mover, manifest, archived, "restore", digest)
        self.assertEqual((result["status"], result["verifiedMoved"]), ("completed", 1))
        self.assertEqual(mover.observe(manifest), initial)
        self.assertEqual(store.finishes, ["archive", "restore"])

    @patch("AI.tools.storage.formal_approval.time.time", return_value=1000)
    def test_interruption_requires_review_and_never_retries(self, _clock):
        manifest, guard, mover = fixture(), Guard(), Mover()
        store = Control(manifest)
        initial = mover.observe(manifest)
        digest = formal_approval.issue(guard, store, manifest, initial, "archive", 60)
        mover.fail_verify = True
        result = formal_execution.execute(guard, store, mover, manifest, initial, "archive", digest)
        self.assertEqual(result["status"], "partial")
        self.assertTrue(result["endpointUnconfirmed"])
        self.assertTrue(result["recoveryRequired"])
        self.assertEqual(result["verifiedMoved"], 0)
        self.assertIsNotNone(store.intent)
        with self.assertRaises(ValueError):
            formal_execution.execute(guard, store, mover, manifest, initial, "archive", digest)

    @patch("AI.tools.storage.formal_approval.time.time", return_value=1000)
    def test_restore_requires_matching_same_batch_move_evidence(self, _clock):
        manifest, guard, mover = fixture(), Guard(), Mover()
        store = Control(manifest)
        mover.move_one(manifest, 0, mover.items[0], "archive")
        archived = mover.observe(manifest)
        digest = formal_approval.issue(guard, store, manifest, archived, "restore", 60)
        with self.assertRaises(ValueError):
            formal_execution.execute(guard, store, mover, manifest, archived, "restore", digest)
        self.assertEqual(store.consumed, {})


if __name__ == "__main__":
    unittest.main()
