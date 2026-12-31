"""Bridge contract checks using in-memory requests and mocked dependencies."""
from contextlib import redirect_stdout
import hashlib
import io
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.storage import independent_direct as subject


PLAN = {"schemaVersion": 1, "sourceRoot": "synthetic-source", "destinationRoot": "synthetic-destination",
        "stateRoot": "synthetic-state", "entries": [{"bytes": 3}], "attestExecutable": False}


class DirectBridgeTests(unittest.TestCase):
    def test_prepare_has_no_runtime_dependency(self):
        with mock.patch.object(subject, "_plan", return_value=PLAN):
            result = subject.prepare({})
        self.assertEqual(result["state"], "review")
        self.assertEqual(result["authorization"], "none")
        self.assertNotIn("runtime_dir", result)
        self.assertEqual(result["approval_digest"], hashlib.sha256(subject._canonical(PLAN)).hexdigest())

    def test_incorrect_approval_never_calls_engine(self):
        with mock.patch.object(subject, "_plan", return_value=PLAN), mock.patch.object(subject.engine, "execute") as engine:
            with self.assertRaisesRegex(ValueError, "selection_approval_mismatch"):
                subject.execute({"approval_digest": "0" * 64})
        engine.assert_not_called()

    def test_valid_approval_emits_only_transient_result(self):
        approval = hashlib.sha256(subject._canonical(PLAN)).hexdigest()
        final = {"kind": "result", "state": "completed", "verifiedMoved": 1,
                 "total": 1, "endpointUnconfirmed": False}
        with mock.patch.object(subject, "_plan", return_value=PLAN), \
             mock.patch.object(subject.engine, "execute", return_value=final) as engine, redirect_stdout(io.StringIO()) as output:
            self.assertIsNone(subject.execute({"approval_digest": approval}))
        self.assertEqual(engine.call_args.args[0], PLAN)
        self.assertIn('"state":"completed"', output.getvalue())
        self.assertNotIn(approval, output.getvalue())

    def test_runtime_preparation_is_no_longer_an_action(self):
        with self.assertRaisesRegex(ValueError, "invalid_action"):
            subject.main({"action": "ensure-runtime"})

    def test_capabilities_is_pure_and_describes_fixed_python_contract(self):
        with mock.patch.object(subject, "inspect") as inspect, mock.patch.object(subject, "_plan") as prepare:
            result = subject.main({"action": "capabilities"})
        self.assertEqual(result["contractRevision"], 1)
        self.assertTrue(all(result[name] for name in ("inspect", "endpoints", "prepare")))
        self.assertFalse(result["execute"])
        self.assertEqual(result["executeReason"], "independent_policy_pin_and_active_history_domain_required")
        self.assertFalse(result["goRuntimeRequired"])
        self.assertFalse(result["automaticRuntimeBuild"])
        inspect.assert_not_called()
        prepare.assert_not_called()

    def test_duplicate_keys_and_nonfinite_numbers_are_refused(self):
        for value in (b'{"action":"inspect","action":"execute"}', b'{"value":NaN}'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                subject.decode_request(value)


if __name__ == "__main__":
    unittest.main()
