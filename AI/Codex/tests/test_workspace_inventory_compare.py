"""Pure-memory regression coverage for read-only V2 comparison."""
import copy
import io
import json
from pathlib import Path
import stat
import sys
import unittest
import zlib
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import workspace_inspector as wi
import v2_manifest


def identity(inode, size=0, mode=stat.S_IFREG, mtime=10):
    return [1, inode, mode, size, mtime, 10, 1, 0]


def manifest(status="complete"):
    return {"volume": "f:", "sources": [{"root_id": "r0", "path": "F:/data", "volume": "f:",
            "identity": identity(1, mode=stat.S_IFDIR)}], "policy": {"protect": [], "exclude": []}, "status": status}


def directory():
    return {"root_id": "r0", "path": "", "kind": "directory", "identity": identity(1, mode=stat.S_IFDIR)}


def file(path, inode, size):
    return {"root_id": "r0", "path": path, "kind": "file", "identity": identity(inode, size), "size_bytes": size}


class InventoryCompareTests(unittest.TestCase):
    def test_reconciliation_and_case_alias(self):
        a, b = manifest(), manifest()
        b["sources"][0]["identity"][4] = 123
        old = [directory(), file("same", 2, 10), file("gone", 3, 20), file("Replace", 4, 30), file("Case", 5, 1)]
        new = [directory(), file("same", 2, 15), file("added", 6, 7), file("replace", 7, 40), file("case", 5, 1)]
        result = wi.inventory_compare_data(a, old, b, new)
        t = result["totals"]
        self.assertEqual((t["baseline_files"], t["current_files"], t["baseline_bytes"], t["current_bytes"]), (4, 4, 61, 63))
        self.assertEqual((t["added_bytes"], t["missing_bytes"], t["resized_bytes_delta"], t["replaced_old_bytes"], t["replaced_new_bytes"]), (7, 20, 5, 30, 40))
        self.assertTrue(result["missing_is_not_archived"])
        self.assertEqual(t, result["roots"]["r0"])

    def test_incomplete_boundary_never_reports_differences(self):
        rows = [directory(), {"root_id": "r0", "path": "protected", "kind": "skipped", "reason": "protected"},
                {"root_id": "r0", "path": "bad", "kind": "error", "reason": "denied"},
                {"root_id": "r0", "path": "excluded", "kind": "skipped", "reason": "excluded"}]
        result = wi.inventory_compare_data(manifest(), [directory()], manifest("partial"), rows)
        self.assertEqual(result["status"], "incomplete")
        self.assertEqual(result["boundaries"]["current"], {"protected": 1, "excluded": 1, "error": 1, "other_skipped": 0})
        self.assertNotIn("totals", result)

    def test_identity_policy_root_and_unknown_blocked(self):
        base, rows = manifest(), [directory(), file("x", 2, 1)]
        for change in ("identity", "path", "policy", "rootrow", "fileid"):
            current, new = copy.deepcopy(base), copy.deepcopy(rows)
            if change == "identity": current["sources"][0]["identity"][1] = 8
            if change == "path": current["sources"][0]["path"] = "F:/other"
            if change == "policy": current["policy"]["protect"] = ["x"]
            if change == "rootrow": new[0]["identity"][1] = 8
            if change == "fileid": new[1]["identity"][1] = 0
            with self.subTest(change=change), self.assertRaises(wi.InspectionError):
                wi.inventory_compare_data(base, rows, current, new)

    def test_overlapping_sources_rejected(self):
        m = manifest()
        m["sources"].append({"root_id": "r1", "path": "f:/DATA/sub", "volume": "f:", "identity": identity(9, mode=stat.S_IFDIR)})
        with self.assertRaises(wi.InspectionError): wi.inventory_compare_data(m, [], m, [])

    def test_single_verified_load_per_report(self):
        m = manifest()
        rows = [directory()]
        with mock.patch.object(v2_manifest, "load_report", side_effect=[(m, rows), (m, rows)]) as load:
            self.assertEqual(wi.inventory_compare("old", "new")["status"], "complete")
            self.assertEqual(load.call_args_list, [mock.call("old"), mock.call("new")])

    def test_physical_volume_and_negative_timestamps(self):
        a, b = manifest(), manifest()
        a["sources"][0]["physical_volume"] = b["sources"][0]["physical_volume"] = "physical-a"
        b["sources"][0]["identity"][4:6] = [-100, -200]
        self.assertEqual(wi.inventory_compare_data(a, [directory()], b, [directory()])["status"], "complete")
        b["sources"][0]["physical_volume"] = "physical-b"
        with self.assertRaises(wi.InspectionError): wi.inventory_compare_data(a, [directory()], b, [directory()])
        del b["sources"][0]["physical_volume"]
        with self.assertRaises(wi.InspectionError): wi.inventory_compare_data(a, [directory()], b, [directory()])

    def test_case_sensitive_paths(self):
        old = [directory(), file("a", 2, 1)]
        new = [directory(), file("A", 3, 2)]
        with mock.patch.object(wi, "_path_key", side_effect=lambda p: p):
            result = wi.inventory_compare_data(manifest(), old, manifest(), new)
        self.assertEqual((result["totals"]["added_files"], result["totals"]["missing_files"], result["totals"]["replaced_files"]), (1, 1, 0))
        b = manifest()
        b["sources"][0]["path"] = "F:/DATA"
        with mock.patch.object(wi, "_path_key", side_effect=lambda p: p), self.assertRaises(wi.InspectionError):
            wi.inventory_compare_data(manifest(), old, b, new)

    def test_decode_errors_are_bounded_json(self):
        for error in (zlib.error("bad compressed data"), EOFError("truncated"), RecursionError("deep")):
            output = type("Output", (), {"buffer": io.BytesIO()})()
            args = type("Args", (), {"baseline": "a", "current": "b"})()
            with self.subTest(error=type(error).__name__), mock.patch.object(wi, "inventory_compare", side_effect=error), mock.patch.object(wi.sys, "stdout", output):
                self.assertEqual(wi.inventory_main(args), 1)
            self.assertEqual(json.loads(output.buffer.getvalue())["status"], "error")
            self.assertLessEqual(len(output.buffer.getvalue()), 8192)

    def test_stdout_limit_and_status(self):
        class Output:
            buffer = io.BytesIO()
        output = Output()
        with mock.patch.object(wi, "inventory_compare", return_value={"status": "complete", "padding": "x" * 9000}), mock.patch.object(wi.sys, "stdout", output):
            self.assertEqual(wi.inventory_main(type("Args", (), {"baseline": "a", "current": "b"})()), 1)
        self.assertLessEqual(len(output.buffer.getvalue()), 8192)
        self.assertEqual(json.loads(output.buffer.getvalue())["status"], "error")


if __name__ == "__main__":
    unittest.main()
