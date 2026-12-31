"""Pure evidence comparison after a separately authorized retirement.

No filesystem, locks, authorization or state changes occur here. The caller
must authenticate independent pins, validate the original closure evidence,
and collect complete current observations under the applicable guards.
"""
import csv
import hashlib
import io
import json
import ntpath
import re

from .manual_cleanup_retirement import manual_v1_draft, read_decision_bytes


def _canonical(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True,
                      separators=(',', ':'), allow_nan=False).encode('utf-8')


def _digest(raw):
    return hashlib.sha256(raw).hexdigest()


def _key(path):
    return ntpath.normcase(ntpath.normpath(path))


def _binding(value, pin, manifest):
    if (not isinstance(value, dict) or value.get('binding_sha256') != pin or
            _digest(_canonical({k: v for k, v in value.items() if k != 'binding_sha256'})) != pin or
            _digest(manifest) != value.get('manifest_sha256') or value.get('schema') != 'manual-v1'):
        raise ValueError('binding_or_manifest_mismatch')


def _rows(raw):
    fields = ['archive_path', 'root', 'bytes', 'sha256', 'keepers_json',
              'purpose', 'rebuild_basis', 'loss_description']
    reader = csv.DictReader(io.StringIO(raw.decode('utf-8-sig'), newline=''))
    if reader.fieldnames != fields:
        raise ValueError('unsupported_manifest')
    rows = list(reader)
    if not rows or any(None in row for row in rows):
        raise ValueError('invalid_manifest_rows')
    roots = sorted({_key(row['root']) for row in rows})
    return [row for root in roots for row in rows if _key(row['root']) == root]


