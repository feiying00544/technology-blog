"""Pure synthetic retirement post-verification checks."""
import copy
import csv
import hashlib
import io
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from AI.tools.storage.legacy import manual_cleanup_retirement_postverify as post
from AI.tools.storage.legacy import manual_cleanup_retirement as retire


def canon(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(',', ':')).encode()


def sha(raw): return hashlib.sha256(raw).hexdigest()


def seal(binding):
    binding['binding_sha256'] = sha(canon(binding))
    return binding


def receipt(binding, rows):
    events = [{'event': 'start', 'binding_sha256': binding['binding_sha256'],
               'manifest_sha256': binding['manifest_sha256'], 'count': len(rows)}]
    for row in rows:
        events += [{'event': 'intent', 'path': row['archive_path'], 'size': int(row['bytes']),
                    'sha256': row['sha256']}, {'event': 'success', 'path': row['archive_path']}]
    events.append({'event': 'complete', 'count': len(rows)})
    return b''.join(canon(event) + b'\n' for event in events)


class PostverifyTests(unittest.TestCase):
    def setUp(self):
        root = r'f:\archive\root'
        first, second, old = (root + r'\one.bin', root + r'\two.bin', root + r'\old.bin')
        fields = ['archive_path', 'root', 'bytes', 'sha256', 'keepers_json',
                  'purpose', 'rebuild_basis', 'loss_description']
        row = dict(zip(fields, [old, root, '4', 'a' * 64, json.dumps([first, second]), 'test', '', '']))
        out = io.StringIO(newline='')
        writer = csv.DictWriter(out, fields, lineterminator='\n')
        writer.writeheader(); writer.writerow(row)
        old_manifest = out.getvalue().encode()
        old_binding = seal({'schema': 'manual-v1', 'count': 1, 'manifest_sha256': sha(old_manifest),
                            'candidate_paths': [old], 'keeper_paths': [first, second],
                            'candidate_roots': [root],
                            'snapshot': {'files': {first: [1, 10, 4], second: [1, 11, 4]},
                                         'directories': {root: [1, 99]}}})
        old_receipt = receipt(old_binding, [row])
        binding_path = r'f:\verify\binding'
        refs = [{'domain': 'legacy', 'binding_path': binding_path,
                 'binding_sha256': old_binding['binding_sha256'],
                 'manifest_sha256': old_binding['manifest_sha256'], 'role': 'row_keeper',
                 'candidate_path': old, 'keeper_path': path, 'volume': 1,
                 'file_id': fid, 'size': 4, 'sha256': 'a' * 64}
                for path, fid in ((first, 10), (second, 11))]
        roots = [{'domain': 'legacy', 'binding_path': binding_path,
                  'binding_sha256': old_binding['binding_sha256'],
                  'manifest_sha256': old_binding['manifest_sha256'], 'role': 'candidate_root',
                  'root_path': root, 'volume': 1, 'file_id': 99}]
        closure = {'binding_path': binding_path, 'binding_sha256': old_binding['binding_sha256'],
                   'manifest_sha256': old_binding['manifest_sha256'],
                   'receipts': [{'path': r'f:\verify\receipt', 'sha256': sha(old_receipt)}],
                   'references': refs, 'roots': roots, 'directory_closure': {'mode': 'none'}}
        closure_bytes = canon(closure); closure_pin = sha(closure_bytes)
        target = {'path': first, 'volume': 1, 'file_id': 10, 'size': 4, 'sha256': 'a' * 64,
                  'loss': 'No recovery copy remains.', 'history_refs': [],
                  'legacy_refs': [dict(x, source_evidence_sha256=closure_pin) for x in [refs[0], roots[0]]]}
        decision_bytes = canon({'version': 1, 'targets': [target]}); decision_pin = sha(decision_bytes)
        new_manifest = retire.manual_v1_draft(decision_bytes, decision_pin)
        new_rows = post._rows(new_manifest)
        new_binding = seal({'schema': 'manual-v1', 'count': 1, 'manifest_sha256': sha(new_manifest),
                            'candidate_paths': [first], 'candidate_roots': [root], 'keeper_paths': [],
                            'snapshot': {'files': {first: [1, 10, 4]}}})
        self.args = dict(decision_bytes=decision_bytes, decision_pin=decision_pin,
                         new_binding=new_binding, new_binding_pin=new_binding['binding_sha256'],
                         new_manifest=new_manifest, new_receipt=receipt(new_binding, new_rows),
                         old_binding=old_binding, old_binding_pin=old_binding['binding_sha256'],
                         old_manifest=old_manifest, old_receipts={r'f:\verify\receipt': old_receipt},
                         closure_bytes=closure_bytes, closure_pin=closure_pin,
                         observations={old: {'state': 'missing'}, first: {'state': 'missing'},
                                       second: {'state': 'file', 'volume': 1, 'file_id': 11,
                                                'size': 4, 'sha256': 'a' * 64}})
        self.first, self.second = first, second

    def test_completed_exit_preserves_unselected_keeper(self):
        result = post.review_after_exit(**self.args)
        self.assertEqual((result['retired'], result['remaining_keepers']), (1, 1))
        self.assertEqual(result['original_recoverability'], 'partially_retired')
        self.assertFalse(result['canExecute'])

    def test_missing_or_changed_other_keeper_fails(self):
        self.args['observations'][self.second] = {'state': 'missing'}
        with self.assertRaisesRegex(ValueError, 'remaining_keeper_changed'):
            post.review_after_exit(**self.args)

    def test_exit_target_must_be_missing(self):
        self.args['observations'][self.first] = {'state': 'file'}
        with self.assertRaisesRegex(ValueError, 'expected_missing_not_verified'):
            post.review_after_exit(**self.args)

    def test_interrupted_new_receipt_is_rejected(self):
        self.args['new_receipt'] = self.args['new_receipt'].rsplit(b'\n', 2)[0] + b'\n'
        with self.assertRaisesRegex(ValueError, 'incomplete_receipt'):
            post.review_after_exit(**self.args)

    def test_changed_old_receipt_and_evidence_pin_are_rejected(self):
        args = copy.deepcopy(self.args)
        args['old_receipts'][r'f:\verify\receipt'] += b'{}\n'
        with self.assertRaisesRegex(ValueError, 'old_receipt_changed'): post.review_after_exit(**args)
        args = copy.deepcopy(self.args); args['closure_pin'] = '0' * 64
        with self.assertRaisesRegex(ValueError, 'closure_pin_mismatch'): post.review_after_exit(**args)

    def test_history_reference_requires_exact_independently_verified_reference(self):
        ref = {'domain': 'go-tool-archive-history-v1', 'manifest_path': r'f:\history\manifest.json',
               'manifest_sha256': 'b' * 64, 'profile_id': 'go-tool', 'batch_id': 'wb',
               'entry_index': 28742, 'role': 'destination', 'source_path': r'f:\source\one.bin',
               'destination_path': self.first, 'size': 4, 'sha256': 'a' * 64,
               'evidence_sha256': 'c' * 64}
        decision = json.loads(self.args['decision_bytes'])
        decision['targets'][0]['history_refs'] = [ref]
        raw = canon(decision); pin = sha(raw)
        manifest = retire.manual_v1_draft(raw, pin)
        old_new = self.args['new_binding']
        new_binding = dict(old_new); new_binding.pop('binding_sha256')
        new_binding['manifest_sha256'] = sha(manifest); seal(new_binding)
        self.args.update(decision_bytes=raw, decision_pin=pin, new_manifest=manifest,
                         new_binding=new_binding, new_binding_pin=new_binding['binding_sha256'],
                         new_receipt=receipt(new_binding, post._rows(manifest)))
        with self.assertRaisesRegex(ValueError, 'history_reference_set_mismatch'):
            post.review_after_exit(**self.args)
        result = post.review_after_exit(**self.args, verified_history_refs=[ref])
        self.assertEqual(result['history_references_checked'], 1)
        with self.assertRaisesRegex(ValueError, 'duplicate_history_reference'):
            post.review_after_exit(**self.args, verified_history_refs=[ref, ref])


if __name__ == '__main__': unittest.main()
