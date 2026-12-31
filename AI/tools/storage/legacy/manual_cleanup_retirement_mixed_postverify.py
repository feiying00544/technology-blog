"""Pure post-retirement comparison for multiple legacy and formal sources.

The caller authenticates every independent pin, supplies complete registries
from held guards, and obtains all observations safely. This code does not open
files, hold locks, establish evidence authenticity or authorize an action.
"""
import hashlib
import json
import ntpath
import re

from .manual_cleanup_retirement import manual_v1_draft, read_decision_bytes
from .manual_cleanup_retirement_postverify import _binding, _canonical, _key, _receipt, _rows
from ..history_index import _path


def _old_source(source):
    required = {'binding', 'binding_pin', 'manifest', 'receipts', 'closure_bytes', 'closure_pin',
                'directory_absence_proof'}
    if not isinstance(source, dict) or set(source) != required:
        raise ValueError('legacy_source_invalid')
    binding, manifest = source['binding'], source['manifest']
    _binding(binding, source['binding_pin'], manifest)
    raw = source['closure_bytes']
    if not isinstance(raw, bytes) or hashlib.sha256(raw).hexdigest() != source['closure_pin']:
        raise ValueError('closure_pin_mismatch')
    closure = json.loads(raw.decode('utf-8'))
    if (_canonical(closure) != raw or closure.get('binding_sha256') != source['binding_pin'] or
            closure.get('manifest_sha256') != binding['manifest_sha256'] or
            not isinstance(closure.get('binding_path'), str) or
            not isinstance(closure.get('receipts'), list) or not closure['receipts'] or
            not isinstance(closure.get('references'), list) or not isinstance(closure.get('roots'), list)):
        raise ValueError('closure_binding_mismatch')
    directory = closure.get('directory_closure')
    if directory is None or (isinstance(directory, dict) and directory.get('mode') == 'none'):
        proof = source['directory_absence_proof']
        expected_identity = hashlib.sha256(_canonical([binding.get('session'), binding.get('batch'),
                                                        source['binding_pin']])).hexdigest()
        if (not isinstance(proof, dict) or set(proof) != {'batch_identity', 'supplement_fingerprint', 'directory_controls'}
                or proof['batch_identity'] != expected_identity or proof['directory_controls'] != 'absent'
                or not isinstance(proof['supplement_fingerprint'], str)
                or not re.fullmatch('[0-9a-f]{64}', proof['supplement_fingerprint'])):
            raise ValueError('directory_absence_not_verified')
    elif not isinstance(directory, dict) or directory.get('mode') != 'v1' or source['directory_absence_proof'] is not None:
        raise ValueError('directory_closure_not_supported')
    else:
        controls = directory.get('controls')
        if (set(directory) != {'version', 'mode', 'plan_sha256', 'controls'} or
                type(directory['version']) is not int or directory['version'] != 1 or
                not isinstance(directory['plan_sha256'], str) or
                not re.fullmatch('[0-9a-f]{64}', directory['plan_sha256']) or
                not isinstance(controls, list) or not controls or
                any(not isinstance(c, dict) or set(c) != {'path', 'sha256'} or
                    not isinstance(c['path'], str) or _path(c['path']) != c['path'] or
                    not isinstance(c['sha256'], str) or not re.fullmatch('[0-9a-f]{64}', c['sha256'])
                    for c in controls) or
                [c['path'] for c in controls] != sorted({c['path'] for c in controls})):
            raise ValueError('directory_closure_invalid')
    records = closure['receipts']
    if (not isinstance(source['receipts'], dict) or
            len(records) != len({r['path'] for r in records}) or
            set(source['receipts']) != {r['path'] for r in records} or
            len(set(source['receipts'].values())) != 1):
        raise ValueError('old_receipts_missing_or_changed')
    rows = _rows(manifest)
    if binding.get('count') != len(rows):
        raise ValueError('binding_count_mismatch')
    for record in records:
        receipt = source['receipts'][record['path']]
        if hashlib.sha256(receipt).hexdigest() != record['sha256']:
            raise ValueError('old_receipt_changed')
        _receipt(receipt, binding, rows)
    if binding.get('snapshot', {}).get('extra_keeper_sha256'):
        raise ValueError('extra_keeper_evidence_not_supported')
    files = binding.get('snapshot', {}).get('files', {})
    refs = []
    for row in rows:
        keepers = json.loads(row['keepers_json'])
        if not isinstance(keepers, list):
            raise ValueError('invalid_old_keeper_list')
        for keeper in keepers:
            path = _key(keeper)
            metadata = files.get(path, [])
            if len(metadata) < 3 or metadata[2] != int(row['bytes']):
                raise ValueError('old_keeper_snapshot_mismatch')
            refs.append({'domain': 'legacy', 'binding_path': closure['binding_path'],
                         'binding_sha256': source['binding_pin'], 'manifest_sha256': binding['manifest_sha256'],
                         'keeper_path': path, 'volume': metadata[0], 'file_id': metadata[1],
                         'size': metadata[2], 'sha256': row['sha256'], 'role': 'row_keeper',
                         'candidate_path': _key(row['archive_path'])})
    if sorted(map(_canonical, refs)) != sorted(map(_canonical, closure['references'])):
        raise ValueError('old_keeper_references_mismatch')
    roots = []
    for root in binding.get('candidate_roots', []):
        path = _key(root); identity = binding.get('snapshot', {}).get('directories', {}).get(path, [])
        if len(identity) != 2:
            raise ValueError('old_root_snapshot_mismatch')
        roots.append({'domain': 'legacy', 'binding_path': closure['binding_path'],
                      'binding_sha256': source['binding_pin'], 'manifest_sha256': binding['manifest_sha256'],
                      'role': 'candidate_root', 'root_path': path, 'volume': identity[0], 'file_id': identity[1]})
    if sorted(map(_canonical, roots)) != sorted(map(_canonical, closure['roots'])):
        raise ValueError('old_root_references_mismatch')
    candidates = list(map(_key, binding.get('candidate_paths', [])))
    if (len(candidates) != len(rows) or set(candidates) != {_key(row['archive_path']) for row in rows} or
            set(map(_key, binding.get('keeper_paths', []))) != {r['keeper_path'] for r in refs}):
        raise ValueError('old_selection_mismatch')
    return closure, rows


