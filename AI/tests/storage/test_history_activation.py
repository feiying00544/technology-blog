"""Synthetic activation ordering and refusal checks; no native writes."""
from contextlib import contextmanager, nullcontext
from pathlib import Path
import sys
import time
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from AI.tools.storage import history_activation as subject

ACL = "a" * 64
IDENTITY = (1, 2, ACL)
DEST = subject._NEW_MINI + r"\reviewed"
PLAN_PIN, POLICY_PIN = "b" * 64, "c" * 64


class Provider(subject.ActivationProvider):
    def __init__(self):
        self.events = []
        self.failure = None
        self.native = Mock()
        self.native.pins = {subject._KEEP_GO: IDENTITY, DEST: IDENTITY}
    def project_guard(self): return nullcontext()
    def check(self, phase):
        self.events.append("check_" + phase)
        if self.failure == "check_" + phase: raise ValueError("synthetic_check")
    def state_identity(self): return IDENTITY
    def inventories(self):
        self.events.append("inventory")
        return [("original", b"data")], {}, [("current", b"data")]
    def check_conflicts(self, records):
        self.events.append("conflicts")
        if self.failure == "conflicts": raise ValueError("synthetic_conflict")
    def hold_records(self, original, identities, current):
        self.events.append("hold_records")
        return nullcontext()
    def verify_inputs(self, claim, approval):
        self.events.append("verify")
        return {"anchor": 1}, {"marker": 1}
    def consume(self, claim):
        self.events.append("consume")
        if self.failure == "consume": raise ValueError("synthetic_consume")
    def publish_anchor(self, claim):
        self.events.append("anchor")
        if self.failure == "anchor": raise ValueError("synthetic_anchor")
    def publish_marker(self, claim):
        self.events.append("marker")
        if self.failure == "marker": raise ValueError("synthetic_marker")


