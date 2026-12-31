"""Read-only, lock-bound evidence collection after a completed retirement.

The entry point does not execute, resume, or authorize a retirement.  It
rebuilds the old closure evidence from the original pinned controls because
the retired keepers are deliberately no longer available to the old verifier.
"""
from contextlib import ExitStack
import hashlib
import json
import ntpath
import os
from pathlib import Path

from . import manual_cleanup_retirement as retirement
from . import manual_cleanup_retirement_directories as directories
from .manual_cleanup_retirement_combined import _binding_matches
from .manual_cleanup_retirement_mixed_postverify import review_mixed_after_exit
from .manual_cleanup_retirement_postverify import _canonical, _receipt, _rows
from ..independent_registry import Index
from ..independent_windows import pinned_directory_chain
from ..ordinary_windows import WindowsHandles


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _old_source(core, binding_path, expected_digest):
    """Reconstruct the exact independently reviewed closure, not its status."""
    binding = core.load_binding(binding_path)
    if core.read_pin(binding) != binding['binding_sha256']:
        raise ValueError('legacy_binding_pin_mismatch')
    parsed, directory_path, directory_sha = core.load_manifest(
        binding['manifest_path'], binding['manifest_sha256'], binding['directories_sha256'])
    if (parsed['schema'] != binding['schema'] or len(parsed['rows']) != binding['count'] or
            directory_path != binding['directories_path'] or directory_sha != binding['directories_sha256']):
        raise ValueError('legacy_manifest_binding_mismatch')
    if binding.get('legacy_script') and core.legacy_gate(
            binding['manifest_path'], binding['manifest_sha256']) != (
                binding['legacy_script'], binding['legacy_script_sha256'], binding['legacy_receipt']):
        raise ValueError('legacy_script_gate_changed')
    manifest = core.read_control(binding['manifest_path'], binding['manifest_sha256'])
    candidates = [str(core.receipt_path(binding_path)), binding.get('legacy_receipt')]
    candidates = [p for p in candidates if p and core.exists_checked(p)]
    if not candidates or len({core.key(core.valid_path(p)) for p in candidates}) != len(candidates):
        raise ValueError('legacy_receipt_not_complete')
    receipts = {core.key(core.valid_path(p)): core.read_control(p) for p in candidates}
    for raw in receipts.values():
        _receipt(raw, binding, _rows(manifest))
    if len(set(receipts.values())) != 1:
        raise ValueError('legacy_receipt_copies_differ')
    evidence = {
        'binding_path': core.key(core.valid_path(str(binding_path))),
        'binding_sha256': binding['binding_sha256'], 'manifest_sha256': binding['manifest_sha256'],
        'receipts': [{'path': core.key(core.valid_path(p)), 'sha256': _sha(receipts[core.key(core.valid_path(p))])}
                     for p in candidates],
        'references': retirement.keeper_references(core, binding_path, binding, parsed),
        'roots': retirement.binding_root_references(core, binding_path, binding),
    }
    _, flow, _ = core.directory_services()
    inventory = directories._inventory(core, flow, binding)
    v1 = inventory[0]
    controls = [str(binding_path), binding['manifest_path'], str(core.pin_filename(binding)), *candidates]
    controls += [binding[k] for k in ('directories_path', 'legacy_script') if binding.get(k)]
    if not any(v1.values()):
        absence = retirement.verify_no_directory_obligations(core, binding)
    else:
        if any(len(v1[k]) != 1 for k in v1):
            raise ValueError('directory_controls_incomplete_or_ambiguous')
        digest = v1['plan'][0]
        if v1['recovery'] != [digest] or v1['pin'] != [digest]:
            raise ValueError('directory_control_digest_mismatch')
        plan, paths = flow.load_exact_plan(core, binding, digest)
        flow.read_directory_pin(core, binding, digest)
        if v1['receipt'] != [ntpath.basename(str(paths['receipt'])).casefold()]:
            raise ValueError('directory_receipt_inventory_mismatch')
        flow.parse_directory_receipt(core.read_control(str(paths['receipt'])), digest,
                                     plan['platform_plan']['items'], core.key)
        if plan['platform_plan']['mode'] == 'completed' and plan['file_receipt_sha256'] != _sha(receipts[core.key(core.valid_path(candidates[0]))]):
            raise ValueError('file_receipt_changed')
        controls += [str(paths[k]) for k in ('plan', 'recovery', 'pin', 'receipt')]
        if len({core.key(core.valid_path(p)) for p in controls}) != len(controls):
            raise ValueError('duplicate_closure_control')
        evidence['directory_closure'] = {
            'version': 1, 'mode': 'v1', 'plan_sha256': digest,
            'controls': sorted(({'path': core.key(core.valid_path(p)),
                                 'sha256': _sha(core.read_control(p))} for p in controls),
                               key=lambda x: x['path'])}
        absence = None
    raw = _canonical(evidence)
    if _sha(raw) != expected_digest or directories._inventory(core, flow, binding) != inventory:
        raise ValueError('legacy_closure_digest_or_inventory_changed')
    source = {'binding': binding, 'binding_pin': binding['binding_sha256'], 'manifest': manifest,
              'receipts': receipts, 'closure_bytes': raw, 'closure_pin': expected_digest,
              'directory_absence_proof': absence}
    return source, controls, inventory


