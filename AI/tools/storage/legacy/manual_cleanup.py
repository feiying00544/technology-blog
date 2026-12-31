#!/usr/bin/env python3
"""Manifest-bound, opt-in manual cleanup with retained local records.

Registration and preview do not authorize deletion.
"""
import argparse
import collections
import contextlib
import csv
import ctypes
import hashlib
import io
import json
import ntpath
import os
import re
import shlex
import stat
import subprocess
import sys
import threading
import time
from ctypes import wintypes
from pathlib import Path

REPARSE, DIRECTORY, READONLY = 0x400, 0x10, 1
READ, ATTR, DELETE = 0x80000000, 0x80, 0x10000
FILE_LIST_DIRECTORY = 0x1
OPEN_REPARSE, BACKUP = 0x00200000, 0x02000000
INVALID = ctypes.c_void_p(-1).value
K = None

def fail(message):
    raise RuntimeError(message)

class FILETIME(ctypes.Structure):
    _fields_ = [("low", wintypes.DWORD), ("high", wintypes.DWORD)]

class INFO(ctypes.Structure):
    _fields_ = [("attrs", wintypes.DWORD), ("created", FILETIME), ("accessed", FILETIME),
                ("written", FILETIME), ("volume", wintypes.DWORD),
                ("size_high", wintypes.DWORD), ("size_low", wintypes.DWORD),
                ("links", wintypes.DWORD), ("index_high", wintypes.DWORD),
                ("index_low", wintypes.DWORD)]

def key(path):
    return ntpath.normcase(path)

def extended(path):
    return "\\\\?\\" + path

def init_api():
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                              ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    k.CreateFileW.restype = wintypes.HANDLE
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    k.CloseHandle.restype = wintypes.BOOL
    k.GetFileInformationByHandle.argtypes = [wintypes.HANDLE, ctypes.POINTER(INFO)]
    k.GetFileInformationByHandle.restype = wintypes.BOOL
    k.ReadFile.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
                           ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
    k.ReadFile.restype = wintypes.BOOL
    k.SetFilePointerEx.argtypes = [wintypes.HANDLE, ctypes.c_longlong,
                                  ctypes.POINTER(ctypes.c_longlong), wintypes.DWORD]
    k.SetFilePointerEx.restype = wintypes.BOOL
    k.GetFileInformationByHandleEx.argtypes = [wintypes.HANDLE, ctypes.c_int,
                                                ctypes.c_void_p, wintypes.DWORD]
    k.GetFileInformationByHandleEx.restype = wintypes.BOOL
    k.SetFileInformationByHandle.argtypes = [wintypes.HANDLE, ctypes.c_int,
                                              ctypes.c_void_p, wintypes.DWORD]
    k.SetFileInformationByHandle.restype = wintypes.BOOL
    return k

def get_info(handle, directory):
    obj = INFO()
    if not K.GetFileInformationByHandle(handle, ctypes.byref(obj)):
        raise ctypes.WinError(ctypes.get_last_error())
    if obj.attrs & REPARSE or bool(obj.attrs & DIRECTORY) != directory:
        fail("Reparse point or unexpected object type")
    if not directory and obj.links != 1:
        fail("Hard-linked file")
    return (obj.volume, (obj.index_high << 32) | obj.index_low,
            (obj.size_high << 32) | obj.size_low, obj.attrs,
            obj.written.high, obj.written.low, obj.links)

def check_fixed_volume(path):
    drive, _ = ntpath.splitdrive(path)
    if not re.fullmatch(r"[A-Za-z]:", drive):
        fail("Only local fixed volumes are supported")
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetDriveTypeW.argtypes = [wintypes.LPCWSTR]
    kernel.GetDriveTypeW.restype = wintypes.UINT
    kernel.QueryDosDeviceW.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD]
    kernel.QueryDosDeviceW.restype = wintypes.DWORD
    if kernel.GetDriveTypeW(drive + "\\") != 3:
        fail("Removable, mapped or non-fixed volume: " + drive)
    target = ctypes.create_unicode_buffer(32768)
    if not kernel.QueryDosDeviceW(drive, target, len(target)):
        raise ctypes.WinError(ctypes.get_last_error())
    if target.value.startswith(("\\\\??\\", "\\??\\", "\\DosDevices\\")):
        fail("SUBST or aliased volume is not allowed: " + drive)
    kernel.GetVolumeInformationW.argtypes = [
        wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(wintypes.DWORD), wintypes.LPWSTR, wintypes.DWORD]
    kernel.GetVolumeInformationW.restype = wintypes.BOOL
    filesystem = ctypes.create_unicode_buffer(64)
    if not kernel.GetVolumeInformationW(drive + "\\", None, 0, None, None, None,
                                         filesystem, len(filesystem)):
        raise ctypes.WinError(ctypes.get_last_error())
    if filesystem.value.casefold() != "ntfs":
        fail("Only NTFS fixed volumes are supported: " + drive)


def open_handle(path, directory=False, delete=False, list_directory=False):
    check_fixed_volume(path)
    if list_directory and not directory:
        fail("Directory listing access requires a directory")
    access = (ATTR | (0 if directory else READ) | (DELETE if delete else 0) |
              (FILE_LIST_DIRECTORY if list_directory else 0))
    share = 3 if directory else 0
    h = K.CreateFileW(extended(path), access, share, None, 3,
                      OPEN_REPARSE | BACKUP, None)
    if h == INVALID:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        result = get_info(h, directory)
        if delete and result[3] & READONLY:
            fail("Read-only file: " + path)
        return h, result
    except BaseException:
        K.CloseHandle(h)
        raise

def exists_checked(path):
    try:
        os.lstat(extended(path))
        return True
    except FileNotFoundError:
        return False

def reject_named_streams(handle, path):
    # FILE_STREAM_INFO entries have a 24-byte fixed header and UTF-16LE name.
    buf = ctypes.create_string_buffer(1024 * 1024)
    if not K.GetFileInformationByHandleEx(handle, 7, buf, len(buf)):
        raise ctypes.WinError(ctypes.get_last_error())
    data = buf.raw
    offset = 0
    while True:
        if offset + 24 > len(data):
            fail("Invalid stream information: " + path)
        next_offset = int.from_bytes(data[offset:offset + 4], "little")
        name_len = int.from_bytes(data[offset + 4:offset + 8], "little")
        end = offset + 24 + name_len
        if name_len % 2 or end > len(data) or (next_offset and
                (next_offset < 24 + name_len or offset + next_offset > len(data))):
            fail("Invalid stream information: " + path)
        name = data[offset + 24:end].decode("utf-16-le")
        if name.upper() != "::$DATA":
            fail("Named stream found: " + path + " " + name)
        if not next_offset:
            return
        offset += next_offset

def read_handle(handle, limit=None):
    if not K.SetFilePointerEx(handle, 0, None, 0):
        raise ctypes.WinError(ctypes.get_last_error())
    digest = hashlib.sha256()
    parts = [] if limit is not None else None
    total = 0
    buf = ctypes.create_string_buffer(1024 * 1024)
    n = wintypes.DWORD()
    while True:
        if not K.ReadFile(handle, buf, len(buf), ctypes.byref(n), None):
            raise ctypes.WinError(ctypes.get_last_error())
        if not n.value:
            break
        chunk = buf.raw[:n.value]
        digest.update(chunk)
        total += n.value
        if parts is not None:
            if total > limit:
                fail("Input exceeds size limit")
            parts.append(chunk)
    return digest.hexdigest(), b"".join(parts) if parts is not None else None

class Guard:
    def __init__(self, list_directories=False):
        self.dirs, self.files, self.ids = {}, {}, set()
        self.volume = None
        self.list_directories = list_directories

    def directory(self, path):
        path = ntpath.normpath(path)
        if key(path) in self.dirs:
            return
        parent = ntpath.dirname(path)
        if parent != path:
            self.directory(parent)
        if self.list_directories:
            h, data = open_handle(path, directory=True, list_directory=True)
        else:
            h, data = open_handle(path, directory=True)
        if self.volume is None:
            self.volume = data[0]
        if data[0] != self.volume:
            K.CloseHandle(h)
            fail("Cross-volume directory: " + path)
        self.dirs[key(path)] = h

    def file(self, path, size, sha, delete=False, collect=False, candidate=False):
        self.directory(ntpath.dirname(path))
        h, data = open_handle(path, delete=delete)
        try:
            if data[0] != self.volume or data[2] != size or data[:2] in self.ids:
                fail("Wrong volume, size, or duplicate identity: " + path)
            if candidate:
                reject_named_streams(h, path)
            actual, contents = read_handle(h, 16 * 1024 * 1024 if collect else None)
            if actual != sha.lower() or get_info(h, False) != data:
                fail("Content or metadata changed: " + path)
            self.ids.add(data[:2])
            self.files[key(path)] = (h, data)
            return contents
        except BaseException:
            K.CloseHandle(h)
            raise

    def verify_file(self, path, sha):
        h, prior = self.files[key(path)]
        if get_info(h, False) != prior or read_handle(h)[0] != sha or get_info(h, False) != prior:
            fail("File changed before deletion: " + path)

    def close(self):
        for h, _ in reversed(list(self.files.values())):
            K.CloseHandle(h)
        self.files.clear()
        for h in reversed(list(self.dirs.values())):
            K.CloseHandle(h)
        self.dirs.clear()

def scan(guard, root):
    guard.directory(root)
    found = {}
    stack = [root]
    reviewed_node_cache = key(root) in {key(value) for value in MINI_NODE_CACHE_ROOTS}
    while stack:
        directory = stack.pop()
        with os.scandir(extended(directory)) as entries:
            for entry in entries:
                if (entry.name in (".", "..") or any(c in entry.name for c in "\\/:")
                        or entry.name.endswith((" ", "."))):
                    fail("Invalid directory entry: " + directory)
                path = ntpath.join(directory, entry.name)
                item = entry.stat(follow_symlinks=False)
                if item.st_file_attributes & REPARSE:
                    fail("Reparse point: " + path)
                if item.st_file_attributes & DIRECTORY:
                    if reviewed_node_cache and not dated_cache_candidate(path, root, directory=True):
                        fail("Unapproved Node cache directory: " + path)
                    guard.directory(path)
                    stack.append(path)
                elif entry.is_file(follow_symlinks=False):
                    if reviewed_node_cache and not dated_cache_candidate(path, root):
                        fail("Unapproved Node cache file: " + path)
                    if key(path) in found:
                        fail("Case-folded duplicate path: " + path)
                    found[key(path)] = path
                else:
                    fail("Non-regular file: " + path)
    return found

PROJECT = Path(__file__).resolve().parents[5] / "go-tool"
VERIFY = PROJECT / "verify"
SUPPLEMENT_ROOT = PROJECT / ".local" / "preserved" / "manual-cleanup-supplements"
LEGACY_FIELDS = ["archive_path", "historical_original_path", "retained_ninth_path",
                 "retained_home_path", "bytes", "sha256", "review_scope"]
GENERAL_FIELDS = ["archive_path", "root", "bytes", "sha256", "keepers_json",
                  "purpose", "rebuild_basis", "loss_description"]
DIRECTORY_FIELDS = ["archive_directory", "file_count", "logical_bytes",
                    "retained_ninth_root", "retained_home_root", "recovery_guidance"]
MANIFEST_LIMIT = 16 * 1024 * 1024
BINDING_LIMIT = 16 * 1024 * 1024
RECEIPT_LIMIT = 16 * 1024 * 1024
ID_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}\Z")
SHA_PATTERN = re.compile(r"[0-9a-f]{64}\Z")
SELECTION_ENV = "GO_TOOL_MANUAL_CLEANUP_SELECTION"
HEX_CACHE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,31}\Z")
BLOCKED_SEGMENTS = {".git", ".codex", ".agents", "data", "workspace-archive",
                    "_workspace-archive-state", "manual-cleanup", "control",
                    "_receipts", "receipts", "node_modules",
                    "system volume information", "$recycle.bin"}
BLOCKED_NAMES = ("manifest", "receipt", "approval", "archive-result", "restore-map",
                 "recovery", "credential", "secret", "private-key", ".workspace-archive")
BLOCKED_EXTENSIONS = (".dpapi", ".sqlite", ".sqlite3", ".db", ".key", ".pem")


def disposition_queue_status():
    """Read the fixed new queue controls; unknown is never treated as absent."""
    try:
        storage_root = PROJECT.parent / "technology-blog"
        if str(storage_root) not in sys.path:
            sys.path.insert(0, str(storage_root))
        from AI.tools.storage.independent_windows import pinned_directory_chain, pinned_json
        base = PROJECT / ".local" / "preserved" / "manual-disposition"
        with contextlib.ExitStack() as stack:
            current = PROJECT
            stack.enter_context(pinned_directory_chain(str(current)))
            for component in (".local", "preserved", "manual-disposition"):
                current = current / component
                if not exists_checked(str(current)):
                    return "absent"
                stack.enter_context(pinned_directory_chain(str(current)))
            manifest = base / "manifest.json"
            pin = base / "manifest-pin.json"
            has_manifest = exists_checked(str(manifest))
            has_pin = exists_checked(str(pin))
            if not has_manifest and not has_pin:
                return "absent"
            if has_manifest != has_pin:
                return "unknown"
            value = stack.enter_context(pinned_json(str(manifest), 128 * 1024 * 1024))
            approval = stack.enter_context(pinned_json(str(pin), 65536))
            if (not isinstance(value, dict) or set(value) != {"version", "proposal", "snapshot"}
                    or type(value["version"]) is not int or value["version"] != 1
                    or not isinstance(value["proposal"], dict) or not isinstance(value["snapshot"], dict)
                    or not isinstance(approval, dict) or set(approval) != {"version", "manifest_sha256"}
                    or type(approval["version"]) is not int or approval["version"] != 1
                    or not isinstance(approval["manifest_sha256"], str)
                    or not SHA_PATTERN.fullmatch(approval["manifest_sha256"])):
                return "unknown"
            with manifest.open("rb") as stream:
                raw = stream.read(128 * 1024 * 1024 + 1)
            if (len(raw) > 128 * 1024 * 1024 or raw != canonical(value)
                    or hashlib.sha256(raw).hexdigest() != approval["manifest_sha256"]):
                return "unknown"
            import importlib.util
            spec = importlib.util.spec_from_file_location(
                "manual_disposition_status_validator", PROJECT / "build" / "manual_disposition.py")
            if spec is None or spec.loader is None:
                return "unknown"
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            module.validate_manifest(value)
            return "present"
    except (OSError, RuntimeError, ValueError, TypeError, KeyError, ImportError):
        return "unknown"


def require_direct_disposition_absent():
    if disposition_queue_status() != "absent":
        fail("新处置队列存在或状态不可核验；请使用统一批次终端。已有回执仍可单独核验。")


def valid_path(path):
    if not isinstance(path, str) or ntpath.normpath(path) != path:
        fail("Path must be a normalized absolute Windows path")
    drive, rest = ntpath.splitdrive(path)
    if not re.fullmatch(r"[A-Za-z]:", drive) or not rest.startswith("\\") or rest == "\\":
        fail("A local absolute path below a volume root is required")
    for part in rest[1:].split("\\"):
        if (not part or part in (".", "..") or part.endswith((" ", "."))
                or any(ord(ch) < 32 or ch in '<>:"/\\\\|?*~' for ch in part)
                or re.fullmatch(r"(?i)(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?", part)):
            fail("Unsafe path component: " + path)
    return path


def under(path, root):
    return key(path).startswith(key(root) + "\\")


def roots_overlap(first, second):
    return key(first) == key(second) or under(first, second) or under(second, first)


DATED_ARCHIVE_ROOTS = (
    r"F:\tmp\go-tool-archive-2026.12.30",
    r"F:\tmp\mini-game-archive-2026.12.30",
    r"H:\tmp\education_project-archive-2026.12.30",
)
MINI_NODE_CACHE_ROOTS = {
    ntpath.join(DATED_ARCHIVE_ROOTS[1], "friends-refresh-test-temp", "node-compile-cache"):
        (400, 1065728, "5b5cbc1e29cd0d52d90419832a8b76b7cf1d06add01cb91c914033df965887ba"),
    ntpath.join(DATED_ARCHIVE_ROOTS[1], "startup-unified-entry-20261205", "tmp", "node-compile-cache"):
        (400, 1065752, "5c986b972fa037394f9125175312f7fa333ed5cc92be8b3c0c06b1a3fffdcbc2"),
}
MINI_NODE_CACHE_VERSION = "v24.19.0-x64-cf738c9d"
GO_CACHE_ROOTS = tuple(ntpath.join(DATED_ARCHIVE_ROOTS[0], "output", *parts) for parts in (
    ("build", "archive-runtime-1.6.0", "gocache"),
    ("build", "go-cache"),
    ("cloud-backup-pair-compare-20261228", "cache"),
    ("cloud-nfsnl-workspace-verify", "cache"),
    ("workspace-verify", "cache"),
))
BROWSER_CACHE_SUFFIXES = (
    ("default", "cache", "cache_data"), ("default", "code cache"),
    ("default", "dawngraphitecache"), ("default", "dawnwebgpucache"),
    ("default", "gpucache"), ("shadercache",), ("grshadercache",),
    ("node-compile-cache",),
)


