import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "tools" / "verification_runner.py"


class VerificationRunnerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.cwd = Path(self.temp.name)

    def cli(self, *args):
        result = subprocess.run([sys.executable, str(SCRIPT), "--cwd", str(self.cwd), *args],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
        return result.returncode, json.loads(result.stdout.decode("utf-8"))

    def test_success_suppresses_output_and_arguments(self):
        rc, result = self.cli("--", sys.executable, "-c", "print('SECRET_TEST_VALUE')")
        self.assertEqual(rc, 0)
        self.assertEqual(result["status"], "passed")
        self.assertEqual(result["product_acceptance"], "not_assessed")
        self.assertNotIn("SECRET_TEST_VALUE", json.dumps(result))

    def test_failure_timeout_skip_and_missing_command(self):
        rc, result = self.cli("--", sys.executable, "-c", "raise SystemExit(7)")
        self.assertEqual((rc, result["status"], result["exit_code"]), (7, "failed", 7))
        rc, result = self.cli("--timeout", "0.1", "--", sys.executable, "-c", "import time; time.sleep(2)")
        self.assertEqual((rc, result["status"]), (124, "timeout"))
        rc, result = self.cli("--skip", "--", sys.executable, "-c", "raise SystemExit(0)")
        self.assertNotEqual(rc, 0)
        self.assertEqual(result["status"], "skipped")
        rc, result = self.cli()
        self.assertNotEqual(rc, 0)
        self.assertEqual(result["status"], "not_executed")

    def test_report_created_before_execution_and_never_overwritten(self):
        output = self.cwd / "report.json"
        rc, result = self.cli("--label", "unit tests", "--output", str(output), "--", sys.executable, "-c", "pass")
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(output.read_text(encoding="utf-8")), result)
        self.assertEqual(result["label"], "unit tests")
        self.assertTrue(result["recorded_at_utc"].endswith("Z"))
        marker = self.cwd / "must-not-exist"
        rc, result = self.cli("--output", str(output), "--", sys.executable, "-c", f"open({str(marker)!r}, 'w').close()")
        self.assertNotEqual(rc, 0)
        self.assertEqual(result["status"], "not_executed")
        self.assertFalse(marker.exists())


if __name__ == "__main__":
    unittest.main()
