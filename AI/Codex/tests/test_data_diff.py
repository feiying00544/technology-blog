import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


TOOL = Path(__file__).resolve().parents[1] / "tools" / "data_diff.py"


class DataDiffTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.old = self.root / "existing.json"
        self.new = self.root / "incoming.json"

    def write(self, path, value):
        path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")

    def cli(self, *args):
        result = subprocess.run([sys.executable, "-B", str(TOOL), str(self.old), str(self.new), *map(str, args)],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=15, check=False)
        return result.returncode, json.loads(result.stdout.decode("utf-8"))

    def test_types_missing_values_and_no_business_data(self):
        self.write(self.old, [{"id": "SECRET-A", "value": None}, {"id": "B", "value": 0},
                              {"id": "C", "value": False}, {"id": "D", "value": ""}, {"id": "E"}])
        self.write(self.new, [{"id": "SECRET-A", "value": ""}, {"id": "B", "value": False},
                              {"id": "C", "value": 0}, {"id": "D"}, {"id": "E", "value": None}])
        code, result = self.cli("--key", "id")
        self.assertEqual(code, 1)
        self.assertEqual(result["summary"]["updated"], 5)
        self.assertTrue(all(row["changed_fields"] == ["value"] for row in result["rows"]["updated"]))
        self.assertNotIn("SECRET-A", json.dumps(result))
        self.assertEqual(result["action"], "preview_only")

    def test_duplicates_and_empty_keys_do_not_become_additions_or_removals(self):
        self.write(self.old, [{"id": "duplicate"}, {"id": "duplicate"}, {"id": ""}, {"id": "only-old"}])
        self.write(self.new, [{"id": "duplicate"}, {"id": None}, {"id": "new"}])
        code, result = self.cli("--key", "id")
        self.assertEqual(code, 3)
        self.assertEqual(result["summary"], {"added": 1, "updated": 0, "unchanged": 0, "only_existing": 1, "conflicts": 3})
        self.assertEqual(result["rows"]["added"], [{"incoming_row": 3}])
        self.assertEqual(result["rows"]["only_existing"], [{"existing_row": 4}])

    def test_verify_binds_keys_roles_and_bytes(self):
        self.write(self.old, [{"id": "x", "site": "a", "n": 1}])
        self.write(self.new, [{"id": "x", "site": "a", "n": 2}])
        report = self.root / "report.json"
        code, _ = self.cli("--key", "id", "--key", "site", "--output", report)
        self.assertEqual(code, 1)
        code, result = self.cli("--key", "id", "--key", "site", "--verify", report)
        self.assertEqual((code, result["verification"]), (1, "matched"))
        self.assertEqual(self.cli("--key", "id", "--verify", report)[0], 4)
        self.old, self.new = self.new, self.old
        self.assertEqual(self.cli("--key", "id", "--key", "site", "--verify", report)[0], 4)
        self.old, self.new = self.new, self.old
        self.write(self.new, [{"id": "x", "site": "a", "n": 3}])
        self.assertEqual(self.cli("--key", "id", "--key", "site", "--verify", report)[0], 4)
        original = report.read_bytes()
        self.assertEqual(self.cli("--key", "id", "--output", report)[0], 2)
        self.assertEqual(report.read_bytes(), original)

    def test_verify_rejects_edited_truncated_or_type_changed_report(self):
        self.write(self.old, [{"id": "x", "n": 1}])
        self.write(self.new, [{"id": "x", "n": 2}])
        report = self.root / "report.json"
        self.assertEqual(self.cli("--key", "id", "--output", report)[0], 1)
        original = json.loads(report.read_text(encoding="utf-8"))
        modified = json.loads(json.dumps(original))
        modified["summary"]["added"] = False
        truncated = {key: original[key] for key in ("schema_version", "type", "keys", "inputs")}
        wrong_rows = json.loads(json.dumps(original))
        wrong_rows["rows"]["updated"] = []
        for value in (modified, truncated, wrong_rows):
            report.write_text(json.dumps(value), encoding="utf-8")
            code, result = self.cli("--key", "id", "--verify", report)
            self.assertEqual((code, result["status"]), (4, "stale"))
        original["verification"] = "matched"
        report.write_text(json.dumps(original), encoding="utf-8")
        self.assertEqual(self.cli("--key", "id", "--verify", report)[0], 1)

    def test_csv_rows_and_invalid_inputs(self):
        self.old = self.root / "existing.csv"
        self.new = self.root / "incoming.csv"
        self.old.write_text('id,value\n1,"line one\nline two"\n2\n', encoding="utf-8")
        self.new.write_text('id,value\n1,"line one\nline two"\n2,\n', encoding="utf-8")
        code, result = self.cli("--key", "id")
        self.assertEqual(code, 1)
        self.assertEqual(result["rows"]["updated"], [{"existing_row": 4, "incoming_row": 4, "changed_fields": ["value"]}])
        self.new.write_text('id,id\n1,2\n', encoding="utf-8")
        self.assertEqual(self.cli("--key", "id")[0], 2)
        self.old = self.root / "existing.json"
        self.new = self.root / "incoming.json"
        self.old.write_text('[{"id":1}]', encoding="utf-8")
        for value in ('[{"id":1,"id":2}]', '[{"id":NaN}]', '[{"id":1e999}]'):
            self.new.write_text(value, encoding="utf-8")
            self.assertEqual(self.cli("--key", "id")[0], 2)

    @unittest.skipUnless(os.name == "nt", "Windows network path behavior")
    def test_network_path_is_rejected_before_read(self):
        self.old = Path(r"\\203.0.113.1\nonexistent\input.json")
        self.write(self.new, [{"id": 1}])
        code, result = self.cli("--key", "id")
        self.assertEqual(code, 2)
        self.assertIn("Network paths", result["error"])


if __name__ == "__main__":
    unittest.main()
