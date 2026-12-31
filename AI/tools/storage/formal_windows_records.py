"""Pinned, exclusive Windows control records for a verified formal batch.

All directories must already exist. The caller owns the history guard and
keeps it held across this context. Failed or uncertain creates are preserved
for explicit recovery. No fallback deletes, replaces, or repairs records.
"""
import ctypes
from ctypes import wintypes
from contextlib import ExitStack
import ntpath
import os
import re

from . import formal_engine
from .independent_windows import _IoStatus, _ObjectAttributes, _UnicodeString, _component, pinned_directory_chain
from .ordinary_windows import WindowsHandles

_LIMIT = 16 * 1024 * 1024
_FILE = re.compile(r"(?:manifest|[0-9a-f]{64}|[0-9]{12})\.json\Z")
_AREAS = {"issued", "consumed", "events"}


class ControlWriteUnconfirmed(RuntimeError):
    """A record may have been created; preserve it for explicit review."""


class NativeRecordBackend:
    """Use only after an independently verified registration and guard."""
    def __init__(self, guard, manifest, acl_policy):
        if os.name != "nt":
            raise RuntimeError("windows_required")
        self.guard = guard
        self.manifest = formal_engine.normalize_manifest(manifest)
        if (not isinstance(acl_policy, dict) or set(acl_policy) != {"file", "directories"}
                or not isinstance(acl_policy["file"], str) or not re.fullmatch(r"[0-9a-f]{64}", acl_policy["file"])
                or not isinstance(acl_policy["directories"], dict)
                or set(acl_policy["directories"]) != {"", "issued", "consumed", "events"}
                or any(not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value)
                       for value in acl_policy["directories"].values())):
            raise ValueError("invalid_control_acl_policy")
        self.acl_policy = {"file": acl_policy["file"], "directories": dict(acl_policy["directories"])}
        self.stack = ExitStack()
        self.directories = {}

    def __enter__(self):
        try:
            self.guard.check()
            binding = self.guard.binding()
            if binding.get("recordPolicyDigest") != formal_engine._digest(self.acl_policy):
                raise ValueError("unbound_control_acl_policy")
            state = binding["stateRoot"]
            if (not isinstance(state, str) or not re.fullmatch(r"[A-Za-z]:\\.*", state)
                    or ntpath.normpath(state) != state):
                raise ValueError("invalid_state_root")
            base = ntpath.join(state, _component(self.manifest["profileId"]), _component(self.manifest["batchId"]))
            for area in ("", "issued", "consumed", "events"):
                path = ntpath.join(base, area) if area else base
                self.stack.enter_context(pinned_directory_chain(path))
                self.directories[area] = self._open_directory(path)
                if self.directories[area][2][6] != self.acl_policy["directories"][area]:
                    raise ValueError("control_directory_acl_mismatch")
            self.guard.check()
            return self
        except BaseException:
            self.stack.close()
            raise

    def __exit__(self, *args):
        self.stack.close()

    def _open_directory(self, path):
        api = WindowsHandles()
        api.check_volume(path)
        handle = api.k.CreateFileW("\\\\?\\" + path, 0x20083, 3, None, 3, 0x02200000, None)
        if handle == ctypes.c_void_p(-1).value:
            raise ValueError("control_directory_unavailable")
        self.stack.callback(api.close, handle)
        info = api.inspect(handle, directory=True)
        if ntpath.normcase(self._path(api, handle)) != ntpath.normcase("\\\\?\\" + path):
            raise ValueError("control_directory_path_changed")
        return api, handle, info, path

    @staticmethod
    def _path(api, handle):
        api.k.GetFinalPathNameByHandleW.argtypes = [wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD]
        api.k.GetFinalPathNameByHandleW.restype = wintypes.DWORD
        value = ctypes.create_unicode_buffer(32768)
        length = api.k.GetFinalPathNameByHandleW(handle, value, len(value), 0)
        if not length or length >= len(value):
            raise ValueError("control_handle_path_unavailable")
        return value.value

    @staticmethod
    def _stable(info):
        return info[0], info[1], info[3], info[6]

    def _check_parent(self, area):
        api, handle, initial, path = self.directories[area]
        current = api.inspect(handle, directory=True)
        if (self._stable(current) != self._stable(initial)
                or ntpath.normcase(self._path(api, handle)) != ntpath.normcase("\\\\?\\" + path)):
            raise ValueError("control_directory_changed")
        return api, handle, current, path

    def _parts(self, path):
        if path in ("manifest.json", "original.bin"):
            return "", path
        if not isinstance(path, str) or path.count("/") != 1:
            raise ValueError("invalid_control_path")
        area, name = path.split("/")
        if area not in _AREAS or not _FILE.fullmatch(name) or name == "manifest.json":
            raise ValueError("invalid_control_path")
        return area, name

    def _open_file(self, area, name, *, create):
        api, parent, parent_info, path = self._check_parent(area)
        name = _component(name)
        ntdll = ctypes.WinDLL("ntdll", use_last_error=True)
        ntdll.NtCreateFile.argtypes = [ctypes.POINTER(wintypes.HANDLE), wintypes.DWORD,
                                      ctypes.POINTER(_ObjectAttributes), ctypes.POINTER(_IoStatus),
                                      ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
                                      wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
        ntdll.NtCreateFile.restype = wintypes.LONG
        encoded = len(name.encode("utf-16-le"))
        text = ctypes.create_unicode_buffer(name)
        string = _UnicodeString(encoded, encoded + 2, ctypes.cast(text, wintypes.LPWSTR))
        attrs = _ObjectAttributes(ctypes.sizeof(_ObjectAttributes), parent, ctypes.pointer(string), 0, None, None)
        status, out = _IoStatus(), wintypes.HANDLE()
        access = 0x40120081 if create else 0x120081
        result = ntdll.NtCreateFile(ctypes.byref(out), access, ctypes.byref(attrs), ctypes.byref(status),
                                    None, 0, 0 if create else 1, 2 if create else 1, 0x00200060, None, 0)
        if result < 0:
            if result == -1073741771:
                raise FileExistsError("control_record_exists")
            raise ValueError("control_record_unavailable")
        handle = out.value
        try:
            if not handle or status.information != (2 if create else 1):
                raise ValueError("control_handle_unavailable")
            info = api.inspect(handle, directory=False)
            if (info[0] != parent_info[0] or info[6] != self.acl_policy["file"]
                    or ntpath.normcase(self._path(api, handle)) != ntpath.normcase("\\\\?\\" + ntpath.join(path, name))):
                raise ValueError("control_record_identity_changed")
            self._check_parent(area)
            return api, handle, info
        except Exception as error:
            if handle:
                api.close(handle)
            if create:
                raise ControlWriteUnconfirmed("created_control_unconfirmed") from error
            raise

    @staticmethod
    def _read_handle(api, handle, initial):
        if initial[2] > _LIMIT:
            raise ValueError("oversized_control_record")
        kernel = api.k
        kernel.ReadFile.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
                                   ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
        kernel.ReadFile.restype = wintypes.BOOL
        result = bytearray()
        while len(result) < initial[2]:
            chunk = ctypes.create_string_buffer(min(1024 * 1024, initial[2] - len(result)))
            count = wintypes.DWORD()
            if not kernel.ReadFile(handle, chunk, len(chunk), ctypes.byref(count), None) or not count.value:
                raise ValueError("control_read_failed")
            result.extend(chunk.raw[:count.value])
        if api.inspect(handle, directory=False) != initial:
            raise ValueError("control_record_changed")
        return bytes(result)

    def read(self, path):
        area, name = self._parts(path)
        self.guard.check()
        api, handle, info = self._open_file(area, name, create=False)
        try:
            data = self._read_handle(api, handle, info)
            self._check_parent(area)
            self.guard.check()
            return data
        finally:
            api.close(handle)

    def create(self, path, data):
        area, name = self._parts(path)
        if area not in _AREAS or not isinstance(data, bytes) or not data or len(data) > _LIMIT:
            raise ValueError("invalid_control_write")
        self._create(area, name, data, check_after=True)

    def create_registration(self, name, data):
        if name not in ("original.bin", "manifest.json") or not isinstance(data, bytes) or not data or len(data) > _LIMIT:
            raise ValueError("invalid_registration_write")
        # The manifest itself is the last write: after creation the pre-import
        # registry guard must be closed and reopened with its independent pin.
        self._create("", name, data, check_after=name != "manifest.json")

    def _create(self, area, name, data, *, check_after):
        self.guard.check()
        api, handle, initial = self._open_file(area, name, create=True)
        try:
            kernel = api.k
            kernel.FlushFileBuffers.argtypes = [wintypes.HANDLE]
            kernel.FlushFileBuffers.restype = wintypes.BOOL
            kernel.SetFilePointerEx.argtypes = [wintypes.HANDLE, ctypes.c_longlong,
                                                ctypes.POINTER(ctypes.c_longlong), wintypes.DWORD]
            kernel.SetFilePointerEx.restype = wintypes.BOOL
            written = wintypes.DWORD()
            buf = ctypes.create_string_buffer(data)
            if (not kernel.WriteFile(handle, buf, len(data), ctypes.byref(written), None)
                    or written.value != len(data) or not kernel.FlushFileBuffers(handle)):
                raise ValueError("control_write_unconfirmed")
            after = api.inspect(handle, directory=False)
            if (after[0:2] != initial[0:2] or after[2] != len(data) or after[3] != initial[3]
                    or after[6] != initial[6] or not kernel.SetFilePointerEx(handle, 0, None, 0)
                    or self._read_handle(api, handle, after) != data):
                raise ValueError("control_write_unconfirmed")
            self._check_parent(area)
            if check_after:
                self.guard.check()
        except Exception as error:
            raise ControlWriteUnconfirmed("control_write_unconfirmed") from error
        finally:
            api.close(handle)

    def preflight_registration(self):
        self.guard.check()
        api, parent, before, path = self._check_parent("")
        names = set()
        with os.scandir("\\\\?\\" + path) as entries:
            for entry in entries:
                if (entry.name not in _AREAS or not entry.is_dir(follow_symlinks=False)
                        or entry.stat(follow_symlinks=False).st_file_attributes & 0x400):
                    raise ValueError("registration_directory_not_empty")
                names.add(entry.name)
        if names != _AREAS or api.inspect(parent, directory=True) != before:
            raise ValueError("registration_directory_changed")
        for area in _AREAS:
            if self.list(area):
                raise ValueError("registration_directory_not_empty")
        self.guard.check()

    def list(self, area):
        if area not in _AREAS:
            raise ValueError("invalid_control_area")
        self.guard.check()
        api, parent, before, path = self._check_parent(area)
        names = []
        with os.scandir("\\\\?\\" + path) as entries:
            for entry in entries:
                if not entry.is_file(follow_symlinks=False):
                    raise ValueError("invalid_control_directory_entry")
                attrs = entry.stat(follow_symlinks=False).st_file_attributes
                if attrs & 0x400 or not _FILE.fullmatch(entry.name) or entry.name == "manifest.json":
                    raise ValueError("invalid_control_directory_entry")
                names.append(entry.name)
        if api.inspect(parent, directory=True) != before:
            raise ValueError("control_directory_changed_during_inventory")
        self._check_parent(area)
        self.guard.check()
        return names