def dated_cache_candidate(path, root, *, directory=False):
    lower_path, lower_root = key(path), key(root)
    if lower_root in {key(value) for value in MINI_NODE_CACHE_ROOTS}:
        if not under(path, root):
            return False
        parts = ntpath.relpath(path, root).split("\\")
        if directory:
            return parts == [MINI_NODE_CACHE_VERSION]
        return (len(parts) == 2 and parts[0] == MINI_NODE_CACHE_VERSION and
                bool(re.fullmatch(r"[0-9a-f]{8}", parts[1])))
    for cache in GO_CACHE_ROOTS:
        cache = key(cache)
        if lower_root == cache or under(lower_root, cache):
            if not under(lower_path, cache):
                return False
            parts = lower_path[len(cache) + 1:].split("\\")
            if directory:
                return len(parts) == 1 and bool(re.fullmatch(r"[0-9a-f]{2}", parts[0]))
            if len(parts) == 1:
                return parts[0] in ("readme", "trim.txt")
            return (len(parts) == 2 and bool(re.fullmatch(r"[0-9a-f]{2}", parts[0]))
                    and bool(re.fullmatch(parts[0] + r"[0-9a-f]{62}-[ad]", parts[1])))
    education = key(DATED_ARCHIVE_ROOTS[2])
    if not under(lower_path, education):
        return False
    parts = lower_path[len(education) + 1:].split("\\")
    if not re.fullmatch(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", parts[0]):
        return False
    for i in range(1, len(parts)):
        for suffix in BROWSER_CACHE_SUFFIXES:
            if tuple(parts[i:i + len(suffix)]) != suffix:
                continue
            cache = education + "\\" + "\\".join(parts[:i + len(suffix)])
            if lower_root != cache and not under(lower_root, cache):
                continue
            rest = parts[i + len(suffix):]
            if not rest or len(rest) > 3:
                continue
            def allowed_dir(part):
                return (part == "index-dir" or
                        (suffix == ("default", "code cache") and part in ("js", "wasm")) or
                        (suffix == ("node-compile-cache",) and bool(re.fullmatch(
                            r"v[0-9]+\.[0-9]+\.[0-9]+-x64-[a-f0-9]{8}", part))))
            if any(not allowed_dir(part) for part in (rest if directory else rest[:-1])):
                continue
            if directory or re.fullmatch(
                    r"[a-f0-9]{16}_[0-2s]|index|the-real-index|data_[0-9]+|f_[a-f0-9]+|[a-f0-9]{8}", rest[-1]):
                return True
    return False


# Read-only qualification only. This function does not admit repository paths
# to candidate_path or authorize registration or disposition.
PROJECT_ARCHIVE_TOPS = {
    r"F:\code\go-tool": (("verify", "archived"), ("output", "archived")),
    r"H:\code\education_project": (("verify", "archived"), ("output", "archived")),
    r"F:\code\mini-game": (("resource", "verify"),),
}
GIT_EXE = r"C:\Program Files\Git\cmd\git.exe"


def project_cache_shape(path):
    valid_path(path)
    for top, prefixes in PROJECT_ARCHIVE_TOPS.items():
        if not under(path, top):
            continue
        rel = key(ntpath.relpath(path, top)).split("\\")
        for prefix in prefixes:
            if tuple(rel[:len(prefix)]) != prefix or len(rel) <= len(prefix):
                continue
            session = rel[len(prefix)]
            pattern = r"archived-session-[a-z0-9][a-z0-9_-]*" if top.endswith("mini-game") else r"session-[a-z0-9][a-z0-9_-]*"
            if not re.fullmatch(pattern, session):
                continue
            parts = rel[len(prefix) + 1:]
            if (top.endswith("go-tool") and len(parts) == 3 and
                    parts[0] in ("cache", "gocache", "go-cache") and
                    re.fullmatch(r"[a-f0-9]{2}", parts[1]) and
                    re.fullmatch(parts[1] + r"[a-f0-9]{62}-[ad]", parts[2])):
                return top
            for suffix in BROWSER_CACHE_SUFFIXES:
                if tuple(parts[:len(suffix)]) != suffix:
                    continue
                rest = parts[len(suffix):]
                if (not rest or len(rest) > 3 or any(
                        item not in ("js", "wasm", "index-dir") for item in rest[:-1])):
                    continue
                if re.fullmatch(r"[a-f0-9]{16}_[0-2s]|index|the-real-index|data_[0-9]+|f_[a-f0-9]+|[a-f0-9]{8}", rest[-1]):
                    return top
    fail("Project path is outside the reviewed cache shapes")


def _qualification_stat(path, *, optional=False):
    try:
        entry = os.lstat(path)
    except FileNotFoundError:
        if optional:
            return None
        raise
    if stat.S_ISLNK(entry.st_mode) or getattr(entry, "st_file_attributes", 0) & REPARSE:
        fail("Qualification path is a link or reparse point")
    return (entry.st_dev, entry.st_ino, entry.st_mode, entry.st_size,
            entry.st_mtime_ns, entry.st_ctime_ns)


def qualify_project_cache_readonly(path):
    top = project_cache_shape(path)
    rel = ntpath.relpath(path, top)
    parents = []
    parent = ntpath.dirname(path)
    while key(parent) != key(top):
        parents.append(parent)
        parent = ntpath.dirname(parent)
    watched = [top, ntpath.join(top, ".git"), ntpath.join(top, ".git", "index"),
               ntpath.join(top, ".git", "config"), ntpath.join(top, ".git", "info", "exclude"),
               path, *parents, *(ntpath.join(p, ".gitignore") for p in [top, *parents]),
               ntpath.join(top, ".git", "index.lock"),
               *(ntpath.join(p, ".git") for p in parents)]
    before = [_qualification_stat(p, optional=i >= 3) for i, p in enumerate(watched)]
    if not before[5] or not stat.S_ISREG(before[5][2]):
        fail("Project candidate is not a regular file")
    if not stat.S_ISDIR(before[1][2]) or not stat.S_ISREG(before[2][2]):
        fail("Unsupported Git metadata")
    lock_offset = 6 + len(parents) + 1 + len(parents)
    if before[lock_offset] is not None or any(value is not None for value in before[lock_offset + 1:]):
        fail("Git index is locked or a nested repository exists")
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT="0")
    def git(*args):
        return subprocess.run([GIT_EXE, "--no-optional-locks", "-c", "core.fsmonitor=false",
                               *args], cwd=top, env=env,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60, check=False)
    result = git("rev-parse", "--show-toplevel")
    if result.returncode or key(ntpath.normpath(result.stdout.decode("utf-8").strip().replace("/", "\\"))) != key(top):
        fail("Git top-level mismatch")
    index = git("ls-files", "--stage", "-z")
    if index.returncode or (index.stdout and not index.stdout.endswith(b"\0")):
        fail("Git index read failed")
    wanted = key(rel)
    for record in index.stdout.split(b"\0"):
        if not record:
            continue
        try:
            metadata, raw_name = record.split(b"\t", 1)
            mode, _, stage = metadata.split(b" ")
            tracked = key(raw_name.decode("utf-8").replace("/", "\\"))
        except (ValueError, UnicodeError):
            fail("Unsupported Git index record")
        if stage != b"0" or tracked == wanted or (mode == b"160000" and under(wanted, tracked)):
            fail("Tracked path, submodule or unmerged Git index")
    ignored = git("check-ignore", "--no-index", "--quiet", "--", rel)
    if ignored.returncode != 0:
        fail("Candidate is not ignored or Git ignore check failed")
    if [_qualification_stat(p, optional=i >= 3) for i, p in enumerate(watched)] != before:
        fail("Project or Git state changed during qualification")
    return True


def candidate_path(path, root, *, directory=False):
    valid_path(root)
    valid_path(path)
    if not under(path, root):
        fail("Candidate outside its root: " + path)
    parts = path[3:].split("\\")
    root_parts = [part.casefold() for part in root[3:].split("\\")]
    archive_root = any(part == "archive" or
                       re.fullmatch(r"[a-z0-9_-]+-archive(?:-[a-z0-9_-]+)?", part)
                       for part in root_parts)
    devspace_payload = any(root_parts[i].startswith("devspace-") and
                           root_parts[i + 1] == "payload"
                           for i in range(len(root_parts) - 1))
    dated_root = any(key(path) == key(item) or under(path, item) for item in DATED_ARCHIVE_ROOTS)
    if dated_root:
        if not dated_cache_candidate(path, root, directory=directory):
            fail("Candidate is outside the reviewed dated-archive cache shapes: " + path)
    elif not (archive_root or devspace_payload):
        fail("Candidates require an archive or devspace payload root: " + path)
    lowered = [part.casefold() for part in parts]
    if (any(part in BLOCKED_SEGMENTS or part.startswith((".workspace-archive", "manual-cleanup-"))
            for part in lowered) or
            any(lowered[i] == "archive" and lowered[i + 1] == "control"
                for i in range(len(lowered) - 1)) or
            lowered[0] in ("windows", "users", "program files", "program files (x86)", "programdata")
            or (lowered[0] == "code" and not any(
                lowered[i:i + 2] == ["archive", "sessions"] and
                "payload" in lowered[i + 2:-1] for i in range(len(lowered) - 1)))):
        fail("Protected control, repository or data path: " + path)
    name = parts[-1].casefold()
    stem = name.rsplit(".", 1)[0]
    if (any(name == word or name.startswith((word + ".", word + "-", word + "_"))
            for word in BLOCKED_NAMES)
            or name == ".env" or name.startswith(".env.")
            or stem in ("secret", "secrets", "credential", "credentials",
                        "private-key", "private_key")
            or name.endswith(BLOCKED_EXTENSIONS)):
        fail("Protected record or data file: " + path)
    if under(path, str(PROJECT)) or key(path) == key(str(PROJECT)):
        fail("Repository files are protected")
    return path


def canonical(obj):
    return json.dumps(obj, ensure_ascii=True, sort_keys=True,
                      separators=(",", ":")).encode("utf-8")


def binding_digest(binding):
    return hashlib.sha256(canonical({k: v for k, v in binding.items()
                                     if k != "binding_sha256"})).hexdigest()


def parse_manifest(data):
    if not isinstance(data, bytes) or len(data) > MANIFEST_LIMIT:
        fail("Manifest exceeds limit")
    reader = csv.DictReader(io.StringIO(data.decode("utf-8-sig"), newline=""))
    if reader.fieldnames not in (LEGACY_FIELDS, GENERAL_FIELDS):
        fail("Unsupported manifest fields")
    legacy = reader.fieldnames == LEGACY_FIELDS
    entries = list(reader)
    if not entries or len(entries) > 50000 or any(None in row for row in entries):
        fail("Invalid manifest row count or column count")
    keeper_roots = []
    if legacy:
        for field in ("retained_ninth_path", "retained_home_path"):
            paths = [valid_path(row[field]) for row in entries]
            keeper_roots.append(ntpath.commonpath(paths))
        if key(keeper_roots[0]) == key(keeper_roots[1]):
            fail("Legacy keeper roots must be distinct")
    rows, seen = [], set()
    for row in entries:
        path = valid_path(row["archive_path"])
        if legacy:
            if row["review_scope"] != "historical_duplicate_review_only":
                fail("Invalid legacy review scope")
            relative = ntpath.relpath(valid_path(row["retained_ninth_path"]), keeper_roots[0])
            if relative.startswith("..\\") or relative == ".":
                fail("Invalid keeper-relative path")
            if key(ntpath.join(keeper_roots[1], relative)) != key(valid_path(row["retained_home_path"])):
                fail("Legacy keeper mapping mismatch")
            suffix = "\\" + relative
            if not key(path).endswith(key(suffix)):
                fail("Legacy candidate mapping mismatch")
            root = path[:-len(suffix)]
            keepers = [row["retained_ninth_path"], row["retained_home_path"]]
            purpose = row["review_scope"]
            rebuild_basis = loss_description = ""
        else:
            root = valid_path(row["root"])
            try:
                keepers = json.loads(row["keepers_json"])
            except (ValueError, TypeError):
                fail("keepers_json must be a JSON array")
            if not isinstance(keepers, list) or len(keepers) > 32:
                fail("Invalid keeper list")
            keepers = [valid_path(p) for p in keepers]
            purpose, rebuild_basis, loss_description = (
                row["purpose"].strip(), row["rebuild_basis"].strip(),
                row["loss_description"].strip())
            if not purpose or (not keepers and (not rebuild_basis or not loss_description)):
                fail("Purpose and either keepers or regeneration and loss evidence are required")
        candidate_path(path, root)
        if key(path) in seen:
            fail("Duplicate candidate path")
        seen.add(key(path))
        if not re.fullmatch(r"[0-9]+", row["bytes"]):
            fail("Invalid byte count")
        sha = row["sha256"].lower()
        if not SHA_PATTERN.fullmatch(sha):
            fail("Invalid SHA-256")
        if len({key(p) for p in keepers}) != len(keepers) or key(path) in {key(p) for p in keepers}:
            fail("Keeper alias in manifest")
        rows.append({"path": path, "root": root, "size": int(row["bytes"]), "sha256": sha,
                     "keepers": keepers, "purpose": purpose, "rebuild_basis": rebuild_basis,
                     "loss_description": loss_description})
    for approved_root, (count, size, expected_digest) in MINI_NODE_CACHE_ROOTS.items():
        group = [row for row in rows if key(row["root"]) == key(approved_root)]
        if not group:
            continue
        digest = hashlib.sha256()
        for row in sorted(group, key=lambda item: ntpath.basename(item["path"])):
            digest.update(ntpath.basename(row["path"]).encode("ascii") + b"\0")
            digest.update(bytes.fromhex(row["sha256"]))
        if (len(group) != count or sum(row["size"] for row in group) != size or
                digest.hexdigest() != expected_digest):
            fail("Reviewed Node cache manifest differs from approved fingerprint")
    roots = sorted({row["root"] for row in rows}, key=key)
    if len({key(root) for root in roots}) != len(roots):
        fail("Case-insensitive root alias")
    root_keys = {key(root) for root in roots}
    for root in root_keys:
        parent = ntpath.dirname(root)
        while parent != ntpath.dirname(parent):
            if parent in root_keys:
                fail("Overlapping candidate roots")
            parent = ntpath.dirname(parent)
    candidates = {key(row["path"]) for row in rows}
    if any(key(p) in candidates for row in rows for p in row["keepers"]):
        fail("Keeper aliases a candidate")
    if legacy:
        relatives = [{key(ntpath.relpath(row["path"], root))
                      for row in rows if key(row["root"]) == key(root)} for root in roots]
        if any(items != relatives[0] for items in relatives):
            fail("Legacy root memberships mismatch")
    return {"schema": "legacy-v1" if legacy else "manual-v1",
            "rows": rows, "roots": roots, "keeper_roots": keeper_roots}


def validate_directories(data, parsed):
    if len(data) > MANIFEST_LIMIT or parsed["schema"] != "legacy-v1":
        fail("Invalid legacy directory evidence")
    reader = csv.DictReader(io.StringIO(data.decode("utf-8-sig"), newline=""))
    if reader.fieldnames != DIRECTORY_FIELDS:
        fail("Legacy directory fields mismatch")
    rows = list(reader)
    if len(rows) != len(parsed["roots"]):
        fail("Legacy directory evidence count mismatch")
    rootmap = {key(root): root for root in parsed["roots"]}
    seen, ordered = set(), []
    for row in rows:
        root = valid_path(row["archive_directory"])
        if key(root) not in rootmap or key(root) in seen:
            fail("Legacy directory evidence root mismatch")
        seen.add(key(root))
        ordered.append(rootmap[key(root)])
        group = [item for item in parsed["rows"] if key(item["root"]) == key(root)]
        if (row["file_count"] != str(len(group)) or
                row["logical_bytes"] != str(sum(item["size"] for item in group)) or
                key(valid_path(row["retained_ninth_root"])) != key(parsed["keeper_roots"][0]) or
                key(valid_path(row["retained_home_root"])) != key(parsed["keeper_roots"][1]) or
                not row["recovery_guidance"].strip()):
            fail("Legacy directory evidence mismatch")
    parsed["roots"] = ordered
    return hashlib.sha256(data).hexdigest()

def read_control(path, expected=None, *, list_directories=False):
    valid_path(path)
    guard = Guard(list_directories=True) if list_directories else Guard()
    try:
        guard.directory(ntpath.dirname(path))
        handle, meta = open_handle(path)
        try:
            if meta[0] != guard.volume or meta[2] > MANIFEST_LIMIT:
                fail("Control file volume or size invalid")
            digest, content = read_handle(handle, MANIFEST_LIMIT)
            if get_info(handle, False) != meta or (expected and digest != expected):
                fail("Control file changed or digest mismatch: " + path)
            return content
        finally:
            K.CloseHandle(handle)
    finally:
        guard.close()


def decode_manifest_control(path, pin, expected_directories=None):
    """Decode pinned manifest data without authorizing any operation."""
    valid_path(path)
    if not SHA_PATTERN.fullmatch(pin):
        fail("An independent lowercase SHA-256 pin is required")
    data = read_control(path, pin)
    parsed = parse_manifest(data)
    directories_path = directories_sha = None
    if parsed["schema"] == "legacy-v1":
        directories_path = ntpath.join(ntpath.dirname(path), "approved-directories.csv")
        directories = read_control(directories_path, expected_directories)
        directories_sha = validate_directories(directories, parsed)
    return parsed, directories_path, directories_sha


def load_manifest(path, pin, expected_directories=None):
    parsed, directories_path, directories_sha = decode_manifest_control(path, pin, expected_directories)
    if any(row["rebuild_basis"].casefold().startswith("retirement:") for row in parsed["rows"]):
        fail("Retirement selections require the separately controlled workflow")
    return parsed, directories_path, directories_sha


def snapshot(parsed, guard, partial=False, for_delete=False):
    expected = {key(item["path"]): item for item in parsed["rows"]}
    present, root_files = set(), {}
    by_root = rows_by_root(parsed)
    for root in parsed["roots"]:
        actual = set(scan(guard, root))
        wanted = {key(item["path"]) for item in by_root[key(root)]}
        if (parsed["schema"] == "legacy-v1" or
                key(root) in {key(value) for value in MINI_NODE_CACHE_ROOTS}) and actual - wanted:
            fail("Unlisted file in legacy candidate root: " + root)
        root_files[key(root)] = sorted(actual)
        present |= actual & wanted
    missing = set(expected) - present
    if missing and not partial:
        fail("Candidate missing; registration or preview cannot continue")
    keepers = {}
    for item in parsed["rows"]:
        for keeper in item["keepers"]:
            identity = (item["size"], item["sha256"])
            if key(keeper) in keepers and keepers[key(keeper)][1:] != identity:
                fail("Conflicting keeper evidence")
            keepers[key(keeper)] = (keeper,) + identity
    extras = {}
    if parsed["schema"] == "legacy-v1":
        for root in parsed["keeper_roots"]:
            actual = scan(guard, root)
            wanted = {p for p in keepers if under(p, root)}
            if not wanted.issubset(actual):
                fail("Legacy keeper tree has missing files: " + root)
            for path_key in set(actual) - wanted:
                path = actual[path_key]
                handle, meta = open_handle(path)
                try:
                    if meta[0] != guard.volume or meta[:2] in guard.ids:
                        fail("Extra keeper identity or volume invalid")
                    sha, _ = read_handle(handle)
                    if get_info(handle, False) != meta:
                        fail("Extra keeper changed")
                    guard.ids.add(meta[:2])
                    guard.files[path_key] = (handle, meta)
                    extras[path_key] = sha
                    handle = None
                finally:
                    if handle is not None:
                        K.CloseHandle(handle)
    for path, size, sha in keepers.values():
        guard.file(path, size, sha)
    for path in sorted(present):
        item = expected[path]
        guard.file(item["path"], item["size"], item["sha256"],
                   delete=for_delete, candidate=True)
    files = {p: list(value[1]) for p, value in sorted(guard.files.items())}
    dirs = {p: list(get_info(h, True)[:2]) for p, h in sorted(guard.dirs.items())}
    return {"files": files, "directories": dirs, "root_files": root_files,
            "extra_keeper_sha256": extras}, sorted(missing)


