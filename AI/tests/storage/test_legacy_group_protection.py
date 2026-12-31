"""In-memory equivalence and invalidation checks for lock-scoped protection."""
import contextlib
import importlib.util
import json
import ntpath
from pathlib import Path, PureWindowsPath
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch


SOURCE = Path(__file__).resolve().parents[2] / "tools" / "storage" / "legacy" / "manual_cleanup_flow.py"
spec = importlib.util.spec_from_file_location("legacy_group_flow", SOURCE)
flow = importlib.util.module_from_spec(spec)
spec.loader.exec_module(flow)
platform_spec = importlib.util.spec_from_file_location("legacy_group_platform", SOURCE.with_name("manual_cleanup_directories.py"))
platform = importlib.util.module_from_spec(platform_spec)
platform_spec.loader.exec_module(platform)
core_spec = importlib.util.spec_from_file_location("legacy_group_core", SOURCE.with_name("manual_cleanup.py"))
real_core = importlib.util.module_from_spec(core_spec)
core_spec.loader.exec_module(real_core)
adapter_spec = importlib.util.spec_from_file_location("legacy_group_adapter", SOURCE.with_name("manual_cleanup_supplement_adapter.py"))
adapter = importlib.util.module_from_spec(adapter_spec)
adapter_spec.loader.exec_module(adapter)


class Registry:
    VERIFY = PureWindowsPath(r"F:\controls")

    def __init__(self):
        self.held = True
        self.token = object()
        self.list_calls = 0
        self.valid_calls = 0
        self.records = []
        self.contents = {}

    def add(self, number, digest=None):
        path = self.VERIFY / ("manual-cleanup-" + str(number) + ".json")
        binding = {"binding_sha256": digest or str(number),
                   "manifest_path": rf"F:\manifests\{number}.csv",
                   "keeper_paths": [rf"F:\keep\{number}"],
                   "candidate_roots": [rf"F:\candidate\{number}"],
                   "candidate_paths": [rf"F:\candidate\{number}\{i}" for i in range(20)],
                   "directories_path": None, "legacy_script": None, "legacy_receipt": None}
        self.records.append((path, binding))
        self.contents[str(path)] = json.dumps(binding).encode()
        return path, binding

    def operation_lock_held(self):
        return self.held

    def operation_lock_token(self):
        return self.token if self.held else None

    def list_bindings(self):
        self.list_calls += 1
        return list(self.records)

    def physical_binding_names(self):
        return frozenset(path.name.casefold() for path, _ in self.records)

    def read_control(self, path, *, list_directories=False):
        if not list_directories:
            raise AssertionError("Guarded reads are required")
        return self.contents[path]

    @staticmethod
    def key(path):
        return ntpath.normcase(path)

    @staticmethod
    def pin_filename(binding):
        return binding["manifest_path"] + ".pin"

    @staticmethod
    def receipt_path(path):
        return str(path) + ".receipt"

    def valid_path(self, path):
        self.valid_calls += 1
        return real_core.valid_path(path)