def review_mixed_after_exit(*, decision_bytes, decision_pin, binding, binding_pin, manifest, receipt,
                            sources, verified_registry_keeper_refs, verified_registry_root_refs,
                            verified_history_refs, observations):
    """Review exact new receipt and all supplied, independently guarded evidence."""
    decision = read_decision_bytes(decision_bytes, decision_pin)
    _binding(binding, binding_pin, manifest)
    if manual_v1_draft(decision_bytes, decision_pin) != manifest:
        raise ValueError('retirement_manifest_mismatch')
    rows = _rows(manifest); targets = decision['targets']; paths = {x['path'] for x in targets}
    candidates = list(map(_key, binding.get('candidate_paths', [])))
    if (binding.get('count') != len(targets) or len(rows) != len(targets) or
            len(candidates) != len(paths) or set(candidates) != paths or binding.get('keeper_paths') != [] or
            set(map(_key, binding.get('candidate_roots', []))) != {_key(row['root']) for row in rows}):
        raise ValueError('binding_selection_mismatch')
    _receipt(receipt, binding, rows)
    if any(not isinstance(x, (list, tuple)) for x in
           (sources, verified_registry_keeper_refs, verified_registry_root_refs, verified_history_refs)):
        raise ValueError('registry_inputs_invalid')
    for collection in (verified_registry_keeper_refs, verified_registry_root_refs):
        if any(not isinstance(ref, dict) for ref in collection):
            raise ValueError('registry_inputs_invalid')
        if len({_canonical(ref) for ref in collection}) != len(collection):
            raise ValueError('duplicate_registry_reference')
    decoded = {}
    for source in sources:
        closure, source_rows = _old_source(source)
        path = closure['binding_path']
        if path in decoded:
            raise ValueError('duplicate_legacy_source')
        decoded[path] = (source, closure, source_rows)
    history_fields = {'domain', 'manifest_path', 'manifest_sha256', 'profile_id', 'batch_id',
                      'entry_index', 'role', 'source_path', 'destination_path', 'size', 'sha256', 'evidence_sha256'}
    history = list(verified_history_refs)
    for ref in history:
        if (not isinstance(ref, dict) or set(ref) != history_fields or
                ref['domain'] != 'go-tool-archive-history-v1' or ref['role'] != 'destination' or
                type(ref['entry_index']) is not int or ref['entry_index'] < 0 or
                type(ref['size']) is not int or ref['size'] < 0 or
                any(not isinstance(ref[k], str) or not re.fullmatch('[0-9a-f]{64}', ref[k])
                    for k in ('manifest_sha256', 'sha256', 'evidence_sha256')) or
                any(not isinstance(ref[k], str) or not ref[k] for k in ('profile_id', 'batch_id')) or
                any(not isinstance(ref[k], str) or not ntpath.isabs(ref[k]) or _path(ref[k]) != ref[k]
                    for k in ('manifest_path', 'source_path', 'destination_path')) or ref['destination_path'] not in paths):
            raise ValueError('invalid_history_reference')
    if len({_canonical(ref) for ref in history}) != len(history):
        raise ValueError('duplicate_history_reference')
    required_sources = set()
    for target in targets:
        path = target['path']; identity = (target['volume'], target['file_id']); parent = ntpath.dirname(path)
        if binding.get('snapshot', {}).get('files', {}).get(path, [])[:3] != [*identity, target['size']]:
            raise ValueError('target_identity_mismatch')
        found = []
        for ref in verified_registry_keeper_refs:
            same_path = ref.get('keeper_path') == path
            same_identity = (ref.get('volume'), ref.get('file_id')) == identity
            if same_path != same_identity:
                if same_path or same_identity: raise ValueError('legacy_keeper_identity_or_path_conflict')
                continue
            if same_path:
                if (ref.get('size'), ref.get('sha256')) != (target['size'], target['sha256']):
                    raise ValueError('legacy_keeper_content_conflict')
                found.append(ref)
        for ref in verified_registry_root_refs:
            root = ref.get('root_path')
            if not isinstance(root, str): raise ValueError('invalid_legacy_root_reference')
            if root == parent or root.startswith(parent + '\\') or parent.startswith(root + '\\'):
                if root != parent: raise ValueError('legacy_candidate_root_overlap')
                found.append(ref)
        annotated = []
        for ref in found:
            source_path = ref.get('binding_path'); item = decoded.get(source_path)
            if item is None: raise ValueError('legacy_source_not_verified')
            source, closure, _ = item
            collection = 'roots' if ref.get('role') == 'candidate_root' else 'references'
            if ref not in closure[collection]: raise ValueError('legacy_source_evidence_mismatch')
            annotated.append(dict(ref, source_evidence_sha256=source['closure_pin']))
            required_sources.add(source_path)
        if (len({_canonical(x) for x in annotated}) != len(annotated) or
                sorted(map(_canonical, annotated)) != sorted(map(_canonical, target['legacy_refs']))):
            raise ValueError('legacy_reference_set_mismatch')
        h = [ref for ref in history if ref['destination_path'] == path]
        if (sorted(map(_canonical, h)) != sorted(map(_canonical, target['history_refs'])) or
                any((ref['size'], ref['sha256']) != (target['size'], target['sha256']) for ref in h)):
            raise ValueError('history_reference_set_mismatch')
        if not found and not h:
            raise ValueError('unattributed_retirement_target')
    if set(decoded) != required_sources:
        raise ValueError('legacy_source_set_mismatch')
    missing = set(paths); remaining = {}
    for source, closure, old_rows in decoded.values():
        missing.update(_key(row['archive_path']) for row in old_rows)
        for ref in closure['references']:
            path = ref['keeper_path']
            if path in paths: continue
            value = {'state': 'file', 'volume': ref['volume'], 'file_id': ref['file_id'],
                     'size': ref['size'], 'sha256': ref['sha256']}
            if path in remaining and remaining[path] != value: raise ValueError('remaining_keeper_evidence_conflict')
            remaining[path] = value
    if missing & set(remaining): raise ValueError('observation_role_conflict')
    if not isinstance(observations, dict) or set(observations) != missing | set(remaining):
        raise ValueError('observations_incomplete')
    if any(observations[path] != {'state': 'missing'} for path in missing):
        raise ValueError('expected_missing_not_verified')
    if any(observations[path] != value for path, value in remaining.items()):
        raise ValueError('remaining_keeper_changed')
    return {'status': 'mixed_retirement_evidence_matches', 'retired': len(targets),
            'legacy_sources': len(decoded), 'history_references_checked': len(history),
            'remaining_keepers': len(remaining), 'old_verify_allowed': False,
            'historical_recovery_obligation': 'retired_for_selected_targets', 'canExecute': False,
            'requires_guarded_observation': True, 'requires_history_guard': True, 'requires_legacy_guard': True}
