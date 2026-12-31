"""Synthetic bootstrap checks; no filesystem or native copy is invoked."""
from contextlib import contextmanager, nullcontext
import json
from pathlib import Path
import sys
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from AI.tools.storage import history_evidence, history_migration as subject


def raw_manifest():
    return json.dumps({"schemaVersion": 1, "profileId": "project", "batchId": "one",
        "batchMode": "archive", "sourceManifest": {"format": "workspace-archive-csv-v1"},
        "sourceRoot": {"canonicalPath": "F:\\source", "volumeId": "v"},
        "destinationRoot": {"canonicalPath": "F:\\archive", "volumeId": "v"},
        "entries": [{"sourceRelativePath": "a", "destinationRelativePath": "b", "bytes": 2,
                     "bytesKnown": True, "sha256": "a" * 64, "state": "pending", "inputIndex": 0}]}).encode()


class Provider(subject.MigrationProvider):
    def __init__(self, records, plan):
        self.original = records
        self.plan = plan
        self.approved = True
        self.absent = True
        self.consumed = False
        self.current = [(row["current"], dict(records)[row["original"]]) for row in plan["claim"]["records"]]
    def project_guard(self): return nullcontext()
    def check(self): pass
    def state_identity(self): return (1, 2, "a" * 64)
    def inventory_originals(self): return self.original
    def source_identities(self): return {path: (1, index + 10, "c" * 64) for index, (path, _) in enumerate(self.original)}
    def verify_external_approval(self, claim, approval): return self.approved and approval == b"external"
    def target_absent(self, destination): return self.absent
    def consume_new(self, claim, approval):
        if self.consumed: raise FileExistsError("already_consumed")
        self.consumed = True
    @contextmanager
    def copy_parent(self, row):
        yield "handle", (1, 2, 0, 0, 0, 0, "a" * 64), "manifest.json", "a" * 64
    def inventory_current(self): return self.current