class GroupProtectionTest(unittest.TestCase):
    def make_registry(self):
        core = Registry()
        for number in range(8):
            core.add(number)
        return core

    def test_equivalent_to_independent_full_scan_and_bounded_reads(self):
        core = self.make_registry()
        # Multiple bindings with one digest and shared candidate names must still
        # follow the original digest-based exclusion rule exactly.
        core.add(8, digest="0")
        core.records[1][1]["candidate_roots"].append(core.records[0][1]["candidate_roots"][0])
        core.records[1][1]["candidate_paths"].append(core.records[0][1]["candidate_paths"][0])
        path, changed = core.records[1]
        core.contents[str(path)] = json.dumps(changed).encode()
        expected = [(path, binding, set(flow.protected_paths(core, path, binding)))
                    for path, binding in core.records]
        core.list_calls = 0
        index = flow.GroupProtectionIndex(core)
        validation_count = sum(len(binding["candidate_roots"]) + len(binding["candidate_paths"])
                               for _, binding in core.records)
        self.assertEqual(core.valid_calls, validation_count)
        platform.base = SimpleNamespace(key=core.key, valid_path=core.valid_path, under=real_core.under)
        probes = [r"F:\candidate", r"F:\candidate\0", r"F:\candidate\01",
                  r"F:\candidate\0\0", r"F:\candidate\0\0\nested",
                  r"F:\candidate\2\unlisted", r"F:\keep\2", r"F:\elsewhere"]
        for path, binding, values in expected:
            full = platform._protected_index(values)
            compressed = platform._protected_index(index.paths(path, binding))
            for probe in probes:
                self.assertEqual(platform._protected(probe, compressed), platform._protected(probe, full))
            self.assertEqual(index.paths(path, binding), index.paths(path, binding))
            self.assertLessEqual(len(index.paths(path, binding)), len(values))
        before = core.valid_calls
        for unused in range(5):
            self.assertEqual(index.valid_key(r"F:\same\path"), r"f:\same\path")
        self.assertEqual(core.list_calls, 1)
        self.assertEqual(core.valid_calls, before + 1)
        index.close(verify=True)
        with self.assertRaisesRegex(ValueError, "outside"):
            index.paths(*core.records[0])

    def test_invalid_candidates_fail_closed_and_are_validated_once(self):
        for candidate in (r"F:\candidate\01\file", r"F:\candidate\0", r"F:\candidate\0\..\escape",
                          r"F:\candidate\0\bad~name", r"F:\elsewhere\file"):
            with self.subTest(candidate=candidate):
                core = Registry()
                path, binding = core.add(0)
                binding["candidate_paths"] = [candidate]
                core.contents[str(path)] = json.dumps(binding).encode()
                with self.assertRaises((ValueError, RuntimeError)):
                    flow.GroupProtectionIndex(core)

    def test_overlapping_roots_shared_across_digests(self):
        core = Registry()
        path0, first = core.add(0, digest="same")
        path1, second = core.add(1, digest="same")
        path2, third = core.add(2)
        root = r"F:\candidate\0"
        second["candidate_roots"] = [root, root + r"\nested"]
        second["candidate_paths"] = [root + r"\nested\file"]
        third["candidate_roots"] = [root]
        third["candidate_paths"] = [root + r"\third"]
        for path, binding in core.records:
            core.contents[str(path)] = json.dumps(binding).encode()
        index = flow.GroupProtectionIndex(core)
        platform.base = SimpleNamespace(key=core.key, valid_path=core.valid_path, under=real_core.under)
        for path, binding in core.records:
            original = platform._protected_index(flow.protected_paths(core, path, binding))
            reduced = platform._protected_index(index.paths(path, binding))
            for probe in (root, root + r"\nested", root + r"\nested\file", root + r"\other",
                          r"F:\candidate\01", r"F:\candidate"):
                self.assertEqual(platform._protected(probe, original), platform._protected(probe, reduced))
        self.assertIn(root, index.paths(path0, first))
        index.close(verify=True)

    def test_compact_results_are_stable_across_fresh_lock_and_large_registry(self):
        core = Registry()
        first_path, first = core.add(0)
        second_path, second = core.add(1)
        second["candidate_paths"] = [rf"F:\candidate\1\{number:05d}" for number in range(3000)]
        core.contents[str(second_path)] = json.dumps(second).encode()
        index = flow.GroupProtectionIndex(core)
        expected_validations = sum(len(binding["candidate_roots"]) + len(binding["candidate_paths"])
                                   for _, binding in core.records)
        self.assertEqual(core.valid_calls, expected_validations)
        first_paths = index.paths(first_path, first)
        self.assertIn(second["candidate_roots"][0], first_paths)
        self.assertNotIn(second["candidate_paths"][0], first_paths)
        for unused in range(20):
            self.assertEqual(first_paths, index.paths(first_path, first))
        self.assertEqual(core.valid_calls, expected_validations)
        self.assertLess(len(first_paths), 20)
        index.close(verify=True)
        core.token = object()
        fresh = flow.GroupProtectionIndex(core)
        self.assertEqual(first_paths, fresh.paths(first_path, first))
        fresh.close(verify=True)

    def test_detects_raw_byte_change_even_when_json_is_identical(self):
        core = self.make_registry()
        index = flow.GroupProtectionIndex(core)
        path, _ = core.records[0]
        core.contents[str(path)] += b" "
        with self.assertRaisesRegex(ValueError, "changed"):
            index.close(verify=True)
        with self.assertRaisesRegex(ValueError, "outside"):
            index.valid_key(r"F:\same")

    def test_detects_added_or_removed_bindings(self):
        for change in ("add", "remove"):
            with self.subTest(change=change):
                core = self.make_registry()
                index = flow.GroupProtectionIndex(core)
                if change == "add":
                    core.add(10)
                else:
                    core.records.pop()
                with self.assertRaisesRegex(ValueError, "changed"):
                    index.close(verify=True)

    def test_never_usable_without_lock_or_for_unindexed_binding(self):
        core = self.make_registry()
        core.held = False
        with self.assertRaisesRegex(ValueError, "requires"):
            flow.GroupProtectionIndex(core)
        core.held = True
        index = flow.GroupProtectionIndex(core)
        with self.assertRaisesRegex(ValueError, "absent"):
            index.paths(PureWindowsPath(r"F:\unknown"), core.records[0][1])
        core.held = False
        with self.assertRaisesRegex(ValueError, "outside"):
            index.paths(*core.records[0])
        core.held = True
        index.close(verify=False)
        with self.assertRaisesRegex(ValueError, "outside"):
            index.paths(*core.records[0])
        index = flow.GroupProtectionIndex(core)
        core.token = object()
        with self.assertRaisesRegex(ValueError, "outside"):
            index.paths(*core.records[0])

    def test_invalid_path_is_not_cached(self):
        core = self.make_registry()
        index = flow.GroupProtectionIndex(core)
        for unused in range(2):
            with self.assertRaises(RuntimeError):
                index.valid_key("bad")
        self.assertEqual(core.valid_calls, sum(len(binding["candidate_roots"]) +
                         len(binding["candidate_paths"]) for _, binding in core.records) + 2)
        index.close(verify=True)

    def test_index_rejects_inconsistent_loaded_binding(self):
        core = self.make_registry()
        core.contents[str(core.records[0][0])] = b"{}"
        with self.assertRaisesRegex(ValueError, "changed"):
            flow.GroupProtectionIndex(core)


