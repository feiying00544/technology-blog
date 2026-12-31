"""Safety primitives for the interactive manual directory cleanup workflow.

The caller owns consent, authorization, durable receipts and orchestration.
"""

import contextlib
import ctypes
import functools
import hashlib
import ntpath
import sys
from ctypes import wintypes
from types import SimpleNamespace

base = None
_BAD_ATTRIBUTES = 0x1 | 0x2 | 0x4 | 0x400 | 0x1000 | 0x40000 | 0x400000
_INVALID = ctypes.c_void_p(-1).value


def configure(module_globals):
    """Explicitly inject the reviewed manual_cleanup module globals."""
    global base
    if base is not None:
        raise RuntimeError("Directory helper already configured")
    if module_globals.get("K") is None:
        module_globals["K"] = module_globals["init_api"]()
    base = SimpleNamespace(**module_globals)
    base.K.LocalFree.argtypes = [ctypes.c_void_p]
    base.K.LocalFree.restype = ctypes.c_void_p


def _key(path):
    return base.key(ntpath.normpath(path))


def _overlap(a, b):
    a, b = _key(a), _key(b)
    return a == b or base.under(a, b) or base.under(b, a)


def _protected_index(paths):
    paths = tuple(paths)
    if not paths:
        raise RuntimeError("A complete protected-path index is required")
    return _protected_index_cached(paths)


@functools.lru_cache(maxsize=4)
def _protected_index_cached(paths):
    exact = {_key(base.valid_path(path)) for path in paths}
    ancestors = set()
    for path in exact:
        parent = ntpath.dirname(path)
        while parent != path:
            ancestors.add(parent)
            path, parent = parent, ntpath.dirname(parent)
    return exact, ancestors


def _protected(path, index):
    exact, ancestors = index
    path = _key(path)
    if path in ancestors:
        return True
    while True:
        if path in exact:
            return True
        parent = ntpath.dirname(path)
        if parent == path:
            return False
        path = parent


def _open(path, delete=False):
    base.valid_path(path)
    base.check_fixed_volume(path)
    access = base.ATTR | 0x20000 | 0x1 | (base.DELETE if delete else 0)
    handle = base.K.CreateFileW(base.extended(path), access, 3, None, 3,
                                base.OPEN_REPARSE | base.BACKUP, None)
    if handle == _INVALID:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        info = base.INFO()
        if not base.K.GetFileInformationByHandle(handle, ctypes.byref(info)):
            raise ctypes.WinError(ctypes.get_last_error())
        if not info.attrs & base.DIRECTORY or info.attrs & _BAD_ATTRIBUTES or info.links != 1:
            raise RuntimeError("Unsupported directory attributes")
        return handle, info
    except BaseException:
        base.K.CloseHandle(handle)
        raise


def _identity(info):
    return [info.volume, (info.index_high << 32) | info.index_low]


class _AclSize(ctypes.Structure):
    _fields_ = [("count", wintypes.DWORD), ("used", wintypes.DWORD),
                ("free", wintypes.DWORD)]


def _security(handle):
    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    adv.GetSecurityInfo.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD,
                                    ctypes.c_void_p, ctypes.c_void_p,
                                    ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p,
                                    ctypes.POINTER(ctypes.c_void_p)]
    adv.GetSecurityInfo.restype = wintypes.DWORD
    adv.GetSecurityDescriptorControl.argtypes = [ctypes.c_void_p,
        ctypes.POINTER(wintypes.WORD), ctypes.POINTER(wintypes.DWORD)]
    adv.GetSecurityDescriptorControl.restype = wintypes.BOOL
    adv.GetAclInformation.argtypes = [ctypes.c_void_p, ctypes.c_void_p,
                                      wintypes.DWORD, wintypes.DWORD]
    adv.GetAclInformation.restype = wintypes.BOOL
    adv.GetAce.argtypes = [ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p)]
    adv.GetAce.restype = wintypes.BOOL
    adv.ConvertSecurityDescriptorToStringSecurityDescriptorW.argtypes = [
        ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD,
        ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.DWORD)]
    adv.ConvertSecurityDescriptorToStringSecurityDescriptorW.restype = wintypes.BOOL
    dacl, descriptor = ctypes.c_void_p(), ctypes.c_void_p()
    error = adv.GetSecurityInfo(handle, 1, 7, None, None, ctypes.byref(dacl),
                                None, ctypes.byref(descriptor))
    if error:
        raise OSError(error, "Owner, group or DACL unavailable")
    try:
        control, revision = wintypes.WORD(), wintypes.DWORD()
        if not adv.GetSecurityDescriptorControl(descriptor, ctypes.byref(control),
                                                ctypes.byref(revision)):
            raise ctypes.WinError(ctypes.get_last_error())
        if not control.value & 0x4 or not dacl.value or control.value & 0x1000:
            raise RuntimeError("Unsupported DACL")
        info = _AclSize()
        if not adv.GetAclInformation(dacl, ctypes.byref(info), ctypes.sizeof(info), 2):
            raise ctypes.WinError(ctypes.get_last_error())
        for index in range(info.count):
            ace = ctypes.c_void_p()
            if not adv.GetAce(dacl, index, ctypes.byref(ace)):
                raise ctypes.WinError(ctypes.get_last_error())
            if not ctypes.string_at(ace.value, 2)[1] & 0x10:
                raise RuntimeError("Explicit DACL entry is unsupported")
        output, length = ctypes.c_void_p(), wintypes.DWORD()
        if not adv.ConvertSecurityDescriptorToStringSecurityDescriptorW(
                descriptor, 1, 7, ctypes.byref(output), ctypes.byref(length)):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            sddl = ctypes.wstring_at(output.value)
        finally:
            base.K.LocalFree(output)
        if not sddl or any(part not in sddl for part in ("O:", "G:", "D:")):
            raise RuntimeError("Incomplete owner, group or DACL")
        return sddl
    finally:
        if descriptor.value:
            base.K.LocalFree(descriptor)


