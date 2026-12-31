"""Synthetic formal-only post-retirement evidence checks."""
import copy
import hashlib
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from AI.tools.storage.legacy import manual_cleanup_retirement as retirement
from AI.tools.storage.legacy import manual_cleanup_retirement_postverify as common
from AI.tools.storage.legacy import manual_cleanup_retirement_mixed_postverify as subject


def canonical(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(',', ':')).encode()


def digest(raw): return hashlib.sha256(raw).hexdigest()


def receipt(binding, rows):
    events = [{'event': 'start', 'binding_sha256': binding['binding_sha256'],
               'manifest_sha256': binding['manifest_sha256'], 'count': len(rows)}]
    for row in rows:
        events.extend([{'event': 'intent', 'path': row['archive_path'], 'size': int(row['bytes']),
                        'sha256': row['sha256']}, {'event': 'success', 'path': row['archive_path']}])
    events.append({'event': 'complete', 'count': len(rows)})
    return b''.join(canonical(event) + b'\n' for event in events)


class FormalPostverifyTests(unittest.TestCase):
    def setUp(self):
        targets, refs = [], []
        for group, count in (('04', 3), ('05', 18), ('06', 1)):
            for i in range(count):
                path = 'f:\\archive\\batch-' + group + '\\file-' + str(i) + '.test'
                ref = {'domain': 'go-tool-archive-history-v1',
                       'manifest_path': 'f:\\history\\batch-' + group + '\\manifest.json',
                       'manifest_sha256': 'a' * 64, 'profile_id': 'go-tool', 'batch_id': group,
                       'entry_index': i, 'role': 'destination',
                       'source_path': 'f:\\source\\batch-' + group + '\\file-' + str(i) + '.test',
                       'destination_path': path, 'size': 4, 'sha256': 'b' * 64,
                       'evidence_sha256': 'c' * 64}
                refs.append(ref)
                targets.append({'path': path, 'volume': 1, 'file_id': len(targets) + 1, 'size': 4,
                                'sha256': 'b' * 64, 'loss': 'Recovery will no longer be available.',
                                'legacy_refs': [], 'history_refs': [ref]})
        decision = canonical({'version': 1, 'targets': targets}); pin = digest(decision)
        manifest = retirement.manual_v1_draft(decision, pin); rows = common._rows(manifest)
        binding = {'version': 1, 'schema': 'manual-v1', 'count': len(targets),
                   'manifest_sha256': digest(manifest), 'candidate_paths': [x['path'] for x in targets],
                   'candidate_roots': sorted({row['root'] for row in rows}), 'keeper_paths': [],
                   'snapshot': {'files': {x['path']: [x['volume'], x['file_id'], x['size']] for x in targets}}}
        binding['binding_sha256'] = digest(canonical(binding))
        self.args = {'decision_bytes': decision, 'decision_pin': pin, 'binding': binding,
                     'binding_pin': binding['binding_sha256'], 'manifest': manifest,
                     'receipt': receipt(binding, rows), 'verified_history_refs': refs,
                     'sources': [], 'verified_registry_keeper_refs': [], 'verified_registry_root_refs': [],
                     'observations': {x['path']: {'state': 'missing'} for x in targets}}

    def test_formal_only_complete_22(self):
        result = subject.review_mixed_after_exit(**self.args)
        self.assertEqual((result['retired'], result['history_references_checked']), (22, 22))
        self.assertEqual(result['historical_recovery_obligation'], 'retired_for_selected_targets')
        self.assertFalse(result['canExecute'])

    def test_unresolved_legacy_or_root_is_refused(self):
        target = json.loads(self.args['decision_bytes'])['targets'][0]
        keeper = {'keeper_path': target['path'], 'volume': target['volume'], 'file_id': target['file_id'],
                  'size': target['size'], 'sha256': target['sha256'], 'binding_path': 'f:\\verify\\other'}
        root = {'root_path': target['path'].rsplit('\\', 1)[0], 'binding_path': 'f:\\verify\\other'}
        for key, ref in (('verified_registry_keeper_refs', keeper), ('verified_registry_root_refs', root)):
            args = copy.deepcopy(self.args); args[key] = [ref]
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'legacy_source_not_verified'):
                subject.review_mixed_after_exit(**args)

    def test_incomplete_extra_and_duplicate_history_ref_are_refused(self):
        args = copy.deepcopy(self.args); args['verified_history_refs'].pop()
        with self.assertRaisesRegex(ValueError, 'history_reference_set_mismatch'):
            subject.review_mixed_after_exit(**args)
        args = copy.deepcopy(self.args); args['verified_history_refs'].append(args['verified_history_refs'][0])
        with self.assertRaisesRegex(ValueError, 'duplicate_history_reference'):
            subject.review_mixed_after_exit(**args)

    def test_bad_receipt_or_actual_missing_observation_is_refused(self):
        args = copy.deepcopy(self.args); args['receipt'] = args['receipt'].rsplit(b'\n', 2)[0] + b'\n'
        with self.assertRaisesRegex(ValueError, 'incomplete_receipt'):
            subject.review_mixed_after_exit(**args)
        args = copy.deepcopy(self.args); args['observations'].pop(next(iter(args['observations'])))
        with self.assertRaisesRegex(ValueError, 'observations_incomplete'):
            subject.review_mixed_after_exit(**args)

    def test_tampered_binding_pin_is_refused(self):
        args = copy.deepcopy(self.args); args['binding_pin'] = 'd' * 64
        with self.assertRaisesRegex(ValueError, 'binding_or_manifest_mismatch'):
            subject.review_mixed_after_exit(**args)


if __name__ == '__main__': unittest.main()