def compare_snapshot(before, after, missing=()):
    absent = set(missing)
    expected_files = {p: v for p, v in before["files"].items() if p not in absent}
    roots = {root: sorted(set(paths) - absent) for root, paths in before["root_files"].items()}
    if (expected_files != after["files"] or before["directories"] != after["directories"]
            or roots != after["root_files"]
            or before["extra_keeper_sha256"] != after["extra_keeper_sha256"]):
        fail("File, directory or tree membership drift")


def binding_filename(session, batch):
    if not ID_PATTERN.fullmatch(session or "") or not HEX_CACHE.fullmatch(batch or ""):
        fail("Invalid session or batch identifier")
    digest = hashlib.sha256((session + "\0" + batch).encode("utf-8")).hexdigest()
    return VERIFY / ("manual-cleanup-" + digest + ".json")


def load_binding(path, *, list_directories=False):
    data = (read_control(str(path), list_directories=True) if list_directories
            else read_control(str(path)))
    if len(data) > BINDING_LIMIT:
        fail("Binding exceeds limit")
    binding = json.loads(data.decode("utf-8"))
    if (not isinstance(binding, dict) or binding.get("version") != 1
            or binding.get("binding_sha256") != binding_digest(binding)):
        fail("Binding digest or version mismatch")
    if binding_filename(binding.get("session"), binding.get("batch")) != path:
        fail("Binding location or identity mismatch")
    return binding


def is_pin_filename(name):
    return bool(re.fullmatch(r"manual-cleanup-pin-[0-9a-f]{64}\.json", name, re.IGNORECASE))


def list_bindings(session=None):
    if session is not None and not ID_PATTERN.fullmatch(session):
        fail("Invalid session identifier")
    found = []
    for path in VERIFY.glob("manual-cleanup-*.json"):
        if is_pin_filename(path.name):
            continue
        binding = load_binding(path)
        if session is None or binding["session"] == session:
            found.append((path, binding))
    return sorted(found, key=lambda item: (item[1]["session"], item[1]["batch"]))


def resolve_binding(session, batch):
    if session and batch:
        path = binding_filename(session, batch)
        return path, load_binding(path)
    if batch and not session:
        fail("A session is required with a batch")
    if not session:
        fail("No session available; use list and specify --session and --batch")
    choices = list_bindings(session)
    if len(choices) != 1:
        fail("Expected exactly one binding for this session; use list and specify a batch")
    return choices[0]


def budget_modules():
    tests_dir = PROJECT / "tests"
    names = ("run_verify_budget", "run_storage_budget", "test_cache_seed", "run_worktree_budget")

    def check_origins():
        for name in names:
            if name in sys.modules:
                origin = getattr(sys.modules[name], "__file__", None)
                if not isinstance(origin, str) or Path(origin).resolve() != (tests_dir / (name + ".py")).resolve():
                    fail("Unexpected storage budget module location")

    check_origins()
    sys.path.insert(0, str(tests_dir))
    import run_verify_budget
    check_origins()
    return run_verify_budget


_OPERATION_STATE = threading.local()


def operation_lock_held():
    return bool(getattr(_OPERATION_STATE, "held", False))


def operation_lock_token():
    return getattr(_OPERATION_STATE, "token", None) if operation_lock_held() else None


@contextlib.contextmanager
def operation_lock():
    """Serialize cooperating manual-cleanup processes; no lock file is created."""
    if operation_lock_held():
        fail("Manual-cleanup operation lock is not reentrant")
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.argtypes = (ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR)
    kernel.CreateMutexW.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.ReleaseMutex.argtypes = (wintypes.HANDLE,)
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    name = "Global\\GoToolManualCleanup-" + hashlib.sha256(
        os.path.normcase(str(PROJECT)).encode("utf-8")).hexdigest()
    handle = kernel.CreateMutexW(None, False, name)
    if not handle:
        fail("Cannot create manual-cleanup mutex")
    acquired = False
    try:
        if kernel.WaitForSingleObject(handle, 0) not in (0, 0x80):
            fail("Another manual-cleanup operation is active")
        acquired = True
        _OPERATION_STATE.held = True
        _OPERATION_STATE.token = object()
        yield
    finally:
        if acquired:
            _OPERATION_STATE.held = False
            _OPERATION_STATE.token = None
            kernel.ReleaseMutex(handle)
        kernel.CloseHandle(handle)


def write_binding(path, content):
    if len(content) > BINDING_LIMIT:
        fail("Binding exceeds size limit")
    budget = budget_modules()
    with budget.run_worktree_budget.shared_write_guard(PROJECT, len(content), 1):
        budget.enforce(PROJECT, path, len(content), 1)
        flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_BINARY
        fd = os.open(path, flags, 0o600)
        with os.fdopen(fd, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())


def command_line(*args):
    def quote(value):
        return "'" + str(value).replace("'", "''") + "'"
    return "python -I -B " + " ".join(quote(item) for item in
                                       (str(PROJECT / "build" / "manual_cleanup.py"), *args))


def show_commands(binding):
    print("Binding SHA-256:", binding["binding_sha256"])
    print("手动处理已确认批次:", command_line("--manual"))
    print("登记或预演不代表删除授权。")


def legacy_gate(manifest_path, manifest_sha256):
    """Read sibling legacy script as data; never execute it."""
    import ast
    parent = ntpath.dirname(manifest_path)
    candidates = []
    with os.scandir(extended(parent)) as entries:
        for entry in entries:
            if re.fullmatch(r"manual-delete-[a-zA-Z0-9_-]+\.py", entry.name):
                candidates.append(ntpath.join(parent, entry.name))
    if len(candidates) != 1:
        fail("Expected one sibling legacy manual-delete script")
    script = candidates[0]
    data = read_control(script)
    tree = ast.parse(data.decode("utf-8"))
    values = {}
    for node in tree.body:
        if not isinstance(node, ast.Assign) or len(node.targets) != 1:
            continue
        target = node.targets[0]
        if not isinstance(target, ast.Name) or target.id not in ("BASE", "CONTROL", "RECEIPT", "MANIFEST_SHA"):
            continue
        if target.id in values:
            fail("Duplicate legacy script gate assignment")
        value = node.value
        if isinstance(value, ast.Constant) and isinstance(value.value, str):
            values[target.id] = value.value
        elif (isinstance(value, ast.BinOp) and isinstance(value.op, ast.Add)
              and isinstance(value.left, ast.Name) and value.left.id in values
              and isinstance(value.right, ast.Constant) and isinstance(value.right.value, str)):
            values[target.id] = values[value.left.id] + value.right.value
    receipt = valid_path(values.get("RECEIPT"))
    if (values.get("MANIFEST_SHA", "").lower() != manifest_sha256
            or key(values.get("CONTROL", "")) != key(parent) or key(ntpath.dirname(receipt)) != key(parent)
            or not re.fullmatch(r"manual-delete-[a-zA-Z0-9_-]+-receipt\.jsonl",
                                ntpath.basename(receipt))):
        fail("Legacy script receipt gate could not be independently established")
    return script, hashlib.sha256(data).hexdigest(), receipt


def register(args):
    session = args.session or os.environ.get("CODEX_THREAD_ID")
    path = binding_filename(session, args.batch)
    manifest_path = valid_path(args.manifest)
    pin = args.sha256.lower()
    with operation_lock():
        parsed, directories_path, directories_sha = load_manifest(manifest_path, pin)
        if any(under(manifest_path, root) or key(manifest_path) == key(root)
               for root in parsed["roots"]):
            fail("Manifest must be outside candidate roots")
        if directories_path and any(under(directories_path, root) for root in parsed["roots"]):
            fail("Directory evidence must be outside candidate roots")
        legacy_script = legacy_script_sha = legacy_receipt = None
        if parsed["schema"] == "legacy-v1":
            legacy_script, legacy_script_sha, legacy_receipt = legacy_gate(manifest_path, pin)
        guard = Guard()
        try:
            observed, _ = snapshot(parsed, guard)
        finally:
            guard.close()
        binding = {"version": 1, "session": session, "batch": args.batch,
                   "manifest_path": manifest_path, "manifest_sha256": pin,
                   "directories_path": directories_path, "directories_sha256": directories_sha,
                   "legacy_script": legacy_script, "legacy_script_sha256": legacy_script_sha,
                   "legacy_receipt": legacy_receipt,
                   "schema": parsed["schema"], "count": len(parsed["rows"]),
                   "logical_bytes": sum(item["size"] for item in parsed["rows"]),
                   "candidate_paths": sorted(key(item["path"]) for item in parsed["rows"]),
                   "candidate_roots": parsed["roots"],
                   "without_keeper_count": sum(not item["keepers"] for item in parsed["rows"]),
                   "keeper_paths": sorted({key(path) for item in parsed["rows"]
                                           for path in item["keepers"]} |
                                          set(observed["extra_keeper_sha256"])),
                   "snapshot": observed}
        binding["binding_sha256"] = binding_digest(binding)
        if exists_checked(str(path)):
            existing = load_binding(path)
            if existing != binding:
                fail("Existing binding differs; no automatic rebinding")
            print("Existing identical binding reused:", path)
            show_commands(existing)
            return 0
        for _, previous in list_bindings():
            if previous["manifest_sha256"] == pin:
                fail("This manifest is already associated with another batch")
            candidates, keepers = set(binding["candidate_paths"]), set(binding["keeper_paths"])
            old_candidates, old_keepers = set(previous["candidate_paths"]), set(previous["keeper_paths"])
            if candidates & (old_candidates | old_keepers) or keepers & old_candidates:
                fail("Candidate or keeper conflicts with another binding")
            for root in binding["candidate_roots"]:
                for old_root in previous["candidate_roots"]:
                    if roots_overlap(root, old_root):
                        fail("Candidate root overlaps another binding")
        write_binding(path, canonical(binding) + b"\n")
        print("Binding created:", path)
        show_commands(binding)
        return 0

_RECEIPT_IO_METRICS = {"attempts": 0, "seconds": 0.0}


def receipt_io_snapshot():
    return _RECEIPT_IO_METRICS["attempts"], _RECEIPT_IO_METRICS["seconds"]


def report_receipt_io(stage, before):
    if sys.stdout.isatty():
        attempts, elapsed = receipt_io_snapshot()
        print(stage, "回执 flush/fsync 尝试:", attempts - before[0],
              "次；累计:", f"{elapsed - before[1]:.2f}", "秒", flush=True)


def append_event(receipt, event, **values):
    payload = canonical({"event": event, "time_ns": time.time_ns(), **values}) + b"\n"
    for stream in receipt:
        if stream.tell() + len(payload) > RECEIPT_LIMIT:
            fail("Receipt size limit reached")
        stream.write(payload)
        started = time.monotonic()
        try:
            stream.flush()
            os.fsync(stream.fileno())
        finally:
            _RECEIPT_IO_METRICS["attempts"] += 1
            _RECEIPT_IO_METRICS["seconds"] += time.monotonic() - started


def delete_one(guard, path):
    handle, _ = guard.files[key(path)]
    disposition = ctypes.c_ubyte(1)
    if not K.SetFileInformationByHandle(handle, 4, ctypes.byref(disposition),
                                         ctypes.sizeof(disposition)):
        raise ctypes.WinError(ctypes.get_last_error())
    if not K.CloseHandle(handle):
        raise ctypes.WinError(ctypes.get_last_error())
    del guard.files[key(path)]
    if exists_checked(path):
        fail("Candidate path remains after deletion: " + path)


def rows_by_root(parsed):
    groups = {key(root): [] for root in parsed["roots"]}
    for item in parsed["rows"]:
        groups[key(item["root"])].append(item)
    return groups


def ordered_rows(parsed):
    groups = rows_by_root(parsed)
    return [item for root in parsed["roots"] for item in groups[key(root)]]


def run_deletion(binding, parsed, guard, receipt):
    removed = set()
    count = 0
    started = time.monotonic()
    last_report = started
    receipt_before = receipt_io_snapshot()
    show_progress = sys.stdout.isatty()
    if show_progress:
        print("文件阶段开始：", binding["count"], "项", flush=True)
    append_event(receipt, "start", manifest_sha256=binding["manifest_sha256"],
                 binding_sha256=binding["binding_sha256"], count=binding["count"])
    try:
        groups = rows_by_root(parsed)
        for root in parsed["roots"]:
            current = set(scan(guard, root))
            prior = set(binding["snapshot"]["root_files"][key(root)]) - removed
            if current != prior:
                fail("Candidate root changed before processing: " + root)
            for item in groups[key(root)]:
                path = item["path"]
                guard.verify_file(path, item["sha256"])
                append_event(receipt, "intent", path=path, size=item["size"],
                             sha256=item["sha256"])
                delete_one(guard, path)
                removed.add(key(path))
                count += 1
                append_event(receipt, "success", path=path)
                now = time.monotonic()
                if show_progress and (now - last_report >= 5 or count == binding["count"]):
                    print("文件阶段进度:", count, "/", binding["count"],
                          "耗时:", int(now - started), "秒", flush=True)
                    last_report = now
            if set(scan(guard, root)) != (prior - removed):
                fail("Candidate root changed after processing: " + root)
        for root in parsed["roots"]:
            prior = set(binding["snapshot"]["root_files"][key(root)])
            if set(scan(guard, root)) != prior - removed:
                fail("Final candidate tree drift: " + root)
        if parsed["schema"] == "legacy-v1":
            for root in parsed["keeper_roots"]:
                actual = set(scan(guard, root))
                expected = {path for path in binding["snapshot"]["files"] if under(path, root)}
                if actual != expected:
                    fail("Final legacy keeper tree drift: " + root)
        append_event(receipt, "complete", count=count)
    except BaseException as exc:
        try:
            append_event(receipt, "interrupted", completed=count,
                         error=type(exc).__name__ + ": " + str(exc))
        except BaseException:
            pass
        raise
    finally:
        report_receipt_io("文件阶段", receipt_before)


def receipt_path(binding_path):
    return binding_path.with_suffix(".receipt.jsonl")


def inspect_receipts(binding_path, binding, parsed, missing):
    local = str(receipt_path(binding_path))
    old = binding["legacy_receipt"]
    paths = [p for p in (local, old) if p and exists_checked(p)]
    if not paths:
        print("No receipt; completion is unverified")
        return False
    records = [read_control(p) for p in paths]
    if old and local in paths and old not in paths:
        print("Legacy shared receipt is missing; completion is unverified")
        return False
    if len(records) == 2 and records[0] != records[1]:
        print("Receipt copies differ; completion is unverified")
        return False
    try:
        data = records[0]
        if not data.endswith(b"\n"):
            raise ValueError("incomplete trailing record")
        events = [json.loads(line) for line in data.splitlines()]
        expected = ordered_rows(parsed)
        if not events or events[0].get("event") != "start":
            raise ValueError("missing start")
        first = events[0]
        if (first.get("manifest_sha256") != binding["manifest_sha256"]
                or first.get("count") != len(expected)):
            raise ValueError("receipt binding mismatch")
        receipt_binding = first.get("binding_sha256")
        if receipt_binding is None:
            if not old or paths != [old]:
                raise ValueError("receipt association missing")
        elif receipt_binding != binding["binding_sha256"]:
            raise ValueError("receipt association mismatch")
        elif old and len(paths) != 2:
            raise ValueError("one of the shared receipt copies is missing")
        success, pending, complete = 0, None, False
        for index, event in enumerate(events[1:], 1):
            kind = event.get("event")
            if kind == "intent":
                if pending is not None or success >= len(expected):
                    raise ValueError("unexpected intent")
                row = expected[success]
                if (event.get("path"), event.get("size"), event.get("sha256")) != (
                        row["path"], row["size"], row["sha256"]):
                    raise ValueError("intent does not match manifest order")
                pending = row["path"]
            elif kind == "success":
                if pending is None or event.get("path") != pending:
                    raise ValueError("unexpected success")
                pending = None
                success += 1
            elif kind == "complete":
                if (index != len(events) - 1 or pending is not None
                        or success != len(expected) or event.get("count") != success):
                    raise ValueError("invalid completion")
                complete = True
            elif kind == "interrupted":
                print("Interrupted after successes:", success, "pending:", pending)
                return False
            else:
                raise ValueError("unknown event")
        print("Receipt successes:", success, "pending:", pending, "complete:", complete)
        return complete and len(missing) == len(expected)
    except (ValueError, TypeError, AttributeError, UnicodeError) as exc:
        print("Receipt invalid or interrupted:", str(exc))
        return False


def confirm_execution(binding):
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        fail("Execution requires an interactive terminal")
    phrase = "DELETE " + str(binding["count"]) + " FILES PERMANENTLY"
    print("Session:", binding["session"], "batch:", binding["batch"])
    print("Manifest:", binding["manifest_path"], "SHA-256:", binding["manifest_sha256"])
    print("Files:", binding["count"], "logical bytes:", binding["logical_bytes"])
    print("Distinct keeper files:", len(binding["keeper_paths"]),
          "files without keeper:", binding["without_keeper_count"])
    roots = binding["candidate_roots"]
    for root in roots[:8]:
        print("Candidate root:", root)
    if len(roots) > 8:
        print("Additional candidate roots:", len(roots) - 8)
    print("Binding SHA-256:", binding["binding_sha256"])
    print("WARNING: permanent deletion without the recycle bin.")
    print("Close applications and stop concurrent writers; no automatic resume.")
    return input("Type " + phrase + " exactly: ") == phrase


