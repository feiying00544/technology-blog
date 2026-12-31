"""Synthetic-only checks for disk inspection and workbench contracts."""
import contextlib
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch


TOOLS = Path(__file__).resolve().parents[2] / "tools"
sys.path.insert(0, str(TOOLS))
from storage import disk_analysis, disk_bridge, disk_cli, disk_scan


EPOCH = 116444736000000000


class Node:
    def __init__(self, ident, *, size=0, children=None, attributes=0, allocation=None):
        self.ident, self.size, self.children = ident, size, children
        self.attributes = attributes | (0x10 if children is not None else 0)
        self.allocated = size if allocation is None else allocation

    def __enter__(self):
        return self

    def __exit__(self, *unused):
        return False

    def info(self):
        return SimpleNamespace(index_high=0, index_low=self.ident, size_high=0, size_low=self.size)

    def entries(self):
        for name, child in self.children.items():
            yield {"name": name, "attributes": child.attributes, "size": child.size,
                   "file_id": child.ident, "created": EPOCH, "written": EPOCH}

    def open_child(self, name, directory, **unused):
        if name not in self.children:
            raise FileNotFoundError(name)
        child = self.children[name]
        if child.attributes & 0x400 or bool(child.children is not None) != directory:
            raise ValueError("unsafe_path")
        return child

    def allocation(self):
        return (1, self.ident), self.allocated, 1


class Backend:
    def __init__(self, tree, idle="idle"):
        self.tree, self.state = tree, idle

    def volumes(self):
        return [{"root": "C:\\", "totalBytes": 1000, "freeBytes": 800, "status": "ok"},
                {"root": "D:\\", "totalBytes": 2000, "freeBytes": 300, "status": "ok"}]

    def open_root(self, root):
        if root != "C:\\":
            raise ValueError("invalid_volume")
        return self.tree

    def idle(self, probe):
        return self.state


def target(**changes):
    result = {"id": "cache", "name": "Cache", "path": r"%LOCALAPPDATA%\Cache", "action": "permanent",
              "scope": "contents", "followReparsePoints": False, "requireIdle": [],
              "minAgeHours": 0, "protectRecentHours": 0}
    result.update(changes)
    return result


def config(*targets):
    return {"policyVersion": 7, "allowedRoots": [r"%LOCALAPPDATA%"], "targets": list(targets)}


