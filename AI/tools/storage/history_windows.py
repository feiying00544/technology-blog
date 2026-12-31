"""Exclusive child creation with an independently pinned child ACL digest."""
import ctypes
import hashlib
from ctypes import wintypes
from contextlib import contextmanager
import ntpath
import os
import re
import threading

from .independent_windows import (_IoStatus, _ObjectAttributes, _UnicodeString, _component, exclusive_file,
                                  DirectoryCreationUnconfirmed)
from .ordinary_windows import WindowsHandles
from .history_index import _path

_ACTIVE = set()
_ACTIVE_LOCK = threading.Lock()


def domain_mutex_name(project_root):
    """Return the canonical global mutex name for one exact project root."""
    key = hashlib.sha256(_path(project_root).encode("utf-8")).hexdigest()
    return "Global\\history-domain-v1-" + key


@contextmanager
def domain_lease(project_root):
    """Acquire a zero-wait bootstrap lease; abandoned leases require review."""
    if os.name != "nt":
        raise RuntimeError("windows_required")
    name = domain_mutex_name(project_root)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    kernel.CreateMutexW.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.ReleaseMutex.argtypes = [wintypes.HANDLE]
    kernel.ReleaseMutex.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL
    with _ACTIVE_LOCK:
        if name in _ACTIVE:
            raise ValueError("history_domain_busy")
        _ACTIVE.add(name)
    handle, acquired = None, False
    try:
        handle = kernel.CreateMutexW(None, False, name)
        if not handle:
            raise OSError(ctypes.get_last_error(), "history_domain_lease_unavailable")
        status = kernel.WaitForSingleObject(handle, 0)
        if status == 0x80:
            acquired = True
            raise ValueError("history_domain_lease_abandoned")
        if status != 0:
            raise ValueError("history_domain_busy")
        acquired = True
        yield
    finally:
        if acquired:
            kernel.ReleaseMutex(handle)
        if handle:
            kernel.CloseHandle(handle)
        with _ACTIVE_LOCK:
            _ACTIVE.discard(name)


def _stable(info):
    return info[0], info[1], info[3], info[6]


@contextmanager
def create_child(parent, name, expected_parent, child_acl):
    """Create once relative to a held parent; retain uncertain results."""
    if os.name != "nt":
        raise RuntimeError("windows_required")
    name = _component(name)
    if not isinstance(child_acl, str) or not re.fullmatch(r"[0-9a-f]{64}", child_acl):
        raise ValueError("invalid_child_acl")
    api = WindowsHandles()
    kernel = api.k
    ntdll = ctypes.WinDLL("ntdll", use_last_error=True)
    kernel.GetFinalPathNameByHandleW.argtypes = [wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD]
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
    if _stable(before) != _stable(expected_parent):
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
        if (_stable(after) != _stable(before) or child[0] != before[0] or child[6] != child_acl
                or final_path(parent) != parent_path or final_path(handle) != full):
            raise ValueError("created_directory_evidence_changed")
    except Exception as error:
        if handle and handle != ctypes.c_void_p(-1).value:
            api.close(handle)
        raise DirectoryCreationUnconfirmed("directory_creation_unconfirmed") from error
    try:
        yield api, handle, child
    finally:
        api.close(handle)


class CopyUnconfirmed(RuntimeError):
    """A target may have been created; retain it for explicit review."""


