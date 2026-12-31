"""Synthetic mixed-source post-retirement evidence comparison."""
import copy
import csv
import hashlib
import io
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from AI.tools.storage.legacy import manual_cleanup_retirement as retirement
from AI.tools.storage.legacy import manual_cleanup_retirement_postverify as common
from AI.tools.storage.legacy import manual_cleanup_retirement_mixed_postverify as subject


def canonical(value): return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(',', ':')).encode()
def sha(value): return hashlib.sha256(value).hexdigest()
def seal(value): value['binding_sha256'] = sha(canonical(value)); return value


def receipt(binding, rows):
    events = [{'event':'start', 'binding_sha256':binding['binding_sha256'],
               'manifest_sha256':binding['manifest_sha256'], 'count':len(rows)}]
    for row in rows:
        events.extend([{'event':'intent', 'path':row['archive_path'], 'size':int(row['bytes']),
                        'sha256':row['sha256']}, {'event':'success', 'path':row['archive_path']}])
    events.append({'event':'complete', 'count':len(rows)})
    return b''.join(canonical(e) + b'\n' for e in events)


def source(index, count=1):
    root = 'f:\\archive\\old' + str(index)
    fields = ['archive_path', 'root', 'bytes', 'sha256', 'keepers_json', 'purpose', 'rebuild_basis', 'loss_description']
    pairs = [(root + '\\old' + str(i) + '.bin', root + '\\keeper' + str(i) + '.bin', index * 10 + i)
             for i in range(count)]
    rows = [dict(zip(fields, [old, root, '4', 'a' * 64, json.dumps([keeper]), 'test', '', '']))
            for old, keeper, _ in pairs]
    stream = io.StringIO(newline=''); w = csv.DictWriter(stream, fields, lineterminator='\n'); w.writeheader(); w.writerows(rows)
    manifest = stream.getvalue().encode()
    binding = seal({'schema':'manual-v1','session':'session','batch':'batch'+str(index),
                    'count':count,'manifest_sha256':sha(manifest),
                    'candidate_paths':[p[0] for p in pairs],'candidate_roots':[root],
                    'keeper_paths':[p[1] for p in pairs],
                    'snapshot':{'files':{keeper:[1,fid,4] for _,keeper,fid in pairs},
                                'directories':{root:[1,100+index]}}})
    raw_receipt = receipt(binding, rows); bpath = 'f:\\verify\\binding' + str(index)
    refs = [{'domain':'legacy','binding_path':bpath,'binding_sha256':binding['binding_sha256'],
             'manifest_sha256':binding['manifest_sha256'],'keeper_path':keeper,'volume':1,'file_id':fid,
             'size':4,'sha256':'a'*64,'role':'row_keeper','candidate_path':old} for old,keeper,fid in pairs]
    rootref = {'domain':'legacy','binding_path':bpath,'binding_sha256':binding['binding_sha256'],
               'manifest_sha256':binding['manifest_sha256'],'role':'candidate_root','root_path':root,
               'volume':1,'file_id':100+index}
    directory = ({'version':1,'mode':'v1','plan_sha256':'e'*64,
                  'controls':[{'path':'f:\\verify\\directory-control','sha256':'f'*64}]}
                 if index==2 else {'version':1,'mode':'none','controls':[]})
    closure = canonical({'binding_path':bpath,'binding_sha256':binding['binding_sha256'],
                         'manifest_sha256':binding['manifest_sha256'],
                         'receipts':[{'path':'f:\\verify\\receipt'+str(index),'sha256':sha(raw_receipt)}],
                         'references':refs,'roots':[rootref],'directory_closure':directory})
    pin = sha(closure)
    targets = [{'path':ref['keeper_path'],'volume':1,'file_id':ref['file_id'],'size':4,'sha256':'a'*64,
                'loss':'No recovery copy promised.',
                'legacy_refs':[dict(ref,source_evidence_sha256=pin),dict(rootref,source_evidence_sha256=pin)],
                'history_refs':[]} for ref in refs]
    absence = None if index == 2 else {'batch_identity':sha(canonical([binding['session'],binding['batch'],binding['binding_sha256']])),
                                      'supplement_fingerprint':'d'*64,'directory_controls':'absent'}
    data = {'binding':binding,'binding_pin':binding['binding_sha256'],'manifest':manifest,
            'receipts':{'f:\\verify\\receipt'+str(index):raw_receipt},'closure_bytes':closure,
            'closure_pin':pin,'directory_absence_proof':absence}
    return data, targets, refs, rootref, [p[0] for p in pairs]


