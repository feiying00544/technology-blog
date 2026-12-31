"""Read-only Windows volume and handle-relative directory primitives."""
import ctypes
import contextlib
from ctypes import wintypes
import hashlib
import ntpath
import os
import re


_INVALID = ctypes.c_void_p(-1).value
_REPARSE = 0x400
_DIRECTORY = 0x10
_BAD_ALLOCATION = 0x200 | 0x800


class _FileTime(ctypes.Structure):
    _fields_ = [("low", wintypes.DWORD), ("high", wintypes.DWORD)]


class _FileInfo(ctypes.Structure):
    _fields_ = [("attrs", wintypes.DWORD), ("created", _FileTime), ("accessed", _FileTime),
                ("written", _FileTime), ("volume", wintypes.DWORD), ("size_high", wintypes.DWORD),
                ("size_low", wintypes.DWORD), ("links", wintypes.DWORD),
                ("index_high", wintypes.DWORD), ("index_low", wintypes.DWORD)]


class _StandardInfo(ctypes.Structure):
    _fields_ = [("allocation", ctypes.c_longlong), ("size", ctypes.c_longlong),
                ("links", wintypes.DWORD), ("delete_pending", ctypes.c_ubyte),
                ("directory", ctypes.c_ubyte)]


class _UnicodeString(ctypes.Structure):
    _fields_ = [("length", wintypes.USHORT), ("maximum", wintypes.USHORT),
                ("buffer", wintypes.LPWSTR)]


class _ObjectAttributes(ctypes.Structure):
    _fields_ = [("length", wintypes.ULONG), ("root", wintypes.HANDLE),
                ("name", ctypes.POINTER(_UnicodeString)), ("attributes", wintypes.ULONG),
                ("security", ctypes.c_void_p), ("quality", ctypes.c_void_p)]


class _IoStatus(ctypes.Structure):
    _fields_ = [("status", ctypes.c_void_p), ("information", ctypes.c_size_t)]


class _ProcessEntry(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("usage", wintypes.DWORD), ("pid", wintypes.DWORD),
                ("heap", ctypes.c_size_t), ("module", wintypes.DWORD), ("threads", wintypes.DWORD),
                ("parent", wintypes.DWORD), ("priority", wintypes.LONG), ("flags", wintypes.DWORD),
                ("exe", wintypes.WCHAR * 260)]


class _ServiceStatus(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("state", wintypes.DWORD), ("controls", wintypes.DWORD),
                ("win_exit", wintypes.DWORD), ("service_exit", wintypes.DWORD),
                ("checkpoint", wintypes.DWORD), ("wait_hint", wintypes.DWORD)]


def _winerror():
    return ctypes.WinError(ctypes.get_last_error())


