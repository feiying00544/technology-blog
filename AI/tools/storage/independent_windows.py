"""Low-level, handle-bound Windows rename for archive implementations.

This primitive does not authorize a move, acquire a lease or coordination
lock, inspect registrations, hash content, or create destination directories.
Those duties and independent endpoint verification belong to the caller.
"""
import ctypes
from ctypes import wintypes
from contextlib import contextmanager, ExitStack
import hashlib
import json
import ntpath
import os
import re

from .ordinary_windows import WindowsHandles


class _RenameInfo(ctypes.Structure):
    _fields_ = [("replace", ctypes.c_ubyte), ("root", wintypes.HANDLE),
                ("name_length", wintypes.DWORD), ("name", ctypes.c_ushort)]


class _Overlapped(ctypes.Structure):
    _fields_ = [("internal", ctypes.c_size_t), ("internal_high", ctypes.c_size_t),
                ("offset", wintypes.DWORD), ("offset_high", wintypes.DWORD),
                ("event", wintypes.HANDLE)]


class _ProcessEntry(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("usage", wintypes.DWORD), ("pid", wintypes.DWORD),
                ("heap", ctypes.c_size_t), ("module", wintypes.DWORD), ("threads", wintypes.DWORD),
                ("parent_pid", wintypes.DWORD), ("priority", wintypes.LONG), ("flags", wintypes.DWORD),
                ("executable", wintypes.WCHAR * 260)]


class _UnicodeString(ctypes.Structure):
    _fields_ = [("length", wintypes.USHORT), ("maximum_length", wintypes.USHORT),
                ("buffer", wintypes.LPWSTR)]


class _ObjectAttributes(ctypes.Structure):
    _fields_ = [("length", wintypes.DWORD), ("root", wintypes.HANDLE),
                ("name", ctypes.POINTER(_UnicodeString)), ("attributes", wintypes.DWORD),
                ("security_descriptor", ctypes.c_void_p), ("security_qos", ctypes.c_void_p)]


class _IoStatus(ctypes.Structure):
    _fields_ = [("status", ctypes.c_void_p), ("information", ctypes.c_size_t)]


class EndpointUnconfirmed(RuntimeError):
    """The rename succeeded but its destination could not be verified."""


class DirectoryCreationUnconfirmed(RuntimeError):
    """A directory was created but its security or identity was not confirmed."""


def _component(value):
    if (not isinstance(value, str) or not value or value in (".", "..")
            or value[-1] in ". " or any(ord(ch) < 32 or ch in '\\/:*?"<>|' for ch in value)
            or re.fullmatch(r"(?i)(CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9])(?:\..*)?", value)):
        raise ValueError("invalid_name")
    return value


def _rename_buffer(path):
    encoded = path.encode("utf-16-le", errors="strict")
    if not encoded or len(encoded) > 65534 or b"\0\0" in [encoded[i:i + 2] for i in range(0, len(encoded), 2)]:
        raise ValueError("invalid_destination")
    offset = _RenameInfo.name.offset
    buffer = ctypes.create_string_buffer(offset + len(encoded) + 2)
    header = _RenameInfo.from_buffer(buffer)
    header.replace = 0
    header.root = None
    header.name_length = len(encoded)
    ctypes.memmove(ctypes.addressof(buffer) + offset, encoded, len(encoded))
    return buffer


