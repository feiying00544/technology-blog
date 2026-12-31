"""Synthetic Windows API structures; never opens a real filesystem handle."""
import ctypes
from ctypes import wintypes
import hashlib
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from storage import disk_windows


class FakeKernel:
    def __init__(self, record):
        self.record, self.calls, self.closed = record, 0, []

    def GetFileInformationByHandleEx(self, handle, mode, buffer, size):
        self.calls += 1
        if self.calls == 1:
            ctypes.memmove(buffer, self.record, len(self.record))
            return 1
        ctypes.set_last_error(18)
        return 0

    def CloseHandle(self, handle):
        self.closed.append(handle)
        return 1


def record(name="item", *, step=0, attributes=0x10, ident=77):
    encoded = name.encode("utf-16-le")
    data = bytearray(104 + len(encoded))
    data[0:4] = step.to_bytes(4, "little")
    data[40:48] = (12).to_bytes(8, "little")
    data[56:60] = attributes.to_bytes(4, "little")
    data[60:64] = len(encoded).to_bytes(4, "little")
    data[96:104] = ident.to_bytes(8, "little")
    data[104:] = encoded
    return bytes(data)


class WindowsPrimitivesTest(unittest.TestCase):
    def test_directory_record_decodes_without_filesystem(self):
        kernel = FakeKernel(record())
        handle = disk_windows.Handle(SimpleNamespace(k=kernel), 123)
        self.assertEqual(list(handle.entries())[0], {"name": "item", "attributes": 16, "size": 12,
                                                    "created": 0, "written": 0, "file_id": 77})
        self.assertEqual(kernel.calls, 2)

    def test_bad_directory_record_is_rejected(self):
        kernel = FakeKernel(record("bad:name"))
        with self.assertRaisesRegex(ValueError, "invalid_directory_record"):
            list(disk_windows.Handle(SimpleNamespace(k=kernel), 123).entries())
        kernel = FakeKernel(record(step=4))
        with self.assertRaisesRegex(ValueError, "invalid_directory_record"):
            list(disk_windows.Handle(SimpleNamespace(k=kernel), 123).entries())

    def test_child_open_is_relative_and_rejects_reparse(self):
        kernel = FakeKernel(b"")
        calls = []
        def open_file(handle, access, attrs, io, size, flags, share, disposition, options, ea, ea_len):
            calls.append((attrs._obj.root, share, options))
            ctypes.cast(handle, ctypes.POINTER(wintypes.HANDLE))[0] = 456
            return 0
        nt = SimpleNamespace(NtCreateFile=open_file)
        parent = disk_windows.Handle(SimpleNamespace(k=kernel, nt=nt), 123)
        with patch.object(disk_windows.Handle, "info", return_value=SimpleNamespace(attrs=0x10)):
            with parent.open_child("safe", True) as child:
                self.assertEqual(child.value, 456)
        self.assertEqual(calls[0][0], 123)
        self.assertTrue(calls[0][2] & 0x00200000)
        self.assertEqual(kernel.closed, [456])
        with patch.object(disk_windows.Handle, "info", return_value=SimpleNamespace(attrs=0x410)):
            with self.assertRaisesRegex(ValueError, "unsafe_path"):
                parent.open_child("junction", True)
        with self.assertRaisesRegex(ValueError, "unsafe_path"):
            parent.open_child("..", True)

    def test_policy_is_opened_relative_and_digest_pinned(self):
        data = b'{"policyVersion":7}'
        calls = []
        class FakeNode:
            def __init__(self, level=0):
                self.level = level
            def __enter__(self):
                return self
            def __exit__(self, *unused):
                return False
            def open_child(self, name, directory, **kwargs):
                calls.append((name, directory, kwargs))
                return FakeNode(self.level + 1)
            def info(self):
                return SimpleNamespace(links=1)
            def read(self, limit):
                return data
        disk = object.__new__(disk_windows.WindowsDisk)
        disk.open_root = lambda root: FakeNode()
        self.assertEqual(disk.read_policy(r"C:\repo\policy.json", hashlib.sha256(data).hexdigest()), data)
        self.assertEqual(calls[-1], ("policy.json", False, {"read": True, "lock": True}))
        with self.assertRaisesRegex(ValueError, "hash_mismatch"):
            disk.read_policy(r"C:\repo\policy.json", "0" * 64)
        with self.assertRaisesRegex(ValueError, "unsafe_path"):
            disk.read_policy(r"C:\repo\..\policy.json", "0" * 64)

    def test_process_and_mutex_probes_fail_closed(self):
        class FakeProbes:
            def __init__(self):
                self.closed = []
                self.image = "example.exe"
            def CreateToolhelp32Snapshot(self, flags, pid):
                return 123
            def Process32FirstW(self, handle, entry):
                entry._obj.exe = self.image
                return True
            def Process32NextW(self, handle, entry):
                ctypes.set_last_error(18)
                return False
            def CloseHandle(self, handle):
                self.closed.append(handle)
                return True
            def OpenMutexW(self, access, inherit, name):
                ctypes.set_last_error(5)
                return 0
        disk = object.__new__(disk_windows.WindowsDisk)
        disk.k = FakeProbes()
        self.assertEqual(disk.idle("process:example.exe"), "busy")
        self.assertEqual(disk.idle("process:other.exe"), "idle")
        self.assertEqual(disk.idle("process:../bad"), "unavailable")
        self.assertEqual(disk.idle("msi"), "unavailable")
        self.assertEqual(disk.k.closed, [123, 123])


if __name__ == "__main__":
    unittest.main()