class DiskReadOnlyTest(unittest.TestCase):
    def setUp(self):
        self.root = Node(1, children={"Users": Node(2, children={"A": Node(3, children={"Local": Node(4, children={
            "Cache": Node(5, children={"data": Node(6, size=11, allocation=16),
                                       "History": Node(7, size=99),
                                       "junction": Node(8, children={}, attributes=0x400),
                                       "nested": Node(9, children={"other": Node(10, size=3, allocation=8)})})})})})})
        self.api = Backend(self.root)
        self.env = {"LOCALAPPDATA": r"C:\Users\A\Local"}

    def test_scan_honors_protected_names_reparse_and_allocation(self):
        result = disk_scan.scan(config(target()), self.api, self.env)
        row = result["targets"][0]
        self.assertEqual(row["scan"]["candidateBytes"], 14)
        self.assertEqual(row["scan"]["fileCount"], 2)
        self.assertEqual(row["scan"]["protectedSkipped"], 1)
        self.assertEqual(row["scan"]["reparseSkipped"], 1)
        self.assertEqual(row["knownAllocatedBytes"], 24)
        self.assertIsNone(row["allocatedBytes"])
        self.assertFalse(result["complete"])

    def test_scan_rejects_broad_paths_and_blocks_busy_probe(self):
        bad = target(path=r"C:\Other\Cache")
        with self.assertRaisesRegex(ValueError, "unsafe_path"):
            disk_scan.scan(config(bad), self.api, self.env)
        result = disk_scan.scan(config(target(requireIdle=["browser:chrome.exe"])), Backend(self.root, "busy"), self.env)
        self.assertEqual(result["targets"][0]["scan"]["status"], "skipped-process")
        self.assertFalse(result["complete"])

    def test_scan_age_matching_missing_and_entry_limit(self):
        aged = target(scope="matchingFiles", match=["*.bin"], minAgeHours=1)
        row = disk_scan.scan(config(aged), self.api, self.env)["targets"][0]
        self.assertEqual(row["scan"]["fileCount"], 0)
        missing = target(path=r"%LOCALAPPDATA%\Missing")
        row = disk_scan.scan(config(missing), self.api, self.env)["targets"][0]
        self.assertEqual(row["scan"]["status"], "not-found")
        row = disk_scan.scan(config(target()), self.api, self.env, max_items=1)["targets"][0]
        self.assertTrue(row["scan"]["truncated"])

    def test_matching_is_case_sensitive_and_empty_pattern_matches_all(self):
        cache = self.root.children["Users"].children["A"].children["Local"].children["Cache"]
        cache.children = {"one.dmp": Node(6, size=1), "two.DMP": Node(7, size=2)}
        filtered = disk_scan.scan(config(target(scope="matchingFiles", match=["*.dmp"])), self.api, self.env)
        self.assertEqual(filtered["targets"][0]["scan"]["fileCount"], 1)
        all_files = disk_scan.scan(config(target(scope="matchingFiles", match=[])), self.api, self.env)
        self.assertEqual(all_files["targets"][0]["scan"]["fileCount"], 2)

    def test_analysis_root_groups_and_budget(self):
        root = Node(1, children={"folder": Node(2, children={"a": Node(3, size=17)}),
                                 "file": Node(4, size=4), "link": Node(5, children={}, attributes=0x400)})
        result = disk_analysis.analyze(root)
        self.assertEqual(result["total"]["logicalBytes"], 21)
        self.assertEqual(result["skippedReparseCount"], 1)
        self.assertFalse(result["complete"])
        limited = disk_analysis.analyze(root, limit=1)
        self.assertTrue(limited["truncated"])
        self.assertEqual(limited["stopReason"], "entryLimit")

    def test_estimates_preserve_unknown_cross_volume_release(self):
        same = disk_cli.estimate("C:\\", "c:\\", 100, 5, self.api.volumes())
        self.assertEqual(same["payloadReleaseBytes"], 0)
        self.assertEqual(same["projectedDestinationFree"], 795)
        cross = disk_cli.estimate("C:\\", "D:\\", 250, 10, self.api.volumes())
        self.assertIsNone(cross["payloadReleaseBytes"])
        self.assertEqual(cross["projectedDestinationFree"], 40)
        with self.assertRaises(ValueError):
            disk_cli.estimate("C:\\", "D:\\", 2**63 - 1, 1, self.api.volumes())

    def test_ui_actions_use_no_runtime_parameters(self):
        self.assertEqual(disk_cli.execute({"action": "volumes"}, backend=self.api)["volumes"], self.api.volumes())
        self.assertEqual(disk_cli.execute({"action": "estimate", "volume": "C:\\", "destination": "D:\\",
                                          "bytes": "10", "recordBytes": "2"}, backend=self.api)["requiredDestinationBytes"], 12)
        self.assertEqual(disk_cli.execute({"action": "capabilities"})["writesFiles"], False)
        with self.assertRaises(ValueError):
            disk_cli.execute({"action": "analysis", "volume": "C:\\bad"}, backend=self.api)

    def test_fixed_policy_schema_and_all_targets_with_memory_backend(self):
        raw = disk_cli.POLICY.read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), disk_cli.POLICY_SHA)
        policy = json.loads(raw)
        environment = {"LOCALAPPDATA": r"C:\Users\A\Local", "APPDATA": r"C:\Users\A\Roaming",
                       "TEMP": r"C:\Users\A\Local\Temp", "USERPROFILE": r"C:\Users\A",
                       "ProgramData": r"C:\ProgramData", "SystemRoot": r"C:\Windows", "SystemDrive": "C:"}
        backend = Backend(Node(1, children={}))
        result = disk_scan.scan(policy, backend, environment)
        self.assertEqual(len(result["targets"]), 34)
        self.assertEqual(len(result["targetNames"]), 34)
        self.assertFalse(result["complete"])

    def test_hardlinks_and_cancellation_stay_non_destructive(self):
        cache = self.root.children["Users"].children["A"].children["Local"].children["Cache"]
        cache.children = {"first": Node(6, size=10, allocation=16), "second": Node(6, size=10, allocation=16)}
        row = disk_scan.scan(config(target(requireIdle=["process:example.exe"])), self.api, self.env)["targets"][0]
        self.assertEqual(row["knownAllocatedBytes"], 16)
        self.assertEqual(row["duplicateHardlinkEntries"], 1)
        self.assertTrue(row["complete"])
        cancelled = disk_analysis.analyze(self.root, cancelled=lambda: True)
        self.assertEqual(cancelled["stopReason"], "cancelled")
        self.assertFalse(cancelled["complete"])

    def test_overlapping_targets_do_not_double_count_files_or_directories(self):
        first = target(id="first")
        second = target(id="second")
        rows = disk_scan.scan(config(first, second), self.api, self.env)["targets"]
        self.assertEqual(rows[0]["scan"]["fileCount"], 2)
        self.assertEqual(rows[1]["scan"]["fileCount"], 0)
        self.assertNotIn("dirCount", rows[1]["scan"])

    def test_bridge_envelope_is_sanitized_and_does_not_require_runtime(self):
        import io
        request = b'{"action":"volumes"}\n'
        output = io.StringIO()
        reader = iter(bytes([byte]) for byte in request)
        with patch.object(disk_bridge.os, "read", side_effect=lambda fd, count: next(reader)), \
             patch.object(disk_bridge.threading, "Thread"), \
             patch.object(disk_bridge.disk_cli, "execute", return_value={"volumes": []}) as execute, \
             contextlib.redirect_stdout(output):
            disk_bridge.main()
        self.assertEqual(json.loads(output.getvalue()), {"ok": True, "result": {"volumes": []}})
        self.assertEqual(execute.call_args.args[0], {"action": "volumes"})

        output = io.StringIO()
        reader = iter(bytes([byte]) for byte in request)
        with patch.object(disk_bridge.os, "read", side_effect=lambda fd, count: next(reader)), \
             patch.object(disk_bridge.threading, "Thread"), \
             patch.object(disk_bridge.disk_cli, "execute", side_effect=OSError("private path")), \
             contextlib.redirect_stdout(output):
            disk_bridge.main()
        self.assertEqual(json.loads(output.getvalue()), {"ok": False, "error": "unavailable"})

    def test_old_bridge_entry_loads_shared_python(self):
        bridge = TOOLS.parents[1].parent / "go-tool" / "build" / "workbench" / "disk_bridge.py"
        spec = importlib.util.spec_from_file_location("legacy_disk_bridge", bridge)
        loaded = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(loaded)
        self.assertEqual(Path(loaded.__file__), TOOLS / "storage" / "disk_bridge.py")
        with patch.object(loaded.disk_cli, "execute", return_value={"readOnly": True}) as execute:
            self.assertEqual(loaded.execute({"action": "volumes"}), {"readOnly": True})
        self.assertEqual(execute.call_args.args[0], {"action": "volumes"})

    def test_selected_targets_and_budget_are_validated(self):
        raw = json.dumps(config(target())).encode("utf-8")
        self.api.read_policy = lambda path, expected: raw
        with patch.dict(disk_cli.os.environ, self.env, clear=True):
            result = disk_cli.execute({"action": "scan", "targetIds": ["cache"], "maxItems": 2}, backend=self.api)
            self.assertEqual(len(result["targets"]), 1)
            self.assertTrue(result["targets"][0]["scan"]["truncated"])
            with self.assertRaisesRegex(ValueError, "invalid_action"):
                disk_cli.execute({"action": "scan", "targetIds": ["missing"]}, backend=self.api)

    def test_invalid_requests_do_not_query_the_backend(self):
        with patch.object(self.api, "volumes", side_effect=AssertionError("unexpected IO")):
            with self.assertRaisesRegex(ValueError, "invalid_volume"):
                disk_cli.execute({"action": "estimate", "volume": "C:\\bad", "destination": "D:\\",
                                  "bytes": "0", "recordBytes": "0"}, backend=self.api)
            with self.assertRaisesRegex(ValueError, "invalid_limit"):
                disk_cli.execute({"action": "analysis", "volume": "C:\\", "maxEntries": 100001}, backend=self.api)


if __name__ == "__main__":
    unittest.main()
