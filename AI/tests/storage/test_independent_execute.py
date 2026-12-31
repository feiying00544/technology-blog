"""Direct archive control-flow tests using only fake handles and records."""
from contextlib import contextmanager, nullcontext
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.storage import independent_execute as subject


HASH = "a" * 64
BATCH = "wb-" + "1" * 32
SOURCE = r"F:\repo\output\independent\go-tool-session-build-test" + "\\" + BATCH
DESTINATION = r"F:\repo\output\archived\go-tool-archive\test" + "\\" + BATCH
FILE_INFO = (7, 12, 3, 0, 1, 2, "file-security")
DIR_INFO = (7, 13, 0, 16, 1, 2, "directory-security")


def plan():
    return {"schemaVersion": 1, "sourceRoot": SOURCE, "destinationRoot": DESTINATION,
            "stateRoot": r"F:\repo\.local\archive\state", "policyPin": HASH, "attestExecutable": False,
            "entries": [{"sourceRelativePath": "tmp/go-build1/b001/_pkg_.a",
                         "destinationRelativePath": "tmp/go-build1/b001/_pkg_.a",
                         "bytes": 3, "sha256": HASH, "category": "tmp"}]}


class PlanTests(unittest.TestCase):
    def test_binding_and_categories(self):
        self.assertEqual(subject.validate_plan(plan()), r"F:\repo")
        for mutation in (lambda x: x.update(destinationRoot=r"F:\elsewhere"),
                         lambda x: x.update(stateRoot=r"F:\repo\verify\workspace-archive"),
                         lambda x: x["entries"][0].update(sourceRelativePath="tmp/../secret"),
                         lambda x: x["entries"][0].update(category="executable"),
                         lambda x: x["entries"][0].update(sourceRelativePath="tmp/go-build1/b001/password.o",
                                                           destinationRelativePath="tmp/go-build1/b001/password.o")):
            value = plan()
            mutation(value)
            with self.subTest(value=value), self.assertRaises(ValueError):
                subject.validate_plan(value)

    def test_preflight_hashes_each_non_executable_before_any_move(self):
        value = plan()
        second = dict(value["entries"][0])
        second.update(sourceRelativePath="tmp/go-build1/b001/other.o",
                      destinationRelativePath="tmp/go-build1/b001/other.o")
        value["entries"].append(second)
        api = SimpleNamespace(inspect=lambda *args, **kwargs: DIR_INFO)
        chain = ((2, (7, 13)),)
        with mock.patch.object(subject, "_nearest_existing", return_value=r"F:\repo"), \
             mock.patch.object(subject, "_missing", return_value=True), \
             mock.patch.object(subject, "pinned_directory_chain", return_value=nullcontext((api, 2, chain))), \
             mock.patch.object(subject, "exclusive_file", side_effect=lambda *a: nullcontext((api, 1, FILE_INFO))) as opened:
            evidence = subject._preflight(value, r"F:\repo", 7, FILE_INFO, {})
        self.assertEqual(opened.call_count, 2)
        self.assertEqual(len(evidence), 2)
        self.assertEqual(evidence[0][4:], (((7, 13),), ((7, 13),)))


class ExecutionTests(unittest.TestCase):
    def run_case(self, *, endpoint_error=False, lock_error=False, progress_error=False):
        api = SimpleNamespace(inspect=lambda *args, **kwargs: DIR_INFO)
        registry = mock.MagicMock()
        registry.__enter__.return_value = registry
        rename = mock.Mock()
        if lock_error:
            registry.__enter__.side_effect = ValueError("coordination_unavailable")
        def progress(event):
            if progress_error:
                raise OSError("synthetic progress failure")
        executable = {"path": "out/go-tool.exe", "bytes": 3, "sha256": HASH}
        validation = mock.Mock(return_value=executable)
        with mock.patch.object(subject, "_capacity"), mock.patch.object(subject, "_missing", return_value=True), \
             mock.patch.object(subject, "pinned_directory_chain", return_value=nullcontext((api, 2, ()))), \
             mock.patch.object(subject, "executable_short_basename", return_value="go-tool.exe"), \
             mock.patch.object(subject, "exclusive_file", side_effect=lambda *a: nullcontext((api, 1, FILE_INFO))), \
             mock.patch.object(subject, "require_executable_idle"), \
             mock.patch.object(subject, "_preflight", return_value=[(FILE_INFO, DIR_INFO, r"F:\repo", DIR_INFO, (), ())]), \
             mock.patch.object(subject, "_selected_index", return_value="selection"), \
             mock.patch.object(subject, "load_history_policy", return_value="policy"), \
             mock.patch.object(subject, "guard", return_value=registry), \
             mock.patch.object(subject, "_destination_parent", return_value=(api, 3, DIR_INFO)), \
             mock.patch.object(subject, "NativeRename", return_value=rename), \
             mock.patch.object(subject, "_verify_endpoints", side_effect=ValueError("synthetic") if endpoint_error else None):
            if lock_error:
                with self.assertRaisesRegex(ValueError, "coordination_unavailable"):
                    subject.execute(plan(), nullcontext, validation, progress)
                result = None
            else:
                result = subject.execute(plan(), nullcontext, validation, progress)
        validation.assert_called_once()
        return result, rename, registry

    def test_success_counts_only_confirmed_endpoint(self):
        result, rename, registry = self.run_case()
        self.assertEqual((result["state"], result["verifiedMoved"]), ("completed", 1))
        rename.rename.assert_called_once()
        registry.check.assert_called_once()

    def test_unconfirmed_endpoint_is_partial_even_with_zero_verified(self):
        result, rename, _ = self.run_case(endpoint_error=True)
        self.assertEqual((result["state"], result["verifiedMoved"], result["endpointUnconfirmed"]), ("partial", 0, True))
        rename.rename.assert_called_once()

    def test_missing_lock_refuses_before_move(self):
        result, rename, registry = self.run_case(lock_error=True)
        self.assertIsNone(result)
        rename.rename.assert_not_called()
        registry.check.assert_not_called()

    def test_progress_failure_stops_with_partial_result(self):
        result, _, _ = self.run_case(progress_error=True)
        self.assertEqual((result["state"], result["verifiedMoved"], result["errorCode"]),
                         ("partial", 1, "progress_unavailable"))


if __name__ == "__main__":
    unittest.main()
