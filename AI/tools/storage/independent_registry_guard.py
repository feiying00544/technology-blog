"""Read and pin existing archive registrations under the caller's lock.

The caller must hold the existing coordination lock for every check and while
moving each chunk. No control directory or record is created by this module.
"""
from contextlib import ExitStack
import ntpath
import os
import re
import stat

from .independent_registry import conflicts, index_manifest
from .independent_windows import observe_file_identity, pinned_directory_chain, pinned_json


_DIGEST = re.compile(r"[0-9a-f]{64}\Z")
_MAX_RECORDS = 1_000_000


def _key(path):
    return ntpath.normcase(path).casefold()


def _entry_info(entry):
    info = entry.stat(follow_symlinks=False)
    if entry.is_symlink() or getattr(info, "st_file_attributes", 0) & 0x400:
        raise ValueError("registry_reparse")
    return info


def _manifests(root):
    pending, paths, visited = [root], [], set()
    while pending:
        directory = pending.pop()
        key = _key(directory)
        if key in visited or len(visited) >= _MAX_RECORDS:
            raise ValueError("registry_ambiguous")
        visited.add(key)
        with pinned_directory_chain(directory):
            with os.scandir(directory) as iterator:
                for entry in iterator:
                    info = _entry_info(entry)
                    if stat.S_ISDIR(info.st_mode):
                        pending.append(entry.path)
                    elif entry.name.casefold() == "manifest.json":
                        if not stat.S_ISREG(info.st_mode) or len(paths) >= _MAX_RECORDS:
                            raise ValueError("registry_invalid")
                        paths.append(entry.path)
    return paths


def _identity(path):
    return observe_file_identity(path)


class RegistryGuard:
    def __init__(self, state_root, selected_index):
        self.root = state_root
        self.selected = selected_index
        self._stack = ExitStack()
        self._records = {}

    def close(self):
        self._stack.close()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def _formal(self):
        seen = set()
        for path in _manifests(self.root):
            key = _key(path)
            if key in seen:
                raise ValueError("registry_ambiguous")
            seen.add(key)
            with pinned_directory_chain(ntpath.dirname(path)):
                if key not in self._records:
                    value, identity = self._stack.enter_context(pinned_json(path, 512 * 1024 * 1024, with_identity=True))
                    if _identity(path) != identity:
                        raise ValueError("registry_changed")
                    index = index_manifest(value)
                    if conflicts(self.selected, index):
                        raise ValueError("registry_conflict")
                    self._records[key] = identity
                elif _identity(path) != self._records[key]:
                    raise ValueError("registry_changed")
        if seen != self._records.keys():
            raise ValueError("registry_changed")

    def _active(self):
        base = ntpath.join(self.root, ".ordinary-active")
        try:
            info = os.lstat(base)
        except FileNotFoundError:
            return
        if not stat.S_ISDIR(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ValueError("active_registry_invalid")
        with pinned_directory_chain(base):
            with os.scandir(base) as iterator:
                entries = list(iterator)
            if len(entries) > _MAX_RECORDS:
                raise ValueError("active_registry_invalid")
            for entry in entries:
                info = _entry_info(entry)
                if not stat.S_ISDIR(info.st_mode) or not _DIGEST.fullmatch(entry.name):
                    raise ValueError("active_registry_invalid")
                with pinned_directory_chain(entry.path):
                    active_path = ntpath.join(entry.path, "active.json")
                    with pinned_json(active_path, 64 * 1024 * 1024) as active:
                        if (type(active.get("schemaVersion")) is not int or active["schemaVersion"] != 1
                                or active.get("digest") != entry.name):
                            raise ValueError("active_registry_invalid")
                        index = index_manifest(active.get("manifest"))
                    result_path = ntpath.join(entry.path, "result.json")
                    try:
                        os.lstat(result_path)
                    except FileNotFoundError:
                        state = None
                    else:
                        with pinned_json(result_path, 64 * 1024 * 1024) as result:
                            if (type(result.get("schemaVersion")) is not int or result["schemaVersion"] != 1
                                    or result.get("approvalDigest") != entry.name
                                    or result.get("state") not in ("completed", "failed", "partial")):
                                raise ValueError("active_registry_invalid")
                            state = result["state"]
                    if state != "completed" and conflicts(self.selected, index):
                        raise ValueError("active_registry_conflict")

    def check(self):
        self._active()
        self._formal()
