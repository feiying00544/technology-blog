"""Synthetic binding and completion checks for the ordinary backend."""
from contextlib import nullcontext
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from storage import ordinary_backend
from storage.ordinary_snapshot import Entry
from storage.project_policy import session_scope


class BackendTests(unittest.TestCase):
    def setUp(self):
        self.scope = session_scope(r"F:\code\go-tool", "verify", "session-a")
        self.summary = {"files": 0, "dirs": 1, "logical_bytes": 0, "selection_sha256": "a" * 64}
        self.record = Entry("", True, 1, 2, 0, 16, 1, 1, "a" * 64)
        self.api = mock.Mock()
        self.patches = [
            mock.patch.object(ordinary_backend, "batch_lease", return_value=nullcontext()),
            mock.patch.object(ordinary_backend.ordinary_store, "load", return_value=((1, 2), self.summary, ((), "x"))),
            mock.patch.object(ordinary_backend, "GitIndexGuard"),
            mock.patch.object(ordinary_backend, "scan_tree", return_value=([self.record], (), self.summary)),
        ]
        for patcher in self.patches:
            patcher.start()
            self.addCleanup(patcher.stop)
        ordinary_backend.GitIndexGuard.return_value.segment.side_effect = nullcontext

    def test_changed_scope_is_not_eligible(self):
        ordinary_backend.scan_tree.return_value = ([self.record], (), dict(self.summary, logical_bytes=1))
        with self.assertRaises(ValueError):
            with ordinary_backend.Backend(self.api).prepare(self.scope):
                self.fail("changed scope must not be yielded")

    def test_completed_payload_consumes_only_its_binding(self):
        backend = ordinary_backend.Backend(self.api)
        with backend.prepare(self.scope) as prepared, \
             mock.patch.object(ordinary_backend.ordinary_execute, "execute",
                               return_value={"state": "completed", "confirmed_removed": 1}), \
             mock.patch.object(ordinary_backend.ordinary_store, "consume") as consume:
            result = backend.execute(prepared, self.summary["selection_sha256"])
        self.assertEqual(result["state"], "completed")
        consume.assert_called_once_with(self.scope, ((), "x"), self.api)

    def test_list_uses_only_signed_summary_and_root_identity(self):
        self.api.ancestor_identity.return_value = (1, 2)
        with mock.patch.object(ordinary_backend.ordinary_store, "list_selectors",
                               return_value=(["verify--session-a"], 1)), \
             mock.patch.object(ordinary_backend, "scan_tree", side_effect=AssertionError("must not scan")):
            result = ordinary_backend.Backend(self.api).list(self.scope.root)
        self.assertEqual(result["blocked"], 1)
        self.assertEqual(result["batches"][0]["state"], "ready")
        self.assertEqual(result["batches"][0]["selection_sha256"], "a" * 64)

    def test_list_mismatched_root_is_not_selectable(self):
        self.api.ancestor_identity.return_value = (1, 999)
        with mock.patch.object(ordinary_backend.ordinary_store, "list_selectors",
                               return_value=(["verify--session-a"], 0)):
            result = ordinary_backend.Backend(self.api).list(self.scope.root)
        self.assertEqual(result["batches"][0]["state"], "changed")
        self.assertEqual(result["batches"][0]["selection_sha256"], "0" * 64)


if __name__ == "__main__":
    unittest.main()