def _source_paths(targets, keepers, roots):
    needed = {}
    for target in targets:
        path = target['path']; parent = ntpath.dirname(path)
        for ref in keepers:
            if ref['keeper_path'] == path or (ref['volume'], ref['file_id']) == (target['volume'], target['file_id']):
                needed.setdefault(ref['binding_path'], set())
        for ref in roots:
            root = ref['root_path']
            if root == parent or root.startswith(parent + '\\') or parent.startswith(root + '\\'):
                needed.setdefault(ref['binding_path'], set())
        for ref in target['legacy_refs']:
            needed.setdefault(ref['binding_path'], set()).add(ref['source_evidence_sha256'])
    if any(len(digests) != 1 for digests in needed.values()):
        raise ValueError('legacy_source_not_independently_pinned')
    return {path: next(iter(digests)) for path, digests in needed.items()}


def _observations(core, targets, sources, stack):
    missing = {t['path'] for t in targets}
    remaining = {}
    for source in sources:
        closure = json.loads(source['closure_bytes'].decode('utf-8'))
        missing.update(core.key(core.valid_path(row['archive_path'])) for row in _rows(source['manifest']))
        for ref in closure['references']:
            if ref['keeper_path'] in {t['path'] for t in targets}:
                continue
            value = (ref['volume'], ref['file_id'], ref['size'], ref['sha256'])
            if ref['keeper_path'] in remaining and remaining[ref['keeper_path']] != value:
                raise ValueError('remaining_keeper_evidence_conflict')
            remaining[ref['keeper_path']] = value
    if missing & set(remaining):
        raise ValueError('observation_role_conflict')
    held_dirs = set()
    def check_missing():
        for path in sorted(missing):
            parent = ntpath.dirname(path)
            while not core.exists_checked(parent):
                previous, parent = parent, ntpath.dirname(parent)
                if previous == parent:
                    raise ValueError('missing_path_parent_unknown')
            if parent not in held_dirs:
                stack.enter_context(pinned_directory_chain(parent)); held_dirs.add(parent)
            if core.exists_checked(path):
                raise ValueError('expected_missing_not_verified')
    check_missing()
    observations = {path: {'state': 'missing'} for path in missing}
    guards = []
    for path, (volume, file_id, size, digest) in sorted(remaining.items()):
        guard = core.Guard(); stack.callback(guard.close)
        guard.file(path, size, digest, candidate=True)
        if guard.files[path][1][:3] != (volume, file_id, size):
            raise ValueError('remaining_keeper_identity_changed')
        guards.append((guard, path, digest))
        observations[path] = {'state': 'file', 'volume': volume, 'file_id': file_id,
                              'size': size, 'sha256': digest}
    def recheck():
        check_missing()
        for guard, path, digest in guards:
            guard.verify_file(path, digest)
    return observations, recheck