def _no_streams(handle):
    buf = ctypes.create_string_buffer(1024 * 1024)
    if not base.K.GetFileInformationByHandleEx(handle, 7, buf, len(buf)):
        error = ctypes.get_last_error()
        if error == 38:
            return
        raise OSError(error, "Directory stream inspection failed")
    raise RuntimeError("Directory contains data streams")


def _metadata(handle, info):
    _no_streams(handle)
    sddl = _security(handle)
    latest = base.INFO()
    if not base.K.GetFileInformationByHandle(handle, ctypes.byref(latest)):
        raise ctypes.WinError(ctypes.get_last_error())
    if (_identity(latest) != _identity(info) or latest.attrs != info.attrs
            or (latest.created.high, latest.created.low) != (info.created.high, info.created.low)
            or (latest.written.high, latest.written.low) != (info.written.high, info.written.low)):
        raise RuntimeError("Directory changed while inspecting metadata")
    return {"identity": _identity(info), "attributes": info.attrs,
            "creation": [info.created.high, info.created.low],
            "access": [info.accessed.high, info.accessed.low],
            "written": [info.written.high, info.written.low],
            "owner_group_dacl": sddl,
            "security_sha256": hashlib.sha256(sddl.encode("utf-8")).hexdigest()}


def _inputs(binding, parsed, protected_paths):
    protected = _protected_index(protected_paths)
    if binding.get("binding_sha256") != base.binding_digest(binding):
        raise RuntimeError("Binding digest mismatch")
    if set(map(_key, binding["candidate_paths"])) != {_key(r["path"]) for r in parsed["rows"]}:
        raise RuntimeError("Manifest and binding candidates differ")
    roots = [_key(p) for p in binding["candidate_roots"]]
    if roots != [_key(p) for p in parsed["roots"]]:
        raise RuntimeError("Manifest and binding roots differ")
    if any(_overlap(a, b) for i, a in enumerate(roots) for b in roots[i + 1:]):
        raise RuntimeError("Overlapping roots")
    return protected


def _closure(binding, parsed, protected):
    baseline = binding["snapshot"]
    expected_dirs = baseline["directories"]
    candidates = {_key(r["path"]) for r in parsed["rows"]}
    result = []
    for root in map(_key, binding["candidate_roots"]):
        files = set(baseline["root_files"][root])
        dirs = {p for p in expected_dirs if base.under(p, root)}
        ancestor = set()
        for path in candidates:
            if base.under(path, root):
                parent = ntpath.dirname(path)
                while base.under(parent, root):
                    ancestor.add(parent)
                    parent = ntpath.dirname(parent)
        children, direct_files = {}, {}
        for path in dirs:
            children.setdefault(ntpath.dirname(path), set()).add(path)
        for path in files:
            direct_files.setdefault(ntpath.dirname(path), set()).add(path)
        selected = set()
        for directory in sorted(dirs, key=lambda p: (-p.count("\\"), p)):
            if (directory in ancestor and not _protected(directory, protected)
                    and direct_files.get(directory, set()) <= candidates
                    and children.get(directory, set()) <= selected):
                base.candidate_path(directory, root, directory=True)
                selected.add(directory)
                result.append((root, directory))
    return result


