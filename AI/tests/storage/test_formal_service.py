"""Exercise the JSON boundary in memory without creating control state."""
import io
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from AI.tools.storage import formal_service
from test_formal_engine import fixture, observations


def call(data):
    output = io.StringIO()
    code = formal_service.main(io.BytesIO(data), output)
    return code, json.loads(output.getvalue())


class ServiceTest(unittest.TestCase):
    def test_capabilities_and_unavailable_operations_are_honest(self):
        code, result = call(b'{"protocol":"python-formal-v1","action":"capabilities"}')
        self.assertEqual(code, 0)
        self.assertEqual(result["actions"], ["capabilities", "reconcile", "plan", "import-plan", "import", "issue", "verify", "archive", "restore", "recovery-plan", "recover"])
        self.assertFalse(result["canExecute"])
        self.assertTrue(result["requiresPreexistingRegistration"])
        self.assertEqual(result["unavailable"], [])

    def test_plan_and_duplicate_json_fields(self):
        request = {"protocol": "python-formal-v1", "action": "plan", "manifest": fixture(),
                   "observations": observations(), "operation": "archive"}
        code, result = call(json.dumps(request).encode())
        self.assertEqual(code, 0)
        self.assertEqual(result["counts"], {"pending": 1})
        self.assertFalse(result["canExecute"])
        code, result = call(b'{"protocol":"python-formal-v1","action":"plan","action":"capabilities"}')
        self.assertEqual(code, 2)
        self.assertEqual(result["reason"], "invalid_or_unavailable_evidence")


if __name__ == "__main__":
    unittest.main()
