"""Memory-only checks for guarded, non-retrying empty batch preparation."""
from contextlib import contextmanager
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from AI.tools.storage import history_prepare
from AI.tools.storage.history_guard import HistorySelection
from AI.tools.storage.independent_registry import Index


class PrepareTest(unittest.TestCase):
    def setUp(self):
        self.index = Index(frozenset(), frozenset(), frozenset())
        self.selection = HistorySelection(self.index, None, "pin")
        self.manifest = {"profileId": "project", "batchId": "batch"}
        self.policy = {"file": "a" * 64, "directories": {"": "b" * 64, "issued": "c" * 64,
                                                               "consumed": "d" * 64, "events": "e" * 64}}
        self.created = []
        self.fail_on = None

    def patches(self):
        test = self
        class Guard:
            def binding(self): return {"stateRoot": r"F:\state", "recordPolicyDigest": "bound"}
            def check(self): pass
        @contextmanager
        def guard(*_args): yield Guard()
        @contextmanager
        def directory(*_args):
            class API:
                def ancestor_identity(self, _handle): return (1, 2)
            yield API(), "pinned-parent", ()
        @contextmanager
        def parent(*_args): yield None, "parent", (1, 2, 0, 0, 0, 0, "acl")
        @contextmanager
        def create(_parent, name, _info, acl):
            if name == test.fail_on:
                raise ValueError("synthetic_failure")
            test.created.append((name, acl))
            yield None, name, (1, 3, 0, 0, 0, 0, acl)
        def listing(path):
            return [] if path.endswith(("issued", "consumed", "events")) else ["issued", "consumed", "events"]
        return [patch.object(history_prepare, "guard", guard),
                patch.object(history_prepare, "pinned_directory_chain", directory),
                patch.object(history_prepare, "open_create_directory", parent),
                patch.object(history_prepare, "create_child", create),
                patch.object(history_prepare.formal_engine, "normalize_manifest", return_value=self.manifest),
                patch.object(history_prepare.formal_engine, "_digest", return_value="bound"),
                patch.object(history_prepare, "index_manifest", return_value=self.index),
                patch.object(history_prepare.os, "listdir", listing)]

    def run_prepare(self):
        from contextlib import ExitStack
        with ExitStack() as stack:
            for patcher in self.patches(): stack.enter_context(patcher)
            return history_prepare.prepare(r"F:\state", self.selection, self.manifest, self.policy)

    def test_creates_only_expected_directories_with_separate_acl_pins(self):
        result = self.run_prepare()
        self.assertEqual(result["recordsCreated"], 0)
        self.assertEqual(self.created, [("batch", "b" * 64), ("issued", "c" * 64),
                                        ("consumed", "d" * 64), ("events", "e" * 64)])

    def test_partial_failure_never_retries_or_cleans(self):
        self.fail_on = "consumed"
        with self.assertRaises(history_prepare.PreparationUnconfirmed) as raised:
            self.run_prepare()
        self.assertEqual(raised.exception.stage, "consumed")
        self.assertEqual(raised.exception.completed, ("", "issued"))
        self.assertEqual([name for name, _ in self.created], ["batch", "issued"])

    def test_rejects_invalid_policy_before_any_creation(self):
        self.policy["directories"].pop("events")
        with self.assertRaises(ValueError): self.run_prepare()
        self.assertEqual(self.created, [])


if __name__ == "__main__":
    unittest.main()
