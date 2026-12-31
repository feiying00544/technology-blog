"""In-memory tests of Windows stream and interactive gates."""
import io
import ctypes
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from storage.ordinary_windows import WindowsHandles, _stream_names, batch_lease, user_protect, path_is_absent
from storage.project_policy import session_scope


def stream_record(name, step=0):
    encoded = name.encode("utf-16-le")
    return step.to_bytes(4, "little") + len(encoded).to_bytes(4, "little") + bytes(16) + encoded


class WindowsPrimitiveTests(unittest.TestCase):
    def test_stream_parser(self):
        self.assertEqual(_stream_names(stream_record("::$DATA")), ["::$DATA"])
        for data in (b"", (40).to_bytes(4, "little") + bytes(20),
                     bytes(4) + (3).to_bytes(4, "little") + bytes(20)):
            with self.subTest(data=data), self.assertRaises(ValueError):
                _stream_names(data)

    def test_only_missing_is_absent(self):
        with mock.patch("storage.ordinary_windows.os.lstat", side_effect=FileNotFoundError()):
            self.assertTrue(path_is_absent(r"F:\synthetic"))
        with mock.patch("storage.ordinary_windows.os.lstat", side_effect=PermissionError()):
            with self.assertRaises(PermissionError):
                path_is_absent(r"F:\synthetic")
        with mock.patch("storage.ordinary_windows.os.lstat", return_value=object()):
            self.assertFalse(path_is_absent(r"F:\synthetic"))

    def test_noninteractive_disposition_is_refused(self):
        instance = WindowsHandles.__new__(WindowsHandles)
        instance.k = mock.Mock()
        with mock.patch.object(sys, "stdin", io.StringIO()):
            with self.assertRaises(RuntimeError):
                instance.dispose(1)
        instance.k.SetFileInformationByHandle.assert_not_called()

    def test_protected_bytes_and_nonblocking_lease(self):
        encrypted = user_protect(b"synthetic control data")
        self.assertEqual(user_protect(encrypted, decrypt=True), b"synthetic control data")
        scope = session_scope(r"F:\code\go-tool", "verify", "session-synthetic")
        with batch_lease(scope):
            with self.assertRaises(ValueError):
                with batch_lease(scope):
                    self.fail("a batch lease must not be reentered")

    def test_rename_request_is_no_replace(self):
        instance = WindowsHandles.__new__(WindowsHandles)
        instance.check_volume = mock.Mock()
        instance.k = mock.Mock()
        seen = []

        def fake_set(handle, kind, pointer, size):
            seen.append((handle, kind, ctypes.cast(pointer, ctypes.POINTER(ctypes.c_ubyte))[0], size))
            return True

        instance.k.SetFileInformationByHandle.side_effect = fake_set
        instance.rename_no_replace(123, r"F:\code\go-tool\verify\archived\session-a")
        self.assertEqual(seen[0][:3], (123, 3, 0))


if __name__ == "__main__":
    unittest.main()
