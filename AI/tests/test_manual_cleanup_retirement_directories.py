"""Synthetic checks for read-only legacy directory closure evidence."""
import hashlib
import ntpath
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from AI.tools.storage.legacy import manual_cleanup_retirement_directories as module


class FakeGuard:
    def __init__(self, core):
        self.core = core
        self.held = {}

    def file(self, path, size, sha, candidate=False):
        raw = self.core.files[path]
        if len(raw) != size or hashlib.sha256(raw).hexdigest() != sha or not candidate:
            raise ValueError('control_changed')
        self.held[ntpath.normcase(path)] = sha
        self.core.locked.add(ntpath.normcase(path))

    def verify_file(self, path, sha):
        if self.held[path] != sha or hashlib.sha256(self.core.files[path]).hexdigest() != sha:
            raise ValueError('control_changed')

    def close(self):
        self.core.locked.difference_update(self.held)
        self.core.closed += 1


class FakeFlow:
    digest = 'a' * 64
    identity = 'b' * 64

    def batch_identity(self, binding):
        return self.identity

    def exact_control_paths(self, core, binding, digest):
        return {kind: 'f:\\verify\\' + kind for kind in ('plan', 'recovery', 'pin', 'receipt')}

    def verify_directory_result(self, core, platform, binding_path, binding, parsed):
        core.verified += 1
        return core.verify_result


class FakeCore:
    VERIFY = 'f:\\verify'

    def __init__(self):
        self.binding = {'binding_sha256': 'c' * 64, 'manifest_sha256': 'd' * 64,
                        'manifest_path': 'f:\\verify\\manifest', 'directories_sha256': None,
                        'directories_path': None, 'legacy_receipt': None,
                        'schema': 'manual-v1', 'count': 1}
        self.flow = FakeFlow()
        self.parsed = {'schema': 'manual-v1', 'rows': [{}]}
        self.files = {p: p.encode() for p in ('f:\\verify\\binding', 'f:\\verify\\manifest',
                      'f:\\verify\\filepin', 'f:\\verify\\filereceipt',
                      'f:\\verify\\plan', 'f:\\verify\\recovery',
                      'f:\\verify\\pin', 'f:\\verify\\receipt')}
        self.closed = 0
        self.locked = set()
        self.verified = 0
        self.verify_result = 0
        self.supplement = {}
        self.change_inventory = False
        self.inventories = 0

    def operation_lock_held(self): return True
    def load_binding(self, path): return self.binding
    def read_pin(self, binding): return binding['binding_sha256']
    def load_manifest(self, *args): return self.parsed, None, None
    def directory_services(self): return self, self.flow, object()
    def multi_control_inventory(self):
        self.inventories += 1
        plans = [self.flow.digest] if not self.change_inventory or self.inventories == 1 else []
        return {self.flow.identity}, {self.flow.identity: {'plan': plans, 'recovery': [self.flow.digest]}}
    def directory_pin_inventory(self, binding, cache): return [self.flow.digest]
    def control_pattern_names(self, directory, pattern): return {'receipt'}
    def supplement_control_names(self): return [], False, ['present']
    def supplement_adapter(self): return self
    def index_control_names(self, names): return {}
    def supplement_binding_control(self, *args): return self.supplement
    def receipt_path(self, path): return 'f:\\verify\\filereceipt'
    def pin_filename(self, binding): return 'f:\\verify\\filepin'
    def exists_checked(self, path): return path in self.files
    def read_control(self, path):
        path = ntpath.normcase(str(path))
        if path in self.locked: raise PermissionError('exclusive handle')
        return self.files[path]
    def valid_path(self, path): return str(path)
    def key(self, path): return ntpath.normcase(str(path))
    def Guard(self): return FakeGuard(self)


class ClosureTests(unittest.TestCase):
    def setUp(self):
        self.core = FakeCore()
        self.refs = mock.patch.object(module.retirement, 'keeper_references', return_value=['keeper'])
        self.roots = mock.patch.object(module.retirement, 'binding_root_references', return_value=['root'])
        self.refs.start()
        self.roots.start()
        self.addCleanup(self.refs.stop)
        self.addCleanup(self.roots.stop)

    def verify(self):
        return module.verify_completed_source(self.core, 'f:\\verify\\binding')

    def test_v1_closure_calls_verifier_and_binds_every_control(self):
        result = self.verify()
        self.assertEqual(self.core.verified, 1)
        self.assertEqual(result['directory_closure']['plan_sha256'], self.core.flow.digest)
        self.assertEqual(len(result['directory_closure']['controls']), 8)
        self.assertEqual(self.core.closed, 8)
        self.assertEqual(result['references'], ['keeper'])

    def test_unknown_or_present_supplement_fails_closed(self):
        for value in ({'unknown': True}, {'plan': ['a' * 64]}):
            with self.subTest(value=value):
                self.core.supplement = value
                with self.assertRaises(ValueError): self.verify()
                self.assertEqual(self.core.verified, 0)

    def test_v1_inventory_drift_fails_and_closes_handles(self):
        self.core.change_inventory = True
        with self.assertRaisesRegex(ValueError, 'directory_control_inventory_changed'): self.verify()
        self.assertEqual(self.core.closed, 8)

    def test_failed_directory_verification_rejects_closure(self):
        self.core.verify_result = 1
        with self.assertRaisesRegex(ValueError, 'directory_result_not_verified'): self.verify()
        self.assertEqual(self.core.closed, 0)

    def test_incomplete_v1_controls_fail_before_verification(self):
        self.core.directory_pin_inventory = lambda *args: []
        with self.assertRaisesRegex(ValueError, 'directory_controls_incomplete_or_ambiguous'): self.verify()
        self.assertEqual(self.core.verified, 0)


if __name__ == '__main__':
    unittest.main()
