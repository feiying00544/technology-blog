"""Synthetic producer, lease, and archive-handoff checks."""
from contextlib import nullcontext
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from storage import ordinary_job, ordinary_producer
from storage.ordinary_snapshot import Entry
from storage.project_policy import session_scope


class FakeApi:
    def __init__(self):
        self.renamed = []

    def open(self, path, **kwargs):
        return path

    def close(self, handle):
        pass

    def ancestor_identity(self, handle):
        return 1, 7

    def inspect(self, handle, *, directory):
        return 1, 7, 0, 16, 10, 10, "a" * 64

    def rename_no_replace(self, handle, destination):
        self.renamed.append((handle, destination))


class ProducerTests(unittest.TestCase):
    def setUp(self):
        self.scope = session_scope(r"F:\code\go-tool", "verify", "session-a")
        self.api = FakeApi()
        self.record = Entry("", True, 1, 7, 0, 16, 10, 10, "a" * 64)
        self.patches = [
            mock.patch.object(ordinary_producer, "batch_lease", return_value=nullcontext()),
            mock.patch.object(ordinary_producer.os, "mkdir"),
            mock.patch.object(ordinary_producer, "path_is_absent", return_value=True),
            mock.patch.object(ordinary_producer, "GitIndexGuard"),
            mock.patch.object(ordinary_producer, "check_git"),
            mock.patch.object(ordinary_producer, "scan_tree", return_value=([self.record], (), {})),
            mock.patch.object(ordinary_producer.ordinary_store, "save"),
        ]
        for patcher in self.patches:
            patcher.start()
            self.addCleanup(patcher.stop)
        ordinary_producer.GitIndexGuard.return_value.segment.side_effect = nullcontext

    def test_success_binds_only_after_handle_rename(self):
        with mock.patch.object(ordinary_producer.ordinary_job, "run"):
            result = ordinary_producer.produce(self.scope, [r"F:\tool.exe"], self.api)
        self.assertEqual(result["state"], "archived")
        self.assertEqual(self.api.renamed, [(self.scope.source, self.scope.archived)])
        ordinary_producer.ordinary_store.save.assert_called_once()

    def test_running_descendant_does_not_move_or_bind(self):
        with mock.patch.object(ordinary_producer.ordinary_job, "run",
                               side_effect=ordinary_job.ProducerIncomplete()):
            result = ordinary_producer.produce(self.scope, [r"F:\tool.exe"], self.api)
        self.assertEqual(result["state"], "producer_incomplete")
        self.assertEqual(self.api.renamed, [])
        ordinary_producer.ordinary_store.save.assert_not_called()

    def test_binding_failure_reports_unbound(self):
        ordinary_producer.ordinary_store.save.side_effect = OSError("synthetic")
        with mock.patch.object(ordinary_producer.ordinary_job, "run"):
            result = ordinary_producer.produce(self.scope, [r"F:\tool.exe"], self.api)
        self.assertEqual(result["state"], "archived_unbound")


if __name__ == "__main__":
    unittest.main()