class ActivationTest(unittest.TestCase):
    def test_native_guard_acquires_all_history_locks_in_order_and_releases_on_busy(self):
        provider = object.__new__(subject.WindowsActivationProvider)
        provider.stack = None
        provider.used = False
        provider.native = Mock()
        provider.destination = DEST
        provider.check = Mock()
        events = []

        @contextmanager
        def lock(root):
            events.append(("acquire", root))
            if root == subject._OLD_MINI:
                raise ValueError("coordination_unavailable")
            try:
                yield
            finally:
                events.append(("release", root))

        with patch.object(subject, "existing_coordination_lock", side_effect=lock):
            with self.assertRaisesRegex(ValueError, "coordination_unavailable"):
                with provider.project_guard():
                    self.fail("busy history lock must prevent activation")
        self.assertEqual(events, [("acquire", subject._STATE), ("acquire", subject._KEEP_GO),
                                  ("acquire", subject._OLD_MINI), ("release", subject._KEEP_GO),
                                  ("release", subject._STATE)])
        provider.native._pin.assert_not_called()
        provider.check.assert_not_called()
        self.assertIsNone(provider.stack)
        self.assertIsNone(provider.native.stack)

    def test_native_check_pins_ancestors_and_still_strictly_checks_leaf(self):
        native = object.__new__(subject.WindowsActivationProvider)
        native.stack = object()
        native.native = Mock()
        api = Mock()
        api.inspect.return_value = (1, 2, 0, 16, 0, 0, ACL)
        root, leaf = "f:\\", r"f:\leaf"
        native.native.held = {leaf: (api, 2, ((1, None), (2, None)), (root, leaf))}
        native.native.pins = {root: IDENTITY, leaf: IDENTITY}
        with patch.object(subject, "ancestor_identity", return_value=IDENTITY), \
             patch.object(subject, "path_is_absent", return_value=True):
            native.check("initial")
            api.inspect.assert_called_once_with(2, directory=True)
            api.inspect.side_effect = ValueError("explicit DACL entry is unsupported")
            with self.assertRaisesRegex(ValueError, "explicit DACL"):
                native.check("initial")

    def setUp(self):
        self.provider = Provider()
        self.plan = {"claim": {"originalDigest": "d" * 64, "destinationRoot": DEST, "copies": 32,
                     "records": [{"original": "o", "current": "n", "sha256": "e" * 64}]},
                     "reviewDigest": PLAN_PIN}
        self.claim = {"kind": "history-activation-approval-v1", "planDigest": PLAN_PIN,
                      "policyDigest": POLICY_PIN, "stateIdentity": list(IDENTITY),
                      "anchorSha256": "f" * 64, "markerSha256": "0" * 64,
                      "copyNonce": "1" * 32, "nonce": "2" * 32, "expires": int(time.time()) + 600}
        self.doc = {"projectRoot": r"f:\code\go-tool", "historyRoots": [(subject._KEEP_GO, IDENTITY), (DEST, IDENTITY)],
                    "stateIdentity": IDENTITY, "relocationMappings": [("o", "n", "e" * 64)]}
        self.proof = {"historyConflictingRecords": 0, "anchorProposal": {"anchor": 1}, "markerProposal": {"marker": 1}}

    def run_activation(self):
        with patch.object(subject, "domain_lease", return_value=nullcontext()), \
             patch.object(subject, "relocation_plan", return_value=self.plan), \
             patch.object(subject, "verify_plan_readback"), \
             patch.object(subject, "_policy", return_value=(self.doc, POLICY_PIN)), \
             patch.object(subject, "preflight", return_value=self.proof), \
             patch.object(subject, "proposal"):
            return subject.activate(self.plan, PLAN_PIN, object(), POLICY_PIN, {}, self.claim, {}, self.provider)

    def test_publication_is_last_after_consume_anchor_and_second_readback(self):
        self.assertEqual(self.run_activation()["status"], "active_readback_matched")
        events = self.provider.events
        self.assertLess(events.index("consume"), events.index("anchor"))
        self.assertLess(events.index("anchor"), events.index("marker"))
        self.assertEqual(events.count("inventory"), 2)
        self.assertEqual(events.count("conflicts"), 2)
        self.assertEqual(events[-1], "check_active")

    def test_copy_nonce_reuse_expiry_and_missing_provider_refuse(self):
        with self.assertRaisesRegex(ValueError, "trusted_activation_provider_required"):
            subject.activate({}, PLAN_PIN, object(), POLICY_PIN, {}, {}, {})
        for change in ("nonce", "expires"):
            self.setUp()
            self.claim[change] = self.claim["copyNonce"] if change == "nonce" else 0
            with self.assertRaisesRegex(ValueError, "invalid_activation_approval_claim"):
                self.run_activation()
            self.assertFalse(self.provider.events)

    def test_drift_conflict_or_formal_root_mismatch_prevents_consumption(self):
        for change in ("root", "conflict", "mapping"):
            self.setUp()
            if change == "root": self.doc["historyRoots"][1] = (subject._OLD_MINI, IDENTITY)
            if change == "conflict": self.proof["historyConflictingRecords"] = 1
            if change == "mapping": self.doc["relocationMappings"] = []
            with self.subTest(change=change), self.assertRaises(ValueError): self.run_activation()
            self.assertNotIn("consume", self.provider.events)

    def test_failure_before_marker_never_publishes_and_marker_failure_is_uncertain(self):
        for stage in ("consume", "anchor", "check_anchor", "marker", "check_active"):
            self.setUp()
            self.provider.failure = stage
            with self.subTest(stage=stage), self.assertRaises(subject.ActivationUnconfirmed) as captured:
                self.run_activation()
            if stage not in ("marker", "check_active"):
                self.assertNotIn("marker", self.provider.events)
            if stage == "marker": self.assertEqual(captured.exception.stage, "marker")
            if stage == "check_active": self.assertEqual(captured.exception.stage, "active_readback")

    def test_guard_exit_failure_after_consumption_is_unconfirmed(self):
        @contextmanager
        def failed_exit():
            yield
            raise OSError("unlock failed")

        self.provider.project_guard = failed_exit
        with self.assertRaises(subject.ActivationUnconfirmed) as captured:
            self.run_activation()
        self.assertEqual(captured.exception.stage, "guard_exit")
        self.assertIsInstance(captured.exception.__cause__, OSError)
        self.assertIn("marker", self.provider.events)

    def test_native_requires_independent_preissued_pins(self):
        with self.assertRaisesRegex(ValueError, "independent_activation_pin_required"):
            subject.WindowsActivationProvider(destination=DEST, directory_pins={}, current_pins={}, input_pins={}, acl_policy={}, budget={})

    def test_native_requires_distinct_preissued_receipt_and_exact_staged_pins(self):
        def pin(digest):
            return {"bytes": 4, "sha256": digest, "identity": IDENTITY}
        pins = {"approval": pin("a" * 64), "copyReceipt": pin("b" * 64),
                "anchor": pin("c" * 64), "marker": pin("d" * 64)}
        p = subject.WindowsActivationProvider(destination=DEST,
                directory_pins={subject._STATE: IDENTITY}, current_pins={DEST + r"\manifest.json": IDENTITY}, input_pins=pins,
                acl_policy={"anchor": ACL, "marker": ACL, "consumed": ACL},
                budget={"max_records": 100, "max_bytes": 10000})
        claim = dict(self.claim, anchorSha256="c" * 64, markerSha256="d" * 64)
        receipt = {"kind": "history-copy-approval-v1", "nonce": claim["copyNonce"],
                   "planDigest": PLAN_PIN, "stateIdentity": claim["stateIdentity"], "expires": 1}
        values = [claim, receipt, {"anchor": 1}, {"marker": 1}]
        with patch.object(p, "_read", side_effect=values):
            self.assertEqual(p.verify_inputs(claim, {"sha256": "a" * 64}), ({"anchor": 1}, {"marker": 1}))
        receipt["nonce"] = "3" * 32
        with patch.object(p, "_read", side_effect=[claim, receipt, {}, {}]):
            with self.assertRaisesRegex(ValueError, "activation_evidence_mismatch"):
                p.verify_inputs(claim, {"sha256": "a" * 64})
        self.assertIsNone(p.approved)

    def test_native_conflict_checks_close_guards_on_failure(self):
        p = object.__new__(subject.WindowsActivationProvider)
        guard = Mock()
        guard.check.side_effect = ValueError("registry_conflict")
        with patch.object(subject.formal_review, "decode_json", return_value={}), \
             patch.object(subject, "index_manifest", return_value=object()), \
             patch.object(subject, "HistoryRegistryGuard", return_value=guard):
            with self.assertRaisesRegex(ValueError, "registry_conflict"):
                p.check_conflicts([("synthetic", b"{}")])
        guard.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
