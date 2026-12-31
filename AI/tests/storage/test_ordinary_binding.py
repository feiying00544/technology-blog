"""Pure-memory binding scope and identity checks."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from storage.ordinary_binding import decode, encode
from storage.project_policy import session_scope


class BindingTests(unittest.TestCase):
    def test_scope_and_identity_are_bound(self):
        scope = session_scope(r"F:\code\go-tool", "verify", "session-a")
        summary = {"files": 3, "dirs": 1, "logical_bytes": 6, "selection_sha256": "a" * 64}
        payload = encode(scope, (3, 4), summary)
        self.assertEqual(decode(scope.root, payload), (scope, (3, 4), summary))
        with self.assertRaises(ValueError):
            decode(r"F:\code\mini-game", payload)
        with self.assertRaises(ValueError):
            decode(scope.root, payload + b" ")
        with self.assertRaises(ValueError):
            encode(scope, (3, 0), summary)
        with self.assertRaises(ValueError):
            encode(scope, (3, 4), dict(summary, selection_sha256="invalid"))


if __name__ == "__main__":
    unittest.main()