class ClassifiedProtectionReuseTest(unittest.TestCase):
    def setUp(self):
        self.registry = Registry()
        self.registry.add(0)
        self.registry.add(1)
        self.records = list(self.registry.records)
        self.flow = SimpleNamespace(batch_identity=lambda binding: binding["binding_sha256"])
        self.directory_pin = "a" * 64
        self.supplement_pin = "b" * 64

    def test_supplied_classifications_preserve_protection_and_pin_checks(self):
        summaries = [(path, binding, {}) for path, binding in self.records]
        with patch.object(real_core, "directory_services", return_value=(real_core, self.flow, None)), \
             patch.object(real_core, "selection_records", side_effect=lambda: iter(summaries)) as selections, \
             patch.object(real_core, "multi_controls", side_effect=lambda path, binding: {str(path)}), \
             patch.object(real_core, "directory_pin_inventory", return_value=[self.directory_pin]) as directory_pins, \
             patch.object(real_core, "supplement_pin_inventory", side_effect=lambda binding, cache:
                          ({binding["binding_sha256"]: {"pin": [self.supplement_pin]}}, None)) as supplement_pins:
            original = real_core.supplement_protection_index()
            self.assertEqual(selections.call_count, 2)
            selections.reset_mock()
            directory_pins.reset_mock()
            supplement_pins.reset_mock()
            actual = real_core.supplement_protection_index(_records=self.records)
            self.assertEqual(original, actual)
            selections.assert_not_called()
            self.assertEqual(directory_pins.call_count, len(self.records))
            self.assertEqual(supplement_pins.call_count, len(self.records))
            self.assertIn(str(self.records[0][0]), actual[0])
            with self.assertRaisesRegex(RuntimeError, "reusable complete sequence"):
                real_core.supplement_protection_index(_records=iter(self.records))
            supplement_pins.side_effect = lambda binding, cache: ({binding["binding_sha256"]: {"pin": ["bad"]}}, None)
            with self.assertRaisesRegex(RuntimeError, "Invalid supplement pin"):
                real_core.supplement_protection_index(_records=self.records)

    def test_group_preparation_classifies_only_once(self):
        path, binding = self.records[0]
        binding.update(session="s", batch="b", manifest_sha256="m", directories_sha256=None,
                       directories_path=None, schema="manual-v1", count=0, logical_bytes=0)
        plan = {"source": {"mode": "future"}, "scope": [{"root": "root", "container": "container"}],
                "items": [{"category": "candidate_root"}]}
        ctx = {"source": plan["source"], "scope": plan["scope"]}
        signed = {"plan": plan, "paths": {"plan": "p", "recovery": "r"}}
        summary = {"selection_id": "selected", "supplement_status": "future", "pin_status": "valid",
                   "directory_count": 0, "root_count": 1, "empty_count": 0,
                   "file_ancestor_count": 0, "intermediate_count": 0}
        engine = MagicMock()
        engine.load_plan.return_value = {"plan": plan}
        engine.build_context.return_value = ctx
        engine.load_signed.return_value = signed
        flow_mock, adapter_mock, protection = MagicMock(), MagicMock(), MagicMock()
        flow_mock.batch_identity.return_value = "identity"
        adapter_mock.index_control_names.return_value = {"identity": {"plan": ["a" * 64]}}
        data = [(path, binding, summary), (self.records[1][0], self.records[1][1], {"selection_id": "other"})]
        with contextlib.ExitStack() as stack:
            for name, replacement in (
                ("directory_services", (real_core, flow_mock, None)),
                ("supplement_adapter", adapter_mock),
                ("multi_control_inventory", (set(), {})),
                ("supplement_control_names", ([], False, None)),
                ("multi_protected_paths", [r"F:\protected"]),
                ("load_manifest", ({"schema": "manual-v1", "rows": []}, None, None)),
            ):
                stack.enter_context(patch.object(real_core, name, return_value=replacement))
            selections = stack.enter_context(patch.object(real_core, "selection_records", side_effect=lambda: iter(data)))
            protect = stack.enter_context(patch.object(real_core, "supplement_protection_index", return_value=(set(), {})))
            stack.enter_context(patch.object(real_core, "manual_review_details"))
            stack.enter_context(patch("builtins.print"))
            result = real_core._prepare_supplement_group(["selected"], engine, protection)
        selections.assert_called_once_with()
        protection.validate_records.assert_called_once_with(self.records)
        protect.assert_called_once_with(_records=self.records)
        self.assertEqual(result[0]["selection_id"], "selected")

    def test_classified_records_must_match_exact_held_registry(self):
        index = flow.GroupProtectionIndex(self.registry)
        index.validate_records(self.records)
        path, binding = self.records[0]
        altered = dict(binding, binding_sha256="changed")
        for records in ([(path, altered), self.records[1]], self.records[:1],
                        self.records + [self.records[0]],
                        [(PureWindowsPath(str(path).upper()), binding), self.records[1]]):
            with self.subTest(records=records), self.assertRaisesRegex(ValueError, "binding"):
                index.validate_records(records)
        self.registry.token = object()
        with self.assertRaisesRegex(ValueError, "outside"):
            index.validate_records(self.records)

    def test_changed_candidate_still_rejected_with_supplied_records(self):
        path, binding = self.records[0]
        changed = dict(binding, candidate_paths=[r"F:\candidate\01\file"])
        with patch.object(real_core, "directory_services", return_value=(real_core, self.flow, None)), \
             patch.object(real_core, "multi_controls", return_value=set()), \
             patch.object(real_core, "directory_pin_inventory", return_value=[]):
            with self.assertRaisesRegex(RuntimeError, "outside"):
                real_core.multi_protected_index(_records=[(path, changed)])


