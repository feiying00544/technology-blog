"""Synthetic backend checks; never accesses real endpoint paths."""
from contextlib import contextmanager
import unittest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from AI.tools.storage.formal_observe import scan_with_backend
from test_formal_review import fixture


class Backend:
    def __init__(self, items, fail=False):
        self.items, self.fail, self.calls = items, fail, []

    @contextmanager
    def roots(self, roots):
        if self.fail:
            raise ValueError("root_identity_mismatch")
        yield

    def file(self, root, relative):
        self.calls.append(relative)
        return self.items[relative]


class ObserveTest(unittest.TestCase):
    def test_observes_both_endpoints_and_keeper_without_authorizing(self):
        m = fixture()
        m["entries"][0]["identicalRetainedPath"] = "keeper/a.txt"
        matching = {"kind": "file", "bytes": 3, "sha256": "a" * 64}
        fake = Backend({"dir/a.txt": {"kind": "missing"}, "saved/a.txt": matching, "keeper/a.txt": matching})
        result = scan_with_backend(m, fake)
        self.assertEqual(result["counts"], {"archived": 1})
        self.assertEqual(fake.calls, ["dir/a.txt", "saved/a.txt", "keeper/a.txt"])
        self.assertFalse(result["canExecute"])
        self.assertFalse(result["active_state_root_verified"])
        self.assertEqual(result["observations"], "sampled_individually_not_atomic")
        fake.items["keeper/a.txt"] = {"kind": "unknown"}
        self.assertEqual(scan_with_backend(m, fake)["counts"], {"keeper_conflict": 1})

    def test_unbound_root_stops_before_any_endpoint(self):
        fake = Backend({}, fail=True)
        with self.assertRaises(ValueError):
            scan_with_backend(fixture(), fake)
        self.assertEqual(fake.calls, [])


if __name__ == "__main__":
    unittest.main()
