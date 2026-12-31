"""Single-request transport checks with in-memory streams only."""
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from AI.tools.storage import independent_bridge as subject


class IndependentBridgeTest(unittest.TestCase):
    def test_read_only_capabilities(self):
        out, err = io.StringIO(), io.StringIO()
        with patch.object(subject.shared, "main", return_value={"schema": 1, "execute": False}) as handler:
            code = subject.main(io.BytesIO(b'{"action":"capabilities"}\n'), out, err)
        self.assertEqual(code, 0)
        self.assertFalse(json.loads(out.getvalue())["execute"])
        handler.assert_called_once_with({"action": "capabilities"})
        self.assertEqual(err.getvalue(), "")

    def test_duplicate_request_is_rejected_before_dispatch(self):
        out, err = io.StringIO(), io.StringIO()
        with patch.object(subject.shared, "main") as handler:
            code = subject.main(io.BytesIO(b'{"action":"inspect","action":"execute"}\n'), out, err)
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(err.getvalue())["error"], "duplicate_json_key")
        handler.assert_not_called()


if __name__ == "__main__":
    unittest.main()
