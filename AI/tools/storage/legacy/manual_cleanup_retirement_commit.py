"""Read-only registry baseline for a separately authorized registration.

These checks never write a binding, grant authority, or exempt any guard. The
caller retains the same operation lock through both checks and the intervening
registration. This coordinates cooperating writers, not arbitrary processes.
"""
from dataclasses import dataclass
import hashlib
import json
import re


@dataclass(frozen=True)
class RegistrationBaseline:
    core: object
    lock_token: object
    expected_name: str
    expected_bytes: bytes
    records: tuple


def _lock(core, token=None):
    if not core.operation_lock_held():
        raise ValueError('manual_cleanup_lock_required')
    current = core.operation_lock_token()
    if current is None or (token is not None and current is not token):
        raise ValueError('manual_cleanup_lock_changed')
    return current


def _records(core, token):
    _lock(core, token)
    before = core.physical_binding_names()
    if not isinstance(before, frozenset) or len(before) > 10000:
        raise ValueError('binding_inventory_invalid')
    result = []
    for name in sorted(before):
        if not isinstance(name, str) or not re.fullmatch(r'manual-cleanup-[0-9a-f]{64}\.json', name):
            raise ValueError('binding_name_invalid')
        path = core.VERIFY / name
        raw = core.read_control(str(path), list_directories=True)
        binding = core.load_binding(path, list_directories=True)
        try:
            decoded = json.loads(raw.decode('utf-8'))
        except (ValueError, UnicodeError) as exc:
            raise ValueError('binding_bytes_invalid') from exc
        if decoded != binding or core.read_control(str(path), list_directories=True) != raw:
            raise ValueError('binding_changed_during_inventory')
        result.append((name, len(raw), hashlib.sha256(raw).hexdigest()))
    if core.physical_binding_names() != before:
        raise ValueError('binding_inventory_changed')
    _lock(core, token)
    return tuple(result)


def capture_registration_baseline(core, expected_binding):
    """Capture old binding bytes and the exact proposed canonical new binding."""
    token = _lock(core)
    if (not isinstance(expected_binding, dict) or type(expected_binding.get('version')) is not int or
            expected_binding.get('version') != 1 or
            expected_binding.get('binding_sha256') != core.binding_digest(expected_binding)):
        raise ValueError('expected_binding_invalid')
    path = core.binding_filename(expected_binding.get('session'), expected_binding.get('batch'))
    name = path.name
    if (path.parent != core.VERIFY or not re.fullmatch(r'manual-cleanup-[0-9a-f]{64}\.json', name)):
        raise ValueError('expected_binding_name_invalid')
    expected_bytes = core.canonical(expected_binding) + b'\n'
    records = _records(core, token)
    if name in {row[0] for row in records}:
        raise ValueError('expected_binding_already_exists')
    return RegistrationBaseline(core, token, name, expected_bytes, records)


def verify_unique_registration(core, baseline):
    """Accept exactly one expected new binding and unchanged old binding bytes."""
    if not isinstance(baseline, RegistrationBaseline) or baseline.core is not core:
        raise ValueError('registration_baseline_invalid')
    _lock(core, baseline.lock_token)
    current = _records(core, baseline.lock_token)
    old = {name: (size, digest) for name, size, digest in baseline.records}
    now = {name: (size, digest) for name, size, digest in current}
    if set(now) != set(old) | {baseline.expected_name}:
        raise ValueError('binding_inventory_unexpected')
    if any(now[name] != record for name, record in old.items()):
        raise ValueError('existing_binding_changed')
    expected = (len(baseline.expected_bytes), hashlib.sha256(baseline.expected_bytes).hexdigest())
    if now[baseline.expected_name] != expected:
        raise ValueError('new_binding_bytes_mismatch')
    raw = core.read_control(str(core.VERIFY / baseline.expected_name), list_directories=True)
    if raw != baseline.expected_bytes or core.physical_binding_names() != frozenset(now):
        raise ValueError('new_binding_changed')
    _lock(core, baseline.lock_token)
    return {'status': 'unique_registration_matches', 'existing_count': len(old),
            'new_binding_name': baseline.expected_name, 'canExecute': False,
            'requires_continuing_lock': True}