def execute(binding_path, binding, parsed, guard, *, confirmed=False, before_disposition=None):
    retirement_path = str(PROJECT / ".local" / "preserved" / "manual-retirement" / "manual-v1.csv")
    retirement = key(binding["manifest_path"]) == key(retirement_path)
    if retirement:
        from AI.tools.storage.legacy import manual_cleanup_retirement
        retirement_core, _, _ = directory_services()
        manual_cleanup_retirement._before_retirement_receipt(retirement_core, binding, parsed, guard)
    elif not confirmed and not confirm_execution(binding):
        fail("Confirmation not supplied")
    if before_disposition is not None:
        before_disposition()
    local = receipt_path(binding_path)
    old = binding["legacy_receipt"]
    if exists_checked(str(local)) or (old and exists_checked(old)):
        fail("Receipt exists; execution and automatic resume prohibited")
    max_receipt = 4096 + sum(2 * len(canonical(item["path"])) + 512
                             for item in parsed["rows"])
    if max_receipt > RECEIPT_LIMIT:
        fail("Projected receipt exceeds limit; no deletion attempted")
    budget = budget_modules()
    with budget.run_worktree_budget.shared_write_guard(PROJECT, max_receipt, 1):
        budget.enforce(PROJECT, local, max_receipt, 1)
        streams = []
        try:
            if old:
                guard.directory(ntpath.dirname(old))
                fd = os.open(extended(old), os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_BINARY, 0o600)
                streams.append(os.fdopen(fd, "wb"))
            fd = os.open(str(local), os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_BINARY, 0o600)
            streams.append(os.fdopen(fd, "wb"))
            if retirement:
                manual_cleanup_retirement._recheck_retirement_pin_after_receipt(retirement_core, binding, guard)
            elif read_pin(binding) != binding["binding_sha256"]:
                fail("Independent file pin changed before disposition")
            run_deletion(binding, parsed, guard, streams)
        finally:
            for stream in reversed(streams):
                stream.close()
    print("Receipt:", local)


def run_bound(args):
    explicit_session, explicit_batch = args.session, args.batch
    session = explicit_session or os.environ.get("CODEX_THREAD_ID")
    if args.execute and (not explicit_session or not explicit_batch):
        fail("Execution requires explicit --session and --batch")
    with operation_lock():
        if args.execute:
            require_direct_disposition_absent()
        path, binding = resolve_binding(session, explicit_batch)
        if args.execute and args.binding_sha256 != binding["binding_sha256"]:
            fail("Execution requires the independently confirmed binding SHA-256")
        if args.execute and read_pin(binding) != binding["binding_sha256"]:
            fail("Independent file pin does not match the binding")
        if args.execute:
            supplement_fingerprint = capture_no_supplement(binding)
        parsed, directories_path, directories_sha = load_manifest(
            binding["manifest_path"], binding["manifest_sha256"], binding["directories_sha256"])
        if (parsed["schema"] != binding["schema"] or len(parsed["rows"]) != binding["count"]
                or directories_path != binding["directories_path"]
                or directories_sha != binding["directories_sha256"]):
            fail("Binding and manifest no longer agree")
        if binding["legacy_script"]:
            script, script_sha, gate = legacy_gate(binding["manifest_path"], binding["manifest_sha256"])
            if (script != binding["legacy_script"] or script_sha != binding["legacy_script_sha256"]
                    or gate != binding["legacy_receipt"]):
                fail("Legacy script or shared receipt gate changed")
        if args.verify:
            core, flow, platform = directory_services()
            if flow.any_directory_receipt(core, binding):
                return flow.verify_directory_result(core, platform, path, binding, parsed)
        guard = Guard()
        try:
            observed, missing = snapshot(parsed, guard, partial=args.verify,
                                         for_delete=args.execute)
            compare_snapshot(binding["snapshot"], observed, missing)
            print("Binding SHA-256:", binding["binding_sha256"])
            print("Candidates:", binding["count"], "missing:", len(missing),
                  "legacy extra keepers:", len(observed["extra_keeper_sha256"]))
            if args.verify:
                missing_set = set(missing)
                remaining = [item["path"] for item in ordered_rows(parsed)
                             if key(item["path"]) not in missing_set]
                for remaining_path in remaining[:20]:
                    print("Remaining:", remaining_path)
                if len(remaining) > 20:
                    print("Additional remaining:", len(remaining) - 20)
                return 0 if inspect_receipts(path, binding, parsed, missing) else 1
            if args.execute:
                def before_direct_disposition():
                    require_direct_disposition_absent()
                    require_same_supplement(binding, supplement_fingerprint)
                execute(path, binding, parsed, guard, before_disposition=before_direct_disposition)
            else:
                print("Read-only preview passed; registration is not deletion approval.")
                show_commands(binding)
            return 0
        finally:
            guard.close()


def pin_filename(binding):
    identity = [key(binding["manifest_path"]), binding["session"], binding["batch"]]
    name = "manual-cleanup-pin-" + hashlib.sha256(canonical(identity)).hexdigest() + ".json"
    return ntpath.join(ntpath.dirname(binding["manifest_path"]), name)


def pin_contents(binding, independent_digest):
    if not SHA_PATTERN.fullmatch(independent_digest or ""):
        fail("Independent binding SHA-256 is required")
    if independent_digest != binding["binding_sha256"]:
        fail("Independent binding SHA-256 does not match the binding")
    return {"version": 1, "session": binding["session"], "batch": binding["batch"],
            "manifest_path": binding["manifest_path"], "manifest_sha256": binding["manifest_sha256"],
            "binding_sha256": independent_digest}


def save_pin(args):
    """Save an independently reviewed digest; never derive approval from a binding."""
    with operation_lock():
        binding_path, binding = resolve_binding(args.session, args.batch)
        record = pin_contents(binding, args.binding_sha256.lower())
        parsed, dirs, dirs_sha = load_manifest(binding["manifest_path"], binding["manifest_sha256"],
                                               binding["directories_sha256"])
        if dirs != binding["directories_path"] or dirs_sha != binding["directories_sha256"]:
            fail("Directory evidence changed")
        if binding["legacy_script"]:
            script, digest, gate = legacy_gate(binding["manifest_path"], binding["manifest_sha256"])
            if (script, digest, gate) != (binding["legacy_script"], binding["legacy_script_sha256"],
                                         binding["legacy_receipt"]):
                fail("Legacy receipt gate changed")
        if exists_checked(str(receipt_path(binding_path))) or (
                binding["legacy_receipt"] and exists_checked(binding["legacy_receipt"])):
            fail("Receipt exists; no new confirmation record will be created")
        target = pin_filename(binding)
        all_roots = list(parsed["roots"])
        for _, existing in list_bindings():
            all_roots.extend(existing["candidate_roots"])
        if any(under(target, root) or key(target) == key(root) for root in all_roots):
            fail("Confirmation record must be outside all candidate roots")
        guard = Guard()
        try:
            guard.directory(ntpath.dirname(target))
            fd = os.open(extended(target), os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_BINARY, 0o600)
            with os.fdopen(fd, "wb") as stream:
                stream.write(canonical(record) + b"\n")
                stream.flush()
                os.fsync(stream.fileno())
        finally:
            guard.close()
        print("独立确认记录已保存:", target)
        return 0


def read_pin(binding, *, list_directories=False):
    data = (read_control(pin_filename(binding), list_directories=True) if list_directories
            else read_control(pin_filename(binding)))
    try:
        record = json.loads(data.decode("utf-8"))
    except (ValueError, UnicodeError):
        fail("独立确认记录无效")
    if record != pin_contents(binding, record.get("binding_sha256") if isinstance(record, dict) else ""):
        fail("独立确认记录与批次不符")
    return record["binding_sha256"]


def receipt_exists(binding_path, binding):
    return (exists_checked(str(receipt_path(binding_path))) or
            bool(binding["legacy_receipt"] and exists_checked(binding["legacy_receipt"])))


def selection_exists(path):
    """Observe one control path only after validating its local directory chain."""
    valid_path(path)
    guard = Guard(list_directories=True)
    try:
        guard.directory(ntpath.dirname(path))
        return exists_checked(path)
    finally:
        guard.close()



def classify_supplement_status(path, binding, file_status, directory_status, file_pin,
                               plan_status, plan_digest, directory_plans, pin_cache, control, receipt_lease):
    result = supplement_adapter().unavailable_status(control, file_status, directory_status)
    result["plan_sha256"] = None
    if not SUPPLEMENT_WORKFLOW_READY:
        return result
    try:
        core, flow, _ = directory_services()
        identity = flow.batch_identity(binding).casefold()
        v1 = dict((directory_plans or {}).get(identity, {"plan": [], "recovery": []}))
        v1["pin"] = directory_pin_inventory(binding, {} if pin_cache is None else pin_cache)
        observed = supplement_status_service().summarize(core, path, binding, file_status, directory_status,
            plan_status, plan_digest, v1, control, receipt_lease=receipt_lease)
        states = ("none", "future", "residual", "blocked", "receipted")
        receipts = ("none", "pending", "recorded", "unknown", "incomplete")
        fields = ("root_count", "empty_count", "file_ancestor_count", "intermediate_count")
        valid = (isinstance(observed, dict) and observed.get("supplement_status") in states and
                 observed.get("receipt_state") in receipts and isinstance(observed.get("fingerprint"), str) and
                 SHA_PATTERN.fullmatch(observed["fingerprint"]) is not None and
                 all(type(observed.get(field)) is int and observed[field] >= 0 for field in fields))
        if valid:
            kind, total = observed["supplement_status"], sum(observed[field] for field in fields)
            if kind in ("future", "residual"):
                valid = (total > 0 and file_pin == "valid" and
                         isinstance(observed.get("plan_sha256"), str) and
                         SHA_PATTERN.fullmatch(observed["plan_sha256"]) is not None and
                         ((kind == "future" and file_status == directory_status == "absent") or
                          (kind == "residual" and file_status == "present" and observed["receipt_state"] == "recorded")))
            else:
                valid = total == 0
        if valid:
            result.update(observed)
        else:
            result.update(supplement_status="blocked", receipt_state="unknown", plan_sha256=None)
    except (OSError, RuntimeError, ValueError, UnicodeError, TypeError, KeyError, AttributeError):
        result.update(supplement_status="blocked", receipt_state="unknown", plan_sha256=None)
    return result


def selection_summary(path, binding, directory_receipts, directory_plans=None, pin_cache=None, supplement_control=None, receipt_lease=None):
    """Return bounded metadata; these observations do not approve a batch."""
    count, size = binding["count"], binding["logical_bytes"]
    if (type(count) is not int or not 0 < count <= 50000 or type(size) is not int
            or not 0 <= size <= (1 << 63) - 1
            or not SHA_PATTERN.fullmatch(binding["binding_sha256"])):
        fail("Invalid batch metadata")
    try:
        valid_path(binding["manifest_path"])
        valid_path(pin_filename(binding))
        read_pin(binding, list_directories=True)
        pin_status = "valid"
    except FileNotFoundError:
        pin_status = "missing"
    except (OSError, RuntimeError, ValueError, UnicodeError, TypeError, KeyError):
        pin_status = "invalid"
    try:
        local = selection_exists(str(receipt_path(path)))
        legacy = binding["legacy_receipt"]
        old = selection_exists(legacy) if legacy else False
        file_status = "present" if local or old else "absent"
    except (OSError, RuntimeError, ValueError, UnicodeError, TypeError, KeyError):
        file_status = "unknown"
    _, flow, _ = directory_services()
    directory_status = ("present" if flow.batch_identity(binding).casefold() in directory_receipts
                        else "absent")
    plan_status, directory_count, plan_digest = directory_plan_selection(
        binding, pin_status, file_status, directory_status, directory_plans or {}, pin_cache)
    supplement = classify_supplement_status(path, binding, file_status, directory_status, pin_status,
                                            plan_status, plan_digest, directory_plans, pin_cache,
                                            supplement_control or {}, receipt_lease)
    hint = batch_project_hint(binding)
    if hint not in ("mini-game", "go-tool", "education_project"):
        hint = "未标注"
    identity = {"domain": "go-tool-manual-cleanup-selection-v1", "binding_file": path.name,
                "binding_sha256": binding["binding_sha256"], "pin_status": pin_status,
                "file_receipt_status": file_status, "directory_receipt_status": directory_status,
                "directory_plan_status": plan_status, "directory_count": directory_count,
                "directory_plan_sha256": plan_digest,
                "supplement_status": supplement["supplement_status"],
                "supplement_fingerprint": supplement["fingerprint"],
                "supplement_plan_sha256": supplement["plan_sha256"],
                "supplement_counts": [supplement[name] for name in
                                      ("root_count", "empty_count", "file_ancestor_count", "intermediate_count")],
                "receipt_state": supplement["receipt_state"]}
    result = {"selection_id": hashlib.sha256(canonical(identity)).hexdigest(),
              "project_hint": hint, "session": binding["session"], "batch": binding["batch"],
              "item_count": count, "logical_bytes": size, "pin_status": pin_status,
              "file_receipt_status": file_status, "directory_receipt_status": directory_status,
              "directory_plan_status": plan_status, "directory_count": directory_count,
              "supplement_status": supplement["supplement_status"],
              "empty_count": supplement["empty_count"], "root_count": supplement["root_count"],
              "intermediate_count": supplement["intermediate_count"],
              "file_ancestor_count": supplement["file_ancestor_count"],
              "receipt_state": supplement["receipt_state"]}
    reason = supplement.get("retain_reason")
    if isinstance(reason, str) and 0 < len(reason) <= 128 and not any(ord(ch) < 32 or ord(ch) == 127 for ch in reason):
        result["retain_reason"] = reason
    elif (supplement["supplement_status"] == "none" and supplement["receipt_state"] == "recorded"
          and file_status == "present"):
        roots = binding.get("candidate_roots")
        if (isinstance(roots, list) and roots and all(isinstance(root, str) for root in roots)
                and len({key(root) for root in roots}) == len(roots)):
            result["retain_reason"] = f"原 v1 不含候选根；无已签署补充范围，保留 {len(roots)} 个根"
    elif supplement["supplement_status"] == "blocked":
        result["retain_reason"] = "补充控制状态待核验"
    elif supplement["supplement_status"] == "receipted":
        result["retain_reason"] = "已有补充回执，仅允许核验"
    return result


def _selection_records_impl(receipt_lease=None):
    """Enumerate only this repository's guarded control directory, without retaining bindings."""
    guard = Guard(list_directories=True)
    try:
        guard.directory(str(VERIFY))
        names, receipts, plans, pin_cache, plan_count = [], set(), {}, {}, 0
        supplement_pin_cache = {}
        supplement_names, supplement_unknown, supplement_root_state = supplement_control_names()
        with os.scandir(str(VERIFY)) as entries:
            for entry in entries:
                name = entry.name
                if re.fullmatch(r"manual-cleanup-.*\.json", name, re.IGNORECASE):
                    if is_pin_filename(name):
                        continue
                    if not re.fullmatch(r"manual-cleanup-[0-9a-f]{64}\.json", name, re.IGNORECASE):
                        fail("Invalid binding filename")
                    names.append(name)
                    if len(names) > 10000:
                        fail("Too many batches")
                match = re.fullmatch(r"directory-receipt-([0-9a-f]{64})-.*\.jsonl", name, re.IGNORECASE)
                if match:
                    receipts.add(match.group(1).casefold())
                    if len(receipts) > 10000:
                        fail("Too many directory receipt identities")
                match = re.fullmatch(r"directory-(plan|recovery)-([0-9a-f]{64})-(.*)\.json", name, re.IGNORECASE)
                if match:
                    record = plans.setdefault(match.group(2).casefold(), {"plan": [], "recovery": []})
                    record[match.group(1).casefold()].append(match.group(3).casefold())
                    plan_count += 1
                    if plan_count > 20000:
                        fail("Too many directory controls")
        indexed_supplements = supplement_adapter().index_control_names(supplement_names)
        for name in sorted(names, key=str.casefold):
            path = VERIFY / name
            binding = load_binding(path, list_directories=True)
            _, flow, _ = directory_services()
            identity = flow.batch_identity(binding).casefold()
            control = supplement_binding_control(binding, indexed_supplements, supplement_unknown,
                                                  supplement_root_state, supplement_pin_cache)
            yield path, binding, selection_summary(path, binding, receipts, plans, pin_cache, control, receipt_lease)
    finally:
        guard.close()



def selection_records():
    if not SUPPLEMENT_WORKFLOW_READY:
        if operation_lock_held():
            yield from _selection_records_impl()
        else:
            with operation_lock():
                yield from _selection_records_impl()
        return
    core, _, _ = directory_services()
    status = supplement_status_service()
    with status.receipt_read_lease(core, borrow_held=operation_lock_held()) as lease:
        if lease is None:
            fail("Another manual-cleanup operation is active")
        yield from _selection_records_impl(lease)


def selection_list():
    summaries, ids = [], set()
    for _, _, item in selection_records():
        if item["selection_id"] in ids:
            fail("Ambiguous batch selection")
        ids.add(item["selection_id"])
        summaries.append(item)
    return summaries


def select_exact(selection_id):
    if not isinstance(selection_id, str) or not SHA_PATTERN.fullmatch(selection_id):
        fail("Invalid batch selection")
    selected = None
    for path, binding, summary in selection_records():
        if summary["selection_id"] != selection_id:
            continue
        if selected is not None:
            fail("Batch selection missing or ambiguous")
        selected = ((path, binding), summary)
    if selected is None:
        fail("Batch selection missing or ambiguous")
    pair, summary = selected
    if (summary["pin_status"] in ("invalid", "unknown") or
            "unknown" in (summary["file_receipt_status"], summary["directory_receipt_status"])):
        fail("Batch status is unavailable")
    if (summary["pin_status"] == "missing" and summary["file_receipt_status"] == "absent"
            and summary["directory_receipt_status"] == "absent"):
        fail("Batch requires an independent pin")
    return pair, summary


def check_selection(selection_id, path, binding):
    (current_path, current), _ = select_exact(selection_id)
    if current_path != path or current != binding:
        fail("Selected batch changed")


def batch_project_hint(binding):
    roots = binding["candidate_roots"]
    parts = [part for root in roots for part in root.split("\\")]
    for project in ("mini-game", "go-tool", "education_project"):
        if any(part.casefold() == project or part.casefold().startswith(project + "-archive")
               for part in parts):
            return project
    matches = [part for part in parts if part.casefold().endswith("-archive") or
               "-archive-" in part.casefold()]
    return matches[0] if matches else "未标注"


def format_size(size):
    unit = "GiB" if size >= 1024 ** 3 else "MiB"
    divisor = 1024 ** 3 if unit == "GiB" else 1024 ** 2
    return f"{size / divisor:.2f} {unit}"