class NativeRename:
    """Use only with exclusive source and pinned, non-reparse parent handles."""

    def __init__(self):
        if os.name != "nt":
            raise RuntimeError("Windows required")
        self.api = WindowsHandles()
        self.kernel = self.api.k
        self.kernel.GetFinalPathNameByHandleW.argtypes = [wintypes.HANDLE, wintypes.LPWSTR,
                                                          wintypes.DWORD, wintypes.DWORD]
        self.kernel.GetFinalPathNameByHandleW.restype = wintypes.DWORD

    def _path(self, handle):
        result = ctypes.create_unicode_buffer(32768)
        size = self.kernel.GetFinalPathNameByHandleW(handle, result, len(result), 0)
        if not size or size >= len(result):
            raise OSError("handle_path_unavailable")
        return result.value

    def rename(self, source, source_parent, destination_parent, source_name, destination_name,
               expected_source, expected_source_parent, expected_destination_parent):
        """Rename once, preserving identity; caller owns all handles and checks."""
        source_name, destination_name = _component(source_name), _component(destination_name)
        info = self.api.inspect(source, directory=False)
        left = self.api.inspect(source_parent, directory=True)
        right = self.api.inspect(destination_parent, directory=True)
        if (info != expected_source or left != expected_source_parent or right != expected_destination_parent
                or info[0] != left[0] or info[0] != right[0] or left[6] != right[6]):
            raise ValueError("move_evidence_changed")
        source_path = ntpath.join(self._path(source_parent), source_name)
        if self._path(source) != source_path:
            raise ValueError("source_path_changed")
        destination_path = ntpath.join(self._path(destination_parent), destination_name)
        buffer = _rename_buffer(destination_path)
        # Compare descriptors and identities again immediately before the syscall.
        if (self.api.inspect(source, directory=False) != info
                or self.api.inspect(source_parent, directory=True) != left
                or self.api.inspect(destination_parent, directory=True) != right):
            raise ValueError("move_evidence_changed")
        if not self.kernel.SetFileInformationByHandle(source, 3, buffer, len(buffer)):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            after = self.api.inspect(source, directory=False)
            if ((after[0], after[1], after[2], after[3], after[6]) !=
                    (info[0], info[1], info[2], info[3], info[6])
                    or self._path(source) != destination_path
                    or self._path(destination_parent) != ntpath.dirname(destination_path)):
                raise ValueError("rename_identity_or_path_changed")
        except Exception as error:
            raise EndpointUnconfirmed("rename_endpoint_unconfirmed") from error


@contextmanager
def existing_coordination_lock(state_root):
    """Hold an already existing coordination.lock without creating control state."""
    if os.name != "nt":
        raise RuntimeError("Windows required")
    if (not isinstance(state_root, str) or not re.fullmatch(r"[A-Za-z]:\\.*", state_root)
            or ntpath.normpath(state_root) != state_root):
        raise ValueError("invalid_state_root")
    api = WindowsHandles()
    kernel = api.k
    kernel.GetFinalPathNameByHandleW.argtypes = [wintypes.HANDLE, wintypes.LPWSTR,
                                                  wintypes.DWORD, wintypes.DWORD]
    kernel.GetFinalPathNameByHandleW.restype = wintypes.DWORD
    kernel.LockFileEx.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD,
                                  wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(_Overlapped)]
    kernel.LockFileEx.restype = wintypes.BOOL
    kernel.UnlockFileEx.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD,
                                    wintypes.DWORD, ctypes.POINTER(_Overlapped)]
    kernel.UnlockFileEx.restype = wintypes.BOOL

    def path_of(handle):
        buffer = ctypes.create_unicode_buffer(32768)
        size = kernel.GetFinalPathNameByHandleW(handle, buffer, len(buffer), 0)
        if not size or size >= len(buffer) or not buffer.value.startswith("\\\\?\\"):
            raise ValueError("lock_path_unavailable")
        return ntpath.normcase(buffer.value[4:])

    chain, current = [], state_root
    while True:
        chain.append(current)
        parent = ntpath.dirname(current)
        if parent == current:
            break
        current = parent
    with ExitStack() as stack:
        for path in reversed(chain):
            handle = api.open(path, directory=True, ancestor=True)
            stack.callback(api.close, handle)
            if path_of(handle) != ntpath.normcase(path):
                raise ValueError("lock_parent_changed")
        lock_path = ntpath.join(state_root, "coordination.lock")
        api.check_volume(lock_path)
        handle = kernel.CreateFileW("\\\\?\\" + lock_path, 0x80020080, 3, None, 3, 0x00200000, None)
        if handle == ctypes.c_void_p(-1).value:
            raise ValueError("coordination_unavailable")
        stack.callback(api.close, handle)
        initial = api.inspect(handle, directory=False)
        if path_of(handle) != ntpath.normcase(lock_path):
            raise ValueError("coordination_unavailable")
        overlap = _Overlapped()
        if not kernel.LockFileEx(handle, 3, 0, 1, 0, ctypes.byref(overlap)):
            raise ValueError("coordination_unavailable")
        try:
            if api.inspect(handle, directory=False) != initial or path_of(handle) != ntpath.normcase(lock_path):
                raise ValueError("coordination_unavailable")
            yield
        finally:
            if not kernel.UnlockFileEx(handle, 0, 1, 0, ctypes.byref(overlap)):
                raise OSError("coordination_unlock_failed")


