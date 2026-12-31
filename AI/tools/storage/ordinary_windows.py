"""Conservative Windows handle primitives for ordinary-session inspection.

These primitives do not establish producer ownership, select a batch, or grant
deletion authority. Callers must hold the applicable ancestor handles and bind
every operation to independently validated selection and user confirmation.
"""
import ctypes
from ctypes import wintypes
from contextlib import contextmanager
import hashlib
import ntpath
import os
import re
import sys
import threading


_INVALID = ctypes.c_void_p(-1).value
_BAD_ATTRIBUTES = 0x1 | 0x2 | 0x4 | 0x400 | 0x1000 | 0x40000 | 0x400000
_DIRECTORY = 0x10
_OPEN_REPARSE = 0x00200000
_BACKUP = 0x02000000
_READ_ATTRIBUTES = 0x80
_READ_CONTROL = 0x20000
_DELETE = 0x10000
_LIST_DIRECTORY = 1
_ACTIVE = set()
_ACTIVE_LOCK = threading.Lock()


def path_is_absent(path):
    """Return true only when the endpoint is confirmed absent."""
    try:
        os.lstat("\\\\?\\" + path)
    except FileNotFoundError:
        return True
    return False


class _FileTime(ctypes.Structure):
    _fields_ = [("low", wintypes.DWORD), ("high", wintypes.DWORD)]


class _Info(ctypes.Structure):
    _fields_ = [("attrs", wintypes.DWORD), ("created", _FileTime), ("accessed", _FileTime),
                ("written", _FileTime), ("volume", wintypes.DWORD),
                ("size_high", wintypes.DWORD), ("size_low", wintypes.DWORD),
                ("links", wintypes.DWORD), ("index_high", wintypes.DWORD),
                ("index_low", wintypes.DWORD)]


class _BasicInfo(ctypes.Structure):
    _fields_ = [("created", ctypes.c_longlong), ("accessed", ctypes.c_longlong),
                ("written", ctypes.c_longlong), ("changed", ctypes.c_longlong),
                ("attributes", wintypes.DWORD)]


class _AclSize(ctypes.Structure):
    _fields_ = [("count", wintypes.DWORD), ("used", wintypes.DWORD), ("free", wintypes.DWORD)]


class _Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_ubyte))]


def user_protect(data, *, decrypt=False):
    """Bind small ordinary-session control data to the current Windows user."""
    if os.name != "nt" or not isinstance(data, bytes) or not data or len(data) > 16384:
        raise ValueError("invalid control data or platform")
    crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    source_storage = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
    source = _Blob(len(data), source_storage)
    entropy_data = b"ordinary-session-binding-v1"
    entropy_storage = (ctypes.c_ubyte * len(entropy_data)).from_buffer_copy(entropy_data)
    entropy = _Blob(len(entropy_data), entropy_storage)
    result = _Blob()
    if decrypt:
        function = crypt.CryptUnprotectData
        function.argtypes = [ctypes.POINTER(_Blob), ctypes.c_void_p, ctypes.POINTER(_Blob),
                             ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_Blob)]
    else:
        function = crypt.CryptProtectData
        function.argtypes = [ctypes.POINTER(_Blob), wintypes.LPCWSTR, ctypes.POINTER(_Blob),
                             ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_Blob)]
    function.restype = wintypes.BOOL
    if not function(ctypes.byref(source), None, ctypes.byref(entropy), None, None, 1, ctypes.byref(result)):
        raise ValueError("control binding failed")
    try:
        if not result.size or result.size > 16384:
            raise ValueError("invalid protected control data")
        return ctypes.string_at(result.data, result.size)
    finally:
        kernel.LocalFree(result.data)


@contextmanager
def batch_lease(scope):
    """Acquire only this batch's named lease without waiting."""
    if os.name != "nt":
        raise ValueError("Windows required")
    from .project_policy import batch_id
    key = hashlib.sha256((ntpath.normcase(scope.root) + "\0" + batch_id(scope)).encode("utf-8")).hexdigest()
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
        if key in _ACTIVE:
            raise ValueError("batch busy")
        _ACTIVE.add(key)
    handle, acquired = None, False
    try:
        handle = kernel.CreateMutexW(None, False, "Global\\ordinary-session-v1-" + key)
        if not handle:
            raise OSError(ctypes.get_last_error(), "batch lease unavailable")
        status = kernel.WaitForSingleObject(handle, 0)
        if status == 0x80:
            acquired = True
            raise ValueError("abandoned batch lease")
        if status != 0:
            raise ValueError("batch busy")
        acquired = True
        yield
    finally:
        if acquired:
            kernel.ReleaseMutex(handle)
        if handle:
            kernel.CloseHandle(handle)
        with _ACTIVE_LOCK:
            _ACTIVE.discard(key)


