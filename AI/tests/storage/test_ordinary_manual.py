"""In-memory terminal selection and confirmation tests."""
import io
from contextlib import nullcontext
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from storage import ordinary_manual
from storage.project_policy import batch_id


class Tty(io.StringIO):
    def isatty(self):
        return True


class ManualTests(unittest.TestCase):
    def setUp(self):
        self.root = r"F:\code\go-tool"
        self.digest = "a" * 64
        self.requested = [("verify--session-a", self.digest), ("output--session-b", self.digest)]
        self.backend = mock.Mock()
        self.backend.prepare.side_effect = lambda scope: nullcontext(SimpleNamespace(
            scope=scope, summary={"state": "ready", "selection_sha256": self.digest,
                                  "files": 1, "dirs": 1, "logical_bytes": 5}))
        self.backend.execute.return_value = {"state": "completed", "confirmed_removed": 2}

    def run_manual(self, text):
        output = Tty()
        with mock.patch.object(ordinary_manual.sys, "stdin", Tty(text)), \
             mock.patch.object(ordinary_manual.sys, "stdout", output):
            result = ordinary_manual.run(self.root, self.requested, self.backend)
        return result, output.getvalue()

    def test_selection_requires_one_explicit_confirmation(self):
        result, output = self.run_manual("DELETE\n")
        self.assertEqual(result, {"state": "completed", "confirmed_removed": 4})
        self.assertEqual(self.backend.execute.call_count, 2)
        self.assertEqual(output.count("输入 DELETE"), 1)

    def test_cancel_never_executes(self):
        result, _ = self.run_manual("no\n")
        self.assertEqual(result["state"], "cancelled")
        self.backend.execute.assert_not_called()

    def test_subset_is_exact(self):
        self.requested = self.requested[1:]
        result, _ = self.run_manual("DELETE\n")
        self.assertEqual(result["state"], "completed")
        actual = self.backend.execute.call_args.args[0]
        self.assertEqual(batch_id(actual.scope), "output--session-b")

    def test_unconfirmed_first_endpoint_remains_partial(self):
        self.backend.execute.return_value = {"state": "partial", "confirmed_removed": 0,
                                             "reason": "endpoint_unconfirmed"}
        result, _ = self.run_manual("DELETE\n")
        self.assertEqual(result["state"], "partial")
        self.assertEqual(result["reason"], "endpoint_unconfirmed")
        self.assertEqual(self.backend.execute.call_count, 1)


if __name__ == "__main__":
    unittest.main()
