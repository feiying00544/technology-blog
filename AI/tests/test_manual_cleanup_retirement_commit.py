"""Synthetic, in-memory tests for registration baseline comparison."""
import hashlib
import json
from pathlib import Path, PureWindowsPath
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from AI.tools.storage.legacy import manual_cleanup_retirement_commit as module


class FakeCore:
    VERIFY = PureWindowsPath(r'f:\verify')

    def __init__(self):
        self.token = object()
        self.held = True
        self.files = {}
        self.fail_read = False

    def operation_lock_held(self): return self.held
    def operation_lock_token(self): return self.token if self.held else None
    def canonical(self, value):
        return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(',', ':')).encode()
    def binding_digest(self, binding):
        return hashlib.sha256(self.canonical({k: v for k, v in binding.items() if k != 'binding_sha256'})).hexdigest()
    def binding_filename(self, session, batch):
        digest = hashlib.sha256((session + '\0' + batch).encode()).hexdigest()
        return self.VERIFY / ('manual-cleanup-' + digest + '.json')
    def physical_binding_names(self): return frozenset(self.files)
    def read_control(self, path, list_directories=False):
        if self.fail_read: raise OSError('denied')
        return self.files[PureWindowsPath(path).name]
    def load_binding(self, path, list_directories=False):
        value = json.loads(self.files[path.name])
        if self.binding_filename(value['session'], value['batch']) != path or value['binding_sha256'] != self.binding_digest(value):
            raise ValueError('invalid_binding')
        return value
    def make(self, batch):
        value = {'version': 1, 'session': 's', 'batch': batch, 'value': batch}
        value['binding_sha256'] = self.binding_digest(value)
        return value
    def add(self, binding):
        self.files[self.binding_filename(binding['session'], binding['batch']).name] = self.canonical(binding) + b'\n'


class RegistryTests(unittest.TestCase):
    def setUp(self):
        self.core = FakeCore()
        self.old = self.core.make('old'); self.core.add(self.old)
        self.new = self.core.make('new')
        self.baseline = module.capture_registration_baseline(self.core, self.new)

    def check(self): return module.verify_unique_registration(self.core, self.baseline)

    def test_exact_addition_succeeds_without_authority(self):
        self.core.add(self.new)
        result = self.check()
        self.assertEqual(result['existing_count'], 1)
        self.assertFalse(result['canExecute'])

    def test_missing_or_extra_binding_is_rejected(self):
        with self.assertRaisesRegex(ValueError, 'binding_inventory_unexpected'): self.check()
        self.core.add(self.new); self.core.add(self.core.make('extra'))
        with self.assertRaisesRegex(ValueError, 'binding_inventory_unexpected'): self.check()

    def test_existing_binding_removed_or_changed_is_rejected(self):
        self.core.add(self.new)
        name = self.core.binding_filename('s', 'old').name
        raw = self.core.files.pop(name)
        with self.assertRaisesRegex(ValueError, 'binding_inventory_unexpected'): self.check()
        changed = dict(self.old); changed['value'] = 'changed'
        changed['binding_sha256'] = self.core.binding_digest(changed)
        self.core.files[name] = self.core.canonical(changed) + b'\n'
        with self.assertRaisesRegex(ValueError, 'existing_binding_changed'): self.check()
        self.core.files[name] = raw

    def test_new_binding_must_have_exact_expected_bytes(self):
        self.core.add(self.new)
        name = self.core.binding_filename('s', 'new').name
        self.core.files[name] = self.core.files[name].rstrip(b'\n')
        with self.assertRaisesRegex(ValueError, 'new_binding_bytes_mismatch'): self.check()

    def test_lock_token_and_read_error_fail_closed(self):
        self.core.add(self.new); self.core.token = object()
        with self.assertRaisesRegex(ValueError, 'manual_cleanup_lock_changed'): self.check()
        self.core.token = self.baseline.lock_token; self.core.fail_read = True
        with self.assertRaises(OSError): self.check()

    def test_existing_proposed_name_refuses_capture(self):
        self.core.add(self.new)
        with self.assertRaisesRegex(ValueError, 'expected_binding_already_exists'):
            module.capture_registration_baseline(self.core, self.new)

    def test_invalid_or_ambiguous_names_are_rejected(self):
        self.core.files['manual-cleanup-invalid.json'] = b'{}'
        with self.assertRaisesRegex(ValueError, 'binding_name_invalid'): self.check()


if __name__ == '__main__': unittest.main()