class PhysicalRegistryTest(unittest.TestCase):
    def setUp(self):
        self.first = {"binding_sha256": "a", "snapshot": {"files": {r"f:\archive\a": [1, 30]},
                     "directories": {r"f:\archive\root": [1, 20]}}}
        self.other = {"binding_sha256": "b", "snapshot": {"files": {r"f:\other\keep": [1, 40]},
                     "directories": {r"f:\other\root": [1, 50]}}}
        self.path, self.other_path = Path("first"), Path("other")
        self.entry = {"binding_path": self.path, "binding": self.first,
                      "signed": {"plan": {"items": [{"path": r"f:\archive\root",
                                                    "metadata": {"identity": [1, 20]}}]}}}
        self.core = MagicMock()
        self.core.key.side_effect = lambda value: value.casefold()
        self.core.valid_path.side_effect = lambda value: value
        self.core.binding_digest.side_effect = lambda value: value["binding_sha256"]
        self.core.physical_binding_names.return_value = frozenset({"first", "other"})
        self.core.identity_registry_records.side_effect = lambda: iter(
            [(self.path, self.first, {}), (self.other_path, self.other, {})])
        self.core.physical_control_descriptor.side_effect = lambda path, binding: {"path": str(path)}
        self.core.physical_control_identities.return_value = {(1, 99)}
        self.core.Path = Path
        self.core.load_binding.side_effect = lambda path: self.first if path == self.path else self.other
        self.protection = MagicMock()
        self.protection.bindings = {str(self.path): "a", str(self.other_path): "b"}

    def test_cached_guard_matches_full_guard_and_avoids_reload(self):
        expected = adapter.physical_guard(self.core, [self.entry])
        index = adapter.PhysicalRegistryIndex(self.core, [self.entry], self.protection)
        self.core.identity_registry_records.reset_mock()
        self.core.load_binding.reset_mock()
        for unused in range(3):
            self.assertEqual(adapter.physical_guard(self.core, [self.entry], _registry_index=index), expected)
        self.core.identity_registry_records.assert_not_called()
        self.core.load_binding.assert_not_called()
        self.assertEqual(self.protection.recheck.call_count, 5)
        self.assertEqual(self.core.physical_control_identities.call_count, 4)

    def test_cached_guard_rejects_conflict_stale_bytes_and_missing_target(self):
        self.other["snapshot"]["files"][r"f:\other\keep"] = [1, 20]
        index = adapter.PhysicalRegistryIndex(self.core, [self.entry], self.protection)
        with self.assertRaisesRegex(ValueError, "conflicts"):
            adapter.physical_guard(self.core, [self.entry], _registry_index=index)
        self.other["snapshot"]["files"][r"f:\other\keep"] = [1, 40]
        index = adapter.PhysicalRegistryIndex(self.core, [self.entry], self.protection)
        self.protection.recheck.side_effect = ValueError("binding changed")
        with self.assertRaisesRegex(ValueError, "binding changed"):
            adapter.physical_guard(self.core, [self.entry], _registry_index=index)
        self.protection.recheck.side_effect = None
        missing = dict(self.entry, signed={"plan": {"items": [{"path": r"f:\other\root",
                                                                  "metadata": {"identity": [1, 50]}}]}})
        missing["binding"] = self.other
        missing["binding_path"] = self.other_path
        with self.assertRaisesRegex(ValueError, "stale or incomplete"):
            adapter.physical_guard(self.core, [missing], _registry_index=index)
        self.core.physical_control_identities.return_value = {(1, 20)}
        with self.assertRaisesRegex(ValueError, "control identity"):
            adapter.physical_guard(self.core, [self.entry], _registry_index=index)


if __name__ == "__main__":
    unittest.main()