def batch_summary(index, binding_path, binding, ambiguous=False):
    import datetime
    modified = os.stat(binding_path, follow_symlinks=False)
    stamp = datetime.datetime.fromtimestamp(modified.st_ctime).strftime("%Y-%m-%d %H:%M")
    if receipt_exists(binding_path, binding):
        status = "有回执：可核验或按计划回收目录"
    else:
        try:
            read_pin(binding)
            status = "待预演"
        except FileNotFoundError:
            status = "缺独立确认：仅预演"
        except (OSError, RuntimeError, ValueError, UnicodeError):
            status = "确认记录异常：仅预演"
    session_note = " | 会话: " + binding["session"] if ambiguous else ""
    print(f"[{index}] {binding['batch']}{session_note} | 项目线索: {batch_project_hint(binding)} | "
          f"绑定文件创建时间: {stamp} | {binding['count']} 项 / "
          f"{format_size(binding['logical_bytes'])} | {status}")


def list_batches():
    found = list_bindings()
    if not found:
        print("没有已关联的批次。")
    counts = collections.Counter(binding["batch"].casefold() for _, binding in found)
    for number, (path, binding) in enumerate(found, 1):
        batch_summary(number, path, binding, counts[binding["batch"].casefold()] > 1)
    return found


def manual_review_details(binding, parsed, combined=False):
    print("批次:", binding["batch"], "绑定:", binding["binding_sha256"][:12])
    print("清单:", binding["manifest_path"])
    print("候选:", binding["count"], "项；逻辑字节:", binding["logical_bytes"])
    print("保留文件:", len(binding["keeper_paths"]),
          "；无保留件的候选:", binding["without_keeper_count"])
    for root in binding["candidate_roots"][:8]:
        print("范围:", root)
    if len(binding["candidate_roots"]) > 8:
        print("其他范围:", len(binding["candidate_roots"]) - 8)
    descriptions = sorted({(item["purpose"], item["rebuild_basis"], item["loss_description"])
                           for item in parsed["rows"]})
    if (len(descriptions) > 50 or any(len(text) > 512 or
            any(ord(ch) < 32 or ord(ch) == 127 for ch in text)
            for row in descriptions for text in row)):
        fail("用途、再生依据或损失说明无法安全展示，请先审阅清单并拆分批次")
    for purpose, basis, loss in descriptions:
        print("用途:", purpose)
        if basis:
            print("再生依据:", basis)
        if loss:
            print("损失说明:", loss)
    if parsed["schema"] == "legacy-v1":
        print("可按历史映射利用保留件恢复；原位置快照并不完整，恢复前须核对冲突和元数据。")
    if combined:
        print("永久删除所选文件及签署的空子目录，不进入回收站；保留候选根、保留件和记录。")
    else:
        print("永久删除所选文件，不进入回收站；保留目录、保留件和记录。")


_DIRECTORY_SERVICES = None


def directory_services():
    global _DIRECTORY_SERVICES
    if _DIRECTORY_SERVICES is None:
        import importlib.util
        import types
        modules = []
        for filename, name in (("manual_cleanup_flow.py", "manual_cleanup_flow"),
                               ("manual_cleanup_directories.py", "manual_cleanup_directories")):
            spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(filename))
            if spec is None or spec.loader is None:
                fail("Directory support module is unavailable")
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            modules.append(module)
        modules[1].configure(globals())
        _DIRECTORY_SERVICES = (types.SimpleNamespace(**globals()), *modules)
    return _DIRECTORY_SERVICES



def ensure_no_supplement_controls(binding):
    """Prevent old disposition paths from omitting a supplement control record."""
    _, flow, _ = directory_services()
    identity = flow.batch_identity(binding).casefold()
    guard = Guard(list_directories=True)
    try:
        state = observe_supplement_root(guard)
    finally:
        guard.close()
    if state[0] == "present":
        for kind in ("plan", "recovery", "receipt"):
            if control_pattern_exists(str(SUPPLEMENT_ROOT), "directory-supplement-" + kind + "-" + identity + "-*"):
                fail("Supplement controls require the supplement workflow; refresh the selection")
    parent = ntpath.dirname(binding["manifest_path"])
    if control_pattern_exists(parent, "directory-supplement-pin-" + identity + "-*"):
        fail("Supplement controls require the supplement workflow; refresh the selection")


def manual_once(selection_id=None):
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        fail("手动模式必须使用交互式终端")
    summary = None
    if selection_id is None:
        batches = list_batches()
        if not batches:
            return 0
        choice = input("选择批次编号，或输入 0 退出: ").strip()
        if choice == "0" or choice == "":
            print("已取消。")
            return 0
        if not choice.isascii() or not choice.isdecimal() or not 1 <= int(choice) <= len(batches):
            fail("无效编号；未删除任何文件")
        selected_path, selected = batches[int(choice) - 1]
    else:
        (selected_path, selected), summary = select_exact(selection_id)
        print("已选会话:", summary["session"], "批次:", summary["batch"])
        print("项目线索:", summary["project_hint"], "项数:", summary["item_count"],
              "逻辑字节:", summary["logical_bytes"])
        print("独立确认:", summary["pin_status"], "文件回执:", summary["file_receipt_status"],
              "目录回执:", summary["directory_receipt_status"])
    core, flow, platform = directory_services()
    if summary is None:
        names, unknown, state = supplement_control_names()
        control = supplement_binding_control(selected, supplement_adapter().index_control_names(names),
                                             unknown, state, {})
        supplement_status = supplement_adapter().unavailable_status(control, "absent", "absent")["supplement_status"]
    else:
        supplement_status = summary.get("supplement_status", "none")
    if supplement_status == "receipted":
        choice = input("已有补充回执，仅允许核验。输入 1 核验，其他输入退出: ").strip()
        if choice != "1":
            return 0
        if selection_id is not None:
            check_selection(selection_id, selected_path, selected)
        names, unknown, _ = supplement_control_names()
        if unknown:
            fail("Supplement receipt status is unavailable")
        identity = flow.batch_identity(selected).casefold()
        receipts = supplement_adapter().index_control_names(names).get(identity, {}).get("receipt", [])
        if len(receipts) != 1 or not SHA_PATTERN.fullmatch(receipts[0]):
            fail("Supplement receipt is missing or ambiguous")
        supplement_bound_command("verify", selected["session"], selected["batch"], receipts[0])
        return 2
    if supplement_status in ("blocked", "future"):
        print("补充控制待核验或需从勾选入口处理；未执行。")
        return 1
    has_receipt = (summary["file_receipt_status"] == "present" if summary is not None
                   else receipt_exists(selected_path, selected))
    fixed_verify = summary is not None and (summary["file_receipt_status"] == "present" or
                                             summary["directory_receipt_status"] == "present")
    if fixed_verify:
        action = input("已有回执，仅核验此批次。输入 1 核验，其他输入退出: ").strip()
    elif has_receipt:
        action = input("[1] 核验文件及目录  [2] 单独目录回收  [0] 退出: ").strip()
    else:
        action = input("[1] 仅文件  [2] 文件和本批产生的空子目录  [0] 退出: ").strip()
    if action in ("", "0"):
        print("已取消。")
        return 0
    if action == "2":
        if fixed_verify:
            fail("已有回执的固定选择仅允许核验")
        supplement_fingerprint = capture_no_supplement(selected)
        def check_directory_selection():
            require_direct_disposition_absent()
            if selection_id is not None:
                check_selection(selection_id, selected_path, selected)
            require_same_supplement(selected, supplement_fingerprint)
        check_directory_selection()
        return flow.manual_directories(core, platform, selected["session"], selected["batch"],
                                       selected_path, selected, has_receipt,
                                       selection_check=check_directory_selection)
    if action != "1":
        fail("无效操作编号")
    with operation_lock():
        if selection_id is not None:
            check_selection(selection_id, selected_path, selected)
        path, binding = resolve_binding(selected["session"], selected["batch"])
        if path != selected_path or binding != selected or receipt_exists(path, binding) != has_receipt:
            fail("选择后的批次关联或文件回执状态发生变化")
        parsed, dirs, dirs_sha = load_manifest(binding["manifest_path"], binding["manifest_sha256"],
                                               binding["directories_sha256"])
        if (parsed["schema"] != binding["schema"] or len(parsed["rows"]) != binding["count"]
                or dirs != binding["directories_path"] or dirs_sha != binding["directories_sha256"]):
            fail("清单关联发生变化")
        if binding["legacy_script"]:
            legacy = legacy_gate(binding["manifest_path"], binding["manifest_sha256"])
            if legacy != (binding["legacy_script"], binding["legacy_script_sha256"],
                          binding["legacy_receipt"]):
                fail("旧版回执门禁发生变化")
        if fixed_verify or receipt_exists(path, binding):
            if flow.any_directory_receipt(core, binding):
                return 2 if flow.verify_directory_result(core, platform, path, binding, parsed) == 0 else 1
            guard = Guard()
            try:
                observed, missing = snapshot(parsed, guard, partial=True)
                compare_snapshot(binding["snapshot"], observed, missing)
                print("批次已有回执，只进行事后核验。")
                return 2 if inspect_receipts(path, binding, parsed, missing) else 1
            finally:
                guard.close()
        require_direct_disposition_absent()
        supplement_fingerprint = capture_no_supplement(binding)
        guard = Guard()
        try:
            observed, missing = snapshot(parsed, guard)
            compare_snapshot(binding["snapshot"], observed, missing)
            print("只读预演通过。")
            manual_review_details(binding, parsed)
        finally:
            guard.close()
        try:
            pin = read_pin(binding)
        except FileNotFoundError:
            print("缺少独立确认记录；仅完成预演，不能执行。")
            return 1
        if pin != binding["binding_sha256"]:
            fail("独立确认摘要不匹配")
        phrase = "DELETE " + str(binding["count"]) + " FILES PERMANENTLY"
        if input("如确认永久删除，请逐字输入 " + phrase + "；其他输入取消: ") != phrase:
            print("已取消，未删除任何文件。")
            return 0
        if selection_id is not None:
            check_selection(selection_id, selected_path, selected)
        if load_binding(path) != selected:
            fail("确认后批次关联已变化")
        current, current_dirs, current_dirs_sha = load_manifest(
            binding["manifest_path"], binding["manifest_sha256"], binding["directories_sha256"])
        if (current != parsed or current_dirs != dirs or current_dirs_sha != dirs_sha):
            fail("确认后清单或目录证据已变化")
        if binding["legacy_script"] and legacy_gate(
                binding["manifest_path"], binding["manifest_sha256"]) != (
                binding["legacy_script"], binding["legacy_script_sha256"], binding["legacy_receipt"]):
            fail("确认后旧版回执门禁已变化")
        if receipt_exists(path, binding) or read_pin(binding) != pin:
            fail("确认后回执或独立确认记录已变化")
        require_direct_disposition_absent()
        require_same_supplement(binding, supplement_fingerprint)
        guard = Guard()
        try:
            observed, missing = snapshot(parsed, guard, for_delete=True)
            compare_snapshot(binding["snapshot"], observed, missing)
            if selection_id is not None:
                check_selection(selection_id, selected_path, selected)
            execute(path, binding, parsed, guard, confirmed=True)
        finally:
            guard.close()
        guard = Guard()
        try:
            observed, missing = snapshot(parsed, guard, partial=True)
            compare_snapshot(binding["snapshot"], observed, missing)
            print("删除后自动核验:")
            return 2 if inspect_receipts(path, binding, parsed, missing) else 1
        finally:
            guard.close()




def multi_control_inventory():
    """Take one guarded receipt and plan inventory for the whole selection."""
    guard = Guard(list_directories=True)
    try:
        guard.directory(str(VERIFY))
        receipts, plans, plan_count = set(), {}, 0
        with os.scandir(str(VERIFY)) as entries:
            for entry in entries:
                match = re.fullmatch(r"directory-receipt-([0-9a-f]{64})-.*\.jsonl",
                                     entry.name, re.IGNORECASE)
                if match:
                    receipts.add(match.group(1).casefold())
                    if len(receipts) > 10000:
                        fail("Too many directory receipt identities")
                match = re.fullmatch(r"directory-(plan|recovery)-([0-9a-f]{64})-(.*)\.json",
                                     entry.name, re.IGNORECASE)
                if match:
                    record = plans.setdefault(match.group(2).casefold(), {"plan": [], "recovery": []})
                    record[match.group(1).casefold()].append(match.group(3).casefold())
                    plan_count += 1
                    if plan_count > 20000:
                        fail("Too many directory controls")
        return receipts, plans
    finally:
        guard.close()


def control_pattern_exists(directory, pattern):
    """Query a precise control-file prefix without enumerating the registry."""
    class FindData(ctypes.Structure):
        _fields_ = [("attributes", wintypes.DWORD), ("created", FILETIME),
                    ("accessed", FILETIME), ("written", FILETIME),
                    ("size_high", wintypes.DWORD), ("size_low", wintypes.DWORD),
                    ("reserved0", wintypes.DWORD), ("reserved1", wintypes.DWORD),
                    ("name", wintypes.WCHAR * 260), ("short_name", wintypes.WCHAR * 14)]
    guard = Guard(list_directories=True)
    try:
        guard.directory(directory)
        K.FindFirstFileW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(FindData)]
        K.FindFirstFileW.restype = wintypes.HANDLE
        K.FindClose.argtypes = [wintypes.HANDLE]
        K.FindClose.restype = wintypes.BOOL
        data = FindData()
        ctypes.set_last_error(0)
        handle = K.FindFirstFileW(extended(ntpath.join(directory, pattern)), ctypes.byref(data))
        if handle == INVALID:
            error = ctypes.get_last_error()
            if error in (2, 18):
                return False
            raise ctypes.WinError(error)
        if not handle:
            fail("Control-file query failed")
        if not K.FindClose(handle):
            raise ctypes.WinError(ctypes.get_last_error())
        return True
    finally:
        guard.close()



def control_pattern_names(directory, pattern):
    """Enumerate a targeted control prefix through the Windows file query."""
    class FindData(ctypes.Structure):
        _fields_ = [("attributes", wintypes.DWORD), ("created", FILETIME),
                    ("accessed", FILETIME), ("written", FILETIME),
                    ("size_high", wintypes.DWORD), ("size_low", wintypes.DWORD),
                    ("reserved0", wintypes.DWORD), ("reserved1", wintypes.DWORD),
                    ("name", wintypes.WCHAR * 260), ("short_name", wintypes.WCHAR * 14)]
    guard = Guard(list_directories=True)
    try:
        guard.directory(directory)
        K.FindFirstFileW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(FindData)]
        K.FindFirstFileW.restype = wintypes.HANDLE
        K.FindNextFileW.argtypes = [wintypes.HANDLE, ctypes.POINTER(FindData)]
        K.FindNextFileW.restype = wintypes.BOOL
        K.FindClose.argtypes = [wintypes.HANDLE]
        K.FindClose.restype = wintypes.BOOL
        data = FindData()
        ctypes.set_last_error(0)
        handle = K.FindFirstFileW(extended(ntpath.join(directory, pattern)), ctypes.byref(data))
        if handle == INVALID:
            error = ctypes.get_last_error()
            if error in (2, 18):
                return set()
            raise ctypes.WinError(error)
        if not handle:
            fail("Control-file enumeration failed")
        try:
            names = set()
            while True:
                name = data.name.casefold()
                if name in names:
                    fail("Ambiguous control filenames")
                names.add(name)
                if len(names) > 10000:
                    fail("Too many matching control files")
                if not K.FindNextFileW(handle, ctypes.byref(data)):
                    error = ctypes.get_last_error()
                    if error != 18:
                        raise ctypes.WinError(error)
                    break
            return names
        finally:
            if not K.FindClose(handle):
                raise ctypes.WinError(ctypes.get_last_error())
    finally:
        guard.close()


def multi_refresh_plan_names(binding, digest):
    _, flow, _ = directory_services()
    identity = flow.batch_identity(binding).casefold()
    wanted = set() if digest is None else {digest}
    for directory, kind in ((str(VERIFY), "plan"), (str(VERIFY), "recovery"),
                            (ntpath.dirname(binding["manifest_path"]), "pin")):
        prefix = "directory-" + kind + "-" + identity + "-"
        names = control_pattern_names(directory, prefix + "*.json")
        expected = {prefix + value + ".json" for value in wanted}
        if names != expected:
            fail("Directory control names changed; refresh the selection")


def multi_directory_receipt_exists(binding):
    _, flow, _ = directory_services()
    return control_pattern_exists(str(VERIFY),
        "directory-receipt-" + flow.batch_identity(binding) + "-*.jsonl")


def directory_pin_inventory(binding, cache):
    """Read pin names once per protected control directory and inventory."""
    parent = ntpath.dirname(binding["manifest_path"])
    parent_key = key(parent)
    if parent_key not in cache:
        found = collections.defaultdict(list)
        guard = Guard(list_directories=True)
        try:
            guard.directory(parent)
            with os.scandir(extended(parent)) as entries:
                for entry in entries:
                    match = re.fullmatch(r"directory-pin-([0-9a-f]{64})-(.*)\.json", entry.name, re.IGNORECASE)
                    if match:
                        found[match.group(1).casefold()].append(match.group(2).casefold())
        finally:
            guard.close()
        cache[parent_key] = found
    _, flow, _ = directory_services()
    return cache[parent_key].get(flow.batch_identity(binding).casefold(), [])


def directory_plan_selection(binding, pin_status, file_status, directory_status, plans, pin_cache=None):
    """Classify control records without reading or scanning candidate trees."""
    if file_status != "absent" or directory_status != "absent":
        return "none", 0, None
    core, flow, _ = directory_services()
    identity = flow.batch_identity(binding).casefold()
    record = plans.get(identity, {"plan": [], "recovery": []})
    candidates, recoveries = record["plan"], record["recovery"]
    try:
        pins = directory_pin_inventory(binding, {} if pin_cache is None else pin_cache)
        if not candidates and not recoveries and not pins:
            return "none", 0, None
        if (len(candidates) != 1 or len(recoveries) != 1 or len(pins) != 1 or
                candidates != recoveries or candidates != pins or
                not SHA_PATTERN.fullmatch(candidates[0])):
            return "blocked", 0, None
        digest = candidates[0]
        if pin_status != "valid" or read_pin(binding) != binding["binding_sha256"]:
            return "blocked", 0, None
        plan, _ = flow.load_exact_plan(core, binding, digest)
        flow.read_directory_pin(core, binding, digest)
        pp = plan["platform_plan"]
        if (not isinstance(pp, dict) or pp.get("version") != 1 or
                pp.get("binding_sha256") != binding["binding_sha256"] or
                not isinstance(pp.get("items"), list)):
            return "blocked", 0, None
        count = len(pp["items"])
        if any(not isinstance(item, dict) or not isinstance(item.get("path"), str) or
               not isinstance(item.get("root"), str) or not isinstance(item.get("metadata"), dict) or
               not isinstance(item.get("ancestor_ids"), dict) for item in pp["items"]):
            return "blocked", 0, None
        if (pp.get("mode") != "future" or plan["file_receipt_sha256"] is not None or
                pp.get("requires_completed_file_receipt") is not True or count < 1):
            return "blocked", 0, None
        return "ready", count, digest
    except (OSError, RuntimeError, ValueError, UnicodeError, TypeError, KeyError, AttributeError):
        return "blocked", 0, None