def copy_verified(source, size, digest, parent, parent_info, name, file_acl, *, source_identity=None):
    """Copy one pinned file to a new child of a held parent; never replace.

    The caller must pin source ancestors, hold both project and domain guards,
    and consume the independently approved exact plan before invoking this
    primitive. Failure can leave a partial target; this function never retries.
    """
    if os.name != "nt":
        raise RuntimeError("windows_required")
    name = _component(name)
    if not isinstance(file_acl, str) or not re.fullmatch(r"[0-9a-f]{64}", file_acl):
        raise ValueError("invalid_file_acl")
    api = WindowsHandles()
    kernel = api.k
    ntdll = ctypes.WinDLL("ntdll", use_last_error=True)
    ntdll.NtCreateFile.argtypes = [ctypes.POINTER(wintypes.HANDLE), wintypes.DWORD,
                                  ctypes.POINTER(_ObjectAttributes), ctypes.POINTER(_IoStatus),
                                  ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
                                  wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
    ntdll.NtCreateFile.restype = wintypes.LONG
    for method in ("ReadFile", "WriteFile"):
        fn = getattr(kernel, method)
        fn.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
        fn.restype = wintypes.BOOL
    kernel.FlushFileBuffers.argtypes = [wintypes.HANDLE]
    kernel.FlushFileBuffers.restype = wintypes.BOOL
    kernel.SetFilePointerEx.argtypes = [wintypes.HANDLE, ctypes.c_longlong, ctypes.POINTER(ctypes.c_longlong), wintypes.DWORD]
    kernel.SetFilePointerEx.restype = wintypes.BOOL
    if _stable(api.inspect(parent, directory=True)) != _stable(parent_info):
        raise ValueError("parent_evidence_changed")
    with exclusive_file(source, size, digest) as (src_api, src, src_info):
        if source_identity is not None and (src_info[0], src_info[1], src_info[6]) != source_identity:
            raise ValueError("source_identity_changed")
        if src_info[0] != parent_info[0]:
            raise ValueError("different_volume")
        text = ctypes.create_unicode_buffer(name)
        encoded = len(name.encode("utf-16-le"))
        if encoded > 65532:
            raise ValueError("invalid_name")
        string = _UnicodeString(encoded, encoded + 2, ctypes.cast(text, wintypes.LPWSTR))
        attrs = _ObjectAttributes(ctypes.sizeof(_ObjectAttributes), parent, ctypes.pointer(string), 0, None, None)
        status, output = _IoStatus(), wintypes.HANDLE()
        result = ntdll.NtCreateFile(ctypes.byref(output), 0xC0120081, ctypes.byref(attrs), ctypes.byref(status),
                                    None, 0, 0, 2, 0x00200060, None, 0)
        if result < 0:
            raise ValueError("copy_target_unavailable")
        handle = output.value
        try:
            if not handle or status.information != 2:
                raise ValueError("copy_target_unavailable")
            before = api.inspect(handle, directory=False)
            if before[0] != parent_info[0] or before[6] != file_acl:
                raise ValueError("copy_target_acl_mismatch")
            buf = ctypes.create_string_buffer(1024 * 1024)
            total = 0
            while True:
                read, written = wintypes.DWORD(), wintypes.DWORD()
                if not kernel.ReadFile(src, buf, len(buf), ctypes.byref(read), None):
                    raise ValueError("source_read_failed")
                if not read.value:
                    break
                total += read.value
                if total > size or not kernel.WriteFile(handle, buf, read.value, ctypes.byref(written), None) or written.value != read.value:
                    raise ValueError("copy_write_failed")
            if total != size or not kernel.FlushFileBuffers(handle) or not kernel.SetFilePointerEx(handle, 0, None, 0):
                raise ValueError("copy_flush_failed")
            hashed, read_total = hashlib.sha256(), 0
            while True:
                count = wintypes.DWORD()
                if not kernel.ReadFile(handle, buf, len(buf), ctypes.byref(count), None):
                    raise ValueError("copy_readback_failed")
                if not count.value:
                    break
                read_total += count.value
                if read_total > size:
                    raise ValueError("copy_readback_failed")
                hashed.update(buf.raw[:count.value])
            after = api.inspect(handle, directory=False)
            if (read_total != size or hashed.hexdigest() != digest or after[0:2] != before[0:2]
                    or after[2] != size or after[6] != file_acl or src_api.inspect(src, directory=False) != src_info
                    or _stable(api.inspect(parent, directory=True)) != _stable(parent_info)):
                raise ValueError("copy_readback_mismatch")
            return {"bytes": size, "sha256": digest, "identity": after[0:2]}
        except Exception as error:
            raise CopyUnconfirmed("copy_target_unconfirmed") from error
        finally:
            if handle:
                api.close(handle)
