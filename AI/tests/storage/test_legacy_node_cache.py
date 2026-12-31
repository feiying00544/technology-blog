"""In-memory checks for the two reviewed historical Node cache roots."""
import csv
import hashlib
import importlib.util
import io
import ntpath
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch


LEGACY = Path(__file__).resolve().parents[2] / "tools" / "storage" / "legacy"


def load(name):
    spec = importlib.util.spec_from_file_location("node_test_" + name, LEGACY / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


core = load("manual_cleanup")
supplement = load("manual_cleanup_supplement")


def manifest(root, rows):
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=core.GENERAL_FIELDS, lineterminator="\n")
    writer.writeheader()
    for name, sha in rows:
        writer.writerow({"archive_path": ntpath.join(root, core.MINI_NODE_CACHE_VERSION, name),
                         "root": root, "bytes": "1", "sha256": sha, "keepers_json": "[]",
                         "purpose": "cache", "rebuild_basis": "regenerate", "loss_description": "cache"})
    return output.getvalue().encode("utf-8")


def fingerprint(rows):
    digest = hashlib.sha256()
    for name, sha in sorted(rows):
        digest.update(name.encode("ascii") + b"\0" + bytes.fromhex(sha))
    return digest.hexdigest()


class FakeEntry:
    def __init__(self, name, directory=False):
        self.name = name
        self.directory = directory

    def stat(self, *, follow_symlinks):
        return SimpleNamespace(st_file_attributes=core.DIRECTORY if self.directory else 0)

    def is_file(self, *, follow_symlinks):
        return not self.directory


class ScanEntries:
    def __init__(self, entries):
        self.entries = entries

    def __enter__(self):
        return iter(self.entries)

    def __exit__(self, *unused):
        return False


class NodeCacheQualificationTest(unittest.TestCase):
    def setUp(self):
        self.roots = list(core.MINI_NODE_CACHE_ROOTS)
        self.container = core.DATED_ARCHIVE_ROOTS[1]

    def test_exact_roots_version_and_file_shape(self):
        for root in self.roots:
            version = ntpath.join(root, core.MINI_NODE_CACHE_VERSION)
            with self.subTest(root=root):
                self.assertTrue(core.dated_cache_candidate(version, root, directory=True))
                self.assertTrue(core.dated_cache_candidate(ntpath.join(version, "a0b1c2d3"), root))
                for path in (ntpath.join(version, "A0b1c2d3"), ntpath.join(version, "abcdef0"),
                             ntpath.join(version, "abcdef00.db"), ntpath.join(root, "other", "abcdef00"),
                             ntpath.join(version, "nested", "abcdef00")):
                    self.assertFalse(core.dated_cache_candidate(path, root))
                self.assertFalse(core.dated_cache_candidate(ntpath.join(version, "nested"), root, directory=True))
                self.assertFalse(core.dated_cache_candidate(ntpath.join(root, "v24.19.1-x64-cf738c9d"), root, directory=True))
                self.assertFalse(core.dated_cache_candidate(ntpath.join(version, "abcdef00"), version))
        other = ntpath.join(self.container, "other", "node-compile-cache")
        self.assertFalse(core.dated_cache_candidate(ntpath.join(other, core.MINI_NODE_CACHE_VERSION, "abcdef00"), other))

    def test_supplement_root_requires_exact_registered_root_and_container(self):
        for root in self.roots:
            binding = {"candidate_roots": [root]}
            self.assertEqual(supplement.reviewed_root(core, binding, root, self.container), (self.container, True))
            version = ntpath.join(root, core.MINI_NODE_CACHE_VERSION)
            self.assertTrue(supplement.eligible_subdirectory(core, binding, root, self.container, version))
            self.assertFalse(supplement.eligible_subdirectory(core, binding, root, self.container, ntpath.join(version, "nested")))
            with self.assertRaises(ValueError):
                supplement.reviewed_root(core, {"candidate_roots": []}, root, self.container)
            with self.assertRaises(ValueError):
                supplement.reviewed_root(core, binding, root, ntpath.dirname(root))
        other = ntpath.join(self.container, "other", "node-compile-cache")
        with self.assertRaises(ValueError):
            supplement.reviewed_root(core, {"candidate_roots": [other]}, other, self.container)

    def test_manifest_requires_entire_pinned_fingerprint(self):
        root = self.roots[0]
        rows = [(f"{i:08x}", hashlib.sha256(str(i).encode("ascii")).hexdigest()) for i in range(400)]
        approved = {root: (400, 400, fingerprint(rows))}
        with patch.object(core, "MINI_NODE_CACHE_ROOTS", approved):
            self.assertEqual(len(core.parse_manifest(manifest(root, rows))["rows"]), 400)
            for changed in (rows[:-1], rows[:-1] + [(rows[-1][0], "0" * 64)],
                            rows[:-1] + [("ABCDEF01", rows[-1][1])]):
                with self.subTest(change=changed[-1][0]), self.assertRaises(RuntimeError):
                    core.parse_manifest(manifest(root, changed))
            with self.assertRaises(RuntimeError):
                core.parse_manifest(manifest(root, rows).replace(b",1,", b",2,", 1))

    def test_scan_rejects_extra_or_unapproved_entries(self):
        root = self.roots[0]
        version = ntpath.join(root, core.MINI_NODE_CACHE_VERSION)
        guard = SimpleNamespace(directory=lambda path: None)
        trees = {core.extended(root): [FakeEntry(core.MINI_NODE_CACHE_VERSION, True)],
                 core.extended(version): [FakeEntry("abcdef01")]}
        def fake_scandir(path):
            return ScanEntries(trees[path])
        with patch.object(core.os, "scandir", side_effect=fake_scandir):
            self.assertEqual(len(core.scan(guard, root)), 1)
            for entries in ([FakeEntry("ABCDEF01")], [FakeEntry("unexpected", True)],
                            [FakeEntry("abcdef01"), FakeEntry("more.db")]):
                trees[core.extended(version)] = entries
                with self.assertRaises(RuntimeError):
                    core.scan(guard, root)

    def test_snapshot_rejects_unlisted_file_before_file_reads(self):
        root = self.roots[0]
        wanted = ntpath.join(root, core.MINI_NODE_CACHE_VERSION, "abcdef01")
        extra = ntpath.join(root, core.MINI_NODE_CACHE_VERSION, "abcdef02")
        parsed = {"roots": [root], "rows": [{"root": root, "path": wanted}], "schema": "manual-v1"}
        with patch.object(core, "scan", return_value={core.key(wanted): wanted, core.key(extra): extra}):
            with self.assertRaisesRegex(RuntimeError, "Unlisted file"):
                core.snapshot(parsed, SimpleNamespace())


if __name__ == "__main__":
    unittest.main()
