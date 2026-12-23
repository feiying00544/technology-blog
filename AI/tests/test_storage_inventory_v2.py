"""Synthetic read-only V2 inventory tests; no files are created."""
import sys
import io
import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import storage_inventory_v2 as inv


class Provider:
    def __init__(self, count=3):
        self.count = count
        self.changed = False
        self.roots = {"r000000": Path("F:/synthetic-source")}

    def inspect(self, root_id, rel):
        if rel == "":
            return "directory", [1, 1, 16384, 0, 1, 1, 1, 0], [f"f{i:06}" for i in range(self.count)], None
        n = int(rel[1:])
        if n == 1 and self.count == 3:
            raise PermissionError("synthetic denial")
        return "file", [1, n + 2, 32768, n + 1, 1, 1, 1, 0], None, None

    def current_signature(self, root_id, rel):
        if self.changed and rel == "f000000":
            return [0]
        return self.inspect(root_id, rel)[1]


class InventoryRegression(unittest.TestCase):
    def test_windows_transient_attribute_does_not_change_identity(self):
        st = SimpleNamespace(st_dev=1, st_ino=2, st_mode=16384, st_size=0, st_mtime_ns=3,
                             st_ctime_ns=4, st_nlink=1, st_file_attributes=0x10000010)
        before = inv.signature(st)
        st.st_file_attributes = 0x10
        self.assertEqual(before, inv.signature(st))
        st.st_file_attributes = 0x410
        self.assertTrue(inv.is_reparse(st))
        self.assertNotEqual(before, inv.signature(st))

    def test_partial_resume_and_sibling_error(self):
        provider = Provider()
        first = inv.scan(provider, ["r0"], max_entries=2)
        self.assertEqual(first["status"], "partial")
        self.assertFalse(first["exhausted"])
        second = inv.scan(provider, ["r0"], previous=first["rows"])
        self.assertTrue(second["exhausted"])
        self.assertEqual(second["status"], "partial")
        self.assertEqual([r["path"] for r in second["rows"]], ["", "f000000", "f000001", "f000002"])
        self.assertEqual(second["rows"][2]["kind"], "error")
        provider.changed = True
        self.assertEqual(inv.scan(provider, ["r0"])["status"], "partial")

    def test_empty_directory_policy_and_directory_totals(self):
        class Tree:
            def inspect(self, root_id, rel):
                identities = {"": [1, 1, 16384, 0, 1, 1, 1, 0],
                              "empty": [1, 2, 16384, 0, 1, 1, 1, 0],
                              "file": [1, 3, 32768, 7, 1, 1, 1, 0]}
                if rel == "": return "directory", identities[rel], ["empty", "file", "secret"], None
                if rel == "empty": return "directory", identities[rel], [], None
                if rel == "file": return "file", identities[rel], None, None
                raise AssertionError("protected path must not be inspected")
            def current_signature(self, root_id, rel):
                return self.inspect(root_id, rel)[1]
        result = inv.scan(Tree(), ["r0"], protect=["secret"])
        self.assertEqual(result["status"], "partial")
        by_path = {r["path"]: r for r in result["rows"]}
        self.assertEqual(by_path["secret"]["reason"], "protected")
        self.assertEqual(by_path["empty"]["summary"]["subtree_files"], 0)
        self.assertEqual(by_path[""]["summary"]["subtree_files"], 1)
        self.assertEqual(by_path[""]["summary"]["subtree_directories"], 1)
        self.assertEqual(by_path[""]["summary"]["subtree_logical_bytes"], 7)
        self.assertEqual(by_path[""]["summary"]["coverage"], "partial")

    def test_resume_detects_changed_record_and_forged_prefix(self):
        provider = Provider(4)
        first = inv.scan(provider, ["r0"], max_entries=2)
        forged = first["rows"][:1] + [dict(first["rows"][1], size_bytes=99)]
        with self.assertRaises(ValueError):
            inv.scan(provider, ["r0"], previous=forged)
        with self.assertRaises(ValueError):
            inv.scan(provider, ["r0"], previous=first["rows"][1:])

    def test_cli_budget_and_report_contract_without_disk(self):
        import v2_manifest
        out = io.BytesIO()
        written = []
        fake_stat = SimpleNamespace(st_dev=1, st_ino=1, st_mode=16384, st_size=0,
                                    st_mtime_ns=1, st_ctime_ns=1, st_nlink=1, st_file_attributes=0)
        def write_report(path, metadata, rows):
            rows = list(rows)
            written.append((path, metadata, rows))
            return {"totals": {"rows": len(rows), "files": sum(r["kind"] == "file" for r in rows),
                               "logical_bytes": sum(r.get("size_bytes", 0) for r in rows)}}
        root = Path("F:/synthetic-source")
        report = Path("F:/synthetic-report")
        volume = root.drive.lower() if root.drive else "1"
        with patch.object(inv, "_ordinary_directory", side_effect=lambda p: p), \
             patch.object(Path, "lstat", return_value=fake_stat), \
             patch.object(Path, "iterdir", return_value=iter(())), \
             patch.object(inv, "_physical_volume", return_value="synthetic-volume"), \
             patch.object(inv, "LocalProvider", return_value=Provider(4)), \
             patch.object(v2_manifest, "write_report", side_effect=write_report), \
             patch.object(sys, "stdout", SimpleNamespace(buffer=out)):
            code = inv.main(["scan", "--root", str(root), "--report-root", volume + "=" + str(report), "--max-entries", "2"])
        data = out.getvalue()
        self.assertLessEqual(len(data), 8192)
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(data)["status"], "partial")
        self.assertEqual(written[0][1]["checkpoint"]["processed"], 2)
        self.assertEqual(len(written[0][2]), 2)
        self.assertEqual(written[0][1]["authority"], "review_only_no_move_or_delete")

    def test_soft_time_budget_guarantees_progress_and_resume(self):
        provider = Provider(4)
        ticks = iter([0.0, 10.0])
        first = inv.scan(provider, ["r0"], max_seconds=1, clock=lambda: next(ticks))
        self.assertEqual(first["status"], "partial")
        self.assertEqual(len(first["rows"]), 1)
        self.assertFalse(first["exhausted"])
        resumed = inv.scan(provider, ["r0"], previous=first["rows"])
        self.assertEqual(resumed["status"], "complete")
        self.assertEqual(len(resumed["rows"]), 5)
        for bad in (0, -1, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                inv.scan(provider, ["r0"], max_seconds=bad)

    def test_large_in_memory_tree(self):
        result = inv.scan(Provider(225150), ["r0"])
        files = [row for row in result["rows"] if row["kind"] == "file"]
        self.assertEqual(result["status"], "complete")
        self.assertEqual(len(files), 225150)
        self.assertEqual(sum(r["size_bytes"] for r in files), 225150 * 225151 // 2)


if __name__ == "__main__":
    unittest.main()