@contextmanager
def exclusive_file(path, expected_size, expected_sha256):
    """Pin and hash a candidate on one exclusive handle; caller pins its parents."""
    if os.name != "nt":
        raise RuntimeError("Windows required")
    if (not isinstance(path, str) or not re.fullmatch(r"[A-Za-z]:\\.+", path)
            or ntpath.normpath(path) != path or type(expected_size) is not int or expected_size < 0
            or not isinstance(expected_sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_sha256)):
        raise ValueError("invalid_file_evidence")
    api = WindowsHandles()
    api.check_volume(path)
    kernel = api.k
    kernel.ReadFile.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
                                ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
    kernel.ReadFile.restype = wintypes.BOOL
    kernel.SetFilePointerEx.argtypes = [wintypes.HANDLE, ctypes.c_longlong,
                                       ctypes.POINTER(ctypes.c_longlong), wintypes.DWORD]
    kernel.SetFilePointerEx.restype = wintypes.BOOL
    kernel.GetFinalPathNameByHandleW.argtypes = [wintypes.HANDLE, wintypes.LPWSTR,
                                                  wintypes.DWORD, wintypes.DWORD]
    kernel.GetFinalPathNameByHandleW.restype = wintypes.DWORD
    handle = kernel.CreateFileW("\\\\?\\" + path, 0x80030080, 0, None, 3, 0x00200000, None)
    if handle == ctypes.c_void_p(-1).value:
        raise ValueError("file_unavailable_or_in_use")
    try:
        initial = api.inspect(handle, directory=False)
        name = ctypes.create_unicode_buffer(32768)
        length = kernel.GetFinalPathNameByHandleW(handle, name, len(name), 0)
        if (initial[2] != expected_size or not length or length >= len(name)
                or not name.value.startswith("\\\\?\\")
                or ntpath.normcase(name.value[4:]) != ntpath.normcase(path)):
            raise ValueError("file_evidence_changed")
        hashed, total = hashlib.sha256(), 0
        buffer = ctypes.create_string_buffer(1024 * 1024)
        while True:
            size = wintypes.DWORD()
            if not kernel.ReadFile(handle, buffer, len(buffer), ctypes.byref(size), None):
                raise ValueError("file_read_failed")
            if size.value == 0:
                break
            total += size.value
            if total > expected_size:
                raise ValueError("file_evidence_changed")
            hashed.update(buffer.raw[:size.value])
        if (total != expected_size or hashed.hexdigest() != expected_sha256
                or api.inspect(handle, directory=False) != initial):
            raise ValueError("file_evidence_changed")
        if not kernel.SetFilePointerEx(handle, 0, None, 0):
            raise ValueError("file_rewind_failed")
        yield api, handle, initial
    finally:
        api.close(handle)


@contextmanager
def pinned_directory_chain(path):
    """Pin an existing absolute directory chain without creating any path."""
    if os.name != "nt":
        raise RuntimeError("Windows required")
    if (not isinstance(path, str) or not re.fullmatch(r"[A-Za-z]:\\.*", path)
            or ntpath.normpath(path) != path):
        raise ValueError("invalid_directory")
    api = WindowsHandles()
    kernel = api.k
    kernel.GetFinalPathNameByHandleW.argtypes = [wintypes.HANDLE, wintypes.LPWSTR,
                                                  wintypes.DWORD, wintypes.DWORD]
    kernel.GetFinalPathNameByHandleW.restype = wintypes.DWORD
    chain, current = [], path
    while True:
        chain.append(current)
        parent = ntpath.dirname(current)
        if parent == current:
            break
        current = parent
    with ExitStack() as stack:
        volume, held = None, []
        for directory in reversed(chain):
            handle = api.open(directory, directory=True, ancestor=True)
            stack.callback(api.close, handle)
            identity = api.ancestor_identity(handle)
            if volume is None:
                volume = identity[0]
            if identity[0] != volume:
                raise ValueError("directory_volume_changed")
            final = ctypes.create_unicode_buffer(32768)
            length = kernel.GetFinalPathNameByHandleW(handle, final, len(final), 0)
            if (not length or length >= len(final) or not final.value.startswith("\\\\?\\")
                    or ntpath.normcase(final.value[4:]) != ntpath.normcase(directory)):
                raise ValueError("directory_path_changed")
            held.append((handle, identity))
        yield api, held[-1][0], tuple(held)