class MixedPostverifyTests(unittest.TestCase):
    def setUp(self):
        a, ta, ra, rta, oa = source(1, 2); b, tb, rb, rtb, ob = source(2)
        targets = ta + tb; history = []
        wb = targets[-1]
        wbref = {'domain':'go-tool-archive-history-v1','manifest_path':'f:\\history\\wb\\manifest.json',
                 'manifest_sha256':'b'*64,'profile_id':'go-tool','batch_id':'wb','entry_index':28742,
                 'role':'destination','source_path':'f:\\source\\wb.exe','destination_path':wb['path'],
                 'size':4,'sha256':'a'*64,'evidence_sha256':'c'*64}
        wb['history_refs'].append(wbref); history.append(wbref)
        for i in range(22):
            path = 'f:\\archive\\formal\\file' + str(i) + '.test'
            ref = {'domain':'go-tool-archive-history-v1','manifest_path':'f:\\history\\manifest.json',
                   'manifest_sha256':'b'*64,'profile_id':'go-tool','batch_id':'04','entry_index':i,
                   'role':'destination','source_path':'f:\\source\\file'+str(i)+'.test',
                   'destination_path':path,'size':4,'sha256':'a'*64,'evidence_sha256':'c'*64}
            targets.append({'path':path,'volume':1,'file_id':i+1000,'size':4,'sha256':'a'*64,
                            'loss':'Recovery obligation ended.','legacy_refs':[],'history_refs':[ref]})
            history.append(ref)
        decision = canonical({'version':1,'targets':targets}); pin = sha(decision)
        manifest = retirement.manual_v1_draft(decision,pin);rows=common._rows(manifest)
        binding = seal({'schema':'manual-v1','count':25,'manifest_sha256':sha(manifest),
                        'candidate_paths':[t['path'] for t in targets],
                        'candidate_roots':sorted({r['root'] for r in rows}),'keeper_paths':[],
                        'snapshot':{'files':{t['path']:[t['volume'],t['file_id'],t['size']] for t in targets}}})
        self.args = {'decision_bytes':decision,'decision_pin':pin,'binding':binding,
                     'binding_pin':binding['binding_sha256'],'manifest':manifest,'receipt':receipt(binding,rows),
                     'sources':[a,b],'verified_registry_keeper_refs':ra+rb,
                     'verified_registry_root_refs':[rta,rtb],'verified_history_refs':history,
                     'observations':{p:{'state':'missing'} for p in oa+ob+[t['path'] for t in targets]}}

    def test_two_sources_wb_and_22_formal_members(self):
        result=subject.review_mixed_after_exit(**self.args)
        self.assertEqual((result['retired'],result['legacy_sources'],result['history_references_checked']), (25,2,23))
        self.assertFalse(result['canExecute']);self.assertFalse(result['old_verify_allowed'])

    def test_missing_source_or_history_reference_is_refused(self):
        args=copy.deepcopy(self.args);args['sources'].pop()
        with self.assertRaisesRegex(ValueError,'legacy_source_not_verified'):subject.review_mixed_after_exit(**args)
        args=copy.deepcopy(self.args);args['verified_history_refs'].pop()
        with self.assertRaisesRegex(ValueError,'history_reference_set_mismatch'):subject.review_mixed_after_exit(**args)

    def test_extra_or_mismatched_registry_reference_is_refused(self):
        args=copy.deepcopy(self.args);args['verified_registry_keeper_refs'].pop()
        with self.assertRaisesRegex(ValueError,'legacy_reference_set_mismatch'):subject.review_mixed_after_exit(**args)
        args=copy.deepcopy(self.args);args['verified_registry_keeper_refs'][0]['file_id']=999
        with self.assertRaisesRegex(ValueError,'legacy_keeper_identity_or_path_conflict'):subject.review_mixed_after_exit(**args)

    def test_receipt_or_observation_missing_fails_closed(self):
        args=copy.deepcopy(self.args);args['receipt']=args['receipt'].rsplit(b'\n',2)[0]+b'\n'
        with self.assertRaisesRegex(ValueError,'incomplete_receipt'):subject.review_mixed_after_exit(**args)
        args=copy.deepcopy(self.args);args['observations'].pop(next(iter(args['observations'])))
        with self.assertRaisesRegex(ValueError,'observations_incomplete'):subject.review_mixed_after_exit(**args)

    def test_absence_proof_and_v1_mode_cannot_be_forged_or_dropped(self):
        args=copy.deepcopy(self.args);args['sources'][0]['directory_absence_proof']=None
        with self.assertRaisesRegex(ValueError,'directory_absence_not_verified'):
            subject.review_mixed_after_exit(**args)
        args=copy.deepcopy(self.args);args['sources'][1]['directory_absence_proof']={}
        with self.assertRaisesRegex(ValueError,'directory_closure_not_supported'):
            subject.review_mixed_after_exit(**args)


if __name__ == '__main__': unittest.main()
