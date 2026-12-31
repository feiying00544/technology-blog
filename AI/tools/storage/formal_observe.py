"""Read-only, bounded endpoint comparisons for an explicitly supplied manifest.

Results are observations, not a snapshot, approval, or permission to restore.
No missing control root is created or consulted here.
"""
import ctypes
from ctypes import wintypes
from contextlib import ExitStack, contextmanager
import hashlib
import ntpath
import os
import re

from . import formal_review as review


def _identity(pair):
    volume, file_id = pair[:2]
    vol = "windows-volume-%08x" % volume
    return vol, "%s:%016x" % (vol, file_id)


class WindowsObserver:
    """Pin existing root and parent chains and hash files on read-only handles."""
    def __init__(self, byte_limit):
        if os.name != "nt" or type(byte_limit) is not int or not 0 <= byte_limit <= 64 * 1024**3:
            raise ValueError("invalid_observer_platform_or_budget")
        self.byte_limit = byte_limit

    @contextmanager
    def roots(self, roots):
        from .independent_windows import pinned_directory_chain
        with ExitStack() as stack:
            pinned = []
            for root in roots:
                if not root.get("fileId"):
                    raise ValueError("root_identity_missing")
                api, handle, held = stack.enter_context(pinned_directory_chain(root["canonicalPath"]))
                if _identity(held[-1][1]) != (root["volumeId"], root["fileId"]):
                    raise ValueError("root_identity_mismatch")
                pinned.append((api, handle, held[-1][1]))
            yield pinned
            for api, handle, initial in pinned:
                if api.ancestor_identity(handle) != initial:
                    raise ValueError("root_changed")

    def file(self, root, relative):
        from .independent_windows import pinned_directory_chain
        path = ntpath.normpath(ntpath.join(root["canonicalPath"], review.relative(relative)))
        try:
            with pinned_directory_chain(ntpath.dirname(path)) as (api, parent, held):
                try:
                    handle = api.open(path, directory=False, read=True)
                except OSError as error:
                    if getattr(error, "winerror", None) == 2:
                        if api.ancestor_identity(parent) != held[-1][1]:
                            raise ValueError("parent_changed")
                        return {"kind": "missing"}
                    raise
                try:
                    before = api.inspect(handle, directory=False)
                    if before[2] > self.byte_limit:
                        return {"kind": "unknown", "reason": "byte_limit"}
                    kernel = api.k
                    kernel.GetFinalPathNameByHandleW.argtypes = [wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD]
                    kernel.GetFinalPathNameByHandleW.restype = wintypes.DWORD
                    buf = ctypes.create_unicode_buffer(32768)
                    length = kernel.GetFinalPathNameByHandleW(handle, buf, len(buf), 0)
                    if (not length or length >= len(buf) or not buf.value.startswith("\\\\?\\")
                            or ntpath.normcase(buf.value[4:]) != ntpath.normcase(path)):
                        raise ValueError("file_path_changed")
                    hashed, total = hashlib.sha256(), 0
                    block = ctypes.create_string_buffer(1024 * 1024)
                    while True:
                        size = wintypes.DWORD()
                        if not kernel.ReadFile(handle, block, len(block), ctypes.byref(size), None):
                            raise ValueError("file_read_failed")
                        if not size.value:
                            break
                        total += size.value
                        if total > before[2]:
                            raise ValueError("file_changed")
                        hashed.update(block.raw[:size.value])
                    if total != before[2] or api.inspect(handle, directory=False) != before or api.ancestor_identity(parent) != held[-1][1]:
                        raise ValueError("file_changed")
                    volume, identity = _identity(before)
                    if volume != root["volumeId"]:
                        raise ValueError("file_volume_changed")
                    return {"kind": "file", "bytes": total, "sha256": hashed.hexdigest(), "identity": identity}
                finally:
                    api.close(handle)
        except (OSError, ValueError):
            return {"kind": "unknown", "reason": "unavailable_or_changed"}


def scan_with_backend(manifest, backend):
    """Classify a sampled set with an injected observer; no execution authority."""
    review.validate_manifest(manifest)
    left, right = manifest["sourceRoot"], manifest["destinationRoot"]
    observations = []
    with backend.roots((left, right)):
        for entry in manifest["entries"]:
            item = {"source": backend.file(left, entry["sourceRelativePath"]),
                    "destination": backend.file(right, entry["destinationRelativePath"])}
            if entry.get("identicalRetainedPath"):
                item["retained"] = backend.file(left, entry["identicalRetainedPath"])
            observations.append(item)
    result = review.reconcile(manifest, observations)
    result["observations"] = "sampled_individually_not_atomic"
    result["active_state_root_verified"] = False
    result["canExecute"] = False
    return result


def observe_manifest(manifest, byte_limit):
    return scan_with_backend(manifest, WindowsObserver(byte_limit))