class MigrationTest(unittest.TestCase):
    def setUp(self):
        self.raw = raw_manifest()
        self.records = [(subject._OLD_MINI + r"\minibattle\batch\manifest.json", self.raw),
                        (subject._KEEP_GO + r"\batch\manifest.json", self.raw)]
        self.pin = history_evidence.digest_records(self.records)
        self.identities = {path: (1, index + 10, "c" * 64) for index, (path, _) in enumerate(self.records)}
        self.plan = subject.relocation_plan(self.records, self.pin, subject._NEW_MINI + r"\legacy", self.identities)
        self.provider = Provider(self.records, self.plan)
        self.claim = {"kind": "history-copy-approval-v1", "planDigest": self.plan["reviewDigest"],
                      "stateIdentity": [1, 2, "a" * 64], "expires": int(time.time()) + 300,
                      "nonce": "b" * 32}

    def run_copy(self):
        with patch.object(subject, "domain_lease", return_value=nullcontext()), \
             patch.object(subject, "copy_verified") as copy:
            result = subject.execute_copy(self.plan, self.plan["reviewDigest"], self.claim,
                                          b"external", self.provider)
            return result, copy.call_count

    def test_copy_is_consumed_once_and_readback_does_not_activate(self):
        result, count = self.run_copy()
        self.assertEqual(count, 1)
        self.assertFalse(result["canActivate"])
        with self.assertRaises(subject.MigrationUnconfirmed): self.run_copy()

    def test_untrusted_expired_drift_and_existing_target_fail_before_copy(self):
        with self.assertRaisesRegex(ValueError, "trusted_migration_provider_required"):
            subject.execute_copy(self.plan, self.plan["reviewDigest"], self.claim, b"external")
        for change in ("approval", "target", "identity", "drift", "expiry"):
            with self.subTest(change=change):
                self.setUp()
                if change == "approval": self.provider.approved = False
                if change == "target": self.provider.absent = False
                if change == "identity": self.claim["stateIdentity"][1] = 3
                if change == "drift": self.provider.original = self.records[:-1]
                if change == "expiry": self.claim["expires"] = 0
                with self.assertRaises(ValueError): self.run_copy()
                self.assertFalse(self.provider.consumed)

    def test_copy_failure_and_changed_readback_never_retry_or_activate(self):
        self.provider.current = self.provider.current[:-1]
        with self.assertRaises(subject.MigrationUnconfirmed): self.run_copy()
        self.assertTrue(self.provider.consumed)
        self.setUp()
        with patch.object(subject, "domain_lease", return_value=nullcontext()), \
             patch.object(subject, "copy_verified", side_effect=ValueError("synthetic_failure")) as copy:
            with self.assertRaises(subject.MigrationUnconfirmed):
                subject.execute_copy(self.plan, self.plan["reviewDigest"], self.claim, b"external", self.provider)
            self.assertEqual(copy.call_count, 1)

    def test_source_identity_drift_and_guard_conflict_fail_before_consumption(self):
        self.provider.source_identities = lambda: {path: (1, 999, "c" * 64) for path, _ in self.records}
        with self.assertRaisesRegex(ValueError, "independent_plan_pin_mismatch"): self.run_copy()
        self.assertFalse(self.provider.consumed)
        self.setUp()
        def dual_domain(): raise ValueError("legacy_history_domain_present")
        self.provider.check = dual_domain
        with self.assertRaisesRegex(ValueError, "legacy_history_domain_present"): self.run_copy()
        self.assertFalse(self.provider.consumed)

    def test_scope_pin_and_complete_readback(self):
        self.assertEqual(subject.verify_plan_readback(self.plan, self.plan["reviewDigest"],
                                                       self.provider.current)["records"], 2)
        with self.assertRaises(ValueError): subject.relocation_plan(self.records, "0" * 64, subject._NEW_MINI + r"\legacy", self.identities)
        with self.assertRaises(ValueError): subject.relocation_plan(self.records, self.pin, r"F:\elsewhere", self.identities)
        with self.assertRaises(ValueError): subject.verify_plan_readback(self.plan, self.plan["reviewDigest"], self.provider.current[:-1])
        extra = self.records + [(subject._OLD_MINI + r"\other\batch\manifest.json", self.raw)]
        identities = {path: (1, index + 10, "c" * 64) for index, (path, _) in enumerate(extra)}
        with self.assertRaises(ValueError):
            subject.relocation_plan(extra, history_evidence.digest_records(extra), subject._NEW_MINI + r"\legacy", identities)

    def test_operation_review_cache_reuses_only_exact_ordered_bytes_and_pin(self):
        summary = {"records": 2, "conflicting_records": 0}
        with patch.object(subject, "review", return_value=(summary, object())) as review:
            with subject.operation_review_cache():
                a = subject._review_summary(self.records, self.pin)
                a["records"] = -1
                with subject.operation_review_cache():
                    self.assertEqual(subject._review_summary(list(reversed(self.records)), self.pin), summary)
                self.assertEqual(review.call_count, 1)
                changed = list(self.records)
                changed[0] = (changed[0][0], changed[0][1] + b" ")
                subject._review_summary(changed, self.pin)
                renamed = list(self.records)
                renamed[0] = (renamed[0][0] + ".other", renamed[0][1])
                subject._review_summary(renamed, self.pin)
                subject._review_summary(self.records, "0" * 64)
                self.assertEqual(review.call_count, 4)
            subject._review_summary(self.records, self.pin)
            self.assertEqual(review.call_count, 5)

    def test_review_cache_clears_after_error_and_never_caches_failures(self):
        with patch.object(subject, "review", side_effect=[ValueError("bad"), ({"records": 2}, None),
                                                            ({"records": 2}, None)]) as review:
            with self.assertRaisesRegex(RuntimeError, "stop"):
                with subject.operation_review_cache():
                    with self.assertRaisesRegex(ValueError, "bad"):
                        subject._review_summary(self.records, self.pin)
                    subject._review_summary(self.records, self.pin)
                    raise RuntimeError("stop")
            with subject.operation_review_cache():
                subject._review_summary(self.records, self.pin)
            self.assertEqual(review.call_count, 3)


if __name__ == "__main__":
    unittest.main()
