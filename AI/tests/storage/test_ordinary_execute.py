"""Simulated per-object execution; no filesystem writes or deletion."""
import ntpath
from pathlib import Path
from dataclasses import replace
from contextlib import nullcontext
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from storage import ordinary_execute
from storage.ordinary_scan import _ancestors
from storage.ordinary_snapshot import Entry, summarize
from storage.project_policy import session_scope


class FakeApi:
    def __init__(self, scope, records):
        self.root = scope.archived
        self.items = {ntpath.join(self.root, r.relative) if r.relative else self.root: r for r in records}
        self.disposed = []

    def open(self, path, **kwargs):
        return path

    def ancestor_identity(self, path):
        return 1, len(path)

    def inspect(self, path, *, directory):
        item = self.items[path]
        return (item.volume, item.file_id, item.size, item.attributes,
                item.write_time, item.change_time, item.security_sha256)

    def close(self, path):
        pass

    def dispose(self, path):
        self.disposed.append(path)
        del self.items[path]

    def entries(self, path):
        result = []
        for name, item in self.items.items():
            if name != path and ntpath.dirname(name) == path:
                result.append((ntpath.basename(name), item.directory))
        return iter(result)


class ExecuteTests(unittest.TestCase):
    def setUp(self):
        self.scope = session_scope(r"F:\code\go-tool", "verify", "session-a")
        self.records = [Entry("", True, 1, 1, 0, 16, 1, 1, "a" * 64),
                        Entry("f", False, 1, 2, 5, 0, 2, 2, "b" * 64)]
        self.ancestors = tuple((1, len(p)) for p in _ancestors(self.scope.archived))
        self.digest = summarize(self.scope, self.records, self.ancestors)["selection_sha256"]
        self.api = FakeApi(self.scope, self.records)
        self.git = mock.Mock()
        self.git.segment.side_effect = nullcontext

    def run_fake(self):
        tty = mock.Mock(isatty=mock.Mock(return_value=True))
        with mock.patch.object(ordinary_execute.sys, "stdin", tty), \
             mock.patch.object(ordinary_execute.sys, "stdout", tty), \
             mock.patch.object(ordinary_execute, "_entries", side_effect=self.api.entries), \
             mock.patch.object(ordinary_execute, "path_is_absent", return_value=True):
            return ordinary_execute.execute(self.scope, self.records, self.ancestors,
                                            self.digest, self.api, self.git)

    def test_only_snapshot_items_are_disposed(self):
        result = self.run_fake()
        self.assertEqual(result, {"state": "completed", "confirmed_removed": 2})
        self.assertEqual(self.api.disposed[-1], self.scope.archived)

    def test_added_entry_stops_before_disposition(self):
        extra = Entry("new", False, 1, 3, 1, 0, 1, 1, "c" * 64)
        self.api.items[ntpath.join(self.scope.archived, "new")] = extra
        result = self.run_fake()
        self.assertEqual(result["state"], "blocked")
        self.assertEqual(self.api.disposed, [])

    def test_changed_target_stops_before_disposition(self):
        path = ntpath.join(self.scope.archived, "f")
        self.api.items[path] = replace(self.api.items[path], change_time=3)
        self.assertEqual(self.run_fake()["state"], "blocked")
        self.assertEqual(self.api.disposed, [])

    def test_inaccessible_endpoint_after_attempt_is_partial(self):
        tty = mock.Mock(isatty=mock.Mock(return_value=True))
        with mock.patch.object(ordinary_execute.sys, "stdin", tty), \
             mock.patch.object(ordinary_execute.sys, "stdout", tty), \
             mock.patch.object(ordinary_execute, "_entries", side_effect=self.api.entries), \
             mock.patch.object(ordinary_execute, "path_is_absent", side_effect=PermissionError("synthetic")):
            result = ordinary_execute.execute(self.scope, self.records, self.ancestors,
                                              self.digest, self.api, self.git)
        self.assertEqual((result["state"], result["confirmed_removed"], result["reason"]),
                         ("partial", 0, "endpoint_unconfirmed"))

    def test_wide_directory_is_enumerated_twice(self):
        self.records = [self.records[0]] + [
            Entry("f%04d" % number, False, 1, number + 2, 1, 0, 2, 2, "b" * 64)
            for number in range(1000)]
        self.digest = summarize(self.scope, self.records, self.ancestors)["selection_sha256"]
        self.api = FakeApi(self.scope, self.records)
        tty = mock.Mock(isatty=mock.Mock(return_value=True))
        with mock.patch.object(ordinary_execute.sys, "stdin", tty), \
             mock.patch.object(ordinary_execute.sys, "stdout", tty), \
             mock.patch.object(ordinary_execute, "_entries", side_effect=self.api.entries) as listing, \
             mock.patch.object(ordinary_execute, "path_is_absent", return_value=True):
            result = ordinary_execute.execute(self.scope, self.records, self.ancestors,
                                              self.digest, self.api, self.git)
        self.assertEqual(result["state"], "completed")
        self.assertEqual(listing.call_count, 2)
        self.assertLessEqual(self.git.segment.call_count, 17)


if __name__ == "__main__":
    unittest.main()
