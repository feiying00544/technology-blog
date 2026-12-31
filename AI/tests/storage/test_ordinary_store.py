"""Synthetic non-overwriting binding store checks."""
from contextlib import contextmanager
from pathlib import Path
import sys
import unittest
from unittest import mock
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from storage import ordinary_store
from storage.project_policy import session_scope


class FakeApi:
    def __init__(self):
        self.contents = {}

    def write_new_control(self, path, data):
        if path in self.contents:
            raise FileExistsError()
        self.contents[path] = data

    def read_control(self, path):
        return self.contents[path], (1, 2, len(self.contents[path]), 0, 1, 1, "a" * 64)

    def consume_control(self, path, identity, digest):
        import hashlib
        data, current = self.read_control(path)
        if identity != current or hashlib.sha256(data).hexdigest() != digest:
            raise ValueError("changed")
        del self.contents[path]


@contextmanager
def fake_directory(root, api, *, create):
    yield root + r"\.local\archive\ordinary-session-v1"


class StoreTests(unittest.TestCase):
    def test_binding_is_scoped_and_not_overwritten(self):
        scope = session_scope(r"F:\code\go-tool", "verify", "session-a")
        summary = {"files": 1, "dirs": 1, "logical_bytes": 4, "selection_sha256": "a" * 64}
        api = FakeApi()
        with mock.patch.object(ordinary_store, "_directory", fake_directory), \
             mock.patch.object(ordinary_store, "user_protect", side_effect=lambda value, **kw: value):
            ordinary_store.save(scope, (1, 2), summary, api)
            identity, actual, proof = ordinary_store.load(scope, api)
            self.assertEqual((identity, actual), ((1, 2), summary))
            with self.assertRaises(FileExistsError):
                ordinary_store.save(scope, (1, 2), summary, api)
            ordinary_store.consume(scope, proof, api)
            self.assertEqual(api.contents, {})

    def test_invalid_names_are_counted_without_blocking_valid_names(self):
        entries = [SimpleNamespace(name="verify--session-a.dpapi"), SimpleNamespace(name="bad.dpapi")]
        scanner = mock.MagicMock()
        scanner.__enter__.return_value = iter(entries)
        with mock.patch.object(ordinary_store, "_directory", fake_directory), \
             mock.patch.object(ordinary_store.os, "scandir", return_value=scanner):
            found, invalid = ordinary_store.list_selectors(r"F:\code\go-tool", FakeApi())
        self.assertEqual((found, invalid), (["verify--session-a"], 1))


if __name__ == "__main__":
    unittest.main()