def multi_check_state(selection_id, path, expected_digest, receipts, plans, pin_cache):
    binding = load_binding(path, list_directories=True)
    indexed, unknown, root_state, supplement_pins = pin_cache[("supplement",)]
    control = supplement_binding_control(binding, indexed, unknown, root_state, supplement_pins)
    summary = selection_summary(path, binding, receipts, plans, pin_cache, control)
    if (binding["binding_sha256"] != expected_digest or
            summary["selection_id"] != selection_id or
            summary["pin_status"] != "valid" or
            summary["file_receipt_status"] != "absent" or
            summary["directory_receipt_status"] != "absent" or
            summary["directory_plan_status"] == "blocked"):
        fail("Multi-batch selection, pin, or receipt changed")
    parsed, dirs, dirs_sha = load_manifest(binding["manifest_path"], binding["manifest_sha256"],
                                           binding["directories_sha256"])
    if (parsed["schema"] != binding["schema"] or len(parsed["rows"]) != binding["count"] or
            sum(row["size"] for row in parsed["rows"]) != binding["logical_bytes"] or
            dirs != binding["directories_path"] or dirs_sha != binding["directories_sha256"]):
        fail("Multi-batch manifest association changed")
    if binding["legacy_script"] and legacy_gate(
            binding["manifest_path"], binding["manifest_sha256"]) != (
            binding["legacy_script"], binding["legacy_script_sha256"], binding["legacy_receipt"]):
        fail("Legacy receipt gate changed")
    if read_pin(binding) != expected_digest or receipt_exists(path, binding):
        fail("Multi-batch pin or file receipt changed")
    verify_supplement_identities(binding, control)
    ensure_no_supplement_controls(binding)
    return binding, parsed


def multi_controls(path, binding):
    values = [str(path), str(receipt_path(path)), str(pin_filename(binding)),
              binding["manifest_path"], binding["directories_path"],
              binding["legacy_script"], binding["legacy_receipt"]]
    return {key(value) for value in values if value}



def multi_directory_pin_family(binding):
    _, flow, _ = directory_services()
    return (key(ntpath.dirname(binding["manifest_path"])),
            "directory-pin-" + flow.batch_identity(binding).casefold() + "-")


def multi_intersects_pin_families(paths, families):
    for path in paths:
        name = ntpath.basename(path).casefold()
        if name.startswith("directory-pin-"):
            parent = key(ntpath.dirname(path))
            if any(parent == directory and name.startswith(prefix) for directory, prefix in families):
                return True
    return False


def multi_identity_sets(binding):
    snap = binding["snapshot"]
    candidates = set(binding["candidate_paths"])
    keepers = set(binding["keeper_paths"])
    files = snap["files"]
    if not candidates.issubset(files) or not keepers.issubset(files):
        fail("Binding file identities are incomplete")
    candidate_ids = {tuple(files[path][:2]) for path in candidates}
    keeper_ids = {tuple(files[path][:2]) for path in keepers}
    directories = snap["directories"]
    root_keys = {key(root) for root in binding["candidate_roots"]}
    if not root_keys.issubset(directories):
        fail("Binding root identities are incomplete")
    root_ids = {tuple(directories[root][:2]) for root in root_keys}
    directory_ids = {tuple(value[:2]) for value in directories.values()}
    if len(candidate_ids) != len(candidates):
        fail("Duplicate candidate file identity")
    return candidates, keepers, candidate_ids, keeper_ids, root_ids, directory_ids



def multi_protected_index(*, _records=None):
    """Build one equivalent protected-path index without retaining binding objects."""
    shared = {str(VERIFY)}
    roots = collections.Counter()
    pin_cache = {}
    _, flow, _ = directory_services()
    records = ((path, binding) for path, binding, _ in selection_records()) if _records is None else _records
    for path, binding in records:
        normalized = {key(root) for root in binding["candidate_roots"]}
        roots.update(normalized)
        for candidate in binding["candidate_paths"]:
            parent = ntpath.dirname(key(candidate))
            while parent not in normalized:
                next_parent = ntpath.dirname(parent)
                if next_parent == parent:
                    fail("Registered candidate is outside its protected roots")
                parent = next_parent
        shared.update(binding["keeper_paths"])
        shared.update(multi_controls(path, binding))
        parent = ntpath.dirname(binding["manifest_path"])
        identity = flow.batch_identity(binding).casefold()
        for digest in directory_pin_inventory(binding, pin_cache):
            shared.add(ntpath.join(parent, "directory-pin-" + identity + "-" + digest + ".json"))
    return shared, roots




def physical_binding_names():
    """Read only binding filenames, rejecting ambiguous registry entries."""
    guard = Guard(list_directories=True)
    try:
        guard.directory(str(VERIFY))
        names = set()
        with os.scandir(str(VERIFY)) as entries:
            for entry in entries:
                name = entry.name
                if not re.fullmatch(r"manual-cleanup-.*\.json", name, re.IGNORECASE) or is_pin_filename(name):
                    continue
                if not re.fullmatch(r"manual-cleanup-[0-9a-f]{64}\.json", name, re.IGNORECASE):
                    fail("Invalid registered binding filename")
                normalized = name.casefold()
                if normalized in names:
                    fail("Ambiguous registered binding filename")
                names.add(normalized)
                if len(names) > 10000:
                    fail("Too many registered bindings")
        return frozenset(names)
    finally:
        guard.close()



def identity_registry_records():
    """Load binding snapshots only; do not classify or open any receipts."""
    for name in sorted(physical_binding_names()):
        path = VERIFY / name
        yield path, load_binding(path, list_directories=True), {}


def physical_control_descriptor(path, binding):
    required = [str(path), binding["manifest_path"]]
    required.extend(binding[field] for field in ("directories_path", "legacy_script") if binding.get(field))
    return {"required": required, "optional": list(multi_controls(path, binding)),
            "pin_parent": ntpath.dirname(binding["manifest_path"])}


def physical_control_identities(descriptors):
    """Inventory exact current controls twice; open metadata only, never contents."""
    state_guard = Guard(list_directories=True)
    try:
        supplement_state = observe_supplement_root(state_guard)
    finally:
        state_guard.close()
    directories = {str(VERIFY)}
    if supplement_state[0] == "present":
        directories.add(str(SUPPLEMENT_ROOT))
    directories.update(item["pin_parent"] for item in descriptors)
    required = {key(path) for item in descriptors for path in item["required"]}
    optional = {key(path) for item in descriptors for path in item["optional"]}
    def inventory():
        paths, identities = {}, {}
        for directory in sorted(directories, key=key):
            guard = Guard(list_directories=True)
            try:
                guard.directory(directory)
                identities[key(directory)] = tuple(get_info(guard.dirs[key(directory)], True)[:2])
                with os.scandir(extended(directory)) as entries:
                    for entry in entries:
                        name = entry.name.casefold()
                        if not name.startswith(("manual-cleanup-", "directory-plan-", "directory-recovery-",
                                                "directory-receipt-", "directory-pin-", "directory-supplement-")):
                            continue
                        path = ntpath.join(directory, entry.name)
                        normalized = key(path)
                        if normalized in paths and paths[normalized] != path:
                            fail("Ambiguous control filename")
                        paths[normalized] = path
                        if len(paths) > 50000:
                            fail("Too many control files")
                if tuple(get_info(guard.dirs[key(directory)], True)[:2]) != identities[key(directory)]:
                    fail("Control directory identity changed")
            finally:
                guard.close()
        return paths, identities
    def read_identities(paths):
        result = {}
        for path in paths:
            if not exists_checked(path):
                if path in required:
                    fail("Required control file is missing")
                continue
            guard = Guard()
            try:
                guard.directory(ntpath.dirname(path))
                handle, meta = open_handle(path)
                try:
                    if get_info(handle, False) != meta:
                        fail("Control identity changed")
                    result[path] = tuple(meta[:2])
                finally:
                    K.CloseHandle(handle)
            finally:
                guard.close()
        return result
    before, directory_ids = inventory()
    paths = set(before) | required | optional
    first = read_identities(paths)
    after, after_ids = inventory()
    if before != after or directory_ids != after_ids:
        fail("Control directory changed during identity check")
    second = read_identities(paths)
    final, final_ids = inventory()
    if first != second or before != final or directory_ids != final_ids:
        fail("Control identity changed during identity check")
    state_guard = Guard(list_directories=True)
    try:
        if observe_supplement_root(state_guard) != supplement_state:
            fail("Supplement control directory changed during identity check")
    finally:
        state_guard.close()
    return set(first.values())


def supplement_protection_index(*, _records=None):
    """Build one lock-held protection set for every explicitly reviewed batch."""
    if _records is not None and not isinstance(_records, (list, tuple)):
        fail("Protection records must be a reusable complete sequence")
    shared, roots = multi_protected_index(_records=_records)
    shared.update((str(PROJECT), r"F:\code\mini-game", r"H:\code\education_project",
                   str(SUPPLEMENT_ROOT)))
    pin_cache = {}
    _, flow, _ = directory_services()
    records = ((path, binding) for path, binding, _ in selection_records()) if _records is None else _records
    for _, binding in records:
        identity = flow.batch_identity(binding).casefold()
        records_for_binding, _ = supplement_pin_inventory(binding, pin_cache)
        parent = ntpath.dirname(binding["manifest_path"])
        for digest in records_for_binding.get(identity, {}).get("pin", []):
            if not SHA_PATTERN.fullmatch(digest):
                fail("Invalid supplement pin name requires reconciliation")
            shared.add(ntpath.join(parent, "directory-supplement-pin-" + identity + "-" + digest + ".json"))
    return shared, roots


def multi_protected_paths(binding, index):
    shared, roots = index
    own = {key(root) for root in binding["candidate_roots"]}
    other_roots = {root for root, count in roots.items() if count > (1 if root in own else 0)}
    return sorted(shared | other_roots, key=key)


def multi_load_directory_plan(binding, plans, pin_cache):
    status, count, digest = directory_plan_selection(binding, "valid", "absent", "absent",
                                                     plans, pin_cache)
    if status == "blocked":
        fail("Directory plan is incomplete, invalid, or ambiguous; refresh the selection")
    if status == "none":
        return None
    core, flow, _ = directory_services()
    plan, paths = flow.load_exact_plan(core, binding, digest)
    flow.read_directory_pin(core, binding, digest)
    if len(plan["platform_plan"]["items"]) != count:
        fail("Directory plan changed")
    return digest, plan, paths


def multi_preview_directory(binding, parsed, plans, pin_cache, protection, item=None):
    choice = multi_load_directory_plan(binding, plans, pin_cache)
    count = 0 if choice is None else len(choice[1]["platform_plan"]["items"])
    digest = None if choice is None else choice[0]
    if item is not None and (item["directory_count"], item["directory_digest"]) != (count, digest):
        fail("Directory plan changed; refresh the selection")
    if choice is not None:
        _, _, platform = directory_services()
        protected = multi_protected_paths(binding, protection)
        try:
            platform.verify_plan(choice[1]["platform_plan"], binding, parsed, protected, "preview_future")
            print("目录计划 SHA-256:", choice[0])
            print("目录计划:", choice[2]["plan"], "恢复映射:", choice[2]["recovery"])
        finally:
            platform._protected_index_cached.cache_clear()
    return count, digest


def multi_preview(ids):
    selected = {}
    for path, binding, summary in selection_records():
        selection_id = summary["selection_id"]
        if selection_id in ids:
            if selection_id in selected:
                fail("Batch selection is ambiguous")
            selected[selection_id] = {"id": selection_id, "path": path,
                                      "digest": binding["binding_sha256"],
                                      "session": binding["session"], "batch": binding["batch"],
                                      "directory_count": summary["directory_count"]}
    if len(selected) != len(ids):
        fail("Batch selection missing or changed")
    items = [selected[item] for item in ids]
    with operation_lock():
        receipts, plans = multi_control_inventory()
        names, unknown, state = supplement_control_names()
        pin_cache = {("supplement",): (supplement_adapter().index_control_names(names), unknown, state, {})}
        protection = multi_protected_index() if any(item["directory_count"] for item in items) else None
        for number, item in enumerate(items, 1):
            print(f"已登记批次逐项检查 [{number}/{len(items)}] 批次: {item['batch']}，会话: {item['session']}", flush=True)
            binding, parsed = multi_check_state(item["id"], item["path"], item["digest"], receipts, plans, pin_cache)
            guard = Guard()
            try:
                observed, missing = snapshot(parsed, guard)
                compare_snapshot(binding["snapshot"], observed, missing)
            finally:
                guard.close()
            directory_count, directory_digest = multi_preview_directory(
                binding, parsed, plans, pin_cache, protection)
            item.update(session=binding["session"], batch=binding["batch"],
                        count=binding["count"], size=binding["logical_bytes"],
                        directory_count=directory_count, directory_digest=directory_digest)
            manual_review_details(binding, parsed, combined=directory_count > 0)
            print("已签署空子目录:", directory_count)
            print(f"已登记批次逐项检查 [{number}/{len(items)}] 通过: {binding['batch']}", flush=True)
        multi_recheck_registry(items)
    return items



def multi_recheck_registry(items):
    """Recheck all registered conflicts after confirmation, before disposition."""
    candidates, keepers, candidate_ids, keeper_ids = set(), set(), set(), set()
    root_ids, directory_ids, roots, controls, pin_families = set(), set(), [], set(), set()
    selected = {str(item["path"]): item for item in items}
    for item in items:
        binding = load_binding(item["path"], list_directories=True)
        if binding["binding_sha256"] != item["digest"]:
            fail("Selected binding changed after confirmation")
        c, k, ci, ki, ri, di = multi_identity_sets(binding)
        if (c & (candidates | keepers) or k & candidates or
                ci & (candidate_ids | keeper_ids) or ki & candidate_ids or
                ri & directory_ids or di & root_ids or
                any(roots_overlap(root, previous) for root in binding["candidate_roots"]
                    for previous in roots)):
            fail("Cross-batch candidate, keeper, root, or identity conflict")
        candidates.update(c); keepers.update(k)
        candidate_ids.update(ci); keeper_ids.update(ki)
        root_ids.update(ri); directory_ids.update(di)
        roots.extend(binding["candidate_roots"])
        controls.update(multi_controls(item["path"], binding))
        pin_families.add(multi_directory_pin_family(binding))
    pin_candidates = {path for path in candidates
                      if ntpath.basename(path).casefold().startswith("directory-pin-")}
    if candidates & controls or multi_intersects_pin_families(pin_candidates, pin_families):
        fail("Candidate conflicts with a control file")
    seen = set()
    for path, binding, summary in selection_records():
        path_key = str(path)
        if (candidates & multi_controls(path, binding) or
                multi_intersects_pin_families(pin_candidates, {multi_directory_pin_family(binding)})):
            fail("Candidate conflicts with another batch control file")
        if path_key in selected:
            if (path_key in seen or summary["selection_id"] != selected[path_key]["id"] or
                    binding["binding_sha256"] != selected[path_key]["digest"]):
                fail("Selected batch changed after confirmation")
            seen.add(path_key)
            continue
        if summary["selection_id"] in {item["id"] for item in items}:
            fail("Selected batch is ambiguous")
        c, k, ci, ki, ri, di = multi_identity_sets(binding)
        if (c & (candidates | keepers | controls) or k & candidates or
                multi_intersects_pin_families(c, pin_families) or
                ci & (candidate_ids | keeper_ids) or ki & candidate_ids or
                ri & directory_ids or di & root_ids or
                any(roots_overlap(root, previous) for root in binding["candidate_roots"]
                    for previous in roots)):
            fail("Selected batch conflicts with another registered batch")
    if len(seen) != len(items):
        fail("Selected batch is missing after confirmation")


def multi_report(items, verified, failed=None, attempted=False):
    print("已核验批次:", ", ".join(item["batch"] for item in items[:verified]) or "无")
    if failed is not None:
        print("失败批次:", items[failed]["batch"],
              "；可能部分执行，须人工核对回执" if attempted else "；尚未执行")
        start = failed + 1
    else:
        start = verified
    print("未执行批次:", ", ".join(item["batch"] for item in items[start:]) or "无")


