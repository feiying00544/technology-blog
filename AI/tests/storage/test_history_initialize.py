"""Synthetic tests for inactive history-domain initialization."""
from contextlib import nullcontext
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from AI.tools.storage import history_initialize as subject


ACL = "a" * 64
IDENTITY = (1, 2, ACL)
INFO = (1, 2, 0, 16, 0, 0, ACL)
PARENTS = (subject._ARCHIVE, subject._HISTORY, subject._MINI_LOCAL,
           subject._KEEP_GO, subject._OLD_MINI)
PINS = {path: IDENTITY for path in PARENTS}
ANCESTORS = {name: IDENTITY for path in PARENTS for name in subject.chain_names(path)}


class Api:
    def inspect(self, handle, *, directory):
        return INFO


class InitializationTest(unittest.TestCase):
    def run_initialization(self, *, absent=True, create_error=None):
        api = Api()
        calls = []
        def child(parent, name, info, acl):
            calls.append(name)
            if name == create_error:
                raise ValueError("synthetic_failure")
            return nullcontext((api, name, INFO))
        def chain(path):
            return nullcontext((api, 1, tuple((1, (1, 2)) for _ in subject.chain_names(path))))
        with patch.object(subject, "domain_lease", return_value=nullcontext()), \
             patch.object(subject, "existing_coordination_lock", return_value=nullcontext()) as lock, \
             patch.object(subject, "pinned_directory_chain", side_effect=chain), \
             patch.object(subject, "ancestor_identity", return_value=IDENTITY), \
             patch.object(subject, "open_create_directory", return_value=nullcontext((api, 1, INFO))), \
             patch.object(subject, "path_is_absent", return_value=absent), \
             patch.object(subject, "create_child", side_effect=child), \
             patch.object(subject, "_empty_lock", return_value=IDENTITY), \
             patch.object(subject.os, "listdir", return_value=["coordination.lock"]):
            result = subject.initialize(PINS, {"go": ACL, "mini": ACL}, ANCESTORS)
        return result, calls, lock

    def test_creation_is_inactive_and_holds_both_original_locks(self):
        result, calls, lock = self.run_initialization()
        self.assertFalse(result["active"])
        self.assertEqual(calls, ["state", *subject._CONTROLS, "archive", "history"])
        self.assertEqual([item.args[0] for item in lock.call_args_list],
                         [subject._KEEP_GO, subject._OLD_MINI, subject._STATE])
        self.assertNotIn("history-active.json", str(result))

    def test_existing_target_refuses_before_creation(self):
        with self.assertRaisesRegex(ValueError, "initialization_target_present"):
            self.run_initialization(absent=False)

    def test_partial_result_is_not_retried_or_rolled_back(self):
        with self.assertRaises(subject.InitializationUnconfirmed) as caught:
            self.run_initialization(create_error="activation-issued")
        self.assertTrue(caught.exception.stage.endswith("activation-issued"))
        self.assertIn(subject._STATE, caught.exception.completed)
        self.assertEqual(len(caught.exception.completed), 4)

    def test_missing_pins_fail_before_native_access(self):
        with self.assertRaisesRegex(ValueError, "parent_pins_required"):
            subject.initialize({}, {"go": ACL, "mini": ACL}, ANCESTORS)


if __name__ == "__main__":
    unittest.main()
