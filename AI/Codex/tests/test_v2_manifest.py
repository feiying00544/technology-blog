"""Pure-memory checks for V2 inventory shards."""
import io
import json
import stat
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import v2_manifest as v2


class MemoryFile(io.BytesIO):
    def close(self):
        pass

    def fileno(self):
        return 42


class Info:
    st_dev = 1
    st_ino = 2
    st_size = 0
    st_mtime_ns = 3


class MemoryPath:
    def __init__(self, storage, name=""):
        self.storage, self.name = storage, name

    @property
    def parent(self):
        return MemoryPath(self.storage)

    def __truediv__(self, name):
        return MemoryPath(self.storage, name)

    def iterdir(self):
        return iter(self.storage)

    def open(self, mode):
        if "x" in mode:
            if self.name in self.storage:
                raise FileExistsError(self.name)
            self.storage[self.name] = MemoryFile()
        handle = self.storage[self.name]
        handle.seek(0)
        return handle

    def stat(self):
        return Info()


class ManifestTest(unittest.TestCase):
    def setUp(self):
        self.drive_patch = patch.object(v2, "_require_local_drive")
        self.drive_patch.start()
        self.addCleanup(self.drive_patch.stop)
        self.store = {}
        self.root = MemoryPath(self.store)
        self.meta = {"schema_version": 2, "type": "storage_inventory", "status": "complete", "sources": [{"root_id": "r", "path": "F:/sample", "identity": [1, 2, stat.S_IFDIR, 0, 0, 0, 1, 0]}], "checkpoint": {"processed": 2, "exhausted": True}, "changes": [], "policy": {}, "authority": "review_only_no_move_or_delete", "measurement": "logical_bytes_not_reclaimable"}
        self.rows = [{"root_id": "r", "path": "", "kind": "directory", "identity": [1, 2, stat.S_IFDIR, 0, 0, 0, 1, 0], "purpose": "unknown", "retention": "unknown", "review": "unknown", "summary": {"direct_files": 1, "direct_directories": 0, "direct_logical_bytes": 17, "subtree_files": 1, "subtree_directories": 0, "subtree_logical_bytes": 17, "coverage": "complete"}}, {"root_id": "r", "path": "x", "kind": "file", "identity": [1, 3, stat.S_IFREG, 17, 0, 0, 1, 0], "size_bytes": 17, "hard_link": False}]

    def build(self):
        return v2.write_report(self.root, self.meta, iter(self.rows))

    def verify(self, manifest):
        fake_manifest = self.root / "manifest.json"
        with patch.object(v2, "_manifest", return_value=(fake_manifest, manifest, {"r"})), patch.object(v2, "_ordinary", side_effect=lambda value, *args: value), patch.object(v2.os, "fstat", return_value=Info()):
            return list(v2._validated(fake_manifest, emit=True))

    def test_roundtrip_and_tampering(self):
        with patch.object(v2, "_ordinary", side_effect=lambda value, *args: value):
            manifest = self.build()
        self.assertEqual(self.verify(manifest), self.rows)
        self.assertEqual(manifest["totals"], {"rows": 2, "files": 1, "logical_bytes": 17})
        handle = self.store[manifest["shards"][0]["name"]]
        handle.seek(0, 2)
        handle.write(b"tamper")
        with self.assertRaises(ValueError):
            self.verify(manifest)

    def test_metadata_and_boundaries(self):
        with patch.object(v2, "_ordinary", side_effect=lambda value, *args: value):
            manifest = self.build()
        manifest["shards"][0]["last"] = ["r", "wrong"]
        with self.assertRaises(ValueError):
            self.verify(manifest)
        manifest["shards"][0]["last"] = ["r", "x"]
        manifest["totals"]["logical_bytes"] = 18
        with self.assertRaises(ValueError):
            self.verify(manifest)

    def test_public_verification_and_multiple_shards(self):
        self.rows = self.rows[:1] + [{"root_id": "r", "path": f"f{i:05}", "kind": "file", "identity": [1, i + 3, stat.S_IFREG, i, 0, 0, 1, 0], "size_bytes": i, "hard_link": False} for i in range(10001)]
        self.meta["checkpoint"]["processed"] = len(self.rows)
        summary = self.rows[0]["summary"]
        summary.update(direct_files=10001, subtree_files=10001, direct_logical_bytes=sum(range(10001)), subtree_logical_bytes=sum(range(10001)))
        with patch.object(v2, "_ordinary", side_effect=lambda value, *args: value), patch.object(v2.os, "fstat", return_value=Info()):
            manifest = self.build()
            self.assertEqual(len(manifest["shards"]), 2)
            self.assertEqual(v2.verify_report(self.root / "manifest.json"), manifest)
            self.assertEqual(list(v2.iter_rows(self.root / "manifest.json")), self.rows)
            self.assertEqual(v2.load_report(self.root / "manifest.json"), (manifest, self.rows))

    def test_metadata_digest_and_unstarted_report(self):
        with patch.object(v2, "_ordinary", side_effect=lambda value, *args: value), patch.object(v2.os, "fstat", return_value=Info()):
            manifest = self.build()
            handle = self.store["manifest.json"]
            altered = dict(manifest, policy={"exclude": ["secret"]})
            handle.seek(0)
            handle.truncate()
            handle.write(v2._encode(altered))
            with self.assertRaisesRegex(ValueError, "digest"):
                v2.verify_report(self.root / "manifest.json")
            self.store.clear()
            self.meta.update(status="partial", checkpoint={"processed": 0, "exhausted": False})
            empty = v2.write_report(self.root, self.meta, [])
            self.assertEqual(v2.verify_report(self.root / "manifest.json"), empty)
            self.store.clear()
            self.meta.update(status="complete", checkpoint={"processed": 0, "exhausted": True})
            with self.assertRaises(ValueError):
                v2.write_report(self.root, self.meta, [])

    def test_identity_tree_and_summary_rejections(self):
        root, file = self.rows
        cases = [
            [file],
            [dict(root, kind="error", reason="denied"), file],
            [dict(root, identity=[1, 999, stat.S_IFDIR, 0, 0, 0, 1, 0]), file],
            [root, dict(file, size_bytes=18)],
            [root, dict(file, identity=[1, 3, stat.S_IFREG, 17, 0, 0, 1, 1024])],
            [dict(root, summary={**root["summary"], "subtree_files": 2}), file],
        ]
        for rows in cases:
            self.store.clear()
            with self.subTest(rows=rows), patch.object(v2, "_ordinary", side_effect=lambda value, *args: value), self.assertRaises(ValueError):
                v2.write_report(self.root, self.meta, rows)

    def test_metadata_fail_closed(self):
        import copy
        variants = []
        for update in ({"authority": "approved"}, {"changes": [{"path": "x"}]}, {"checkpoint": {"processed": 2, "exhausted": False}}, {"sources": [{"root_id": "r", "path": "//host/share", "identity": [1, 2, stat.S_IFDIR, 0, 0, 0, 1, 0]}]}):
            value = copy.deepcopy(self.meta)
            value.update(update)
            variants.append(value)
        for value in variants:
            self.store.clear()
            with self.subTest(metadata=value), patch.object(v2, "_ordinary", side_effect=lambda value, *args: value), self.assertRaises(ValueError):
                v2.write_report(self.root, value, self.rows)

    def test_compressed_limits(self):
        with patch.object(v2, "_ordinary", side_effect=lambda value, *args: value), patch.object(v2, "MAX_COMPRESSED_BYTES", 1):
            with self.assertRaisesRegex(ValueError, "compressed shard"):
                self.build()
        self.store.clear()
        with patch.object(v2, "_ordinary", side_effect=lambda value, *args: value):
            manifest = self.build()
        oversized = Info()
        oversized.st_size = v2.MAX_COMPRESSED_BYTES + 1
        with patch.object(v2, "_manifest", return_value=(self.root / "manifest.json", manifest, {"r"})), patch.object(v2, "_ordinary", side_effect=lambda value, *args: value), patch.object(v2.os, "fstat", return_value=oversized), self.assertRaisesRegex(ValueError, "compressed shard"):
            list(v2._validated(self.root / "manifest.json"))

    @unittest.skipUnless(v2.os.name == "nt", "Windows drive classification")
    def test_remote_drive_rejected_before_stat(self):
        self.drive_patch.stop()
        import ctypes
        with patch.object(ctypes.windll.kernel32, "GetDriveTypeW", return_value=4), patch.object(Path, "lstat", side_effect=AssertionError("must not stat remote path")):
            with self.assertRaisesRegex(ValueError, "network"):
                v2._ordinary(Path("Z:/report"), True)

    def test_rows_fail_closed(self):
        for rows in ([self.rows[1], self.rows[0]], [self.rows[1], self.rows[1]], [self.rows[1], {**self.rows[1], "path": "X"}], [{**self.rows[1], "path": "../outside"}], [{"root_id": "r", "path": "x", "kind": "error", "reason": "denied"}]):
            self.store.clear()
            with self.subTest(rows=rows), patch.object(v2, "_ordinary", side_effect=lambda value, *args: value), self.assertRaises(ValueError):
                v2.write_report(self.root, self.meta, rows)

    def test_partial_accepts_error(self):
        self.meta["status"] = "partial"
        self.rows = [{"root_id": "r", "path": "", "kind": "error", "reason": "denied"}]
        self.meta["checkpoint"]["processed"] = 1
        with patch.object(v2, "_ordinary", side_effect=lambda value, *args: value):
            manifest = self.build()
        self.assertEqual(self.verify(manifest), self.rows)


if __name__ == "__main__":
    unittest.main()