@contextmanager
def pinned_json(path, limit, *, with_identity=False):
    """Read one bounded JSON object while holding its file against changes.

    The caller must hold the complete parent chain and the registry lock.
    """
    if os.name != "nt":
        raise RuntimeError("Windows required")
    if (not isinstance(path, str) or not re.fullmatch(r"[A-Za-z]:\\.+", path)
            or ntpath.normpath(path) != path or type(limit) is not int or not 0 < limit <= 512 * 1024 * 1024):
        raise ValueError("invalid_control_path")
    api = WindowsHandles()
    api.check_volume(path)
    kernel = api.k
    kernel.ReadFile.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
                                ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
    kernel.ReadFile.restype = wintypes.BOOL
    kernel.GetFinalPathNameByHandleW.argtypes = [wintypes.HANDLE, wintypes.LPWSTR,
                                                  wintypes.DWORD, wintypes.DWORD]
    kernel.GetFinalPathNameByHandleW.restype = wintypes.DWORD
    handle = kernel.CreateFileW("\\\\?\\" + path, 0x80020080, 1, None, 3, 0x00200000, None)
    if handle == ctypes.c_void_p(-1).value:
        raise ValueError("control_unavailable")
    try:
        initial = api.inspect(handle, directory=False)
        name = ctypes.create_unicode_buffer(32768)
        size = kernel.GetFinalPathNameByHandleW(handle, name, len(name), 0)
        if (initial[2] > limit or not size or size >= len(name) or not name.value.startswith("\\\\?\\")
                or ntpath.normcase(name.value[4:]) != ntpath.normcase(path)):
            raise ValueError("control_changed")
        data = bytearray()
        buffer = ctypes.create_string_buffer(1024 * 1024)
        while True:
            count = wintypes.DWORD()
            if not kernel.ReadFile(handle, buffer, len(buffer), ctypes.byref(count), None):
                raise ValueError("control_unavailable")
            if not count.value:
                break
            data.extend(buffer.raw[:count.value])
            if len(data) > limit:
                raise ValueError("control_too_large")
        if len(data) != initial[2] or api.inspect(handle, directory=False) != initial:
            raise ValueError("control_changed")
        def unique(pairs):
            result = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError("duplicate_json_key")
                result[key] = value
            return result
        def invalid_constant(_):
            raise ValueError("invalid_json_constant")
        try:
            value = json.loads(data.decode("utf-8"), object_pairs_hook=unique, parse_constant=invalid_constant)
        except (UnicodeError, json.JSONDecodeError) as error:
            raise ValueError("invalid_control_json") from error
        if not isinstance(value, dict):
            raise ValueError("invalid_control_json")
        yield (value, (initial[0], initial[1])) if with_identity else value
    finally:
        api.close(handle)