def _receipt(raw, binding, rows):
    if not isinstance(raw, bytes) or not raw.endswith(b'\n'):
        raise ValueError('incomplete_receipt')
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError('duplicate_receipt_key')
            result[key] = value
        return result
    try:
        events = [json.loads(line, object_pairs_hook=unique,
                             parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
                  for line in raw.splitlines()]
    except (ValueError, UnicodeError) as exc:
        raise ValueError('invalid_receipt') from exc
    if len(events) != 2 * len(rows) + 2 or not all(isinstance(x, dict) for x in events):
        raise ValueError('incomplete_receipt')
    first, last = events[0], events[-1]
    if (first.get('event') != 'start' or first.get('binding_sha256') != binding['binding_sha256'] or
            first.get('manifest_sha256') != binding['manifest_sha256'] or type(first.get('count')) is not int or
            first.get('count') != len(rows) or last.get('event') != 'complete' or
            type(last.get('count')) is not int or last.get('count') != len(rows)):
        raise ValueError('receipt_binding_mismatch')
    for number, row in enumerate(rows):
        intent, success = events[1 + number * 2:3 + number * 2]
        if (intent.get('event') != 'intent' or intent.get('path') != row['archive_path'] or
                type(intent.get('size')) is not int or intent.get('size') != int(row['bytes']) or
                intent.get('sha256') != row['sha256'] or
                success.get('event') != 'success' or success.get('path') != row['archive_path']):
            raise ValueError('receipt_entry_mismatch')


def review_after_exit(*, decision_bytes, decision_pin, new_binding, new_binding_pin,
                      new_manifest, new_receipt, old_binding, old_binding_pin,
                      old_manifest, old_receipts, closure_bytes, closure_pin,
                      observations, verified_history_refs=()):
    """Compare a single old manual-v1 source against supplied guarded observations.

    Multiple source bindings and V2 closure are unsupported. The caller must
    independently verify and enumerate every history reference under its guard;
    this function compares those supplied references but does not authenticate
    them. A successful result never grants permission to act.
    """
    decision = read_decision_bytes(decision_bytes, decision_pin)
    _binding(new_binding, new_binding_pin, new_manifest)
    _binding(old_binding, old_binding_pin, old_manifest)
    if manual_v1_draft(decision_bytes, decision_pin) != new_manifest:
        raise ValueError('retirement_manifest_mismatch')
    if not isinstance(closure_bytes, bytes) or _digest(closure_bytes) != closure_pin:
        raise ValueError('closure_pin_mismatch')
    closure = json.loads(closure_bytes.decode('utf-8'))
    if _canonical(closure) != closure_bytes:
        raise ValueError('closure_not_canonical')
    if (closure.get('binding_sha256') != old_binding_pin or
            closure.get('manifest_sha256') != old_binding['manifest_sha256'] or
            not isinstance(closure.get('receipts'), list) or not closure['receipts'] or
            not isinstance(closure.get('references'), list) or not isinstance(closure.get('roots'), list) or
            not isinstance(closure.get('directory_closure'), dict) or
            closure['directory_closure'].get('mode') not in ('none', 'v1')):
        raise ValueError('closure_binding_mismatch')
    if (not isinstance(old_receipts, dict) or len(closure['receipts']) != len({x['path'] for x in closure['receipts']}) or
            set(old_receipts) != {x['path'] for x in closure['receipts']}):
        raise ValueError('old_receipts_missing')
    old_rows, new_rows = _rows(old_manifest), _rows(new_manifest)
    if old_binding.get('count') != len(old_rows) or new_binding.get('count') != len(new_rows):
        raise ValueError('binding_count_mismatch')
    for record in closure['receipts']:
        raw = old_receipts[record['path']]
        if _digest(raw) != record['sha256']:
            raise ValueError('old_receipt_changed')
        _receipt(raw, old_binding, old_rows)
    if len({raw for raw in old_receipts.values()}) != 1:
        raise ValueError('old_receipt_copies_differ')
    _receipt(new_receipt, new_binding, new_rows)
    if old_binding.get('snapshot', {}).get('extra_keeper_sha256'):
        raise ValueError('extra_keeper_evidence_not_supported')
    expected_refs = []
    old_files = old_binding.get('snapshot', {}).get('files', {})
    for row in old_rows:
        keepers = json.loads(row['keepers_json'])
        if not isinstance(keepers, list):
            raise ValueError('invalid_old_keeper_list')
        for keeper in keepers:
            path = _key(keeper)
            metadata = old_files.get(path, [])
            if len(metadata) < 3 or metadata[2] != int(row['bytes']):
                raise ValueError('old_keeper_snapshot_mismatch')
            expected_refs.append({'domain': 'legacy', 'binding_path': closure['binding_path'],
                                  'binding_sha256': old_binding_pin,
                                  'manifest_sha256': old_binding['manifest_sha256'],
                                  'keeper_path': path, 'volume': metadata[0], 'file_id': metadata[1],
                                  'size': metadata[2], 'sha256': row['sha256'],
                                  'role': 'row_keeper', 'candidate_path': _key(row['archive_path'])})
    if sorted(map(_canonical, expected_refs)) != sorted(map(_canonical, closure['references'])):
        raise ValueError('old_keeper_references_mismatch')
    directories = old_binding.get('snapshot', {}).get('directories', {})
    expected_roots = []
    for root in old_binding.get('candidate_roots', []):
        path = _key(root)
        identity = directories.get(path, [])
        if len(identity) != 2:
            raise ValueError('old_root_snapshot_mismatch')
        expected_roots.append({'domain': 'legacy', 'binding_path': closure['binding_path'],
                               'binding_sha256': old_binding_pin,
                               'manifest_sha256': old_binding['manifest_sha256'],
                               'role': 'candidate_root', 'root_path': path,
                               'volume': identity[0], 'file_id': identity[1]})
    if sorted(map(_canonical, expected_roots)) != sorted(map(_canonical, closure['roots'])):
        raise ValueError('old_root_references_mismatch')
    targets = decision['targets']
    target_paths = {item['path'] for item in targets}
    if not isinstance(verified_history_refs, (list, tuple)):
        raise ValueError('invalid_history_references')
    history_fields = {'domain', 'manifest_path', 'manifest_sha256', 'profile_id', 'batch_id',
                      'entry_index', 'role', 'source_path', 'destination_path', 'size',
                      'sha256', 'evidence_sha256'}
    verified_history_refs = list(verified_history_refs)
    for ref in verified_history_refs:
        if (not isinstance(ref, dict) or set(ref) != history_fields or
                ref['domain'] != 'go-tool-archive-history-v1' or ref['role'] != 'destination' or
                type(ref['entry_index']) is not int or ref['entry_index'] < 0 or
                type(ref['size']) is not int or ref['size'] < 0 or
                any(not isinstance(ref[k], str) or not re.fullmatch('[0-9a-f]{64}', ref[k])
                    for k in ('manifest_sha256', 'sha256', 'evidence_sha256')) or
                any(not isinstance(ref[k], str) or not ref[k] for k in ('profile_id', 'batch_id')) or
                any(not isinstance(ref[k], str) or not ntpath.isabs(ref[k]) or _key(ref[k]) != ref[k]
                    for k in ('manifest_path', 'source_path', 'destination_path')) or
                ref['destination_path'] not in target_paths):
            raise ValueError('invalid_history_reference')
    if len({_canonical(ref) for ref in verified_history_refs}) != len(verified_history_refs):
        raise ValueError('duplicate_history_reference')
    new_candidates = list(map(_key, new_binding.get('candidate_paths', [])))
    old_candidates = list(map(_key, old_binding.get('candidate_paths', [])))
    if (len(new_candidates) != len(target_paths) or set(new_candidates) != target_paths or
            len(old_candidates) != len(old_rows) or
            set(old_candidates) != {_key(row['archive_path']) for row in old_rows} or
            set(map(_key, new_binding.get('candidate_roots', []))) != {_key(row['root']) for row in new_rows} or
            new_binding.get('keeper_paths') != [] or
            set(map(_key, old_binding.get('keeper_paths', []))) !=
            {ref['keeper_path'] for ref in closure['references']}):
        raise ValueError('binding_selection_mismatch')
    for target in targets:
        path = target['path']
        historical = [r for r in verified_history_refs if r['destination_path'] == path]
        if (sorted(map(_canonical, historical)) != sorted(map(_canonical, target['history_refs'])) or
                any((ref['size'], ref['sha256']) != (target['size'], target['sha256']) for ref in historical)):
            raise ValueError('history_reference_set_mismatch')
        refs = [r for r in closure['references'] if r['keeper_path'] == path]
        roots = [r for r in closure['roots'] if r['root_path'] == ntpath.dirname(path)]
        parent = ntpath.dirname(path)
        if any(r['root_path'] != parent and (parent.startswith(r['root_path'] + '\\') or
               r['root_path'].startswith(parent + '\\')) for r in closure['roots']):
            raise ValueError('legacy_candidate_root_overlap')
        expected = [dict(r, source_evidence_sha256=closure_pin) for r in refs + roots]
        if (not refs or sorted(map(_canonical, expected)) != sorted(map(_canonical, target['legacy_refs'])) or
                old_files.get(path, [])[:3] != [target['volume'], target['file_id'], target['size']] or
                new_binding.get('snapshot', {}).get('files', {}).get(path, [])[:3] !=
                [target['volume'], target['file_id'], target['size']] or
                any((r['volume'], r['file_id'], r['size'], r['sha256']) !=
                    (target['volume'], target['file_id'], target['size'], target['sha256']) for r in refs)):
            raise ValueError('retirement_legacy_evidence_mismatch')
    expected_missing = target_paths | {_key(row['archive_path']) for row in old_rows}
    remaining = set(map(_key, old_binding['keeper_paths'])) - target_paths
    if not isinstance(observations, dict) or set(observations) != expected_missing | remaining:
        raise ValueError('observations_incomplete')
    for path in expected_missing:
        if observations[path] != {'state': 'missing'}:
            raise ValueError('expected_missing_not_verified')
    for path in remaining:
        refs = [r for r in closure['references'] if r['keeper_path'] == path]
        metadata = old_files.get(path, [])
        if not refs or len(metadata) < 3 or any(r['sha256'] != refs[0]['sha256'] for r in refs):
            raise ValueError('remaining_keeper_evidence_missing')
        expected = {'state': 'file', 'volume': metadata[0], 'file_id': metadata[1],
                    'size': metadata[2], 'sha256': refs[0]['sha256']}
        if observations[path] != expected:
            raise ValueError('remaining_keeper_changed')
    return {'status': 'retirement_evidence_matches', 'retired': len(targets),
            'remaining_keepers': len(remaining),
            'original_recoverability': 'partially_retired' if remaining else 'retired',
            'history_references_checked': len(verified_history_refs),
            'requires_guarded_observation': True, 'requires_history_guard': True, 'canExecute': False}
