"""Synthetic lock and cleanup checks for the combined read-only lease."""
import hashlib
import json
import sys
import unittest
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from AI.tools.storage.legacy import manual_cleanup_retirement_combined as subject


class Protection:
    names = frozenset()
    bytes = {}
    def validate_records(self, records): assert records == []
    def recheck(self): pass
    def close(self, *, verify): pass


class FormalLease(dict):
    def __init__(self): super().__init__(canExecute=False); self.checks = 0
    def recheck(self): self.checks += 1


class FixedLease(dict):
    def recheck(self): pass


class CombinedLeaseTest(unittest.TestCase):
    def setUp(self):
        self.token = object()
        self.core = SimpleNamespace(operation_lock_held=lambda: True, operation_lock_token=lambda: self.token,
            directory_services=lambda: (None, SimpleNamespace(GroupProtectionIndex=lambda _: Protection()), None),
            list_bindings=lambda: [], physical_binding_names=lambda: frozenset(), parse_manifest=lambda _: {})
        self.formal, self.events = FormalLease(), []
        self.decision, self.csv = b"decision", b"csv"
        self.digest = hashlib.sha256(self.decision).hexdigest()
        self.fixed = FixedLease(decision_bytes=self.decision, decision_sha256=self.digest, manifest_bytes=self.csv,
                                manifest_sha256=hashlib.sha256(self.csv).hexdigest(),
                                manifest_path=r"f:\fixed\manual-v1.csv")
        @contextmanager
        def fixed(_core):
            self.events.append("fixed-enter")
            try: yield self.fixed
            finally: self.events.append("fixed-exit")
        @contextmanager
        def guard(*_args):
            self.events.append("guard-enter")
            try: yield object()
            finally: self.events.append("guard-exit")
        @contextmanager
        def formal(*_args):
            self.events.append("formal-enter")
            try: yield self.formal
            finally: self.events.append("formal-exit")
        self.disposition = SimpleNamespace(core=self.core, PROJECT=Path("F:/project"),
            history_pin=lambda: "a" * 64, load_history=lambda *_: object(), history_guard=guard,
            HistorySelection=lambda *x: x)
        api = SimpleNamespace(k=SimpleNamespace(SetFilePointerEx=MagicMock()))
        for item in (patch.object(subject.retirement, "check_manual_v1_draft"),
                     patch.object(subject.retirement, "read_decision_bytes", return_value={"targets": []}),
                     patch.object(subject.retirement, "hold_fixed_retirement_controls", fixed),
                     patch.object(subject, "_old_review", return_value=({"targets_checked": 0}, [])),
                     patch.object(subject, "hold_reviewed_history_references", formal),
                     patch.object(subject, "WindowsHandles", return_value=api)):
            item.start(); self.addCleanup(item.stop)

    def test_lease_checks_both_domains_and_cannot_be_reused(self):
        with subject.hold_review(self.disposition, self.decision, self.digest, self.csv, {}) as lease:
            self.assertFalse(lease["canExecute"])
            lease.recheck()
            self.assertNotIn("fixed-exit", self.events)
        self.assertGreaterEqual(self.formal.checks, 3)
        with self.assertRaisesRegex(ValueError, "retirement_review_not_held"):
            lease.recheck()
        self.assertEqual(self.events[-3:], ["formal-exit", "guard-exit", "fixed-exit"])

    def test_active_lease_is_bound_to_current_thread_and_scope(self):
        import threading
        with subject.hold_review(self.disposition, self.decision, self.digest, self.csv, {}) as lease:
            subject.require_active_lease(lease)
            errors = []
            def other_thread():
                try:
                    subject.require_active_lease(lease)
                except ValueError as exc:
                    errors.append(str(exc))
            thread = threading.Thread(target=other_thread)
            thread.start()
            thread.join()
            self.assertEqual(errors, ["retirement_review_not_held"])
            with self.assertRaisesRegex(ValueError, "retirement_review_not_held"):
                subject.require_active_lease(object())
        with self.assertRaisesRegex(ValueError, "retirement_review_not_held"):
            subject.require_active_lease(lease)

    def test_fixed_bytes_mismatch_stops_before_formal_guard(self):
        self.fixed["manifest_bytes"] = b"different"
        with self.assertRaisesRegex(ValueError, "fixed_retirement_controls_mismatch"):
            with subject.hold_review(self.disposition, self.decision, self.digest, self.csv, {}):
                self.fail("drift was admitted")
        self.assertNotIn("guard-enter", self.events)
        self.assertEqual(self.events, ["fixed-enter", "fixed-exit"])

    def test_lost_manual_lock_fails_and_releases(self):
        with self.assertRaisesRegex(ValueError, "manual_cleanup_lock_changed"):
            with subject.hold_review(self.disposition, self.decision, self.digest, self.csv, {}) as lease:
                self.core.operation_lock_token = lambda: object()
                lease.recheck()
        self.assertIn("fixed-exit", self.events)

    def test_only_the_exact_prepared_binding_can_be_added(self):
        path = r"f:\archive\a.exe"
        target = {"path": path, "volume": 17, "file_id": 42, "size": 3}
        name = "manual-cleanup-" + "a" * 64 + ".json"
        names = [frozenset()]
        self.core.physical_binding_names = lambda: names[0]
        self.core.VERIFY = Path("F:/verify")
        self.core.key = lambda value: str(value).replace("/", "\\").lower()
        self.core.valid_path = lambda value: value
        self.core.canonical = lambda value: json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
        self.core.binding_digest = lambda value: hashlib.sha256(self.core.canonical({k:v for k,v in value.items() if k != "binding_sha256"})).hexdigest()
        self.core.binding_filename = lambda *_: self.core.VERIFY / name
        self.fixed["manifest_path"] = self.core.key(self.disposition.PROJECT / ".local" / "preserved" / "manual-retirement" / "manual-v1.csv")
        binding = {"version": 1, "session": "s", "batch": "b", "schema": "manual-v1", "count": 1,
            "manifest_path": self.fixed["manifest_path"], "manifest_sha256": hashlib.sha256(self.csv).hexdigest(),
            "candidate_paths": [path], "candidate_roots": [r"f:\archive"], "keeper_paths": [],
            "snapshot": {"files": {path: [17, 42, 3]}}}
        binding["binding_sha256"] = self.core.binding_digest(binding)
        self.core.Guard = lambda: SimpleNamespace(close=lambda: None)
        self.core.snapshot = lambda *_args, **_kwargs: (binding["snapshot"], [])
        raw = self.core.canonical(binding) + b"\n"
        baseline = subject.registration.RegistrationBaseline(self.core, self.token, name, raw, ())
        api = SimpleNamespace(k=SimpleNamespace(SetFilePointerEx=MagicMock(return_value=True)),
                              open_index_readonly=lambda _: "handle", close=lambda _: None,
                              inspect=lambda *_args, **_kwargs: (1, 2, len(raw), 0, 0, 0, "x"))
        @contextmanager
        def chain(_path): yield
        with patch.object(subject.retirement, "read_decision_bytes", return_value={"targets": [target]}), \
             patch.object(subject, "WindowsHandles", return_value=api), \
             patch.object(subject, "pinned_directory_chain", chain), \
             patch.object(subject, "_hash_handle", return_value=hashlib.sha256(raw).hexdigest()):
            with subject.hold_review(self.disposition, self.decision, self.digest, self.csv, {}) as lease:
                self.core.snapshot = lambda *_args, **_kwargs: ({**binding["snapshot"], "root_files": {"unexpected": []}}, [])
                with self.assertRaisesRegex(ValueError, "registration_snapshot_mismatch"):
                    lease.prepare_registration(baseline)
                self.core.snapshot = lambda *_args, **_kwargs: (binding["snapshot"], [])
                lease.prepare_registration(baseline)
                names[0] = frozenset([name])
                lease.verify_unique_added()
                lease.recheck()

    def test_only_independently_pinned_ready_self_is_eligible(self):
        target = {"path": r"f:\archive\a.exe", "volume": 17, "file_id": 42, "size": 3}
        name = "manual-cleanup-" + "a" * 64 + ".json"
        self.core.VERIFY = Path("F:/verify")
        self.core.key = lambda value: str(value).replace("/", "\\").lower()
        self.core.valid_path = lambda value: value
        self.core.canonical = lambda value: json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
        self.core.binding_digest = lambda value: hashlib.sha256(self.core.canonical({k:v for k,v in value.items() if k != "binding_sha256"})).hexdigest()
        self.core.binding_filename = lambda *_: self.core.VERIFY / name
        self.fixed["manifest_path"] = self.core.key(self.disposition.PROJECT / ".local" / "preserved" / "manual-retirement" / "manual-v1.csv")
        binding = {"version": 1, "session": "s", "batch": "b", "schema": "manual-v1", "count": 1,
            "manifest_path": self.fixed["manifest_path"], "manifest_sha256": hashlib.sha256(self.csv).hexdigest(),
            "candidate_paths": [target["path"]], "candidate_roots": [r"f:\archive"], "keeper_paths": [],
            "snapshot": {"files": {target["path"]: [17, 42, 3]}}}
        binding["binding_sha256"] = self.core.binding_digest(binding)
        path = self.core.VERIFY / name
        pin = r"f:\fixed\binding-pin.json"
        raw_binding = self.core.canonical(binding) + b"\n"
        contents = {self.core.key(path): raw_binding, self.fixed["manifest_path"]: self.csv, pin: b"pin"}
        self.core.list_bindings = lambda: [(path, binding)]
        self.core.physical_binding_names = lambda: frozenset([name])
        self.core.load_binding = lambda _: binding
        self.core.receipt_exists = lambda *_: False
        self.core.pin_filename = lambda _: pin
        self.core.read_pin = lambda _: binding["binding_sha256"]
        self.core.read_control = lambda p, **_kw: contents[self.core.key(p)]
        self.core.Guard = lambda: SimpleNamespace(close=lambda: None)
        self.core.snapshot = lambda *_args, **_kwargs: (binding["snapshot"], [])
        class P(Protection):
            names = frozenset([name])
            bytes = {str(path): hashlib.sha256(raw_binding).digest()}
            def validate_records(self, records): assert records == [(path, binding)]
        self.core.directory_services = lambda: (None, SimpleNamespace(GroupProtectionIndex=lambda _: P()), None)
        api = SimpleNamespace(k=SimpleNamespace(SetFilePointerEx=MagicMock(return_value=True)),
            open_index_readonly=lambda p: p, close=lambda _: None,
            inspect=lambda p, **_kw: (1, 2, len(contents[p]), 0, 0, 0, "x"))
        @contextmanager
        def chain(_path): yield
        self_selection = subject.ReviewedSelf("s", "b", binding["binding_sha256"], "execute")
        no_dirs = {"directory_controls": "absent"}
        with patch.object(subject.retirement, "read_decision_bytes", return_value={"targets": [target]}), \
             patch.object(subject.retirement, "verify_no_directory_obligations", return_value=no_dirs), \
             patch.object(subject, "WindowsHandles", return_value=api), \
             patch.object(subject, "pinned_directory_chain", chain), \
             patch.object(subject, "_hash_handle", side_effect=lambda _api, handle: hashlib.sha256(contents[handle]).hexdigest()):
            with subject.hold_review(self.disposition, self.decision, self.digest, self.csv, {}, reviewed_self=self_selection) as lease:
                lease.require_execution_binding(binding, self.decision, self.digest)
                with self.assertRaisesRegex(ValueError, "fixed_retirement_controls_mismatch"):
                    lease.require_execution_binding(binding, b"changed", self.digest)
                self.core.receipt_exists = lambda *_: True
                with self.assertRaisesRegex(ValueError, "reviewed_self_not_ready"):
                    lease.require_execution_binding(binding, self.decision, self.digest)
            self.core.receipt_exists = lambda *_: False
            present = [False]
            self.core.exists_checked = lambda _path: present[0]
            self.core.pin_contents = lambda _binding, digest: {"binding_sha256": digest}
            seal_self = subject.ReviewedSelf("s", "b", binding["binding_sha256"], "seal")
            with subject.hold_review(self.disposition, self.decision, self.digest, self.csv, {}, reviewed_self=seal_self) as lease:
                with self.assertRaisesRegex(ValueError, "reviewed_self_binding_mismatch"):
                    lease.verify_sealed()
                lease.require_seal_binding(binding, binding["binding_sha256"])
                contents[pin] = self.core.canonical(self.core.pin_contents(binding, binding["binding_sha256"])) + b"\n"
                present[0] = True
                with self.assertRaisesRegex(ValueError, "reviewed_self_pin_unverified"):
                    lease.recheck()
                lease.verify_sealed()
                lease.recheck()


if __name__ == "__main__": unittest.main()
