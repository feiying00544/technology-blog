"""Memory-only history pin, conflict and fail-closed guard checks."""
import copy
import hashlib
import json
import sys
import unittest
from pathlib import Path
from contextlib import contextmanager
from unittest.mock import patch
import io

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from AI.tools.storage import (formal_engine, history_bootstrap, history_evidence, history_guard,
                              history_migration, history_relocation, independent_registry)


def manifest():
    return {"schemaVersion": 1, "profileId": "project", "batchId": "one",
            "batchMode": "archive", "sourceManifest": {"format": "workspace-archive-csv-v1"},
            "sourceRoot": {"canonicalPath": "F:\\source", "volumeId": "volume-a"},
            "destinationRoot": {"canonicalPath": "F:\\archive", "volumeId": "volume-a"},
            "entries": [{"sourceRelativePath": "a/file", "destinationRelativePath": "b/file",
                         "identicalRetainedPath": "keepers/shared", "bytes": 2,
                         "bytesKnown": True, "sha256": "a" * 64,
                         "state": "pending", "inputIndex": 0}]}


def encoded(value):
    return json.dumps(value).encode("utf-8")


class HistoryEvidenceTest(unittest.TestCase):
    def test_pin_is_order_independent_and_still_not_authority(self):
        first = manifest()
        second = copy.deepcopy(first)
        second["batchId"] = "two"
        second["entries"][0]["sourceRelativePath"] = "another"
        second["entries"][0]["destinationRelativePath"] = "other"
        records = [(r"F:\history\one\manifest.json", encoded(first)),
                   (r"F:\history\two\manifest.json", encoded(second))]
        pin = history_evidence.digest_records(records)
        self.assertEqual(pin, history_evidence.digest_records(list(reversed(records))))
        result, index = history_evidence.review(records, pin,
            ((r"F:\source\a", r"F:\relocated\verify\a"),))
        self.assertEqual(result["records"], 2)
        self.assertEqual(result["conflicting_records"], 0)
        self.assertFalse(result["complete"] or result["can_execute"] or result["relocations_verified"])
        self.assertTrue(index.mapping_conflicts(r"F:\relocated\verify\a\file", r"F:\new\file"))
        with self.assertRaisesRegex(ValueError, "history_pin_mismatch"):
            history_evidence.review(records[:-1], pin)

    def test_cross_batch_conflicts_and_bad_records(self):
        first = manifest()
        second = copy.deepcopy(first)
        second["batchId"] = "two"
        records = [(r"F:\history\one.json", encoded(first)),
                   (r"F:\history\two.json", encoded(second))]
        result, _ = history_evidence.review(records, history_evidence.digest_records(records))
        self.assertEqual(result["conflicting_records"], 1)
        with self.assertRaises(ValueError):
            history_evidence.digest_records(records + [records[0]])
        with self.assertRaises(ValueError):
            history_evidence.digest_records([(r"F:\history\..\one.json", b"{}")])
        with self.assertRaises(ValueError):
            history_evidence.review(records, "")

    def test_relocation_requires_every_original_and_exact_current_bytes(self):
        raw = encoded(manifest())
        old = r"F:\tmp\history\one.json"
        new = r"F:\project\.local\history\one.json"
        source_pin = history_evidence.digest_records([(old, raw)])
        mapping = [{"original": old, "current": new, "sha256": hashlib.sha256(raw).hexdigest()}]
        result = history_relocation.verify([(new, raw)], mapping, source_pin)
        self.assertEqual(result["originalDigest"], source_pin)
        self.assertFalse(result["canExecute"])
        for records, rows, pin in (([(new, raw + b" ")], mapping, source_pin),
                                   ([(new, raw)], mapping, "0" * 64),
                                   ([(new, raw), (new + "2", raw)], mapping, source_pin),
                                   ([(new, raw)], mapping * 2, source_pin)):
            with self.assertRaises(ValueError):
                history_relocation.verify(records, rows, pin)

    def test_policy_can_use_project_internal_mini_history(self):
        identity = (1, 2, "a" * 64)
        root = r"F:\code\go-tool"
        state = root + r"\.local\archive\state"
        go_history = root + r"\.local\archive\history\workspace-archive-2026.12.30"
        mini_history = r"F:\code\mini-game\.local\archive\history\legacy"
        policy = history_guard.HistoryPolicy(root, identity,
                 (history_guard.HistoryRoot(go_history, identity),
                  history_guard.HistoryRoot(mini_history, identity)), "b" * 64, (), "c" * 64,
                 ((r"F:\tmp\mini-game-archive\_workspace-archive-state\manifest.json",
                   mini_history + r"\manifest.json", "d" * 64),))
        document, _ = history_guard._policy(policy, state)
        self.assertEqual(len(document["historyRoots"]), 2)
        invalid = history_guard.HistoryPolicy(root, identity, policy.history_roots[:1], "b" * 64,
                                             (), "c" * 64, policy.relocation_mappings)
        with self.assertRaisesRegex(ValueError, "required_history_roots_or_proof_missing"):
            history_guard._policy(invalid, state)

    def test_offline_migration_preflight_never_authorizes(self):
        raw = encoded(manifest())
        old, new = r"F:\tmp\history\one.json", r"F:\project\.local\history\one.json"
        current_pin = history_evidence.digest_records([(new, raw)])
        original_pin = history_evidence.digest_records([(old, raw)])
        identity = (1, 2, "a" * 64)
        state = r"F:\project\.local\archive\state"
        policy = history_guard.HistoryPolicy(r"F:\project", identity,
                 (history_guard.HistoryRoot(r"F:\project\.local\history", identity),), current_pin, (),
                 original_pin, ((old, new, hashlib.sha256(raw).hexdigest()),))
        pin = history_migration.describe_policy(state, policy)["policyDigest"]
        result = history_migration.preflight(state, policy, pin, [(new, raw)])
        self.assertEqual(result["historyRecords"], 1)
        self.assertFalse(result["canExecute"] or result["lockDomainVerified"] or result["aclSuitabilityVerified"])
        with self.assertRaisesRegex(ValueError, "independent_policy_pin_mismatch"):
            history_migration.preflight(state, policy, "0" * 64, [(new, raw)])

    def test_bootstrap_confirmation_is_only_a_comparison(self):
        raw = encoded(manifest())
        old, new = r"F:\tmp\history\one.json", r"F:\project\.local\history\one.json"
        identity = (1, 2, "a" * 64)
        record_policy = {"file": "b" * 64, "directories": {"": "c" * 64, "issued": "d" * 64,
                                                               "consumed": "e" * 64, "events": "f" * 64}}
        state = r"F:\project\.local\archive\state"
        policy = history_guard.HistoryPolicy(r"F:\project", identity,
                 (history_guard.HistoryRoot(r"F:\project\.local\history", identity),),
                 history_evidence.digest_records([(new, raw)]), (), history_evidence.digest_records([(old, raw)]),
                 ((old, new, hashlib.sha256(raw).hexdigest()),), formal_engine._digest(record_policy))
        pin = history_migration.describe_policy(state, policy)["policyDigest"]
        result = history_bootstrap.proposal(state, policy, pin, record_policy, [(new, raw)])
        check = history_bootstrap.match_independent_confirmation(result, result["reviewDigest"])
        self.assertFalse(check["approvalConsumed"] or check["canExecute"] or result["canExecute"])
        with self.assertRaisesRegex(ValueError, "independent_confirmation_mismatch"):
            history_bootstrap.match_independent_confirmation(result, "0" * 64)
        record_policy["file"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "unbound_control_acl_policy"):
            history_bootstrap.proposal(state, policy, pin, record_policy, [(new, raw)])

    def test_guard_never_activates_from_unproven_input(self):
        with self.assertRaisesRegex(ValueError, "independent_history_policy_required"):
            history_guard.guard(r"F:\project\.local\archive\state", object())

    def test_guard_holds_lock_and_rejects_record_drift_and_alias_conflicts(self):
        root, state = r"f:\history", r"f:\project\.local\archive\state"
        path, identity = root + r"\one\manifest.json", (17, 88, "f" * 64)
        raw = encoded(manifest())
        pin = history_evidence.digest_records([(path, raw)])
        policy = history_guard.HistoryPolicy(r"F:\project", identity,
                    (history_guard.HistoryRoot(root, identity),), pin,
                    ((r"F:\old", r"F:\new"),))
        policy_document, policy_pin = history_guard._policy(policy, state)
        marker = {"schemaVersion": 1, "stateRoot": state, "status": "active", "policyDigest": policy_pin}
        anchor = {"schemaVersion": 1, "policyDigest": policy_pin,
                  "policy": json.loads(json.dumps(policy_document))}
        selected = independent_registry.Index(frozenset({("v", r"f:\other\file")}), frozenset(), frozenset())
        selection = history_guard.HistorySelection(selected, policy, policy_pin)
        class API:
            def inspect(self, _handle, directory):
                return (17, 88, 0, 0, 0, 0, "f" * 64)
        api = API()
        @contextmanager
        def lock(_path):
            yield
        @contextmanager
        def directory(_path):
            yield api, object(), ()
        @contextmanager
        def pinned(path_value, _limit):
            if path_value.endswith("history-active.json"):
                yield marker
            elif path_value.endswith("history-policy-anchor.json"):
                yield anchor
            else:
                yield manifest()
        class Registry:
            def __init__(self, *_args): pass
            def close(self): pass
            def check(self): pass
        with patch.object(history_guard, "existing_coordination_lock", lock), \
             patch.object(history_guard, "domain_lease", lock), \
             patch.object(history_guard, "pinned_directory_chain", directory), \
             patch.object(history_guard, "pinned_json", pinned), \
             patch.object(history_guard, "_manifests", return_value=[path]) as discover, \
             patch.object(history_guard, "HistoryRegistryGuard", Registry), \
             patch.object(history_guard.os.path, "lexists", return_value=False), \
             patch("builtins.open", side_effect=lambda *_args, **_kwargs: io.BytesIO(raw)):
            with history_guard.guard(state, selection) as instance:
                self.assertEqual(instance.binding()["policyDigest"], policy_pin)
                discover.return_value = []
                with self.assertRaisesRegex(ValueError, "history_records_changed"):
                    instance.check()
            discover.return_value = [path]
            conflicting = independent_registry.Index(frozenset({("v", r"f:\new\child")}), frozenset(), frozenset())
            with self.assertRaisesRegex(ValueError, "history_conflict"):
                with history_guard.guard(state, history_guard.HistorySelection(conflicting, policy, policy_pin)):
                    self.fail("alias must be protected")


if __name__ == "__main__":
    unittest.main()