def manual_multi(ids, *, _progress=None):
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        fail("手动模式必须使用交互式终端")
    require_direct_disposition_absent()
    preview_started = time.monotonic()
    try:
        with (_progress("正在预检已登记批次") if _progress is not None else contextlib.nullcontext()):
            items = multi_preview(ids)
    except (Exception, KeyboardInterrupt) as exc:
        print("预演失败:", type(exc).__name__, str(exc))
        print("已核验批次: 无；未执行批次:", len(ids), "批，未删除任何文件。")
        return 1
    print("全部预演耗时:", int(time.monotonic() - preview_started), "秒", flush=True)
    count = sum(item["count"] for item in items)
    size = sum(item["size"] for item in items)
    directory_count = sum(item["directory_count"] for item in items)
    print("会话数:", len({item["session"] for item in items}), "批次数:", len(items),
          "文件数:", count, "目录数:", directory_count,
          "预计逻辑字节:", size, "（" + format_size(size) + "）")
    print("警告：永久删除且不进入回收站；逻辑字节不代表实际释放空间。停止其他写入；失败不自动恢复。")
    if directory_count:
        print("目录恢复信息不包含 SACL，恢复后目录身份可能改变。")
        phrase = f"DELETE {len(items)} BATCHES {count} FILES AND {directory_count} DIRECTORIES PERMANENTLY"
    else:
        phrase = f"DELETE {len(items)} BATCHES {count} FILES PERMANENTLY"
    require_direct_disposition_absent()
    if input("如确认永久删除，请逐字输入 " + phrase + "；其他输入取消: ") != phrase:
        print("已取消，未删除任何文件。")
        return 0
    verified = 0
    active = None
    attempted = False
    file_verified = False
    try:
        with (_progress("确认后正在处理及核验，部分项目可能已处理", confirmed=True)
              if _progress is not None else contextlib.nullcontext()):
            with operation_lock():
                require_direct_disposition_absent()
                preflight_started = time.monotonic()
                receipts, plans = multi_control_inventory()
                names, unknown, state = supplement_control_names()
                pin_cache = {("supplement",): (supplement_adapter().index_control_names(names), unknown, state, {})}
                protection = multi_protected_index() if directory_count else None
                for number, item in enumerate(items, 1):
                    active = number - 1
                    print(f"已登记批次 [{number}/{len(items)}] 确认后预检: {item['batch']}", flush=True)
                    binding, parsed = multi_check_state(item["id"], item["path"], item["digest"], receipts, plans, pin_cache)
                    guard = Guard()
                    try:
                        observed, missing = snapshot(parsed, guard)
                        compare_snapshot(binding["snapshot"], observed, missing)
                    finally:
                        guard.close()
                    multi_preview_directory(binding, parsed, plans, pin_cache, protection, item)
                active = None
                multi_recheck_registry(items)
                print("确认后全组预检耗时:", int(time.monotonic() - preflight_started), "秒", flush=True)
                for number, item in enumerate(items, 1):
                    active = number - 1
                    batch_started = time.monotonic()
                    file_verified = False
                    print(f"已登记批次 [{number}/{len(items)}] 执行批次: {item['batch']}", flush=True)
                    binding, parsed = multi_check_state(item["id"], item["path"], item["digest"], receipts, plans, pin_cache)
                    if multi_directory_receipt_exists(binding):
                        fail("Directory receipt appeared before disposition")
                    choice = multi_load_directory_plan(binding, plans, pin_cache)
                    actual_count = 0 if choice is None else len(choice[1]["platform_plan"]["items"])
                    actual_digest = None if choice is None else choice[0]
                    if (actual_count, actual_digest) != (item["directory_count"], item["directory_digest"]):
                        fail("Directory plan changed; refresh the selection")
                    multi_refresh_plan_names(binding, actual_digest)
                    core, flow, platform = directory_services()
                    protected = multi_protected_paths(binding, protection) if choice is not None else None
                    if choice is not None:
                        platform.verify_plan(choice[1]["platform_plan"], binding, parsed, protected, "preview_future")
                    held = (flow.hold_directory_controls(core, choice[2], choice[1], binding, choice[0])
                            if choice is not None else contextlib.nullcontext())
                    try:
                        with held:
                            guard = Guard()
                            try:
                                observed, missing = snapshot(parsed, guard, for_delete=True)
                                compare_snapshot(binding["snapshot"], observed, missing)
                                attempted = True
                                execute(item["path"], binding, parsed, guard, confirmed=True)
                            finally:
                                guard.close()
                            guard = Guard()
                            try:
                                observed, missing = snapshot(parsed, guard, partial=True)
                                compare_snapshot(binding["snapshot"], observed, missing)
                                if not inspect_receipts(item["path"], binding, parsed, missing):
                                    fail("Post-execution file receipt verification failed")
                                if multi_directory_receipt_exists(binding):
                                    fail("Directory receipt appeared during file disposition")
                            finally:
                                guard.close()
                            file_verified = True
                            print(f"已登记批次 [{number}/{len(items)}] 文件回执已核验: {item['batch']}", flush=True)
                            if choice is not None:
                                digest, plan, paths = choice
                                if read_pin(binding) != item["digest"]:
                                    fail("File pin changed before directory disposition")
                                multi_refresh_plan_names(binding, digest)
                                directory_receipt_before = receipt_io_snapshot()
                                try:
                                    flow.execute_directory_items(core, platform, item["path"], binding, parsed,
                                                                 digest, plan, paths, protected)
                                finally:
                                    report_receipt_io("目录阶段", directory_receipt_before)
                        if choice is not None:
                            if flow.verify_directory_result(core, platform, item["path"], binding, parsed,
                                                            protected=protected) != 0:
                                fail("Post-execution directory receipt verification failed")
                            print(f"已登记批次 [{number}/{len(items)}] 目录回执已核验: {item['batch']}", flush=True)
                    finally:
                        if choice is not None:
                            platform._protected_index_cached.cache_clear()
                    verified += 1
                    attempted = False
                    print(f"已登记批次 [{number}/{len(items)}] 已核验: {item['batch']}；耗时 {int(time.monotonic() - batch_started)} 秒", flush=True)
                active = None
    except (Exception, KeyboardInterrupt) as exc:
        print("已停止:", type(exc).__name__, str(exc))
        if active is not None and file_verified and items[active]["directory_count"]:
            print("文件回执已核验，目录未完成或未核验；停止且不自动续跑。")
        if active is None:
            multi_report(items, verified)
        elif verified == 0 and not attempted:
            print("失败批次:", items[active]["batch"], "；全组未执行。")
            multi_report(items, 0)
        else:
            multi_report(items, verified, active, attempted)
        return 1
    multi_report(items, verified)
    if _progress is not None:
        try:
            print("本次执行阶段结束：已登记批次已核验", verified, "/", len(items),
                  "；历史处置组 0 / 0；合计", verified, "组。", flush=True)
        except Exception:
            pass
    return 0


def parse_multi_selection(value):
    """Validate the complete workbench transport without accepting truncated input."""
    if not isinstance(value, str):
        fail("Invalid multi-batch selection")
    match = re.fullmatch(r"multi-v1:([1-9][0-9]*):([0-9a-f]{64}):(.+)", value, re.ASCII)
    if not match:
        fail("Invalid multi-batch selection")
    count = int(match.group(1))
    ids = match.group(3).split(",")
    if not 2 <= count <= 120 or len(ids) != count:
        fail("Invalid multi-batch count")
    if any(not SHA_PATTERN.fullmatch(item) for item in ids) or len(set(ids)) != count:
        fail("Invalid or duplicate multi-batch ID")
    if hashlib.sha256(match.group(3).encode("ascii")).hexdigest() != match.group(2):
        fail("Multi-batch selection digest mismatch")
    return ids




SUPPLEMENT_WORKFLOW_READY = True


def supplement_engine_ready():
    """Load the complete engine only after independent readiness approval."""
    if not SUPPLEMENT_WORKFLOW_READY:
        fail("Supplement workflow is not ready; no control files were created")
    import importlib.util
    filename = Path(__file__).with_name("manual_cleanup_supplement.py")
    spec = importlib.util.spec_from_file_location("manual_cleanup_supplement", filename)
    if spec is None or spec.loader is None:
        fail("Supplement engine is unavailable")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    required = ("build_context", "preview", "persist_preview", "load_plan", "seal",
                "load_signed", "verify_ready", "execute", "verify_result", "build_result_context")
    if any(not callable(getattr(module, name, None)) for name in required):
        fail("Supplement engine is not ready; no control files were created")
    return module


def supplement_preview_command(data):
    adapter = supplement_adapter()
    batches = adapter.parse_review_request(data, validate_path=valid_path,
                                           session_pattern=ID_PATTERN, batch_pattern=HEX_CACHE)
    engine = supplement_engine_ready()
    core, _, platform = directory_services()
    index = []
    def protected_for_binding(binding):
        if not index:
            index.append(supplement_protection_index())
        return multi_protected_paths(binding, index[0])
    return adapter.preview_reviewed_batches(core, platform, engine, batches, protected_for_binding)



def supplement_bound_command(mode, session, batch, plan_sha256):
    """Explicit review or result verification; never infer scopes from the live tree."""
    if (mode not in ("seal", "verify") or not ID_PATTERN.fullmatch(session or "") or
            not HEX_CACHE.fullmatch(batch or "") or not SHA_PATTERN.fullmatch(plan_sha256 or "")):
        fail("Invalid explicit supplement command")
    engine = supplement_engine_ready()
    core, _, platform = directory_services()
    with operation_lock():
        path = binding_filename(session, batch)
        binding = load_binding(path)
        parsed, dirs, dirs_sha = load_manifest(binding["manifest_path"], binding["manifest_sha256"],
                                               binding["directories_sha256"])
        if (parsed["schema"] != binding["schema"] or len(parsed["rows"]) != binding["count"] or
                dirs != binding["directories_path"] or dirs_sha != binding["directories_sha256"]):
            fail("Original binding or manifest changed")
        protected = multi_protected_paths(binding, supplement_protection_index())
        if mode == "verify":
            ctx = {"binding_path": path, "binding": binding, "parsed": parsed,
                   "protected_paths": protected}
            result = engine.verify_result(core, platform, ctx, plan_sha256=plan_sha256)
            if (not isinstance(result, dict) or result.get("status") != "verified" or
                    result.get("plan_sha256") != plan_sha256 or
                    type(result.get("directories")) is not int or result["directories"] < 0):
                fail("Supplement result is not fully verified")
            return result
        loaded = engine.load_plan(core, binding, plan_sha256=plan_sha256)
        plan = loaded["plan"]
        mode_value = plan["source"]["mode"]
        if mode_value not in ("future", "verified"):
            fail("Invalid supplement source")
        scopes = [(item["root"], item["container"]) for item in plan["scope"]]
        ctx = engine.build_context(core, platform, path, binding, parsed, protected,
                                   requested_mode=mode_value, reviewed_scopes=scopes)
        if ctx["source"] != plan["source"] or ctx["scope"] != plan["scope"]:
            fail("Reviewed supplement scope or source changed")
        supplement_adapter().physical_guard(core, [{"binding_path": path, "binding": binding,
                                                     "signed": {"plan": plan}}])
        engine.seal(core, platform, ctx, plan_sha256=plan_sha256)
        return {"status": "sealed", "session": session, "batch": batch, "plan_sha256": plan_sha256}



def prepare_supplement_group(selection_ids, engine):
    """Rebuild each selected source and signed plan under operation_lock."""
    if not operation_lock_held():
        fail("Supplement group preparation requires the operation lock")
    core, flow, _ = directory_services()
    protection_index = flow.GroupProtectionIndex(core)
    try:
        result = _prepare_supplement_group(selection_ids, engine, protection_index)
        protection_index.close(verify=True)
        return result
    finally:
        if protection_index.active:
            protection_index.close(verify=False)


def _prepare_supplement_group(selection_ids, engine, protection_index):
    core, flow, platform = directory_services()
    adapter = supplement_adapter()
    selected = {}
    records = []
    for path, binding, summary in selection_records():
        records.append((path, binding))
        identity = summary["selection_id"]
        if identity in selection_ids:
            if identity in selected:
                fail("Ambiguous supplement selection")
            selected[identity] = (path, binding, summary)
    if len(selected) != len(selection_ids):
        fail("Selection changed; refresh the workbench")
    protection_index.validate_records(records)
    receipts, plans = multi_control_inventory()
    names, unknown, root_state = supplement_control_names()
    if unknown:
        fail("Supplement control state unavailable")
    indexed = adapter.index_control_names(names)
    pin_cache = {("supplement",): (indexed, unknown, root_state, {})}
    protection = supplement_protection_index(_records=records)
    del records
    entries = []
    for number, identity in enumerate(selection_ids, 1):
        path, binding, summary = selected[identity]
        kind = summary["supplement_status"]
        if kind in ("blocked", "receipted") or summary["pin_status"] != "valid":
            fail("Batch is not eligible for disposition")
        protected = multi_protected_paths(binding, protection)
        print(f"已登记批次逐项检查 [{number}/{len(selection_ids)}] 会话: {binding['session']} 批次: {binding['batch']}", flush=True)
        if kind in ("future", "residual"):
            batch_id = flow.batch_identity(binding).casefold()
            digests = indexed.get(batch_id, {}).get("plan", [])
            if len(digests) != 1 or not SHA_PATTERN.fullmatch(digests[0]):
                fail("Supplement plan is missing or ambiguous")
            digest = digests[0]
            parsed, dirs, dirs_sha = load_manifest(binding["manifest_path"], binding["manifest_sha256"],
                                                   binding["directories_sha256"])
            if (parsed["schema"] != binding["schema"] or len(parsed["rows"]) != binding["count"] or
                    dirs != binding["directories_path"] or dirs_sha != binding["directories_sha256"]):
                fail("Original manifest changed")
            plan = engine.load_plan(core, binding, plan_sha256=digest)["plan"]
            scopes = [(item["root"], item["container"]) for item in plan["scope"]]
            requested = "future" if kind == "future" else "verified"
            ctx = engine.build_context(core, platform, path, binding, parsed, protected,
                                       requested_mode=requested, reviewed_scopes=scopes,
                                       _group_protection=protection_index)
            signed = engine.load_signed(core, ctx, plan_sha256=digest)
            if ctx["scope"] != plan["scope"]:
                fail("Signed supplement scope changed")
            transitioned = kind == "residual" and plan["source"].get("mode") == "future"
            if transitioned:
                engine.verify_ready(core, platform, ctx, signed, phase="before_disposition",
                                    _group_protection=protection_index)
            else:
                if ctx["source"] != plan["source"]:
                    fail("Signed supplement source changed")
                engine.verify_ready(core, platform, ctx, signed,
                                    phase="future_preview" if kind == "future" else "historical_preview",
                                    _group_protection=protection_index)
            categories = {"candidate_root": "root_count", "original_empty": "empty_count",
                          "file_ancestor": "file_ancestor_count", "obsolete_intermediate": "intermediate_count"}
            actual = {field: 0 for field in categories.values()}
            for item in plan["items"]:
                if item.get("category") not in categories:
                    fail("Unknown supplement category")
                actual[categories[item["category"]]] += 1
            if any(actual[field] != summary[field] for field in actual):
                fail("Supplement counts changed")
            v1_count = summary["directory_count"] if kind == "future" else 0
            if kind == "future":
                manual_review_details(binding, parsed, combined=v1_count > 0)
            print("补充计划 SHA-256:", digest, "计划:", signed["paths"]["plan"],
                  "恢复映射:", signed["paths"]["recovery"])
            entries.append({"selection_id": identity, "mode": kind, "binding_path": path,
                "binding": binding, "parsed": parsed, "platform": platform, "ctx": ctx, "signed": signed,
                "file_count": binding["count"] if kind == "future" else 0,
                "logical_bytes": binding["logical_bytes"] if kind == "future" else 0,
                "directory_count": v1_count + len(plan["items"]), "v1_directory_count": v1_count,
                **actual, "protected": protected})
        elif kind == "none":
            current, parsed = multi_check_state(identity, path, binding["binding_sha256"], receipts, plans, pin_cache)
            guard = Guard()
            try:
                observed, missing = snapshot(parsed, guard)
                compare_snapshot(current["snapshot"], observed, missing)
            finally:
                guard.close()
            v1_count, v1_digest = multi_preview_directory(current, parsed, plans, pin_cache, protection)
            manual_review_details(current, parsed, combined=v1_count > 0)
            entries.append({"selection_id": identity, "mode": "file_only", "binding_path": path,
                "binding": current, "parsed": parsed, "platform": platform, "ctx": None, "signed": None,
                "file_count": current["count"], "logical_bytes": current["logical_bytes"],
                "directory_count": v1_count, "v1_directory_count": v1_count, "v1_digest": v1_digest,
                "root_count": 0, "empty_count": 0, "file_ancestor_count": 0,
                "intermediate_count": 0, "protected": protected})
        else:
            fail("Unsupported supplement status")
    if not any(entry["mode"] in ("future", "residual") for entry in entries):
        fail("The supplement selection has no eligible supplement")
    return entries


def complete_supplement_original(entry, engine):
    """Run and verify the already-confirmed original stage for one batch."""
    core, flow, platform = directory_services()
    path, binding, parsed = entry["binding_path"], entry["binding"], entry["parsed"]
    protection_kw = ({"_group_protection": entry["_group_protection"]}
                     if "_group_protection" in entry else {})
    if load_binding(path) != binding or read_pin(binding) != binding["binding_sha256"] or receipt_exists(path, binding):
        fail("Original file stage changed")
    if entry["mode"] == "future":
        plan = entry["signed"]["plan"]
        scopes = [(item["root"], item["container"]) for item in plan["scope"]]
        ctx = engine.build_context(core, platform, path, binding, parsed, entry["protected"],
                                   requested_mode="future", reviewed_scopes=scopes, **protection_kw)
        signed = engine.load_signed(core, ctx, plan_sha256=entry["signed"]["plan_sha256"])
        if signed != entry["signed"] or ctx["scope"] != plan["scope"] or ctx["source"] != plan["source"]:
            fail("Supplement changed before original disposition")
        engine.verify_ready(core, platform, ctx, signed, phase="future_preview", **protection_kw)
        v1_digest = ctx["source"]["v1_plan_sha256"]
    elif entry["mode"] == "file_only":
        ensure_no_supplement_controls(binding)
        v1_digest = entry["v1_digest"]
    else:
        fail("Residual batches cannot repeat the original stage")
    if multi_directory_receipt_exists(binding):
        fail("Directory receipt appeared before disposition")
    multi_refresh_plan_names(binding, v1_digest)
    v1_plan = v1_paths = None
    if v1_digest:
        v1_plan, v1_paths = flow.load_exact_plan(core, binding, v1_digest)
        flow.read_directory_pin(core, binding, v1_digest)
        if v1_plan["platform_plan"]["mode"] != "future":
            fail("Original directory plan is not future mode")
        platform.verify_plan(v1_plan["platform_plan"], binding, parsed, entry["protected"], "preview_future")
    hold = (flow.hold_directory_controls(core, v1_paths, v1_plan, binding, v1_digest)
            if v1_plan else contextlib.nullcontext())
    with hold:
        guard = Guard()
        try:
            observed, missing = snapshot(parsed, guard, for_delete=True)
            compare_snapshot(binding["snapshot"], observed, missing)
            execute(path, binding, parsed, guard, confirmed=True)
        finally:
            guard.close()
        guard = Guard()
        try:
            observed, missing = snapshot(parsed, guard, partial=True)
            compare_snapshot(binding["snapshot"], observed, missing)
            if not inspect_receipts(path, binding, parsed, missing):
                fail("Original file receipt did not verify")
            entry["_file_verified"] = True
        finally:
            guard.close()
        if v1_plan:
            if read_pin(binding) != binding["binding_sha256"]:
                fail("Original file pin changed")
            flow.execute_directory_items(core, platform, path, binding, parsed, v1_digest,
                                         v1_plan, v1_paths, entry["protected"])
    if entry["mode"] == "future":
        verified = engine.build_context(core, platform, path, binding, parsed, entry["protected"],
                                        requested_mode="verified", reviewed_scopes=scopes, **protection_kw)
        return {"verified": True, "ctx": verified}
    if v1_plan and flow.verify_directory_result(core, platform, path, binding, parsed,
                                                protected=entry["protected"]) != 0:
        fail("Original directory receipt did not verify")
    return {"verified": True, "ctx": None}


