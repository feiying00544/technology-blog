"""Pure in-memory tests of review-only archive suggestions."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import storage_profiles as profiles
import storage_classification as classification

ROOT = r'F:\tmp\go-tool-session-build-example\wb-' + '1' * 32
CACHE = 'gocache/ab/' + 'ab' + '0' * 62 + '-d'


def evaluate(path=CACHE, source=ROOT, *, status='complete', guard=None, kind='file'):
    row = {'root_id': 'r', 'path': path, 'kind': kind, 'size_bytes': 3}
    manifest = {'sources': [{'root_id': 'r', 'path': source}], 'status': status}
    with patch.object(classification.storage_git_guard, 'build_guard', return_value={}), \
            patch.object(classification.storage_git_guard, 'guard_row', return_value=(guard or {
                'git_state': 'unverified', 'guard_tier': '', 'guard_reason': 'test'})):
        summary, rows = classification.build_classification(manifest, [row], {'r': 'go-tool'})
    return summary, rows[0]


class SuggestionTests(unittest.TestCase):
    def test_candidate_is_never_executable(self):
        summary, row = evaluate()
        self.assertEqual(row['archive_suggestion'], 'ordinary_candidate')
        self.assertFalse(row['executable'])
        self.assertTrue(row['required_evidence'])
        self.assertEqual(row['tier'], 'E')
        self.assertEqual(summary['authority'], 'review_only_no_move_or_delete')
        self.assertEqual(summary['execution_candidates'], 0)

    def test_patterns_are_narrow_and_case_sensitive(self):
        for path in ('tmp/go-build12/b123/_pkg_.a', 'tmp/go-build2/b1/importcfg.link'):
            self.assertEqual(evaluate(path)[1]['archive_suggestion'], 'ordinary_candidate')
        for path in (CACHE.upper(), CACHE.replace('gocache/ab/', 'gocache/ac/'),
                     'tmp/go-build2/b1/secret.key', 'tmp/go-build2/b1/config.json',
                     'gomodcache/cache/download/example.txt', 'out/other.exe'):
            self.assertEqual(evaluate(path)[1]['archive_suggestion'], 'retain', path)
        self.assertEqual(evaluate(source=ROOT.replace('wb-', 'wb-A'))[1]['archive_suggestion'], 'retain')
        for path in ('gomodcache/cache/download/example.mod', 'gomodcache/cache/download/a.zip', 'out/go-tool.exe'):
            item = evaluate(path)[1]
            self.assertEqual(item['archive_suggestion'], 'ordinary_candidate')
            self.assertFalse(item['executable'])
            self.assertGreaterEqual(len(item['required_evidence']), 5)

    def test_incomplete_protected_and_directories_retain(self):
        self.assertEqual(evaluate(status='partial')[1]['archive_suggestion'], 'retain')
        self.assertEqual(evaluate(kind='directory')[1]['archive_suggestion'], 'retain')
        for tier in ('D', 'E'):
            guard = {'git_state': 'tracked', 'guard_tier': tier, 'guard_reason': 'protected'}
            self.assertEqual(evaluate(guard=guard)[1]['archive_suggestion'], 'retain')

    def test_recognized_evidence_requires_review(self):
        summary, row = evaluate('verify/check/report.json', source=r'F:\code\go-tool')
        self.assertEqual(row['archive_suggestion'], 'recoverable_review')
        self.assertFalse(row['executable'])
        self.assertEqual(summary['execution_candidates'], 0)
        self.assertEqual(evaluate('verify/check/report.json', source=r'F:\code\go-tool',
                                  status='partial')[1]['archive_suggestion'], 'retain')


if __name__ == '__main__':
    unittest.main()
