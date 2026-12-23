"""Pure-memory tests for conservative comparison primitives."""
import sys
import io
import json
import hashlib
import unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import storage_incremental as inc
import v2_manifest as v2


def row(path, number, kind="file"):
    return {"path": path, "kind": kind, "identity": [1, number, 32768, 10, 1, 1, 1, 0], "hard_link": False}


class ComparisonTests(unittest.TestCase):
    def test_merge_and_metadata_revalidation(self):
        old = [row("a", 1), row("b", 2), row("d", 4)]
        new = [row("a", 1), row("b", 3), row("c", 5)]
        actual = {x["path"]: x["identity"] for x in new}
        result = list(inc.compare_rows(old, new, trusted=True, probe=actual.get))
        self.assertEqual([x["status"] for x in result], ["unchanged", "changed", "added", "missing"])

    def test_incomplete_and_denial_fail_closed(self):
        file = row("a", 1)
        def deny(_):
            raise PermissionError("denied")
        self.assertEqual(list(inc.compare_rows([file], [], trusted=False, probe=lambda _: None))[0]["status"], "unknown")
        self.assertEqual(list(inc.compare_rows([file], [file], trusted=True, probe=deny))[0]["status"], "unknown")
        self.assertEqual(list(inc.compare_rows([file], [file], trusted=True, probe=lambda _: [0]))[0]["status"], "unknown")

    def test_order_and_hard_link(self):
        a, b = row("a", 1), row("b", 2)
        with self.assertRaises(ValueError):
            list(inc.compare_rows([b, a], [], trusted=False, probe=lambda _: None))
        a["hard_link"] = True
        self.assertEqual(list(inc.compare_rows([a], [a], trusted=True, probe=lambda _: a["identity"]))[0]["status"], "unknown")

    def test_manifest_binding_multiroot_and_drift(self):
        root = [1, 90, 16384, 0, 1, 1, 1, 0]
        src = {"root_id": "r0", "path": str(Path("F:/source").absolute()), "physical_volume": "volume", "identity": root}
        meta = {"sources": [src], "status": "complete", "policy": {}, "manifest_sha256": "digest"}
        files = [{"root_id": "r0", "path": "", "kind": "directory", "identity": root}, {"root_id": "r0", **row("a", 2)}]
        calls = []
        def verify(path, **kwargs):
            return meta
        def rows(path, **kwargs):
            calls.append((path, kwargs["expected_manifest_sha256"]))
            return iter(files)
        def probe(root_id, path):
            return root if not path else row("a", 2)["identity"]
        with patch.object(v2, "verify_report", side_effect=verify), patch.object(v2, "iter_rows", side_effect=rows):
            result = list(inc.compare_manifests("old", "new", probe=probe))
            self.assertEqual([x["status"] for x in result], ["unchanged", "unchanged"])
            self.assertEqual(calls, [("old", "digest"), ("new", "digest"), ("new", "digest")])
            with self.assertRaisesRegex(ValueError, "changed since"):
                list(inc.compare_manifests("old", "new", probe=probe, expected_current="other"))
            with self.assertRaisesRegex(ValueError, "root changed"):
                values = iter([root, root, root, [0]])
                list(inc.compare_manifests("old", "new", probe=lambda _r, _p: next(values)))

    def test_budget_and_policy_change(self):
        with self.assertRaisesRegex(ValueError, "max_rows"):
            list(inc.compare_manifests("a", "b", probe=lambda *_: None, max_rows=1000001))
        file = row("x", 1)
        file["kind"] = "error"
        self.assertEqual(list(inc.compare_rows([file], [], trusted=True, probe=lambda _: None))[0]["status"], "unknown")

    def test_cli_rejects_unapproved_root_before_stat(self):
        import storage_inventory_v2 as inv
        wanted = str(Path("F:/synthetic-source").absolute())
        meta = {"sources": [{"root_id": "r0", "path": wanted}], "status": "partial", "policy": {}, "totals": {"files": 0, "logical_bytes": 0}, "manifest_sha256": "x"}
        args = SimpleNamespace(current=Path("F:/current/manifest.json"), previous=Path("F:/old/manifest.json"), root=[Path("F:/not-authorized")], max_rows=10, output=None)
        with patch.object(v2, "_ordinary", side_effect=lambda path: path), patch.object(v2, "verify_report", return_value=meta), patch.object(inv, "_ordinary_directory", side_effect=AssertionError("unexpected stat")):
            with self.assertRaisesRegex(ValueError, "explicit roots"):
                inc.run_cli(args)

    def test_cli_empty_partial_and_reconciliation(self):
        import storage_inventory_v2 as inv
        source = Path("F:/synthetic-source").absolute()
        meta = {"sources": [{"root_id": "r0", "path": str(source), "physical_volume": "vol"}], "status": "partial", "policy": {}, "totals": {"files": 0, "logical_bytes": 0}, "manifest_sha256": "x"}
        args = SimpleNamespace(current=Path("F:/current/manifest.json"), previous=Path("F:/old/manifest.json"), root=[source], max_rows=10, output=None)
        with patch.object(v2, "_ordinary", side_effect=lambda path: path), patch.object(v2, "verify_report", return_value=meta), patch.object(inv, "_ordinary_directory", side_effect=lambda path: path), patch.object(inv, "_physical_volume", return_value="vol"), patch.object(inc, "compare_manifests", return_value=iter(())):
            result = inc.run_cli(args)
            self.assertEqual(result["status"], "partial")
            self.assertIsNone(result["unexplained_files"])

    def test_cache_digest_provenance_and_corruption(self):
        class Stream(io.BytesIO):
            def fileno(self): return 10
        info = SimpleNamespace(st_dev=1, st_ino=3, st_size=500, st_mtime_ns=8)
        meta = {"manifest_sha256": "m", "policy": {}, "sources": [], "status": "complete"}
        identity = row("a", 3)["identity"]
        header = {"type": "incremental_review", "current_manifest_sha256": "m", "inventory_status": "complete", "policy": {}, "sources": []}
        item = {"source": "s", "path": "a", "hash_status": "computed", "sha256": "a" * 64, "new_identity": identity}
        def encode(v): return (json.dumps(v, separators=(",", ":")) + "\n").encode()
        prefix = encode(header) + encode(item)
        footer = {"type": "footer", "status": "complete", "content_sha256": hashlib.sha256(prefix).hexdigest()}
        class FakePath:
            def __init__(self, data): self.data = data
            def open(self, mode): return Stream(self.data)
            def stat(self): return info
        with patch.object(v2, "_ordinary", side_effect=lambda path: path), patch.object(v2.os, "fstat", return_value=info):
            self.assertEqual(inc._load_cache(FakePath(prefix + encode(footer)), meta, {("s", "a")}), {("s", "a"): (identity, "a" * 64)})
            with self.assertRaisesRegex(ValueError, "digest"):
                inc._load_cache(FakePath(prefix.replace(b'"a"', b'"b"', 1) + encode(footer)), meta, {("s", "a")})
            with self.assertRaisesRegex(ValueError, "provenance"):
                inc._load_cache(FakePath(prefix + encode(footer)), dict(meta, manifest_sha256="different"), {("s", "a")})
            with self.assertRaisesRegex(ValueError, "incomplete"):
                inc._load_cache(FakePath(prefix), meta, {("s", "a")})
            malformed = encode(header) + encode(dict(item, source=[]))
            malformed_footer = dict(footer, content_sha256=hashlib.sha256(malformed).hexdigest())
            with self.assertRaisesRegex(ValueError, "row identity"):
                inc._load_cache(FakePath(malformed + encode(malformed_footer)), meta, {("s", "a")})
            deep = encode(header) + b"[" * 2000 + b"0" + b"]" * 2000 + b"\n"
            with self.assertRaises(ValueError):
                inc._load_cache(FakePath(deep), meta, {("s", "a")})

    def test_hash_budget_and_short_read_are_accounted(self):
        import asset_inspector as asset
        import storage_inventory_v2 as inv
        identity = row("a", 3)["identity"]
        info = SimpleNamespace(st_dev=1, st_ino=3, st_mode=32768, st_size=10, st_mtime_ns=1, st_ctime_ns=1, st_nlink=1, st_file_attributes=0)
        class Stream(io.BytesIO):
            def fileno(self): return 10
        class FakePath:
            def open(self, mode): return Stream(b"short")
        class Provider:
            def __init__(self, roots): pass
            def path(self, root_id, rel): return FakePath()
        budget = [10, 0]
        with patch.object(inv, "LocalProvider", Provider), patch.object(inc, "local_probe", return_value=lambda *_: identity), patch.object(asset, "verify_open_handle"), patch.object(inv.os, "fstat", return_value=info):
            with self.assertRaisesRegex(ValueError, "shortened"):
                inc._hash_file({"r": Path("F:/fake")}, "r", "a", identity, budget)
            self.assertEqual(budget, [0, 5])
            with self.assertRaisesRegex(ValueError, "budget"):
                inc._hash_file({"r": Path("F:/fake")}, "r", "a", identity, budget)

    def test_cli_cache_reuse_and_budget_failure(self):
        import storage_inventory_v2 as inv
        source = Path("F:/synthetic-source").absolute()
        source_key = str(source).lower()
        identity = row("a", 3)["identity"]
        meta = {"sources": [{"root_id": "r0", "path": str(source), "physical_volume": "vol"}], "status": "complete", "policy": {}, "totals": {"files": 1, "logical_bytes": 10}, "manifest_sha256": "x"}
        args = SimpleNamespace(current=Path("F:/current/manifest.json"), previous=Path("F:/old/manifest.json"), root=[source], max_rows=10, output=Path("F:/report/new.jsonl"), hash_file=["r0=a"], hash_max_bytes=10, hash_cache=Path("F:/report/previous.jsonl"))
        item = {"source": source_key, "path": "a", "status": "unchanged", "old_kind": "file", "new_kind": "file", "old_bytes": 10, "new_bytes": 10, "new_identity": identity}
        class Stream(io.BytesIO):
            def close(self): pass
        for cache, hash_failure, expected in (({(source_key, "a"): (identity, "a" * 64)}, None, "reused"), ({}, ValueError("budget exceeded"), "unknown")):
            stream = Stream()
            with patch.object(v2, "_ordinary", side_effect=lambda path: path), patch.object(v2, "verify_report", return_value=meta), patch.object(inv, "_ordinary_directory", side_effect=lambda path: path), patch.object(inv, "_physical_volume", return_value="vol"), patch.object(inc, "compare_manifests", return_value=iter([dict(item)])), patch.object(inc, "_load_cache", return_value=cache), patch.object(inc, "_hash_file", side_effect=hash_failure) as hashing, patch.object(Path, "open", return_value=stream):
                result = inc.run_cli(args)
                self.assertEqual(result["hash_counts"][expected], 1)
                self.assertEqual(result["status"], "complete" if expected == "reused" else "partial")
                self.assertEqual(result["hash_bytes_read"], 0)
                if expected == "reused": hashing.assert_not_called()
                records = [json.loads(line) for line in stream.getvalue().splitlines()]
                self.assertEqual(records[-1]["status"], result["status"])
                if expected == "reused":
                    data = stream.getvalue()
                    info = SimpleNamespace(st_dev=1, st_ino=4, st_size=len(data), st_mtime_ns=1)
                    class ReadStream(io.BytesIO):
                        def fileno(self): return 10
                    class FakePath:
                        def open(self, mode): return ReadStream(data)
                        def stat(self): return info
                    with patch.object(v2.os, "fstat", return_value=info):
                        self.assertEqual(inc._load_cache(FakePath(), meta, {(source_key, "a")}), {(source_key, "a"): (identity, "a" * 64)})

    def test_output_never_overlaps_sources_even_if_all_sources_empty(self):
        import storage_inventory_v2 as inv
        source = Path("F:/synthetic-source").absolute()
        meta = {"sources": [{"root_id": "r0", "path": str(source), "physical_volume": "vol"}], "all_sources": [], "status": "partial", "policy": {}, "totals": {"files": 0, "logical_bytes": 0}, "manifest_sha256": "x"}
        args = SimpleNamespace(current=Path("F:/current/manifest.json"), previous=Path("F:/old/manifest.json"), root=[source], max_rows=10, output=source / "out.jsonl")
        with patch.object(v2, "_ordinary", side_effect=lambda path: path), patch.object(v2, "verify_report", return_value=meta), patch.object(inv, "_ordinary_directory", side_effect=lambda path: path), patch.object(inv, "_physical_volume", return_value="vol"), patch.object(Path, "open", side_effect=AssertionError("must not create")):
            with self.assertRaisesRegex(ValueError, "output overlaps"):
                inc.run_cli(args)

    def test_stdout_limit_for_long_summary(self):
        import storage_inventory_v2 as inv
        output = io.BytesIO()
        with patch.object(inc, "run_cli", return_value={"status": "complete", "output": "x" * 20000}), patch.object(sys, "stdout", SimpleNamespace(buffer=output)):
            result = inv.main(["incremental", "--previous", "p", "--current", "c", "--root", "r"])
        self.assertEqual(result, 2)
        self.assertLessEqual(len(output.getvalue()), 8192)
        self.assertEqual(json.loads(output.getvalue())["status"], "error")

    def test_interrupted_input_propagates(self):
        def interrupted():
            yield row("a", 1)
            raise RuntimeError("interrupted")
        with self.assertRaisesRegex(RuntimeError, "interrupted"):
            list(inc.compare_rows(interrupted(), [], trusted=True, probe=lambda _: None))


if __name__ == "__main__":
    unittest.main()
