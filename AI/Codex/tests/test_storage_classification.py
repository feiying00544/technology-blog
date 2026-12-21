import sys
import io
import json
from types import SimpleNamespace
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import storage_classification as classification
import storage_inventory_v2 as inventory


def base(row, context):
    tier = {'file': 'A', 'directory': 'A', 'skipped': 'E', 'error': 'E'}[row['kind']]
    if row['path'].endswith('keep'):
        tier = 'D'
    return dict(tier=tier, rule='original', purpose='test', keep_reason='test', rebuild='unknown', review='review')


def guard(row, context):
    return dict(git_state='unverified', guard_tier='E' if row['path'].endswith('guarded') else '', guard_reason='test')


class ClassificationTests(unittest.TestCase):
    def classify(self, rows, status='complete'):
        manifest = {'sources': [{'root_id': 'r', 'path': '/source'}], 'status': status, 'manifest_sha256': 'digest'}
        with patch.object(classification.storage_profiles, 'build_context', return_value={}), \
             patch.object(classification.storage_profiles, 'classify', side_effect=base), \
             patch.object(classification.storage_git_guard, 'build_guard', return_value={}), \
             patch.object(classification.storage_git_guard, 'guard_row', side_effect=guard):
            return classification.build_classification(manifest, rows, {})

    def test_nested_mixed_subtree_and_guard_cannot_be_downgraded(self):
        rows = [dict(root_id='r', path='', kind='directory'),
                dict(root_id='r', path='d', kind='directory'),
                dict(root_id='r', path='d/a', kind='file', size_bytes=5),
                dict(root_id='r', path='d/keep', kind='file', size_bytes=7),
                dict(root_id='r', path='guarded', kind='file', size_bytes=3),
                dict(root_id='r', path='empty', kind='directory')]
        summary, result = self.classify(rows)
        root, child = result[0], result[1]
        self.assertEqual((root['summary']['files'], root['summary']['logical_bytes']), (3, 15))
        self.assertEqual(child['subtree']['D'], {'files': 1, 'bytes': 7})
        self.assertEqual((child['tier'], root['tier']), ('D', 'D'))
        self.assertEqual(result[4]['rule'], 'original')
        self.assertEqual(summary['execution_candidates'], 0)
        self.assertEqual(result[5]['summary']['files'], 0)

    def test_partial_coverage_and_skipped_reason(self):
        _, result = self.classify([dict(root_id='r', path='', kind='directory'),
                                   dict(root_id='r', path='blocked', kind='skipped', reason='excluded')], 'partial')
        self.assertEqual(result[0]['tier'], 'E')
        self.assertEqual(result[0]['summary']['unscanned_reasons'], {'excluded': 1})
        self.assertEqual(result[0]['summary']['coverage'], 'partial')

    def test_status_accounts_for_unscanned_changes_and_repo_failure(self):
        rows = [dict(root_id='r', path='', kind='directory')]
        manifest = {'sources': [{'root_id': 'r', 'path': '/source'}], 'status': 'complete',
                    'checkpoint': {'exhausted': True}, 'changes': []}
        with patch.object(classification.storage_profiles, 'build_context', return_value={}), \
             patch.object(classification.storage_profiles, 'classify', side_effect=base), \
             patch.object(classification.storage_git_guard, 'build_guard', return_value={'state': 'unknown'}), \
             patch.object(classification.storage_git_guard, 'guard_row', side_effect=guard):
            summary, _ = classification.build_classification(manifest, rows, {})
            self.assertEqual(summary['status'], 'complete')
            summary, _ = classification.build_classification(manifest, rows, {}, repos={'r': '/source'})
            self.assertEqual(summary['status'], 'partial')
            for change in ({'changes': [{'reason': 'identity_changed'}]},
                           {'checkpoint': {'exhausted': False}}, {'status': 'partial'}):
                summary, _ = classification.build_classification({**manifest, **change}, rows, {})
                self.assertEqual(summary['status'], 'partial')
            summary, result = classification.build_classification(manifest, rows + [dict(root_id='r', path='broken', kind='error', reason='private/path')], {})
            self.assertEqual(summary['status'], 'partial')
            self.assertEqual(summary['unscanned_reasons'], {'error': 1})
            self.assertNotIn('private/path', json.dumps(summary))
            self.assertEqual(result[1]['reason'], 'private/path')
            self.assertEqual(result[0]['summary']['unscanned_reasons'], {'error': 1})

    def test_protect_windows_separators_are_normalized(self):
        self.assertEqual(classification.parse_mappings([r'r=one\two'], repeated=True), {'r': ['one/two']})

    def test_dispatch_partial_exit_and_default_profiles(self):
        sink = io.TextIOWrapper(io.BytesIO(), encoding='utf-8')
        with patch.object(classification, 'classify_cli', return_value={'status': 'partial'}), patch.object(sys, 'stdout', sink):
            code = inventory.main(['classify', '--manifest', str(Path.cwd() / 'manifest.json')])
        self.assertEqual(code, 2)

    def test_output_overlap_checks_all_sources_before_opening_parent(self):
        root = Path.cwd()
        source1 = {'root_id': 'r', 'path': str(root / 'one')}
        source2 = {'root_id': 'other', 'path': str(root / 'other')}
        manifest = {'sources': [source1], 'all_sources': [source1, source2]}
        args = SimpleNamespace(manifest=root / 'report' / 'manifest.json', profile=[], repo=[], protect=[], output=root / 'other' / 'out.jsonl.gz')
        with patch.object(classification.v2_manifest, 'load_report', return_value=(manifest, [])), \
             patch.object(classification.v2_manifest, '_metadata'), \
             patch.object(classification, 'build_classification', return_value=({'status': 'complete'}, [])), \
             patch.object(inventory, '_ordinary_directory') as directory:
            with self.assertRaisesRegex(ValueError, 'output overlaps source tree'):
                classification.classify_cli(args)
            directory.assert_not_called()
            args.output = root / 'report' / 'out.jsonl.gz'
            with self.assertRaisesRegex(ValueError, 'output overlaps input report tree'):
                classification.classify_cli(args)
            directory.assert_not_called()

    def test_output_volume_is_checked_against_local_sources_only(self):
        root = Path.cwd()
        local = {'root_id': 'r', 'path': str(root / 'one'), 'physical_volume': 'volume-one'}
        other = {'root_id': 'other', 'path': str(root / 'other'), 'physical_volume': 'volume-two'}
        manifest = {'sources': [local], 'all_sources': [local, other]}
        args = SimpleNamespace(manifest=root / 'report' / 'manifest.json', profile=[], repo=[], protect=[], output=root / 'output' / 'out.jsonl.gz')
        with patch.object(classification.v2_manifest, 'load_report', return_value=(manifest, [])), \
             patch.object(classification.v2_manifest, '_metadata'), \
             patch.object(classification, 'build_classification', return_value=({'status': 'complete'}, [])), \
             patch.object(inventory, '_ordinary_directory', side_effect=lambda p: p), \
             patch.object(inventory, '_physical_volume', return_value='volume-two') as volume, \
             patch.object(classification.os, 'open', side_effect=OSError('creation sentinel')) as open_file:
            with self.assertRaisesRegex(ValueError, 'physical volume'):
                classification.classify_cli(args)
            open_file.assert_not_called()
            volume.assert_called_once_with(args.output.parent)
            volume.return_value = 'volume-one'
            with self.assertRaisesRegex(OSError, 'creation sentinel'):
                classification.classify_cli(args)
            open_file.assert_called_once()

    def test_missing_source_volume_blocks_output_creation(self):
        root = Path.cwd()
        source = {'root_id': 'r', 'path': str(root / 'one')}
        manifest = {'sources': [source]}
        args = SimpleNamespace(manifest=root / 'report' / 'manifest.json', profile=[], repo=[], protect=[], output=root / 'output' / 'out.jsonl.gz')
        with patch.object(classification.v2_manifest, 'load_report', return_value=(manifest, [])), \
             patch.object(classification.v2_manifest, '_metadata'), \
             patch.object(classification, 'build_classification', return_value=({'status': 'complete'}, [])), \
             patch.object(inventory, '_ordinary_directory', side_effect=lambda p: p), \
             patch.object(inventory, '_physical_volume', return_value='volume-one'), \
             patch.object(classification.os, 'open') as open_file:
            with self.assertRaisesRegex(ValueError, 'physical volume'):
                classification.classify_cli(args)
            open_file.assert_not_called()

    def test_invalid_mapping_rejected(self):
        with self.assertRaises(ValueError):
            classification.parse_mappings(['r=one', 'r=two'])
        with self.assertRaises(classification.asset.AssetError):
            classification.parse_mappings(['r=../outside'], repeated=True)


if __name__ == '__main__':
    unittest.main()