class Handle:
    def __init__(self, api, value):
        self.api, self.value = api, value

    def close(self):
        if self.value is not None:
            value, self.value = self.value, None
            if not self.api.k.CloseHandle(value):
                raise _winerror()

    def __enter__(self):
        return self

    def __exit__(self, *unused):
        self.close()

    def info(self):
        info = _FileInfo()
        if not self.api.k.GetFileInformationByHandle(self.value, ctypes.byref(info)):
            raise _winerror()
        return info

    def entries(self):
        first = True
        while True:
            buf = ctypes.create_string_buffer(65536)
            mode = 11 if first else 10
            first = False
            if not self.api.k.GetFileInformationByHandleEx(self.value, mode, buf, len(buf)):
                code = ctypes.get_last_error()
                if code == 18:
                    return
                raise ctypes.WinError(code)
            data = buf.raw
            offset = 0
            while True:
                if offset + 104 > len(data):
                    raise ValueError("invalid_directory_record")
                number = lambda pos, size: int.from_bytes(data[offset + pos:offset + pos + size], "little")
                step, length = number(0, 4), number(60, 4)
                if length % 2 or length > len(data) - offset - 104:
                    raise ValueError("invalid_directory_record")
                name = data[offset + 104:offset + 104 + length].decode("utf-16-le", errors="strict")
                if name not in (".", ".."):
                    if not name or any(c in name for c in "\\/:\x00"):
                        raise ValueError("invalid_directory_record")
                    yield {"name": name, "attributes": number(56, 4), "size": number(40, 8),
                           "created": number(8, 8), "written": number(24, 8), "file_id": number(96, 8)}
                if not step:
                    break
                if step < 104 + length or offset + step >= len(data):
                    raise ValueError("invalid_directory_record")
                offset += step

    def open_child(self, name, directory, *, read=False, lock=False):
        if not name or name in (".", "..") or any(c in name for c in "\\/:\x00"):
            raise ValueError("unsafe_path")
        text = ctypes.create_unicode_buffer(name)
        encoded_length = len(name.encode("utf-16-le"))
        if encoded_length > 65532:
            raise ValueError("unsafe_path")
        string = _UnicodeString(encoded_length, encoded_length + 2, ctypes.cast(text, wintypes.LPWSTR))
        attributes = _ObjectAttributes(ctypes.sizeof(_ObjectAttributes), self.value, ctypes.pointer(string),
                                       0x40, None, None)
        io = _IoStatus()
        handle = wintypes.HANDLE()
        options = 0x00200000 | 0x20 | (1 if directory else 0x40)
        status = self.api.nt.NtCreateFile(ctypes.byref(handle), 0x80 | 0x100000 | (1 if directory or read else 0),
                                         ctypes.byref(attributes), ctypes.byref(io), None, 0, 3 if lock and directory else 1 if lock else 7, 1,
                                         options, None, 0)
        if status < 0:
            raise ctypes.WinError(self.api.nt.RtlNtStatusToDosError(status))
        result = Handle(self.api, handle.value)
        try:
            info = result.info()
            if info.attrs & _REPARSE or bool(info.attrs & _DIRECTORY) != directory:
                raise ValueError("unsafe_path")
            return result
        except BaseException:
            result.close()
            raise

    def allocation(self):
        info = self.info()
        standard = _StandardInfo()
        if info.attrs & (_REPARSE | _DIRECTORY | _BAD_ALLOCATION):
            raise ValueError("allocation_unknown")
        if not self.api.k.GetFileInformationByHandleEx(self.value, 1, ctypes.byref(standard), ctypes.sizeof(standard)):
            raise _winerror()
        file_id = (info.index_high << 32) | info.index_low
        if not file_id or not standard.links or standard.allocation < 0:
            raise ValueError("allocation_unknown")
        return (info.volume, file_id), standard.allocation, standard.links

    def read(self, limit):
        data = bytearray()
        while len(data) <= limit:
            buf = ctypes.create_string_buffer(min(65536, limit + 1 - len(data)))
            count = wintypes.DWORD()
            if not self.api.k.ReadFile(self.value, buf, len(buf), ctypes.byref(count), None):
                raise _winerror()
            if not count.value:
                return bytes(data)
            data.extend(buf.raw[:count.value])
        raise ValueError("output_limit")