@contextmanager
def create_pinned_child(parent, name, expected_parent):
    """Create exactly one new child under an already pinned directory handle."""
    if os.name != "nt":
        raise RuntimeError("Windows required")
    name = _component(name)
    api = WindowsHandles()
    kernel = api.k
    ntdll = ctypes.WinDLL("ntdll", use_last_error=True)
    kernel.GetFinalPathNameByHandleW.argtypes = [wintypes.HANDLE, wintypes.LPWSTR,
                                                  wintypes.DWORD, wintypes.DWORD]
    kernel.GetFinalPathNameByHandleW.restype = wintypes.DWORD
    ntdll.NtCreateFile.argtypes = [ctypes.POINTER(wintypes.HANDLE), wintypes.DWORD,
                                  ctypes.POINTER(_ObjectAttributes), ctypes.POINTER(_IoStatus),
                                  ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
                                  wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
    ntdll.NtCreateFile.restype = wintypes.LONG
    def final_path(handle):
        value = ctypes.create_unicode_buffer(32768)
        length = kernel.GetFinalPathNameByHandleW(handle, value, len(value), 0)
        if not length or length >= len(value) or not re.fullmatch(r"\\\\\?\\[A-Za-z]:\\.*", value.value):
            raise ValueError("directory_path_unavailable")
        return value.value
    before = api.inspect(parent, directory=True)
    if before != expected_parent:
        raise ValueError("parent_evidence_changed")
    parent_path = final_path(parent)
    full = ntpath.join(parent_path, name)
    encoded_size = len(name.encode("utf-16-le"))
    if encoded_size > 65532:
        raise ValueError("invalid_name")
    name_buffer = ctypes.create_unicode_buffer(name)
    unicode_name = _UnicodeString(encoded_size, encoded_size + 2, ctypes.cast(name_buffer, wintypes.LPWSTR))
    attributes = _ObjectAttributes(ctypes.sizeof(_ObjectAttributes), parent, ctypes.pointer(unicode_name), 0, None, None)
    status, handle_value = _IoStatus(), wintypes.HANDLE()
    result = ntdll.NtCreateFile(ctypes.byref(handle_value), 0x20085, ctypes.byref(attributes), ctypes.byref(status),
                                None, 0, 3, 2, 0x00200001, None, 0)
    if result < 0:
        raise ValueError("directory_creation_failed")
    handle = handle_value.value
    try:
        if not handle or handle == ctypes.c_void_p(-1).value or status.information != 2:
            raise ValueError("created_directory_handle_unavailable")
        child = api.inspect(handle, directory=True)
        after = api.inspect(parent, directory=True)
        if ((after[0], after[1], after[3], after[6]) != (before[0], before[1], before[3], before[6])
                or child[0] != before[0] or child[6] != before[6] or final_path(parent) != parent_path
                or final_path(handle) != full):
            raise ValueError("created_directory_evidence_changed")
    except Exception as error:
        if handle and handle != ctypes.c_void_p(-1).value:
            api.close(handle)
        raise DirectoryCreationUnconfirmed("directory_creation_unconfirmed") from error
    try:
        yield api, handle, child
    finally:
        api.close(handle)


@contextmanager
def open_create_directory(path):
    """Open an existing directory for child creation; caller pins its ancestors."""
    if os.name != "nt":
        raise RuntimeError("Windows required")
    if (not isinstance(path, str) or not re.fullmatch(r"[A-Za-z]:\\.*", path)
            or ntpath.normpath(path) != path):
        raise ValueError("invalid_directory")
    api = WindowsHandles()
    api.check_volume(path)
    kernel = api.k
    kernel.GetFinalPathNameByHandleW.argtypes = [wintypes.HANDLE, wintypes.LPWSTR,
                                                  wintypes.DWORD, wintypes.DWORD]
    kernel.GetFinalPathNameByHandleW.restype = wintypes.DWORD
    handle = kernel.CreateFileW("\\\\?\\" + path, 0x20085, 3, None, 3, 0x02200000, None)
    if handle == ctypes.c_void_p(-1).value:
        raise ValueError("directory_unavailable")
    try:
        evidence = api.inspect(handle, directory=True)
        actual = ctypes.create_unicode_buffer(32768)
        length = kernel.GetFinalPathNameByHandleW(handle, actual, len(actual), 0)
        if (not length or length >= len(actual) or not actual.value.startswith("\\\\?\\")
                or ntpath.normcase(actual.value[4:]) != ntpath.normcase(path)):
            raise ValueError("directory_path_changed")
        yield api, handle, evidence
    finally:
        api.close(handle)


def observe_file_identity(path):
    """Observe a file identity on a second handle; caller pins its ancestors."""
    if os.name != "nt":
        raise RuntimeError("Windows required")
    if (not isinstance(path, str) or not re.fullmatch(r"[A-Za-z]:\\.+", path)
            or ntpath.normpath(path) != path):
        raise ValueError("invalid_file_path")
    api = WindowsHandles()
    api.check_volume(path)
    kernel = api.k
    kernel.GetFinalPathNameByHandleW.argtypes = [wintypes.HANDLE, wintypes.LPWSTR,
                                                  wintypes.DWORD, wintypes.DWORD]
    kernel.GetFinalPathNameByHandleW.restype = wintypes.DWORD
    handle = kernel.CreateFileW("\\\\?\\" + path, 0x80, 7, None, 3, 0x00200000, None)
    if handle == ctypes.c_void_p(-1).value:
        raise ValueError("file_identity_unavailable")
    try:
        info = api._info(handle, False)
        actual = ctypes.create_unicode_buffer(32768)
        length = kernel.GetFinalPathNameByHandleW(handle, actual, len(actual), 0)
        if (not length or length >= len(actual) or not actual.value.startswith("\\\\?\\")
                or ntpath.normcase(actual.value[4:]) != ntpath.normcase(path)):
            raise ValueError("file_identity_changed")
        return info[0], info[1]
    finally:
        api.close(handle)


def executable_short_basename(path):
    """Discover the EXE alias before acquiring its exclusive file handle."""
    if os.name != "nt":
        raise RuntimeError("Windows required")
    if not isinstance(path, str) or not re.fullmatch(r"[A-Za-z]:\\.+", path) or ntpath.normpath(path) != path:
        raise ValueError("invalid_executable_path")
    api = WindowsHandles()
    kernel = api.k
    kernel.GetShortPathNameW.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD]
    kernel.GetShortPathNameW.restype = wintypes.DWORD
    short = ctypes.create_unicode_buffer(32768)
    size = kernel.GetShortPathNameW(path, short, len(short))
    if not size or size >= len(short):
        raise ValueError("executable_alias_unavailable")
    return _component(ntpath.basename(short.value))


