"""Synthetic checks for the non-authorizing activation candidate."""
import hashlib
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from contextlib import nullcontext
from unittest.mock import mock_open, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from AI.tools.storage import history_activation_authority as subject

IDENTITY = (1, 2, "a" * 64)
POLICY_PIN = "b" * 64
RECEIPT = {"kind": "history-copy-approval-v1", "nonce": "c" * 32,
           "planDigest": subject._PLAN, "stateIdentity": list(IDENTITY), "expires": 100}
RAW = json.dumps(RECEIPT).encode()
PLAN = {"reviewDigest": subject._PLAN, "claim": {"currentDigest": subject._CURRENT,
        "copies": 32, "retained": 47, "records": []}}
DOCUMENT = {"projectRoot": r"f:\code\go-tool", "stateIdentity": IDENTITY,
            "historyRoots": [(subject._KEEP_GO, IDENTITY), (subject._DESTINATION, IDENTITY)],
            "relocationMappings": []}


class CandidateTest(unittest.TestCase):
    def run_candidate(self, *, receipt=RAW, pin=None, conflicts=0):
        with patch.object(subject, "relocation_plan", return_value=PLAN), \
             patch.object(subject, "_policy", return_value=(DOCUMENT, POLICY_PIN)), \
             patch.object(subject, "verify_plan_readback") as readback, \
             patch.object(subject, "preflight", return_value={"historyRecords": 79,
                 "historyConflictingRecords": conflicts, "anchorProposal": {"anchor": True},
                 "markerProposal": {"marker": True}}), \
             patch.object(subject, "proposal", return_value={"reviewDigest": "d" * 64}):
            result = subject.candidate(plan=PLAN, policy=SimpleNamespace(state_identity=IDENTITY),
                policy_pin=POLICY_PIN, record_policy={}, originals=[], source_identities={}, current=[],
                copy_receipt=receipt, copy_receipt_pin=pin or hashlib.sha256(receipt).hexdigest(),
                nonce="e" * 32, expires=200)
        return result, readback

    def test_candidate_cannot_issue_and_binds_staged_bytes(self):
        result, readback = self.run_candidate()
        self.assertFalse(result["canIssue"])
        self.assertEqual(result["authorization"], "none")
        self.assertEqual(result["claim"]["anchorSha256"], hashlib.sha256(result["anchor"]).hexdigest())
        self.assertEqual(result["claim"]["markerSha256"], hashlib.sha256(result["marker"]).hexdigest())
        readback.assert_called_once()

    def test_copy_receipt_digest_is_independent_input(self):
        with self.assertRaisesRegex(ValueError, "invalid_activation_candidate"):
            self.run_candidate(pin="f" * 64)

    def test_duplicate_receipt_keys_rejected(self):
        with self.assertRaisesRegex(ValueError, "duplicate_receipt_key"):
            self.run_candidate(receipt=b'{"kind":"a","kind":"b"}')

    def test_conflicts_never_produce_candidate(self):
        with self.assertRaisesRegex(ValueError, "activation_history_conflict"):
            self.run_candidate(conflicts=1)

    def test_receipt_for_another_state_is_rejected(self):
        altered = json.dumps({**RECEIPT, "stateIdentity": [1, 3, "a" * 64]}).encode()
        with self.assertRaisesRegex(ValueError, "invalid_copy_receipt"):
            self.run_candidate(receipt=altered)

    def test_policy_with_another_root_is_rejected(self):
        altered = {**DOCUMENT, "historyRoots": [(subject._KEEP_GO, IDENTITY),
                                                   (r"f:\code\mini-game\other", IDENTITY)]}
        with patch.object(subject, "_policy", return_value=(altered, POLICY_PIN)), \
             patch.object(subject, "relocation_plan", return_value=PLAN):
            with self.assertRaisesRegex(ValueError, "activation_policy_mismatch"):
                subject.candidate(plan=PLAN, policy=SimpleNamespace(state_identity=IDENTITY),
                    policy_pin=POLICY_PIN, record_policy={}, originals=[], source_identities={}, current=[],
                    copy_receipt=RAW, copy_receipt_pin=hashlib.sha256(RAW).hexdigest(),
                    nonce="e" * 32, expires=200)

    def test_issuer_rejects_unreviewed_acl_before_any_lock(self):
        with patch.object(subject, "domain_lease") as lease:
            with self.assertRaisesRegex(ValueError, "invalid_issuance_evidence"):
                subject.issue(reviewed={"claim": {}, "canIssue": False, "authorization": "none"},
                    plan={}, policy=None, policy_pin=POLICY_PIN, record_policy={}, directory_pins={},
                    current_pins={}, copy_receipt_pin={}, acl_policy={}, budget={})
            lease.assert_not_called()

    def test_exit_failure_after_attempt_is_unconfirmed(self):
        with self.assertRaises(subject.IssuanceUnconfirmed):
            with subject._IssuanceStack() as stack:
                stack.callback(lambda: (_ for _ in ()).throw(ValueError("close failed")))
                stack.attempted = True

    def test_issuer_creates_staged_then_approval_and_marks_failure_unconfirmed(self):
        aliases = [(r"f:\old" + str(i), r"f:\new" + str(i)) for i in range(12)]
        aliases_pin = hashlib.sha256(subject._encoded(sorted([list(x) for x in aliases]))).hexdigest()
        policy = SimpleNamespace(state_identity=IDENTITY, protected_aliases=tuple(aliases))
        reviewed = {"canIssue": False, "authorization": "none", "anchor": b'{"a":1}',
                    "marker": b'{"m":1}', "claim": {"nonce": "e" * 32,
                    "copyNonce": RECEIPT["nonce"], "expires": 1500}}
        current_pins = {"f:\\current\\" + str(i): IDENTITY for i in range(79)}
        receipt_pin = {"bytes": len(RAW), "sha256": hashlib.sha256(RAW).hexdigest(), "identity": IDENTITY}
        info = (1, 2, len(RAW), 0, 0, 0, IDENTITY[2])
        class Native:
            def __init__(self, **kwargs):
                self.pins = {}
            def _pin(self, path): self.pins[path] = IDENTITY
            def check(self): pass
            def _inventory(self, roots):
                return ([], {} if roots[0] == subject._OLD_MINI else current_pins)
        def execute(fail=False):
            with patch.object(subject, "_ALIASES", aliases_pin), patch.object(subject, "_digest", return_value=subject._RECORD_PIN), \
                 patch.object(subject.time, "time", return_value=1000), \
                 patch.object(subject, "domain_lease", return_value=nullcontext()), \
                 patch.object(subject, "existing_coordination_lock", return_value=nullcontext()), \
                 patch.object(subject, "WindowsMigrationProvider", Native), \
                 patch.object(subject, "path_is_absent", return_value=True), \
                 patch("os.listdir", return_value=["coordination.lock"]), \
                 patch.object(subject, "pinned_json", return_value=nullcontext(RECEIPT)), \
                 patch("builtins.open", mock_open(read_data=RAW)), \
                 patch.object(subject, "exclusive_file", return_value=nullcontext((None, None, info))), \
                 patch.object(subject, "candidate", return_value=reviewed), \
                 patch.object(subject, "_policy", return_value=(DOCUMENT, POLICY_PIN)), \
                 patch.object(subject, "_file_creation_parent", return_value=nullcontext((None, 1, info))), \
                 patch.object(subject, "_write_once", side_effect=ValueError("write failed") if fail else
                       lambda parent, parent_info, name, raw, acl: {"bytes":len(raw), "sha256":"f" * 64,
                                                                    "identity":IDENTITY}) as write:
                result = subject.issue(reviewed=reviewed, plan=PLAN, policy=policy, policy_pin=POLICY_PIN,
                    record_policy={}, directory_pins={}, current_pins=current_pins, copy_receipt_pin=receipt_pin,
                    acl_policy={"staged":subject._FILE_ACL,"issued":subject._FILE_ACL},
                    budget={"max_records":79,"max_bytes":162836750})
                return result, write
        result, write = execute()
        self.assertEqual(set(result), {"anchor", "marker", "approval"})
        self.assertEqual([x.args[2].split(".")[-2:] for x in write.call_args_list],
                         [["anchor", "json"], ["active", "json"], ["e" * 32, "json"]])
        with self.assertRaises(subject.IssuanceUnconfirmed):
            execute(fail=True)


if __name__ == "__main__":
    unittest.main()