def _stream_names(data):
    offset = 0
    names = []
    while True:
        if offset + 24 > len(data):
            raise ValueError("invalid stream information")
        step = int.from_bytes(data[offset:offset + 4], "little")
        length = int.from_bytes(data[offset + 4:offset + 8], "little")
        end = offset + 24 + length
        if length % 2 or end > len(data) or (step and (step < 24 + length or offset + step > len(data))):
            raise ValueError("invalid stream information")
        names.append(data[offset + 24:end].decode("utf-16-le", errors="strict"))
        if not step:
            return names
        offset += step


class WindowsHandles:
    def __init__(self):
        if os.name != "nt":
            raise RuntimeError("Windows required")
        self.k = ctypes.WinDLL("kernel32", use_last_error=True)
        self.adv = ctypes.WinDLL("advapi32", use_last_error=True)
        self._checked_drives = set()
        self._configure()

    def _configure(self):
        k, adv = self.k, self.adv
        k.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                  ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
        k.CreateFileW.restype = wintypes.HANDLE
        k.CloseHandle.argtypes = [wintypes.HANDLE]
        k.CloseHandle.restype = wintypes.BOOL
        k.GetFileInformationByHandle.argtypes = [wintypes.HANDLE, ctypes.POINTER(_Info)]
        k.GetFileInformationByHandle.restype = wintypes.BOOL
        k.GetFileInformationByHandleEx.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        k.GetFileInformationByHandleEx.restype = wintypes.BOOL
        k.SetFileInformationByHandle.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        k.SetFileInformationByHandle.restype = wintypes.BOOL
        k.ReadFile.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
                               ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
        k.ReadFile.restype = wintypes.BOOL
        k.WriteFile.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
                                ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
        k.WriteFile.restype = wintypes.BOOL
        k.GetDriveTypeW.argtypes = [wintypes.LPCWSTR]
        k.GetDriveTypeW.restype = wintypes.UINT
        k.QueryDosDeviceW.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD]
        k.QueryDosDeviceW.restype = wintypes.DWORD
        k.GetVolumeInformationW.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD,
                                             ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(wintypes.DWORD),
                                             ctypes.POINTER(wintypes.DWORD), wintypes.LPWSTR, wintypes.DWORD]
        k.GetVolumeInformationW.restype = wintypes.BOOL
        k.LocalFree.argtypes = [ctypes.c_void_p]
        k.LocalFree.restype = ctypes.c_void_p
        adv.GetSecurityInfo.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD,
                                         ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p),
                                         ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
        adv.GetSecurityInfo.restype = wintypes.DWORD
        adv.GetSecurityDescriptorControl.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.WORD),
                                                       ctypes.POINTER(wintypes.DWORD)]
        adv.GetSecurityDescriptorControl.restype = wintypes.BOOL
        adv.GetAclInformation.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD]
        adv.GetAclInformation.restype = wintypes.BOOL
        adv.GetAce.argtypes = [ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p)]
        adv.GetAce.restype = wintypes.BOOL
        adv.ConvertSecurityDescriptorToStringSecurityDescriptorW.argtypes = [
            ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p),
            ctypes.POINTER(wintypes.DWORD)]
        adv.ConvertSecurityDescriptorToStringSecurityDescriptorW.restype = wintypes.BOOL

    def check_volume(self, path):
        drive, tail = ntpath.splitdrive(path)
        if not re.fullmatch(r"[A-Za-z]:", drive) or not tail.startswith("\\") or ntpath.normpath(path) != path:
            raise ValueError("local absolute path required")
        if drive.casefold() in self._checked_drives:
            return
        if self.k.GetDriveTypeW(drive + "\\") != 3:
            raise ValueError("fixed volume required")
        device = ctypes.create_unicode_buffer(32768)
        if not self.k.QueryDosDeviceW(drive, device, len(device)):
            raise ctypes.WinError(ctypes.get_last_error())
        if device.value.startswith(("\\\\??\\", "\\??\\", "\\DosDevices\\")):
            raise ValueError("aliased volume is unsupported")
        filesystem = ctypes.create_unicode_buffer(64)
        if not self.k.GetVolumeInformationW(drive + "\\", None, 0, None, None, None, filesystem, len(filesystem)):
            raise ctypes.WinError(ctypes.get_last_error())
        if filesystem.value.casefold() != "ntfs":
            raise ValueError("NTFS required")
        self._checked_drives.add(drive.casefold())

    def open(self, path, *, directory, delete=False, lock_directory=False, ancestor=False, read=False):
        self.check_volume(path)
        if directory and read:
            raise ValueError("file read access required")
        access = (_READ_ATTRIBUTES | _READ_CONTROL | (_LIST_DIRECTORY if directory else 0) |
                  (_DELETE if delete else 0) | (0x80000000 if read else 0))
        share = (1 if lock_directory else 3) if directory else 0
        handle = self.k.CreateFileW("\\\\?\\" + path, access, share, None, 3, _OPEN_REPARSE | _BACKUP, None)
        if handle == _INVALID:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            if ancestor:
                if not directory or delete:
                    raise ValueError("ancestor must be a non-deleting directory")
                self.ancestor_identity(handle)
            else:
                self._info(handle, directory)
            return handle
        except BaseException:
            self.k.CloseHandle(handle)
            raise

    def close(self, handle):
        if not self.k.CloseHandle(handle):
            raise ctypes.WinError(ctypes.get_last_error())

    def ancestor_identity(self, handle):
        info = _Info()
        if not self.k.GetFileInformationByHandle(handle, ctypes.byref(info)):
            raise ctypes.WinError(ctypes.get_last_error())
        identity = (info.index_high << 32) | info.index_low
        if not info.attrs & _DIRECTORY or info.attrs & 0x400 or not identity:
            raise ValueError("unsupported ancestor")
        return info.volume, identity

    def open_index_readonly(self, path):
        """Deny index write and replacement while this read handle is held."""
        self.check_volume(path)
        handle = self.k.CreateFileW("\\\\?\\" + path, 0x80000000 | _READ_ATTRIBUTES,
                                    1, None, 3, _OPEN_REPARSE, None)
        if handle == _INVALID:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            self._info(handle, directory=False)
            return handle
        except BaseException:
            self.k.CloseHandle(handle)
            raise

    def file_identity(self, handle):
        return self._info(handle, directory=False)[:2]

    def _info(self, handle, directory):
        info, basic = _Info(), _BasicInfo()
        if not self.k.GetFileInformationByHandle(handle, ctypes.byref(info)):
            raise ctypes.WinError(ctypes.get_last_error())
        if not self.k.GetFileInformationByHandleEx(handle, 0, ctypes.byref(basic), ctypes.sizeof(basic)):
            raise ctypes.WinError(ctypes.get_last_error())
        if (bool(info.attrs & _DIRECTORY) != directory or info.attrs & _BAD_ATTRIBUTES or info.links != 1
                or info.attrs != basic.attributes):
            raise ValueError("unsupported object attributes or link count")
        ident = (info.index_high << 32) | info.index_low
        if not ident:
            raise ValueError("missing object identity")
        return (info.volume, ident, (info.size_high << 32) | info.size_low,
                info.attrs, basic.written, basic.changed)

    def _security_sha256(self, handle):
        dacl, descriptor = ctypes.c_void_p(), ctypes.c_void_p()
        error = self.adv.GetSecurityInfo(handle, 1, 7, None, None, ctypes.byref(dacl), None, ctypes.byref(descriptor))
        if error:
            raise OSError(error, "owner, group or DACL unavailable")
        try:
            control, revision = wintypes.WORD(), wintypes.DWORD()
            if not self.adv.GetSecurityDescriptorControl(descriptor, ctypes.byref(control), ctypes.byref(revision)):
                raise ctypes.WinError(ctypes.get_last_error())
            if not control.value & 4 or not dacl.value or control.value & 0x1000:
                raise ValueError("unsupported DACL")
            acl = _AclSize()
            if not self.adv.GetAclInformation(dacl, ctypes.byref(acl), ctypes.sizeof(acl), 2):
                raise ctypes.WinError(ctypes.get_last_error())
            for index in range(acl.count):
                ace = ctypes.c_void_p()
                if not self.adv.GetAce(dacl, index, ctypes.byref(ace)):
                    raise ctypes.WinError(ctypes.get_last_error())
                if not ctypes.string_at(ace.value, 2)[1] & 0x10:
                    raise ValueError("explicit DACL entry is unsupported")
            text, length = ctypes.c_void_p(), wintypes.DWORD()
            if not self.adv.ConvertSecurityDescriptorToStringSecurityDescriptorW(
                    descriptor, 1, 7, ctypes.byref(text), ctypes.byref(length)):
                raise ctypes.WinError(ctypes.get_last_error())
            try:
                sddl = ctypes.wstring_at(text.value)
            finally:
                self.k.LocalFree(text)
            if not sddl or any(part not in sddl for part in ("O:", "G:", "D:")):
                raise ValueError("incomplete security descriptor")
            return hashlib.sha256(sddl.encode("utf-8")).hexdigest()
        finally:
            if descriptor.value:
                self.k.LocalFree(descriptor)

    def inspect(self, handle, *, directory):
        before = self._info(handle, directory)
        # Large stream inventories are unsupported; an insufficient buffer fails closed.
        data = ctypes.create_string_buffer(4096)
        if not self.k.GetFileInformationByHandleEx(handle, 7, data, len(data)):
            error = ctypes.get_last_error()
            if not directory or error != 38:
                raise ctypes.WinError(error)
        elif directory or [name.upper() for name in _stream_names(data.raw)] != ["::$DATA"]:
            raise ValueError("named or unexpected stream")
        security = self._security_sha256(handle)
        if self._info(handle, directory) != before:
            raise ValueError("object changed during inspection")
        return before + (security,)

    def read_control(self, path):
        handle = self.open(path, directory=False, read=True)
        try:
            return self._read_control_handle(handle)
        finally:
            self.close(handle)

    def _read_control_handle(self, handle):
        before = self.inspect(handle, directory=False)
        if before[2] > 16384:
            raise ValueError("control data is oversized")
        buffer = ctypes.create_string_buffer(16385)
        received = wintypes.DWORD()
        if not self.k.ReadFile(handle, buffer, len(buffer), ctypes.byref(received), None):
            raise ctypes.WinError(ctypes.get_last_error())
        if received.value != before[2] or self.inspect(handle, directory=False) != before:
            raise ValueError("control data changed")
        return buffer.raw[:received.value], before

    def consume_control(self, path, expected_identity, expected_digest):
        """Remove only the unchanged control file after confirmed completion."""
        handle = self.open(path, directory=False, read=True, delete=True)
        try:
            data, identity = self._read_control_handle(handle)
            if identity != expected_identity or hashlib.sha256(data).hexdigest() != expected_digest:
                raise ValueError("control data changed")
            self.dispose(handle)
        finally:
            self.close(handle)
        if not path_is_absent(path):
            raise ValueError("control endpoint not confirmed")

    def write_new_control(self, path, data):
        if not isinstance(data, bytes) or not data or len(data) > 16384:
            raise ValueError("invalid control data")
        self.check_volume(path)
        handle = self.k.CreateFileW("\\\\?\\" + path, 0x40000000 | _READ_ATTRIBUTES | _READ_CONTROL,
                                    0, None, 1, _OPEN_REPARSE | _BACKUP, None)
        if handle == _INVALID:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            self.inspect(handle, directory=False)
            buffer = ctypes.create_string_buffer(data)
            written = wintypes.DWORD()
            if not self.k.WriteFile(handle, buffer, len(data), ctypes.byref(written), None):
                raise ctypes.WinError(ctypes.get_last_error())
            if written.value != len(data):
                raise ValueError("short control write")
        finally:
            self.close(handle)

    def dispose(self, handle):
        if not sys.stdin.isatty() or not sys.stdout.isatty():
            raise RuntimeError("interactive terminal required")
        disposition = ctypes.c_ubyte(1)
        if not self.k.SetFileInformationByHandle(handle, 4, ctypes.byref(disposition), ctypes.sizeof(disposition)):
            raise ctypes.WinError(ctypes.get_last_error())

    def rename_no_replace(self, handle, destination):
        """Rename the already-validated handle on the same fixed volume."""
        self.check_volume(destination)
        if not destination.isascii():
            raise ValueError("non-ASCII destination unsupported")

        class RenameInfo(ctypes.Structure):
            _fields_ = [("replace", ctypes.c_ubyte), ("root", wintypes.HANDLE),
                        ("length", wintypes.DWORD), ("name", wintypes.WCHAR * (len(destination) + 1))]

        request = RenameInfo()
        request.replace = 0
        request.root = None
        request.length = len(destination.encode("utf-16-le"))
        request.name = destination
        if not self.k.SetFileInformationByHandle(handle, 3, ctypes.byref(request), ctypes.sizeof(request)):
            raise ctypes.WinError(ctypes.get_last_error())
