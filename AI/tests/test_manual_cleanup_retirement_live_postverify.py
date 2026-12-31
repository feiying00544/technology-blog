"""Synthetic tests for the lock-bound post-retirement entry point."""
from contextlib import contextmanager, nullcontext
import copy
import hashlib
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from AI.tools.storage import history_exit_review
from AI.tools.storage.legacy import manual_cleanup_retirement as retirement
from AI.tools.storage.legacy import manual_cleanup_retirement_live_postverify as subject
from AI.tools.storage.legacy.manual_cleanup_retirement_postverify import _rows
from test_manual_cleanup_retirement_mixed_postverify import MixedPostverifyTests, canonical, receipt, seal, sha, source


class FixedLease(dict):
    def recheck(self): pass


class HistoryLease(dict):
    def recheck(self): pass


class Protection:
    def __init__(self, core):
        self.core = core; self.names = {'binding.json'}
        self.bytes = {str(core.binding_path): hashlib.sha256(core.raw_binding).digest()}
    def validate_records(self, records):
        if records != [(self.core.binding_path, self.core.binding)]: raise ValueError('registry_changed')
    def recheck(self): pass
    def close(self, verify=False): pass


class FakeCore:
    PROJECT = Path('F:/project')
    def __init__(self, binding, manifest, receipt_data):
        self.token = object(); self.binding = binding; self.manifest = manifest
        self.binding_path = Path('F:/verify/binding.json'); self.raw_binding = b'binding'
        self.data = {self.key(str(self.binding_path)): self.raw_binding,
                     self.key('F:/project/.local/preserved/manual-retirement/manual-v1.csv'): manifest,
                     self.key('F:/verify/pin.json'): b'pin', self.key('F:/verify/receipt.jsonl'): receipt_data}
    def operation_lock(self): return nullcontext()
    def operation_lock_token(self): return self.token
    def operation_lock_held(self): return True
    def binding_filename(self, session, batch): return self.binding_path
    def load_binding(self, path): return self.binding
    def read_pin(self, binding): return binding['binding_sha256']
    def receipt_path(self, path): return 'F:/verify/receipt.jsonl'
    def read_control(self, path, expected=None, **kwargs):
        raw = self.data[self.key(str(path))]
        if expected is not None and sha(raw) != expected: raise ValueError('digest_mismatch')
        return raw
    def key(self, path): return str(path).replace('/', '\\').lower()
    def valid_path(self, path): return str(path)
    def directory_services(self): return None, SimpleNamespace(GroupProtectionIndex=Protection), None
    def list_bindings(self): return [(self.binding_path, self.binding)]
    def physical_binding_names(self): return {'binding.json'}
    def pin_filename(self, binding): return 'F:/verify/pin.json'
    def get_info(self, handle, directory): return (1, 2, len(handle), 0, 0, 0, 1)
    def read_handle(self, handle, limit): return sha(handle), handle


class FakeHandles:
    core = None
    def open_index_readonly(self, path): return self.core.data[self.core.key(path)]
    def close(self, handle): pass