def require_executable_idle(path, expected_identity, short_basename):
    """Reject running or uninspectable matches while the EXE is pinned."""
    if os.name != "nt":
        raise RuntimeError("Windows required")
    if (not isinstance(path, str) or not re.fullmatch(r"[A-Za-z]:\\.+", path)
            or ntpath.normpath(path) != path or not isinstance(expected_identity, tuple)
            or len(expected_identity) != 2 or not all(type(v) is int and v > 0 for v in expected_identity)):
        raise ValueError("invalid_executable_evidence")
    names = {ntpath.basename(path).casefold(), _component(short_basename).casefold()}
    api = WindowsHandles()
    kernel = api.k
    kernel.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    kernel.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ProcessEntry)]
    kernel.Process32FirstW.restype = wintypes.BOOL
    kernel.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ProcessEntry)]
    kernel.Process32NextW.restype = wintypes.BOOL
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                                  ctypes.POINTER(wintypes.DWORD)]
    kernel.QueryFullProcessImageNameW.restype = wintypes.BOOL
    snapshot = kernel.CreateToolhelp32Snapshot(2, 0)
    if snapshot == ctypes.c_void_p(-1).value:
        raise ValueError("process_inventory_unavailable")
    try:
        entry = _ProcessEntry()
        entry.size = ctypes.sizeof(entry)
        more = kernel.Process32FirstW(snapshot, ctypes.byref(entry))
        while more:
            if entry.executable.casefold() in names:
                process = kernel.OpenProcess(0x1000, False, entry.pid)
                if not process:
                    raise ValueError("process_identity_unavailable")
                try:
                    image = ctypes.create_unicode_buffer(32768)
                    length = wintypes.DWORD(len(image))
                    if not kernel.QueryFullProcessImageNameW(process, 0, image, ctypes.byref(length)) or not 0 < length.value < len(image):
                        raise ValueError("process_identity_unavailable")
                    if ntpath.normcase(ntpath.normpath(image.value)) == ntpath.normcase(path):
                        raise ValueError("executable_running")
                    other = kernel.CreateFileW("\\\\?\\" + image.value, 0x80, 7, None, 3, 0x00200000, None)
                    if other == ctypes.c_void_p(-1).value:
                        raise ValueError("process_identity_unavailable")
                    try:
                        info = api._info(other, False)
                        if (info[0], info[1]) == expected_identity:
                            raise ValueError("executable_running")
                    finally:
                        api.close(other)
                finally:
                    api.close(process)
            more = kernel.Process32NextW(snapshot, ctypes.byref(entry))
        if ctypes.get_last_error() != 18:
            raise ValueError("process_inventory_incomplete")
    finally:
        api.close(snapshot)
