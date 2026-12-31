"""Fault injection at the native record boundary; no real files are opened."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from AI.tools.storage.formal_windows_records import ControlWriteUnconfirmed, NativeRecordBackend
from test_formal_approval import Guard


class Function:
    def __init__(self, result):
        self.result = result

    def __call__(self, *args):
        return self.result


class Api:
    def __init__(self):
        self.k = type("Kernel", (), {})()
        self.k.FlushFileBuffers = Function(True)
        self.k.SetFilePointerEx = Function(True)
        self.k.WriteFile = Function(False)
        self.closed = []

    def close(self, handle):
        self.closed.append(handle)


class NativeRecordTest(unittest.TestCase):
    def test_failed_write_is_uncertain_and_handle_is_closed(self):
        backend = object.__new__(NativeRecordBackend)
        backend.guard = Guard()
        api = Api()
        backend._open_file = lambda area, name, create: (api, 7, (1, 2, 0, 0, 0, 0, "acl"))
        with self.assertRaises(ControlWriteUnconfirmed):
            backend.create("issued/" + "a" * 64 + ".json", b"data")
        self.assertEqual(api.closed, [7])

    def test_only_exact_record_names_are_accepted(self):
        backend = object.__new__(NativeRecordBackend)
        self.assertEqual(backend._parts("original.bin"), ("", "original.bin"))
        self.assertEqual(backend._parts("events/000000000001.json"), ("events", "000000000001.json"))
        for invalid in ("../manifest.json", "issued/../file", "issued/manifest.json", "elsewhere/x.json"):
            with self.assertRaises(ValueError):
                backend._parts(invalid)


if __name__ == "__main__":
    unittest.main()