def _scan(binding, removed_files, removed_dirs):
    guard = base.Guard()
    try:
        for root in binding["candidate_roots"]:
            root = _key(root)
            actual = set(base.scan(guard, root))
            expected = set(binding["snapshot"]["root_files"][root]) - removed_files
            if actual != expected:
                raise RuntimeError("Root file membership changed")
            actual_dirs = {p for p in guard.dirs if p == root or base.under(p, root)}
            expected_dirs = {p for p in binding["snapshot"]["directories"]
                             if (p == root or base.under(p, root)) and p not in removed_dirs}
            if actual_dirs != expected_dirs:
                raise RuntimeError("Directory membership changed")
        for path, handle in guard.dirs.items():
            before = binding["snapshot"]["directories"].get(path)
            if before is None or list(base.get_info(handle, True)[:2]) != before:
                raise RuntimeError("Directory identity changed")
    finally:
        guard.close()


def predict_candidates(binding, parsed, protected_paths, mode):
    """Predict future emptiness or select after a separately verified file receipt."""
    if mode not in ("future", "completed"):
        raise ValueError("Unsupported mode")
    protected = _inputs(binding, parsed, protected_paths)
    removed = set(binding["candidate_paths"]) if mode == "completed" else set()
    _scan(binding, removed, set())
    items = []
    for root, path in _closure(binding, parsed, protected):
        handle, info = _open(path)
        try:
            if _identity(info) != binding["snapshot"]["directories"].get(path):
                raise RuntimeError("Directory identity changed")
            metadata = _metadata(handle, info)
        finally:
            base.K.CloseHandle(handle)
        chain = {}
        parent = ntpath.dirname(path)
        while True:
            if parent not in binding["snapshot"]["directories"]:
                raise RuntimeError("Missing ancestor identity")
            chain[parent] = binding["snapshot"]["directories"][parent]
            next_parent = ntpath.dirname(parent)
            if next_parent == parent:
                break
            parent = next_parent
        items.append({"path": path, "root": root, "metadata": metadata,
                      "ancestor_ids": chain})
    return {"version": 1, "binding_sha256": binding["binding_sha256"],
            "mode": mode, "requires_completed_file_receipt": True, "items": items}


def verify_plan(plan, binding, parsed, protected_paths, phase, confirmed_removed=()):
    """Recheck a signed plan; the caller verifies the required file receipt."""
    if phase not in ("preview_future", "preview_completed", "execute", "verify"):
        raise ValueError("Unsupported phase")
    protected = _inputs(binding, parsed, protected_paths)
    if (plan.get("version") != 1 or plan.get("binding_sha256") != binding["binding_sha256"]
            or plan.get("mode") not in ("future", "completed")
            or plan.get("requires_completed_file_receipt") is not True):
        raise RuntimeError("Directory plan does not match binding")
    items = plan["items"]
    closure = _closure(binding, parsed, protected)
    if [(x["root"], x["path"]) for x in items] != closure:
        raise RuntimeError("Directory plan scope changed")
    for item in items:
        chain = {}
        parent = ntpath.dirname(item["path"])
        while True:
            identity = binding["snapshot"]["directories"].get(parent)
            if identity is None:
                raise RuntimeError("Missing ancestor identity")
            chain[parent] = identity
            next_parent = ntpath.dirname(parent)
            if next_parent == parent:
                break
            parent = next_parent
        if (item.get("ancestor_ids") != chain or item["metadata"]["identity"] !=
                binding["snapshot"]["directories"].get(item["path"])):
            raise RuntimeError("Directory plan identity changed")
    removed = list(map(_key, confirmed_removed))
    if removed != [x["path"] for x in items[:len(removed)]]:
        raise RuntimeError("Confirmed results are not a postorder prefix")
    if phase.startswith("preview_") and removed:
        raise RuntimeError("Preview cannot contain removal results")
    if phase == "preview_future" and plan.get("mode") != "future":
        raise RuntimeError("Future preview requires a future plan")
    files = set() if phase == "preview_future" else set(binding["candidate_paths"])
    _scan(binding, files, set(removed))
    for item in items[len(removed):]:
        handle, info = _open(item["path"])
        try:
            current = _metadata(handle, info)
        finally:
            base.K.CloseHandle(handle)
        old = item["metadata"]
        for field in ("identity", "attributes", "creation", "owner_group_dacl", "security_sha256"):
            if current[field] != old[field]:
                raise RuntimeError("Directory metadata changed")
        expected_child_change = (any(ntpath.dirname(p) == item["path"] for p in removed)
            or (plan["mode"] == "future" and files and any(
                ntpath.dirname(p) == item["path"] for p in files)))
        if not expected_child_change and current["written"] != old["written"]:
            raise RuntimeError("Directory write time changed")
    return {"directories": len(items), "confirmed_removed": len(removed), "phase": phase}


