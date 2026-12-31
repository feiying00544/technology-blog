"""In-memory checks only: the native rename syscall is never invoked."""
import ctypes
import hashlib
import sys
import unittest
from unittest import mock
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.storage import independent_windows as subject


FILE = (7, 12, 4, 0, 1, 2, "file-security")
LEFT = (7, 13, 0, 16, 1, 2, "parent-security")
RIGHT = (7, 14, 0, 16, 1, 2, "parent-security")


class Api:
    def __init__(self):
        self.values = {1: FILE, 2: LEFT, 3: RIGHT}

    def inspect(self, handle, *, directory):
        return self.values[handle]


class Kernel:
    def __init__(self, paths):
        self.paths, self.calls = paths, 0

    def SetFileInformationByHandle(self, source, kind, buffer, length):
        self.calls += 1
        self.header = subject._RenameInfo.from_buffer(buffer)
        self.encoded = ctypes.string_at(ctypes.addressof(buffer) + subject._RenameInfo.name.offset,
                                        self.header.name_length).decode("utf-16-le")
        self.paths[source] = self.encoded
        return True


class NativeRenameTests(unittest.TestCase):
    def setUp(self):
        self.subject = subject.NativeRename.__new__(subject.NativeRename)
        self.subject.api = Api()
        self.paths = {1: r"\\?\F:\source\item", 2: r"\\?\F:\source", 3: r"\\?\F:\target"}
        self.subject.kernel = Kernel(self.paths)
        self.subject._path = lambda handle: self.paths[handle]

    def move(self):
        self.subject.rename(1, 2, 3, "item", "item", FILE, LEFT, RIGHT)

    def test_single_non_overwriting_rename_and_endpoint_verification(self):
        self.move()
        self.assertEqual(self.subject.kernel.calls, 1)
        self.assertEqual(self.subject.kernel.header.replace, 0)
        self.assertIsNone(self.subject.kernel.header.root)
        self.assertEqual(self.subject.kernel.encoded, r"\\?\F:\target\item")

    def test_security_or_volume_drift_is_refused_before_syscall(self):
        for bad in [(8, *RIGHT[1:]), (*RIGHT[:6], "different")]:
            self.subject.api.values[3] = bad
            with self.assertRaisesRegex(ValueError, "move_evidence_changed"):
                self.move()
            self.assertEqual(self.subject.kernel.calls, 0)

    def test_source_path_drift_is_refused_before_syscall(self):
        self.paths[1] = r"\\?\F:\source\other"
        with self.assertRaisesRegex(ValueError, "source_path_changed"):
            self.move()
        self.assertEqual(self.subject.kernel.calls, 0)

    def test_after_rename_mismatch_is_unconfirmed(self):
        original = self.subject.kernel.SetFileInformationByHandle
        def mismatch(*args):
            result = original(*args)
            self.paths[1] = r"\\?\F:\target\other"
            return result
        self.subject.kernel.SetFileInformationByHandle = mismatch
        with self.assertRaises(subject.EndpointUnconfirmed):
            self.move()
        self.assertEqual(self.subject.kernel.calls, 1)

    def test_names_reject_streams_aliases_and_traversal(self):
        for value in ("", ".", "..", "CON.txt", "COM0", "a:b", "a\\b", "a/b", "bad.", "a\0b"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                subject._component(value)


class Function:
    def __init__(self, function):
        self.function = function

    def __call__(self, *args):
        return self.function(*args)


class LockTests(unittest.TestCase):
    def fixture(self, lock_result=True, open_result=33):
        paths = {1: "\\\\?\\F:\\", 2: r"\\?\F:\state", 33: r"\\?\F:\state\coordination.lock"}
        api = mock.Mock()
        api.open.side_effect = [1, 2]
        api.inspect.return_value = FILE
        kernel = mock.Mock()
        kernel.CreateFileW.return_value = open_result
        def final_path(handle, buffer, length, flags):
            buffer.value = paths[handle]
            return len(buffer.value)
        kernel.GetFinalPathNameByHandleW = Function(final_path)
        kernel.LockFileEx = Function(lambda *args: lock_result)
        kernel.UnlockFileEx = Function(lambda *args: True)
        api.k = kernel
        return api, kernel

    def test_open_existing_only_and_release(self):
        api, kernel = self.fixture()
        with mock.patch.object(subject.os, "name", "nt"), mock.patch.object(subject, "WindowsHandles", return_value=api):
            with subject.existing_coordination_lock(r"F:\state"):
                self.assertEqual(api.close.call_count, 0)
        self.assertEqual(kernel.CreateFileW.call_args.args[4], 3)
        self.assertEqual(api.close.call_count, 3)

    def test_missing_or_busy_refuses_without_creating(self):
        for locked, opened in ((True, ctypes.c_void_p(-1).value), (False, 33)):
            api, kernel = self.fixture(locked, opened)
            with mock.patch.object(subject.os, "name", "nt"), mock.patch.object(subject, "WindowsHandles", return_value=api):
                with self.assertRaisesRegex(ValueError, "coordination_unavailable"):
                    with subject.existing_coordination_lock(r"F:\state"):
                        self.fail("missing or busy lock was accepted")
            self.assertEqual(kernel.CreateFileW.call_args.args[4], 3)


class ExclusiveFileTests(unittest.TestCase):
    def fixture(self, content):
        api = mock.Mock()
        api.inspect.return_value = (7, 12, len(content), 0, 1, 2, "security")
        kernel = mock.Mock()
        kernel.CreateFileW.return_value = 9
        chunks = [content, b""]
        def read(handle, buffer, length, count, overlap):
            chunk = chunks.pop(0)
            ctypes.memmove(buffer, chunk, len(chunk))
            ctypes.cast(count, ctypes.POINTER(subject.wintypes.DWORD))[0] = len(chunk)
            return True
        def final_path(handle, buffer, length, flags):
            buffer.value = r"\\?\F:\source\item"
            return len(buffer.value)
        kernel.ReadFile = Function(read)
        kernel.GetFinalPathNameByHandleW = Function(final_path)
        kernel.SetFilePointerEx = Function(lambda *args: True)
        api.k = kernel
        return api, kernel

    def test_exclusive_handle_is_hashed_and_retained(self):
        api, kernel = self.fixture(b"data")
        with mock.patch.object(subject.os, "name", "nt"), mock.patch.object(subject, "WindowsHandles", return_value=api):
            with subject.exclusive_file(r"F:\source\item", 4, hashlib.sha256(b"data").hexdigest()) as result:
                self.assertEqual(result[1], 9)
                api.close.assert_not_called()
        self.assertEqual(kernel.CreateFileW.call_args.args[2], 0)
        api.close.assert_called_once_with(9)

    def test_digest_mismatch_closes_handle_without_yield(self):
        api, _ = self.fixture(b"data")
        with mock.patch.object(subject.os, "name", "nt"), mock.patch.object(subject, "WindowsHandles", return_value=api):
            with self.assertRaisesRegex(ValueError, "file_evidence_changed"):
                with subject.exclusive_file(r"F:\source\item", 4, "0" * 64):
                    self.fail("invalid digest accepted")
        api.close.assert_called_once_with(9)


class ParentChainTests(unittest.TestCase):
    def test_chain_is_pinned_until_context_exit(self):
        api, _ = LockTests().fixture()
        api.ancestor_identity.side_effect = [(7, 1), (7, 2)]
        with mock.patch.object(subject.os, "name", "nt"), mock.patch.object(subject, "WindowsHandles", return_value=api):
            with subject.pinned_directory_chain(r"F:\state") as (_, parent, handles):
                self.assertEqual(parent, 2)
                self.assertEqual(len(handles), 2)
                api.close.assert_not_called()
        self.assertEqual(api.close.call_count, 2)

    def test_cross_volume_ancestor_refuses(self):
        api, _ = LockTests().fixture()
        api.ancestor_identity.side_effect = [(7, 1), (8, 2)]
        with mock.patch.object(subject.os, "name", "nt"), mock.patch.object(subject, "WindowsHandles", return_value=api):
            with self.assertRaisesRegex(ValueError, "directory_volume_changed"):
                with subject.pinned_directory_chain(r"F:\state"):
                    self.fail("cross-volume chain accepted")
        self.assertEqual(api.close.call_count, 2)


class PinnedJsonTests(unittest.TestCase):
    def test_duplicate_keys_refused_and_handle_closed(self):
        api, kernel = ExclusiveFileTests().fixture(b'{"x":1,"x":2}')
        with mock.patch.object(subject.os, "name", "nt"), mock.patch.object(subject, "WindowsHandles", return_value=api):
            with self.assertRaisesRegex(ValueError, "duplicate_json_key"):
                with subject.pinned_json(r"F:\source\item", 100):
                    self.fail("duplicate key accepted")
        self.assertEqual(kernel.CreateFileW.call_args.args[2], 1)
        api.close.assert_called_once_with(9)

    def test_json_handle_held_for_caller(self):
        api, _ = ExclusiveFileTests().fixture(b'{"x":1}')
        with mock.patch.object(subject.os, "name", "nt"), mock.patch.object(subject, "WindowsHandles", return_value=api):
            with subject.pinned_json(r"F:\source\item", 100) as value:
                self.assertEqual(value, {"x": 1})
                api.close.assert_not_called()
        api.close.assert_called_once_with(9)


class ChildCreationTests(unittest.TestCase):
    def fixture(self, child):
        api = mock.Mock()
        api.open.return_value = 4
        api.inspect.side_effect = [RIGHT, child, RIGHT]
        kernel = mock.Mock()
        paths = {3: r"\\?\F:\target", 4: r"\\?\F:\target\child"}
        def final_path(handle, buffer, length, flags):
            buffer.value = paths[handle]
            return len(buffer.value)
        kernel.GetFinalPathNameByHandleW = Function(final_path)
        def create(out, access, attributes, status, *args):
            ctypes.cast(out, ctypes.POINTER(subject.wintypes.HANDLE))[0] = 4
            ctypes.cast(status, ctypes.POINTER(subject._IoStatus)).contents.information = 2
            return 0
        api.fake_ntdll = SimpleNamespace(NtCreateFile=Function(create))
        api.k = kernel
        return api

    def test_child_is_pinned_and_security_checked(self):
        api = self.fixture((7, 15, 0, 16, 1, 2, "parent-security"))
        with mock.patch.object(subject.os, "name", "nt"), mock.patch.object(subject, "WindowsHandles", return_value=api), \
             mock.patch.object(subject.ctypes, "WinDLL", return_value=api.fake_ntdll):
            with subject.create_pinned_child(3, "child", RIGHT) as (_, handle, _):
                self.assertEqual(handle, 4)
                api.close.assert_not_called()
        api.close.assert_called_once_with(4)

    def test_security_mismatch_reports_creation_unconfirmed(self):
        api = self.fixture((7, 15, 0, 16, 1, 2, "different-security"))
        with mock.patch.object(subject.os, "name", "nt"), mock.patch.object(subject, "WindowsHandles", return_value=api), \
             mock.patch.object(subject.ctypes, "WinDLL", return_value=api.fake_ntdll):
            with self.assertRaises(subject.DirectoryCreationUnconfirmed):
                with subject.create_pinned_child(3, "child", RIGHT):
                    self.fail("unexpected child security accepted")
        api.close.assert_called_once_with(4)


class ProcessTests(unittest.TestCase):
    def fixture(self, image, identity=(7, 20)):
        api = mock.Mock()
        api._info.return_value = (*identity, 4, 0, 1, 2)
        kernel = mock.Mock()
        def short(path, buffer, size):
            buffer.value = path
            return len(path)
        def first(snapshot, pointer):
            entry = ctypes.cast(pointer, ctypes.POINTER(subject._ProcessEntry)).contents
            entry.pid = 123
            entry.executable = "go-tool.exe"
            return True
        def next_entry(snapshot, pointer):
            ctypes.set_last_error(18)
            return False
        def process_image(handle, flags, buffer, length):
            buffer.value = image
            ctypes.cast(length, ctypes.POINTER(subject.wintypes.DWORD))[0] = len(image)
            return True
        kernel.GetShortPathNameW = Function(short)
        kernel.CreateToolhelp32Snapshot = Function(lambda *args: 21)
        kernel.Process32FirstW = Function(first)
        kernel.Process32NextW = Function(next_entry)
        kernel.OpenProcess = Function(lambda *args: 22)
        kernel.QueryFullProcessImageNameW = Function(process_image)
        kernel.CreateFileW.return_value = 23
        api.k = kernel
        return api

    def test_matching_process_image_is_rejected(self):
        api = self.fixture(r"F:\source\go-tool.exe")
        with mock.patch.object(subject.os, "name", "nt"), mock.patch.object(subject, "WindowsHandles", return_value=api):
            with self.assertRaisesRegex(ValueError, "executable_running"):
                subject.require_executable_idle(r"F:\source\go-tool.exe", (7, 12), "go-tool.exe")

    def test_other_image_identity_does_not_conflict(self):
        api = self.fixture(r"F:\other\go-tool.exe")
        with mock.patch.object(subject.os, "name", "nt"), mock.patch.object(subject, "WindowsHandles", return_value=api):
            subject.require_executable_idle(r"F:\source\go-tool.exe", (7, 12), "go-tool.exe")
        self.assertEqual(api.close.call_count, 3)

    def test_other_path_same_identity_is_rejected(self):
        api = self.fixture(r"F:\other\go-tool.exe", (7, 12))
        with mock.patch.object(subject.os, "name", "nt"), mock.patch.object(subject, "WindowsHandles", return_value=api):
            with self.assertRaisesRegex(ValueError, "executable_running"):
                subject.require_executable_idle(r"F:\source\go-tool.exe", (7, 12), "go-tool.exe")


if __name__ == "__main__":
    unittest.main()