def review_completed_fixed(disposition, session, batch):
    """Read a completed fixed batch under both domains; never mutate it.

    Missing observations are point-in-time facts.  Parent directories and
    surviving keepers are held through the final check; an uncooperative writer
    that ignores the operation mutex is not excluded from creating a path.
    """
    from ..history_exit_review import hold_reviewed_history_postverify

    core = disposition.core
    with core.operation_lock():
        token = core.operation_lock_token()
        if token is None:
            raise ValueError('manual_cleanup_lock_required')
        with retirement.hold_fixed_retirement_controls(core) as fixed:
            controls = dict(fixed)
            fixed.recheck()
        decision = retirement.read_decision_bytes(controls['decision_bytes'], controls['decision_sha256'])
        targets = decision['targets']
        inventories = retirement.read_fixed_history_inventories(core, controls['decision_bytes'], controls['decision_sha256'])
        path = core.binding_filename(session, batch)
        binding = core.load_binding(path)
        if (not _binding_matches(core, binding, targets, controls['manifest_bytes'], controls['manifest_path']) or
                core.read_pin(binding) != binding['binding_sha256'] or binding.get('legacy_receipt')):
            raise ValueError('retirement_binding_or_pin_mismatch')
        receipt_path = str(core.receipt_path(path))
        receipt = core.read_control(receipt_path)
        _receipt(receipt, binding, _rows(controls['manifest_bytes']))
        own_directories = retirement.verify_no_directory_obligations(core, binding)
        own_path = core.key(core.valid_path(str(path)))
        _, flow, _ = core.directory_services()
        protection = flow.GroupProtectionIndex(core)
        try:
            records = core.list_bindings()
            protection.validate_records(records)
            if sum(core.key(core.valid_path(str(p))) == own_path and b == binding for p, b in records) != 1:
                raise ValueError('retirement_binding_registry_mismatch')
            keepers = [x for x in retirement.registry_keeper_references(core) if x['binding_path'] != own_path]
            roots = [x for x in retirement.registry_root_references(core) if x['binding_path'] != own_path]
            selected = _source_paths(targets, keepers, roots)
            sources, source_paths, source_inventories = [], [], []
            for source_path, digest in sorted(selected.items()):
                source, paths, inventory = _old_source(core, Path(source_path), digest)
                sources.append(source); source_paths.extend(paths)
                source_inventories.append((source['binding'], inventory))
            names = core.physical_binding_names()
            protection.recheck()
            if names != protection.names:
                raise ValueError('legacy_registry_changed')
            expected = {}
            def collect(p, wanted=None):
                p = core.key(core.valid_path(str(p)))
                raw = core.read_control(p, list_directories=True)
                if wanted is not None and _sha(raw) != wanted:
                    raise ValueError('legacy_control_digest_mismatch')
                if p in expected and expected[p] != raw:
                    raise ValueError('legacy_control_changed')
                expected[p] = raw
            fixed_manifest = core.key(core.valid_path(controls['manifest_path']))
            for record_path, record in records:
                collect(record_path, protection.bytes[str(record_path)].hex())
                collect(record['manifest_path'], record['manifest_sha256'])
                if record.get('directories_path'):
                    collect(record['directories_path'], record['directories_sha256'])
            collect(core.pin_filename(binding))
            collect(receipt_path, _sha(receipt))
            for p in source_paths:
                collect(p)
            for source in sources:
                closure = json.loads(source['closure_bytes'].decode('utf-8'))
                for item in closure['receipts'] + closure.get('directory_closure', {}).get('controls', []):
                    if _sha(expected[item['path']]) != item['sha256']:
                        raise ValueError('legacy_control_digest_mismatch')
            if expected.pop(fixed_manifest) != controls['manifest_bytes']:
                raise ValueError('fixed_retirement_controls_mismatch')
            with ExitStack() as stack:
                fixed = stack.enter_context(retirement.hold_fixed_retirement_controls(core))
                if dict(fixed) != controls:
                    raise ValueError('fixed_retirement_controls_mismatch')
                api = WindowsHandles(); opened = []
                for parent in sorted({ntpath.dirname(p) for p in expected}):
                    stack.enter_context(pinned_directory_chain(parent))
                for p, raw in sorted(expected.items()):
                    handle = api.open_index_readonly(p); stack.callback(api.close, handle)
                    info = core.get_info(handle, False)
                    digest, contents = core.read_handle(handle, len(raw))
                    if contents != raw or digest != _sha(raw) or core.get_info(handle, False) != info:
                        raise ValueError('legacy_control_changed')
                    opened.append((handle, info, raw))
                def recheck_controls():
                    if not core.operation_lock_held() or core.operation_lock_token() is not token:
                        raise ValueError('manual_cleanup_lock_changed')
                    fixed.recheck()
                    if core.physical_binding_names() != names:
                        raise ValueError('legacy_registry_changed')
                    for handle, info, raw in opened:
                        digest, contents = core.read_handle(handle, len(raw))
                        if core.get_info(handle, False) != info or contents != raw or digest != _sha(raw):
                            raise ValueError('legacy_control_changed')
                    if retirement.verify_no_directory_obligations(core, binding) != own_directories:
                        raise ValueError('retirement_directory_state_changed')
                    for old_binding, inventory in source_inventories:
                        if directories._inventory(core, flow, old_binding) != inventory:
                            raise ValueError('directory_control_inventory_changed')
                    if core.physical_binding_names() != names:
                        raise ValueError('legacy_registry_changed')
                recheck_controls()
                policy_pin = disposition.history_pin()
                policy = disposition.load_history(str(disposition.PROJECT), policy_pin)
                empty = Index(frozenset(), frozenset(), frozenset())
                state = str(disposition.PROJECT / '.local' / 'archive' / 'state')
                with disposition.history_guard(state, disposition.HistorySelection(empty, policy, policy_pin)) as held:
                    with hold_reviewed_history_postverify(held, controls['decision_bytes'],
                                                          controls['decision_sha256'], inventories) as history:
                        observations, recheck_observations = _observations(core, targets, sources, stack)
                        result = review_mixed_after_exit(
                            decision_bytes=controls['decision_bytes'], decision_pin=controls['decision_sha256'],
                            binding=binding, binding_pin=binding['binding_sha256'], manifest=controls['manifest_bytes'],
                            receipt=receipt, sources=sources, verified_registry_keeper_refs=keepers,
                            verified_registry_root_refs=roots, verified_history_refs=history['verified_history_refs'],
                            observations=observations)
                        recheck_observations(); history.recheck(); recheck_controls()
                        return result
        finally:
            protection.close(verify=False)