def _require_empty(handle):
    """Enumerate the same directory handle that will be marked for deletion."""
    buf = ctypes.create_string_buffer(65536)
    kind = 11
    while True:
        if not base.K.GetFileInformationByHandleEx(handle, kind, buf, len(buf)):
            error = ctypes.get_last_error()
            if error == 18:
                return
            raise OSError(error, "Directory entries could not be enumerated")
        kind = 10
        offset = 0
        while True:
            if offset + 104 > len(buf):
                raise RuntimeError("Invalid directory entry")
            next_offset = int.from_bytes(buf.raw[offset:offset + 4], "little")
            size = int.from_bytes(buf.raw[offset + 60:offset + 64], "little")
            end = offset + 104 + size
            if size % 2 or end > len(buf) or (next_offset and
                    (next_offset < 104 + size or offset + next_offset > len(buf))):
                raise RuntimeError("Invalid directory entry")
            name = buf.raw[offset + 104:end].decode("utf-16-le")
            if name not in (".", ".."):
                raise RuntimeError("Directory is not empty")
            if not next_offset:
                break
            offset += next_offset


class _Target:
    def __init__(self, handle, item, metadata):
        self.handle = handle
        self.item = item
        self.metadata = metadata
        self.used = False


@contextlib.contextmanager
def open_verified_target(item, plan, protected_paths, confirmed_removed):
    """Hold one verified target and its ancestor handles until disposition ends."""
    removed = list(map(_key, confirmed_removed))
    items = plan["items"]
    if removed != [x["path"] for x in items[:len(removed)]] or len(removed) >= len(items):
        raise RuntimeError("Invalid directory result order")
    if item != items[len(removed)] or _protected(item["path"], _protected_index(protected_paths)):
        raise RuntimeError("Target is not the next authorized directory")
    if not base.under(item["path"], item["root"]):
        raise RuntimeError("Root removal is prohibited")
    ancestors = []
    parent = ntpath.dirname(item["path"])
    while True:
        ancestors.append(parent)
        next_parent = ntpath.dirname(parent)
        if next_parent == parent:
            break
        parent = next_parent
    if set(ancestors) != set(item["ancestor_ids"]):
        raise RuntimeError("Directory ancestor chain changed")
    handles = []
    target = None
    try:
        for parent in reversed(ancestors):
            handle, info = base.open_handle(parent, directory=True)
            handles.append(handle)
            if list(info[:2]) != item["ancestor_ids"][parent]:
                raise RuntimeError("Directory ancestor identity changed")
        handle, info = _open(item["path"], delete=True)
        handles.append(handle)
        current = _metadata(handle, info)
        for field in ("identity", "attributes", "creation", "owner_group_dacl", "security_sha256"):
            if current[field] != item["metadata"][field]:
                raise RuntimeError("Target metadata changed")
        _require_empty(handle)
        target = _Target(handle, item, current)
        yield target
    finally:
        if target is not None:
            target.handle = None
        failure = None
        for handle in reversed(handles):
            if not base.K.CloseHandle(handle) and failure is None:
                failure = ctypes.WinError(ctypes.get_last_error())
        if failure is not None:
            raise failure


def dispose_empty_directory(target):
    """Mark a checked directory for nonrecursive deletion in an interactive run."""
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise RuntimeError("Interactive terminal required")
    if not isinstance(target, _Target) or not target.handle or target.used:
        raise RuntimeError("Target handle is unavailable or already used")
    info = base.INFO()
    if not base.K.GetFileInformationByHandle(target.handle, ctypes.byref(info)):
        raise ctypes.WinError(ctypes.get_last_error())
    current = _metadata(target.handle, info)
    for field in ("identity", "attributes", "creation", "written", "owner_group_dacl", "security_sha256"):
        if current[field] != target.metadata[field]:
            raise RuntimeError("Target metadata changed after intent")
    _require_empty(target.handle)
    target.used = True
    disposition = ctypes.c_ubyte(1)
    if not base.K.SetFileInformationByHandle(target.handle, 4,
                                             ctypes.byref(disposition),
                                             ctypes.sizeof(disposition)):
        raise ctypes.WinError(ctypes.get_last_error())
