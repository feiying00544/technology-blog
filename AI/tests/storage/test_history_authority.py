"""Synthetic checks for the independent history claim issuer."""
from contextlib import nullcontext
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from AI.tools.storage import history_authority as subject

ACL = "a" * 64
PIN = (1, 2, ACL)
PLAN = "b" * 64
CLAIM = {"kind": "history-copy-approval-v1", "planDigest": PLAN,
         "stateIdentity": list(PIN), "expires": 1600, "nonce": "c" * 32}
PINS = {subject._STATE: PIN, subject._ISSUED: PIN}
INFO = (1, 2, 10, 0, 0, 0, ACL)
RESULT = {"bytes": 10, "sha256": "d" * 64, "identity": PIN}


class AuthorityTest(unittest.TestCase):
    def run_issue(self, *, absent=True, review_error=None, readback=None):
        with patch.object(subject.time, "time", return_value=1000), \
             patch.object(subject, "domain_lease", return_value=nullcontext()), \
             patch.object(subject, "existing_coordination_lock", return_value=nullcontext()) as locks, \
             patch.object(subject, "_hold"), patch.object(subject, "_check"), \
             patch.object(subject, "path_is_absent", return_value=absent), \
             patch.object(subject, "_review_originals", side_effect=review_error) as review, \
             patch.object(subject, "_file_creation_parent", return_value=nullcontext((None, 1, INFO))), \
             patch.object(subject, "_write_once", return_value=RESULT) as write, \
             patch.object(subject, "pinned_json", return_value=nullcontext(CLAIM if readback is None else readback)), \
             patch.object(subject, "exclusive_file", return_value=nullcontext((None, None, INFO))):
            result = subject.issue_copy({}, PLAN, CLAIM, PINS, ACL)
        return result, locks, review, write

    def test_review_before_one_write_and_all_locks(self):
        result, locks, review, write = self.run_issue()
        self.assertEqual(result, RESULT)
        self.assertEqual([call.args[0] for call in locks.call_args_list],
                         [subject._STATE, subject._KEEP_GO, subject._OLD_MINI])
        review.assert_called_once()
        write.assert_called_once()
        self.assertEqual(write.call_args.args[2], CLAIM["nonce"] + ".json")

    def test_existing_destination_fails_before_writing(self):
        with self.assertRaisesRegex(ValueError, "issuance_target_present"):
            self.run_issue(absent=False)

    def test_review_failure_prevents_issuance(self):
        with self.assertRaisesRegex(ValueError, "review_failed"):
            self.run_issue(review_error=ValueError("review_failed"))

    def test_failure_after_write_is_unconfirmed(self):
        with self.assertRaises(subject.IssuanceUnconfirmed):
            self.run_issue(readback={})

    def test_expired_or_overlong_claim_rejected_before_locks(self):
        with patch.object(subject.time, "time", return_value=1000), \
             patch.object(subject, "domain_lease") as lease:
            for expiry in (1000, 1901):
                with self.assertRaisesRegex(ValueError, "invalid_issuance_request"):
                    subject.issue_copy({}, PLAN, {**CLAIM, "expires": expiry}, PINS, ACL)
            lease.assert_not_called()

    def test_tuple_state_identity_rejected_before_locks(self):
        with patch.object(subject.time, "time", return_value=1000), \
             patch.object(subject, "domain_lease") as lease:
            with self.assertRaisesRegex(ValueError, "invalid_issuance_request"):
                subject.issue_copy({}, PLAN, {**CLAIM, "stateIdentity": PIN}, PINS, ACL)
            lease.assert_not_called()


if __name__ == "__main__":
    unittest.main()