class WindowsDisk:
    def __init__(self):
        if os.name != "nt":
            raise ValueError("unavailable")
        self.k = ctypes.WinDLL("kernel32", use_last_error=True)
        self.nt = ctypes.WinDLL("ntdll", use_last_error=True)
        k, nt = self.k, self.nt
        k.GetLogicalDrives.argtypes, k.GetLogicalDrives.restype = [], wintypes.DWORD
        k.GetDriveTypeW.argtypes, k.GetDriveTypeW.restype = [wintypes.LPCWSTR], wintypes.UINT
        k.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                                  wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
        k.CreateFileW.restype = wintypes.HANDLE
        k.CloseHandle.argtypes, k.CloseHandle.restype = [wintypes.HANDLE], wintypes.BOOL
        k.GetFileInformationByHandle.argtypes = [wintypes.HANDLE, ctypes.POINTER(_FileInfo)]
        k.GetFileInformationByHandle.restype = wintypes.BOOL
        k.GetFileInformationByHandleEx.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        k.GetFileInformationByHandleEx.restype = wintypes.BOOL
        k.ReadFile.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
        k.ReadFile.restype = wintypes.BOOL
        k.GetFinalPathNameByHandleW.argtypes = [wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD]
        k.GetFinalPathNameByHandleW.restype = wintypes.DWORD
        k.GetDiskFreeSpaceExW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_ulonglong),
                                          ctypes.POINTER(ctypes.c_ulonglong), ctypes.POINTER(ctypes.c_ulonglong)]
        k.GetDiskFreeSpaceExW.restype = wintypes.BOOL
        k.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
        k.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
        k.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ProcessEntry)]
        k.Process32FirstW.restype = wintypes.BOOL
        k.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ProcessEntry)]
        k.Process32NextW.restype = wintypes.BOOL
        k.OpenMutexW.argtypes, k.OpenMutexW.restype = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR], wintypes.HANDLE
        k.WaitForSingleObject.argtypes, k.WaitForSingleObject.restype = [wintypes.HANDLE, wintypes.DWORD], wintypes.DWORD
        k.ReleaseMutex.argtypes, k.ReleaseMutex.restype = [wintypes.HANDLE], wintypes.BOOL
        nt.NtCreateFile.argtypes = [ctypes.POINTER(wintypes.HANDLE), wintypes.ULONG,
                                    ctypes.POINTER(_ObjectAttributes), ctypes.POINTER(_IoStatus), ctypes.c_void_p,
                                    wintypes.ULONG, wintypes.ULONG, wintypes.ULONG, wintypes.ULONG,
                                    ctypes.c_void_p, wintypes.ULONG]
        nt.NtCreateFile.restype = ctypes.c_long
        nt.RtlNtStatusToDosError.argtypes, nt.RtlNtStatusToDosError.restype = [ctypes.c_long], wintypes.ULONG

    def open_root(self, root):
        value = self.k.CreateFileW(root, 0x80 | 1, 7, None, 3, 0x02000000 | 0x00200000, None)
        if value == _INVALID:
            raise _winerror()
        handle = Handle(self, value)
        try:
            info = handle.info()
            if info.attrs & _REPARSE or not info.attrs & _DIRECTORY:
                raise ValueError("unsafe_path")
            buf = ctypes.create_unicode_buffer(32768)
            length = self.k.GetFinalPathNameByHandleW(value, buf, len(buf), 0)
            if not length or length >= len(buf) or buf.value.removeprefix("\\\\?\\").casefold() != root.casefold():
                raise ValueError("unsafe_path")
            return handle
        except BaseException:
            handle.close()
            raise

    def volumes(self):
        mask = self.k.GetLogicalDrives()
        if not mask:
            raise _winerror()
        result = []
        for index in range(26):
            if not mask & (1 << index):
                continue
            root = chr(65 + index) + ":\\"
            kind = self.k.GetDriveTypeW(root)
            if kind in (0, 1):
                raise ValueError("unavailable")
            if kind != 3:
                continue
            try:
                with self.open_root(root):
                    pass
            except ValueError:
                continue
            total, available, free = ctypes.c_ulonglong(), ctypes.c_ulonglong(), ctypes.c_ulonglong()
            ok = self.k.GetDiskFreeSpaceExW(root, ctypes.byref(available), ctypes.byref(total), ctypes.byref(free))
            result.append({"root": root, "totalBytes": total.value if ok else None,
                           "freeBytes": available.value if ok else None, "status": "ok" if ok else "error"})
        return result

    def idle(self, probe):
        if not isinstance(probe, str):
            return "unavailable"
        if probe == "msi":
            mutex = self.k.OpenMutexW(0x00100001, False, "Global\\MSIExecute")
            if not mutex:
                return "idle" if ctypes.get_last_error() == 2 else "unavailable"
            try:
                result = self.k.WaitForSingleObject(mutex, 0)
                if result == 258:
                    return "busy"
                if result == 0:
                    return "idle" if self.k.ReleaseMutex(mutex) else "unavailable"
                if result == 0x80:
                    self.k.ReleaseMutex(mutex)
                return "unavailable"
            finally:
                self.k.CloseHandle(mutex)
        if probe == "windows-update":
            return self._services_idle()
        names = ["chrome.exe", "msedge.exe", "firefox.exe", "iexplore.exe", "brave.exe", "opera.exe", "vivaldi.exe"] if probe == "browser" else []
        if ":" in probe:
            kind, name = probe.split(":", 1)
            if kind not in ("browser", "process") or not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", name):
                return "unavailable"
            names = [name.lower() if name.lower().endswith(".exe") else name.lower() + ".exe"]
        if not names:
            return "unavailable"
        snapshot = self.k.CreateToolhelp32Snapshot(2, 0)
        if snapshot == _INVALID:
            return "unavailable"
        try:
            entry = _ProcessEntry()
            entry.size = ctypes.sizeof(entry)
            ok = self.k.Process32FirstW(snapshot, ctypes.byref(entry))
            while ok:
                if entry.exe.lower() in names:
                    return "busy"
                ok = self.k.Process32NextW(snapshot, ctypes.byref(entry))
            return "idle" if ctypes.get_last_error() == 18 else "unavailable"
        finally:
            self.k.CloseHandle(snapshot)

    def _services_idle(self):
        adv = ctypes.WinDLL("advapi32", use_last_error=True)
        adv.OpenSCManagerW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD]
        adv.OpenSCManagerW.restype = wintypes.HANDLE
        adv.OpenServiceW.argtypes = [wintypes.HANDLE, wintypes.LPCWSTR, wintypes.DWORD]
        adv.OpenServiceW.restype = wintypes.HANDLE
        adv.QueryServiceStatus.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ServiceStatus)]
        adv.QueryServiceStatus.restype = wintypes.BOOL
        adv.CloseServiceHandle.argtypes, adv.CloseServiceHandle.restype = [wintypes.HANDLE], wintypes.BOOL
        manager = adv.OpenSCManagerW(None, None, 1)
        if not manager:
            return "unavailable"
        try:
            for name in ("wuauserv", "TrustedInstaller"):
                service = adv.OpenServiceW(manager, name, 4)
                if not service:
                    if ctypes.get_last_error() == 1060:
                        continue
                    return "unavailable"
                try:
                    state = _ServiceStatus()
                    if not adv.QueryServiceStatus(service, ctypes.byref(state)):
                        return "unavailable"
                    if state.state in (2, 4, 5, 6, 7):
                        return "busy"
                    if state.state not in (1, 3):
                        return "unavailable"
                finally:
                    adv.CloseServiceHandle(service)
            return "idle"
        finally:
            adv.CloseServiceHandle(manager)

    def read_policy(self, path, expected):
        path = str(path)
        drive, tail = ntpath.splitdrive(path)
        if len(drive) != 2 or not drive[0].isalpha() or drive[1] != ":" or not tail.startswith("\\"):
            raise ValueError("unsafe_path")
        parts = tail.split("\\")[1:]
        if not parts or any(not part or part in (".", "..") or ":" in part for part in parts):
            raise ValueError("unsafe_path")
        with contextlib.ExitStack() as stack:
            current = stack.enter_context(self.open_root(drive.upper() + "\\"))
            for part in parts[:-1]:
                current = stack.enter_context(current.open_child(part, True, lock=True))
            policy = stack.enter_context(current.open_child(parts[-1], False, read=True, lock=True))
            if policy.info().links != 1:
                raise ValueError("unsafe_path")
            data = policy.read(1024 * 1024)
            if hashlib.sha256(data).hexdigest() != expected:
                raise ValueError("hash_mismatch")
            return data