def manual_supplement_group(selection_ids):
    require_direct_disposition_absent()
    engine = supplement_engine_ready()
    core, _, _ = directory_services()
    def prepare_direct(ids):
        require_direct_disposition_absent()
        return prepare_supplement_group(ids, engine)
    return supplement_adapter().orchestrate_group(
        core, engine, selection_ids, prepare_direct,
        lambda entry: complete_supplement_original(entry, engine),
        protection_factory=lambda: directory_services()[1].GroupProtectionIndex(core))


def manual_supplement_exact(selection_id):
    return manual_supplement_group([selection_id])


_SUPPLEMENT_ADAPTER = None


def supplement_adapter():
    global _SUPPLEMENT_ADAPTER
    if _SUPPLEMENT_ADAPTER is None:
        import importlib.util
        filename = Path(__file__).with_name("manual_cleanup_supplement_adapter.py")
        spec = importlib.util.spec_from_file_location("manual_cleanup_supplement_adapter", filename)
        if spec is None or spec.loader is None:
            fail("Supplement selection support is unavailable")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _SUPPLEMENT_ADAPTER = module
    return _SUPPLEMENT_ADAPTER



_SUPPLEMENT_ROOT_OBSERVED = False


def observe_supplement_root(guard):
    global _SUPPLEMENT_ROOT_OBSERVED
    # Guard each existing component; a missing suffix is distinct from denial.
    components = [PROJECT, PROJECT / ".local", PROJECT / ".local" / "preserved", SUPPLEMENT_ROOT]
    identities = []
    for index, component in enumerate(components):
        path = str(component)
        if index and not exists_checked(path):
            if _SUPPLEMENT_ROOT_OBSERVED:
                fail("Previously observed supplement control directory is missing")
            return ["absent", index, identities]
        guard.directory(path)
        identities.append(list(get_info(guard.dirs[key(path)], True)[:2]))
    _SUPPLEMENT_ROOT_OBSERVED = True
    return ["present", identities]


def supplement_control_names():
    """Inspect fixed controls under a guarded, identity-bound parent chain."""
    guard = Guard(list_directories=True)
    try:
        state = observe_supplement_root(guard)
        names = []
        if state[0] == "present":
            with os.scandir(str(SUPPLEMENT_ROOT)) as entries:
                names = [entry.name for entry in entries
                         if entry.name.casefold().startswith("directory-supplement-")]
            if len(names) > 30000:
                fail("Too many supplement controls")
        if observe_supplement_root(guard) != state:
            fail("Supplement control directory changed")
        return names, False, state
    except (OSError, RuntimeError, ValueError, UnicodeError, TypeError, KeyError):
        return [], True, ["unknown"]
    finally:
        guard.close()



_SUPPLEMENT_STATUS_SERVICE = None


def supplement_status_service():
    global _SUPPLEMENT_STATUS_SERVICE
    if _SUPPLEMENT_STATUS_SERVICE is None:
        import importlib.util
        filename = Path(__file__).with_name("manual_cleanup_supplement_status.py")
        spec = importlib.util.spec_from_file_location("manual_cleanup_supplement_status", filename)
        if spec is None or spec.loader is None:
            fail("Supplement status support is unavailable")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        if not callable(getattr(module, "summarize", None)) or not callable(getattr(module, "receipt_read_lease", None)):
            fail("Supplement status support is incomplete")
        _SUPPLEMENT_STATUS_SERVICE = module
    return _SUPPLEMENT_STATUS_SERVICE


def supplement_pin_inventory(binding, cache):
    parent = ntpath.dirname(binding["manifest_path"])
    parent_key = key(parent)
    if parent_key not in cache:
        guard = Guard(list_directories=True)
        try:
            guard.directory(parent)
            parent_id = list(get_info(guard.dirs[parent_key], True)[:2])
            with os.scandir(extended(parent)) as entries:
                names = [entry.name for entry in entries
                         if entry.name.casefold().startswith("directory-supplement-pin-")]
                if len(names) > 10000:
                    fail("Too many supplement pins")
            if list(get_info(guard.dirs[parent_key], True)[:2]) != parent_id:
                fail("Supplement pin directory identity changed")
            cache[parent_key] = (supplement_adapter().index_control_names(names), parent_id)
        finally:
            guard.close()
    return cache[parent_key]


def supplement_binding_control(binding, indexed, unknown, root_state, pin_cache):
    _, flow, _ = directory_services()
    identity = flow.batch_identity(binding).casefold()
    control = {kind: list(values) for kind, values in indexed.get(identity, {}).items()}
    control["root_state"] = root_state
    if unknown:
        control["unknown"] = True
    try:
        pin_records, parent_id = supplement_pin_inventory(binding, pin_cache)
        control.setdefault("pin", []).extend(pin_records.get(identity, {}).get("pin", []))
        control["pin_parent_identity"] = parent_id
    except (OSError, RuntimeError, ValueError, UnicodeError, TypeError, KeyError):
        control["unknown"] = True
    return control



def verify_supplement_identities(binding, control):
    if control.get("unknown") or control.get("root_state") is None or control.get("pin_parent_identity") is None:
        fail("Supplement control identity is unavailable")
    guard = Guard(list_directories=True)
    try:
        if observe_supplement_root(guard) != control["root_state"]:
            fail("Supplement control directory changed; refresh the selection")
        parent = ntpath.dirname(binding["manifest_path"])
        guard.directory(parent)
        if list(get_info(guard.dirs[key(parent)], True)[:2]) != control["pin_parent_identity"]:
            fail("Supplement pin directory changed; refresh the selection")
    finally:
        guard.close()



def capture_no_supplement(binding):
    names, unknown, state = supplement_control_names()
    indexed = supplement_adapter().index_control_names(names)
    control = supplement_binding_control(binding, indexed, unknown, state, {})
    result = supplement_adapter().unavailable_status(control, "absent", "absent")
    if result["supplement_status"] != "none":
        fail("Supplement controls require the supplement workflow; refresh the selection")
    verify_supplement_identities(binding, control)
    ensure_no_supplement_controls(binding)
    return result["fingerprint"]


def require_same_supplement(binding, expected):
    if capture_no_supplement(binding) != expected:
        fail("Supplement control identity or state changed; refresh the selection")


def parse_supplement_selection(value):
    return supplement_adapter().parse_single_selection(value)


def manual_mode(selection_id=None):
    if selection_id is not None and selection_id.startswith("supplement-v1"):
        return manual_supplement_exact(parse_supplement_selection(selection_id))
    if selection_id is not None and selection_id.startswith("multi-v1:"):
        ids = parse_multi_selection(selection_id)
        if SUPPLEMENT_WORKFLOW_READY:
            matches = {item["selection_id"]: item for _, _, item in selection_records()
                       if item["selection_id"] in ids}
            if len(matches) != len(ids):
                fail("Selection changed; refresh the workbench")
            if any(matches[item]["supplement_status"] in ("future", "residual") for item in ids):
                return manual_supplement_group(ids)
        return manual_multi(ids)
    if selection_id is not None:
        outcome = manual_once(selection_id)
        return 0 if outcome == 2 else outcome
    while True:
        outcome = manual_once()
        if outcome != 2:
            return outcome
        if input("输入 Y 返回批次列表；按回车退出: ").strip().upper() != "Y":
            return 0


def supplement_failure_source(exc):
    """Return a trusted code location without exception text or filesystem paths."""
    allowed = {name: ntpath.normcase(ntpath.abspath(str(Path(__file__).with_name(name + ".py"))))
               for name in ("manual_cleanup", "manual_cleanup_flow", "manual_cleanup_directories",
                            "manual_cleanup_supplement", "manual_cleanup_supplement_adapter",
                            "manual_cleanup_supplement_budget", "manual_cleanup_supplement_status")}
    found = None
    trace = exc.__traceback__
    while trace is not None:
        code = trace.tb_frame.f_code
        filename = ntpath.normcase(ntpath.abspath(code.co_filename))
        module = next((name for name, path in allowed.items() if filename == path), None)
        function = code.co_name
        if module and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,127}", function):
            found = {"module": module, "function": function, "line": trace.tb_lineno}
        trace = trace.tb_next
    return found


def main(argv=None):
    global K
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "register":
        parser = argparse.ArgumentParser(description="Associate an independently pinned manifest")
        parser.add_argument("--manifest", required=True)
        parser.add_argument("--sha256", required=True)
        parser.add_argument("--batch", required=True)
        parser.add_argument("--session")
        args = parser.parse_args(argv[1:])
        mode = "register"
    elif argv and argv[0] in ("retirement-preview", "retirement-register", "retirement-seal"):
        mode = argv[0]
        parser = argparse.ArgumentParser(description="Review or register the fixed retirement batch", allow_abbrev=False)
        parser.add_argument("--session", required=True)
        parser.add_argument("--batch", required=True)
        if mode in ("retirement-register", "retirement-seal"):
            parser.add_argument("--binding-sha256", required=True)
        args = parser.parse_args(argv[1:])
    elif argv and argv[0] == "retirement-signed-preview":
        parser = argparse.ArgumentParser(description="Read-only signed retirement preflight", allow_abbrev=False)
        parser.add_argument("--selection-id", required=True)
        args = parser.parse_args(argv[1:])
        mode = "retirement-signed-preview"
    elif argv and argv[0] == "seal":
        parser = argparse.ArgumentParser(description="Store an independently confirmed binding pin")
        parser.add_argument("--session", required=True)
        parser.add_argument("--batch", required=True)
        parser.add_argument("--binding-sha256", required=True)
        args = parser.parse_args(argv[1:])
        mode = "seal"
    elif argv and argv[0] in ("directory-preview", "directory-seal"):
        mode = argv[0]
        parser = argparse.ArgumentParser(description="Preview or independently seal a directory plan")
        parser.add_argument("--session", required=True)
        parser.add_argument("--batch", required=True)
        if mode == "directory-seal":
            parser.add_argument("--plan-sha256", required=True)
        args = parser.parse_args(argv[1:])
    elif argv and argv[0] in ("supplement-seal", "supplement-verify"):
        mode = argv[0]
        parser = argparse.ArgumentParser(description="Use an exact independently reviewed supplement")
        parser.add_argument("--session", required=True)
        parser.add_argument("--batch", required=True)
        parser.add_argument("--plan-sha256", required=True)
        args = parser.parse_args(argv[1:])
    elif argv == ["supplement-preview"]:
        args = None
        mode = "supplement-preview"
    elif argv == ["--manual"]:
        args = None
        mode = "manual"
    elif argv == ["--list-batches-json"]:
        args = None
        mode = "list-batches-json"
    elif argv == ["--retirement-status"]:
        args = None
        mode = "retirement-status"
    elif argv == ["--list-batches"]:
        args = None
        mode = "list-batches"
    elif argv and argv[0] == "list":
        parser = argparse.ArgumentParser(description="List registered batches")
        parser.add_argument("--session")
        args = parser.parse_args(argv[1:])
        mode = "list"
    else:
        parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
        parser.add_argument("--session")
        parser.add_argument("--batch")
        modes = parser.add_mutually_exclusive_group()
        modes.add_argument("--execute", action="store_true")
        modes.add_argument("--verify", action="store_true")
        parser.add_argument("--binding-sha256")
        args = parser.parse_args(argv)
        mode = "bound"
    if os.name != "nt":
        fail("Windows is required")
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        K = init_api()
    except (Exception, KeyboardInterrupt) as exc:
        if mode.startswith("supplement-"):
            result = {"status": "stopped", "stage": "initialize", "error_type": type(exc).__name__}
            source = supplement_failure_source(exc)
            if source:
                result["source"] = source
            print(json.dumps(result, ensure_ascii=True))
            return 2
        raise
    if mode in ("supplement-seal", "supplement-verify"):
        try:
            with contextlib.redirect_stdout(sys.stderr):
                result = supplement_bound_command(mode.removeprefix("supplement-"), args.session,
                                                  args.batch, args.plan_sha256)
        except (Exception, KeyboardInterrupt) as exc:
            result = {"status": "stopped", "stage": mode.removeprefix("supplement-"),
                      "error_type": type(exc).__name__}
            source = supplement_failure_source(exc)
            if source:
                result["source"] = source
            print(json.dumps(result, ensure_ascii=True))
            return 2
        print(json.dumps(result, ensure_ascii=True))
        return 0
    if mode == "supplement-preview":
        adapter = None
        try:
            data = sys.stdin.buffer.read(16 * 1024 * 1024 + 1)
            adapter = supplement_adapter()
            with contextlib.redirect_stdout(sys.stderr):
                results = supplement_preview_command(data)
        except (Exception, KeyboardInterrupt) as exc:
            if adapter is not None and isinstance(exc, adapter.PreviewBatchError):
                cause = exc.__cause__ if exc.__cause__ is not None else exc
                result = {"status": "stopped", "stage": "preview", "completed": exc.completed,
                          "failed": {"session": exc.session, "batch": exc.batch, "state": "may_be_partial"},
                          "not_attempted": exc.remaining, "error_type": type(cause).__name__}
            else:
                cause = exc
                result = {"status": "stopped", "stage": "preview", "error_type": type(exc).__name__}
            source = supplement_failure_source(cause)
            if source:
                result["source"] = source
            print(json.dumps(result, ensure_ascii=True))
            return 2
        print(json.dumps({"status": "complete", "batches": results}, ensure_ascii=True))
        return 0
    if mode in ("directory-preview", "directory-seal"):
        core, flow, platform = directory_services()
        if mode == "directory-preview":
            return flow.preview_directories(core, platform, args.session, args.batch)
        return flow.seal_directories(core, platform, args.session, args.batch, args.plan_sha256.lower())
    if mode == "register":
        return register(args)
    if mode in ("retirement-preview", "retirement-register", "retirement-seal", "retirement-signed-preview"):
        import importlib.util
        storage_root = PROJECT.parent / "technology-blog"
        if str(storage_root) not in sys.path:
            sys.path.insert(0, str(storage_root))
        from AI.tools.storage.legacy.manual_cleanup_retirement import (
            preview_fixed_registration, preview_signed_selection, register_fixed, seal_fixed)
        spec = importlib.util.spec_from_file_location("manual_retirement_disposition", PROJECT / "build" / "manual_disposition.py")
        if spec is None or spec.loader is None:
            fail("Retirement protection support is unavailable")
        disposition = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(disposition)
        disposition.core.K = disposition.core.init_api()
        with contextlib.redirect_stdout(sys.stderr):
            if mode == "retirement-preview":
                result = preview_fixed_registration(disposition, args.session, args.batch)
            elif mode == "retirement-register":
                result = register_fixed(disposition, args.session, args.batch, args.binding_sha256)
            elif mode == "retirement-seal":
                result = seal_fixed(disposition, args.session, args.batch, args.binding_sha256)
            else:
                result = preview_signed_selection(disposition, args.selection_id)
        print(json.dumps(result, ensure_ascii=True, sort_keys=True))
        return 0
    if mode == "seal":
        return save_pin(args)
    if mode == "manual":
        return manual_mode(os.environ.get(SELECTION_ENV))
    if mode == "retirement-status":
        storage_root = PROJECT.parent / "technology-blog"
        if str(storage_root) not in sys.path:
            sys.path.insert(0, str(storage_root))
        from AI.tools.storage.legacy.manual_cleanup_retirement import fixed_retirement_status
        core, _, _ = directory_services()
        print(json.dumps(fixed_retirement_status(core), ensure_ascii=True, sort_keys=True))
        return 0
    if mode == "list-batches-json":
        try:
            summaries = selection_list()
            print(json.dumps({"version": 1, "batches": summaries}, ensure_ascii=True))
            return 0
        except RuntimeError as exc:
            if str(exc) == "Another manual-cleanup operation is active":
                print("已有清理运行，请稍后刷新。", file=sys.stderr)
            else:
                print("Stopped: batch status unavailable", file=sys.stderr)
            return 2
        except (OSError, UnicodeError, ValueError, TypeError, KeyError):
            print("Stopped: batch status unavailable", file=sys.stderr)
            return 2
    if mode == "list-batches":
        list_batches()
        return 0
    if mode == "list":
        for path, binding in list_bindings(args.session):
            print(binding["session"], binding["batch"], binding["binding_sha256"], str(path))
        return 0
    if mode == "bound" and args.verify and args.session and args.batch:
        fixed = str(PROJECT / ".local" / "preserved" / "manual-retirement" / "manual-v1.csv")
        with operation_lock():
            _, selected = resolve_binding(args.session, args.batch)
            retirement = key(selected["manifest_path"]) == key(fixed)
            if retirement and args.binding_sha256 and args.binding_sha256 != selected["binding_sha256"]:
                fail("Independent retirement binding SHA-256 does not match")
        if retirement:
            import importlib.util
            storage_root = PROJECT.parent / "technology-blog"
            if str(storage_root) not in sys.path:
                sys.path.insert(0, str(storage_root))
            from AI.tools.storage.legacy.manual_cleanup_retirement_live_postverify import review_completed_fixed
            spec = importlib.util.spec_from_file_location("manual_retirement_postverify", PROJECT / "build" / "manual_disposition.py")
            if spec is None or spec.loader is None:
                fail("Retirement verification support is unavailable")
            disposition = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(disposition)
            disposition.core.K = disposition.core.init_api()
            with contextlib.redirect_stdout(sys.stderr):
                result = review_completed_fixed(disposition, args.session, args.batch)
            print(json.dumps(result, ensure_ascii=True, sort_keys=True))
            return 0
    return run_bound(args)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, RuntimeError, UnicodeError, csv.Error, ValueError, EOFError, KeyboardInterrupt) as exc:
        print("Stopped:", type(exc).__name__, str(exc), file=sys.stderr)
        raise SystemExit(2)