class LivePostverifyTests(unittest.TestCase):
    def setUp(self):
        fixture = MixedPostverifyTests(); fixture.setUp()
        target = copy.deepcopy(json.loads(fixture.args['decision_bytes'])['targets'][3])
        self.decision = canonical({'version':1, 'targets':[target]})
        self.pin = sha(self.decision); self.manifest = retirement.manual_v1_draft(self.decision, self.pin)
        rows = _rows(self.manifest)
        self.binding = seal({'schema':'manual-v1', 'session':'s', 'batch':'b', 'count':1,
            'manifest_sha256':sha(self.manifest), 'candidate_paths':[target['path']],
            'candidate_roots':[rows[0]['root']], 'keeper_paths':[],
            'snapshot':{'files':{target['path']:[target['volume'], target['file_id'], target['size']]}},
            'manifest_path':'F:/project/.local/preserved/manual-retirement/manual-v1.csv'})
        self.receipt = receipt(self.binding, rows)
        self.core = FakeCore(self.binding, self.manifest, self.receipt); FakeHandles.core = self.core
        self.fixed = {'decision_bytes':self.decision, 'decision_sha256':self.pin,
                      'manifest_bytes':self.manifest, 'manifest_sha256':sha(self.manifest),
                      'manifest_path':self.binding['manifest_path']}
        self.history = HistoryLease(verified_history_refs=target['history_refs'])
        self.disposition = SimpleNamespace(core=self.core, PROJECT=self.core.PROJECT,
            history_pin=lambda:'p', load_history=lambda *a:'policy',
            history_guard=lambda *a:nullcontext('held'), HistorySelection=lambda *a:'selection')
        self.observations = {target['path']:{'state':'missing'}}
        self.patches = [
            patch.object(retirement, 'hold_fixed_retirement_controls', lambda core:nullcontext(FixedLease(self.fixed))),
            patch.object(retirement, 'read_fixed_history_inventories', lambda *a:{}),
            patch.object(retirement, 'verify_no_directory_obligations', lambda *a:'none'),
            patch.object(retirement, 'registry_keeper_references', lambda *a:[]),
            patch.object(retirement, 'registry_root_references', lambda *a:[]),
            patch.object(subject, '_binding_matches', lambda *a:True),
            patch.object(subject, 'WindowsHandles', FakeHandles),
            patch.object(subject, 'pinned_directory_chain', lambda path:nullcontext()),
            patch.object(subject, '_observations', lambda *a:(self.observations, lambda:None)),
            patch.object(history_exit_review, 'hold_reviewed_history_postverify',
                         lambda *a:nullcontext(self.history), create=True),
        ]
        for item in self.patches: item.start(); self.addCleanup(item.stop)

    def test_completed_receipt_reaches_held_history_and_real_comparator(self):
        result = subject.review_completed_fixed(self.disposition, 's', 'b')
        self.assertEqual((result['retired'], result['history_references_checked']), (1, 1))
        self.assertFalse(result['canExecute']); self.assertFalse(result['old_verify_allowed'])

    def test_incomplete_receipt_is_refused_before_history(self):
        self.core.data[self.core.key('F:/verify/receipt.jsonl')] = self.receipt[:-1]
        with self.assertRaisesRegex(ValueError, 'incomplete_receipt'):
            subject.review_completed_fixed(self.disposition, 's', 'b')

    def test_missing_observation_and_reference_fail_closed(self):
        self.observations.clear()
        with self.assertRaisesRegex(ValueError, 'observations_incomplete'):
            subject.review_completed_fixed(self.disposition, 's', 'b')
        self.observations = {json.loads(self.decision)['targets'][0]['path']:{'state':'missing'}}
        self.history['verified_history_refs'] = []
        with self.assertRaisesRegex(ValueError, 'history_reference_set_mismatch'):
            subject.review_completed_fixed(self.disposition, 's', 'b')

    def test_unreviewed_legacy_intersection_is_refused(self):
        target = json.loads(self.decision)['targets'][0]
        ref = {'keeper_path':target['path'], 'volume':target['volume'], 'file_id':target['file_id'],
               'binding_path':'f:\\verify\\old'}
        with self.assertRaisesRegex(ValueError, 'legacy_source_not_independently_pinned'):
            subject._source_paths([target], [ref], [])

    def test_rebuilds_old_none_closure_and_rejects_changed_pin(self):
        old, _, refs, root, _ = source(1, 2)
        binding = dict(old['binding'], manifest_path='f:\\verify\\manifest',
                       directories_path=None, directories_sha256=None)
        closure = json.loads(old['closure_bytes']); del closure['directory_closure']
        expected = sha(canonical(closure))
        receipt_path = next(iter(old['receipts']))
        raw = {'f:\\verify\\manifest':old['manifest'], receipt_path:old['receipts'][receipt_path]}
        core = SimpleNamespace(load_binding=lambda p:binding, read_pin=lambda b:b['binding_sha256'],
            load_manifest=lambda *a:({'schema':'manual-v1','rows':[{},{}]}, None, None),
            read_control=lambda p, *a:raw[str(p)], receipt_path=lambda p:receipt_path,
            exists_checked=lambda p:True, key=lambda p:str(p).lower(), valid_path=lambda p:str(p),
            pin_filename=lambda b:'f:\\verify\\pin', directory_services=lambda:(None, object(), None))
        inventory = ({'plan':[], 'recovery':[], 'pin':[], 'receipt':[]}, {})
        with patch.object(subject.directories, '_inventory', return_value=inventory), \
             patch.object(retirement, 'keeper_references', return_value=refs), \
             patch.object(retirement, 'binding_root_references', return_value=[root]), \
             patch.object(retirement, 'verify_no_directory_obligations', return_value=old['directory_absence_proof']):
            result, _, _ = subject._old_source(core, Path(closure['binding_path']), expected)
            self.assertEqual(result['closure_bytes'], canonical(closure))
            with self.assertRaisesRegex(ValueError, 'legacy_closure_digest_or_inventory_changed'):
                subject._old_source(core, Path(closure['binding_path']), '0'*64)

    def test_live_observations_recheck_missing_and_surviving_keeper(self):
        self.patches[8].stop()
        old, targets, _, _, _ = source(1, 2)
        target = targets[0]; live = {'created':False}; guards = []
        class Guard:
            def __init__(self): self.files = {}; self.checked = False; guards.append(self)
            def file(self, path, size, digest, candidate=False):
                self.files[path] = ('handle', (1, 11, 4, 0, 0, 0, 1))
            def verify_file(self, path, digest): self.checked = True
            def close(self): pass
        def exists(path):
            return live['created'] if path == target['path'] else not path.endswith('.bin')
        core = SimpleNamespace(key=lambda p:p.lower(), valid_path=lambda p:p, exists_checked=exists, Guard=Guard)
        from contextlib import ExitStack
        with patch.object(subject, 'pinned_directory_chain', lambda p:nullcontext()), ExitStack() as stack:
            observations, recheck = subject._observations(core, [target], [old], stack)
            self.assertEqual(observations[targets[1]['path']]['file_id'], 11)
            recheck(); self.assertTrue(guards[0].checked)
            live['created'] = True
            with self.assertRaisesRegex(ValueError, 'expected_missing_not_verified'): recheck()

    def test_rebuilds_v1_controls_and_rejects_missing_directory_receipt(self):
        old, _, refs, root, _ = source(2)
        digest = 'e'*64
        binding = dict(old['binding'], manifest_path='f:\\verify\\manifest',
                       directories_path=None, directories_sha256=None)
        receipt_path = next(iter(old['receipts']))
        paths = {name:'f:\\verify\\' + name for name in ('plan','recovery','pin','receipt')}
        paths['pin'] = 'f:\\verify\\directory-pin'
        paths['receipt'] = 'f:\\verify\\directory-receipt'
        controls = [root['binding_path'], binding['manifest_path'], 'f:\\verify\\file-pin',
                    receipt_path] + list(paths.values())
        raw = {p:p.encode() for p in controls}
        raw[binding['manifest_path']] = old['manifest']; raw[receipt_path] = old['receipts'][receipt_path]
        closure = json.loads(old['closure_bytes'])
        closure['directory_closure']['controls'] = sorted(
            ({'path':p, 'sha256':sha(raw[p])} for p in controls), key=lambda x:x['path'])
        plan = {'platform_plan':{'items':[{'path':'f:\\x'}], 'mode':'completed'},
                'file_receipt_sha256':sha(raw[receipt_path])}
        parsed_receipts = []
        flow = SimpleNamespace(load_exact_plan=lambda *a:(plan, paths), read_directory_pin=lambda *a:None,
                               parse_directory_receipt=lambda *a:parsed_receipts.append(a))
        core = SimpleNamespace(load_binding=lambda p:binding, read_pin=lambda b:b['binding_sha256'],
            load_manifest=lambda *a:({'schema':'manual-v1','rows':[{}]}, None, None),
            read_control=lambda p, *a:raw[str(p)], receipt_path=lambda p:receipt_path,
            exists_checked=lambda p:True, key=lambda p:str(p).lower(), valid_path=lambda p:str(p),
            pin_filename=lambda b:'f:\\verify\\file-pin', directory_services=lambda:(None,flow,None))
        inventory = ({'plan':[digest], 'recovery':[digest], 'pin':[digest],
                      'receipt':['directory-receipt']}, {})
        with patch.object(subject.directories, '_inventory', return_value=inventory), \
             patch.object(retirement, 'keeper_references', return_value=refs), \
             patch.object(retirement, 'binding_root_references', return_value=[root]):
            reconstructed, _, _ = subject._old_source(core, Path(root['binding_path']), sha(canonical(closure)))
            self.assertEqual(reconstructed['closure_bytes'], canonical(closure))
            self.assertEqual(len(parsed_receipts), 1)
            broken = copy.deepcopy(inventory); broken[0]['receipt'] = []
            with patch.object(subject.directories, '_inventory', return_value=broken):
                with self.assertRaisesRegex(ValueError, 'directory_controls_incomplete_or_ambiguous'):
                    subject._old_source(core, Path(root['binding_path']), sha(canonical(closure)))


if __name__ == '__main__': unittest.main()
