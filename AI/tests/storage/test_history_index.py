"""Memory-only tests for the offline archive path index."""
import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location(
    "history_index", Path(__file__).resolve().parents[2] / "tools" / "storage" / "history_index.py")
index_module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(index_module)


class ConflictIndexTest(unittest.TestCase):
    def setUp(self):
        self.index = index_module.ConflictIndex(((r"F:\repo\verify", r"F:\tmp\archive\verify"),
                                                 (r"F:\repo\output", r"F:\tmp\archive\output")))
        self.index.add_mapping(r"F:\repo\verify\a\file", r"F:\repo\output\b\file")
        self.index.add_keeper(r"F:\repo\output\keepers\shared")

    def test_endpoints_and_ancestor_both_directions(self):
        for path in (r"f:\REPO\verify\a\file", r"F:\repo\verify\a",
                     r"F:\repo\verify\a\file\child", r"F:\repo\output\b\file"):
            self.assertTrue(self.index.mapping_conflicts(path, r"F:\other\new"))
        self.assertFalse(self.index.mapping_conflicts(r"F:\repo\verify\unrelated", r"F:\other\new"))

    def test_aliases_apply_to_both_sides(self):
        self.assertTrue(self.index.mapping_conflicts(r"F:\tmp\archive\verify\a\file", r"F:\other\new"))
        self.assertTrue(self.index.mapping_conflicts(r"F:\other\new", r"F:\tmp\archive\output\b"))
        self.assertTrue(self.index.mapping_conflicts(r"F:\tmp\archive\output\keepers\shared\child", r"F:\other\new"))
        self.assertTrue(self.index.keeper_conflicts(r"F:\tmp\archive\verify\a"))

    def test_shared_keeper_alone_is_not_a_conflict(self):
        self.assertFalse(self.index.keeper_conflicts(r"F:\repo\output\keepers\shared"))
        self.assertTrue(self.index.mapping_conflicts(r"F:\repo\output\keepers", r"F:\other\new"))

    def test_validated_manifest_paths_and_conflicts(self):
        index = index_module.ConflictIndex()
        record = {'sourceRoot': {'canonicalPath': r'F:\root'},
                  'destinationRoot': {'canonicalPath': r'F:\dest'},
                  'entries': [{'sourceRelativePath': 'a/file', 'destinationRelativePath': 'b/file',
                               'identicalRetainedPath': 'keepers/shared'}],
                  'retainedPaths': ['keepers/other']}
        index.add_validated_manifest(record)
        self.assertTrue(index.mapping_conflicts(r'F:\dest\b', r'F:\other\new'))
        self.assertTrue(index.mapping_conflicts(r'F:\root\keepers\shared\child', r'F:\other\new'))
        self.assertTrue(index.mapping_conflicts(r'F:\root\keepers\other', r'F:\other\new'))
        self.assertFalse(index.keeper_conflicts(r'F:\root\keepers\shared'))
        for bad in (r'F:\absolute', '../outside', 'a//file', 'a/file:stream', 'NUL.txt'):
            record['entries'][0]['sourceRelativePath'] = bad
            before = (len(index.mappings), len(index.keepers))
            with self.assertRaises(ValueError):
                index.add_validated_manifest(record)
            self.assertEqual(before, (len(index.mappings), len(index.keepers)))

    def test_cross_batch_checks_both_endpoints_and_keepers_without_mutation(self):
        index = index_module.ConflictIndex(((r'F:\old\output\early',
                                             r'F:\archive\verify\early'),))
        first = {'sourceRoot': {'canonicalPath': r'F:\old\output\early'},
                 'destinationRoot': {'canonicalPath': r'F:\archive\other'},
                 'entries': [{'sourceRelativePath': 'folder/file', 'destinationRelativePath': 'file',
                              'identicalRetainedPath': 'keepers/shared'}]}
        index.add_validated_manifest(first)
        second = {'sourceRoot': {'canonicalPath': r'F:\new'},
                  'destinationRoot': {'canonicalPath': r'F:\archive\verify\early'},
                  'entries': [{'sourceRelativePath': 'x', 'destinationRelativePath': 'folder/file'}]}
        before = (set(index.mappings), set(index.keepers))
        self.assertTrue(index.manifest_conflicts(second))
        second['destinationRoot']['canonicalPath'] = r'F:\new-destination'
        second['entries'][0]['destinationRelativePath'] = 'new'
        second['retainedPaths'] = [r'..\invalid']
        with self.assertRaises(ValueError):
            index.manifest_conflicts(second)
        self.assertEqual(before, (index.mappings, index.keepers))
        second['retainedPaths'] = []
        self.assertFalse(index.manifest_conflicts(second))
        second['sourceRoot']['canonicalPath'] = r'F:\archive\verify\early'
        second['entries'][0]['sourceRelativePath'] = 'keepers/shared/child'
        self.assertTrue(index.manifest_conflicts(second))

    def test_windows_ambiguities_and_drive_root_alias(self):
        for path in (r'F:\x:stream', 'F:\\file ', 'F:\\file.', r'F:\CON.txt',
                     r'F:\a\LPT1', r'F:\a\x?y'):
            with self.assertRaises(ValueError):
                self.index.add_keeper(path)
        with self.assertRaises(ValueError):
            index_module.ConflictIndex((('F:\\', r'F:\backup'),))
        before = len(self.index.mappings)
        with self.assertRaises(ValueError):
            self.index.add_mapping(r'F:\valid\file', r'F:\invalid:stream')
        self.assertEqual(before, len(self.index.mappings))

    def test_extended_windows_devices_and_space_before_dot(self):
        for name in ('COM¹', 'COM².txt', 'com³.log', 'LPT¹', 'lpt².txt', 'LPT³.log',
                     'CONIN$', 'conin$.txt', 'CONOUT$', 'conout$.txt',
                     'CON .txt', 'regular .txt', 'regular.part .txt'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.index.add_keeper('F:\\folder\\' + name)
        self.index.add_keeper(r'F:\folder\regular.name')

    def test_reject_unsafe_paths_and_ambiguous_aliases(self):
        for value in (r"F:relative", r"F:\repo\..\other", r"\\server\share\file", ""):
            with self.assertRaises(ValueError):
                self.index.add_keeper(value)
        with self.assertRaises(ValueError):
            index_module.ConflictIndex(((r"F:\a", r"F:\b"), (r"F:\a\child", r"F:\c")))


if __name__ == "__main__":
    unittest.main()
