"""Bounded metadata scan of one explicit ordinary-session directory.

The scan is not an ownership proof or deletion authorization. Callers must
validate the independent producer handoff and the repository index separately.
"""
import ntpath
import os
import stat

from .ordinary_snapshot import Entry, MAX_ENTRIES, summarize
from .project_policy import batch_id


MAX_DEPTH = 128
_PROTECTED_NAMES = {".git", ".local", ".run-tests-owned", "marker.dpapi", "coordination.lock", "build.dpapi"}


def _entries(path):
    items = []
    with os.scandir("\\\\?\\" + path) as entries:
        for item in entries:
            name = item.name
            if (not name or name in (".", "..") or any(c in name for c in "\\/:")
                    or name.endswith((".", " ")) or name.casefold() in _PROTECTED_NAMES):
                raise ValueError("invalid directory entry")
            info = item.stat(follow_symlinks=False)
            if info.st_file_attributes & 0x400:
                raise ValueError("reparse entry")
            if stat.S_ISDIR(info.st_mode):
                is_directory = True
            elif stat.S_ISREG(info.st_mode):
                is_directory = False
            else:
                raise ValueError("unsupported entry")
            items.append((name, is_directory))
            if len(items) > MAX_ENTRIES:
                raise ValueError("entry limit exceeded")
    items.sort(key=lambda item: ntpath.normcase(item[0]))
    return iter(items)


def _ancestors(path):
    result = []
    current = ntpath.dirname(path)
    while True:
        result.append(current)
        parent = ntpath.dirname(current)
        if parent == current:
            return list(reversed(result))
        current = parent


def scan_tree(scope, api, *, source=False):
    """Return one in-memory snapshot and guarded ancestor identities."""
    batch_id(scope)
    selected_path = scope.source if source else scope.archived
    handles, frames, records, ancestors = [], [], [], []
    try:
        for parent in _ancestors(selected_path):
            handle = api.open(parent, directory=True, ancestor=True)
            handles.append(handle)
            identity = api.ancestor_identity(handle)
            if ancestors and identity[0] != ancestors[0][0]:
                raise ValueError("cross-volume ancestor")
            ancestors.append(identity)
        handle = api.open(selected_path, directory=True)
        handles.append(handle)
        info = api.inspect(handle, directory=True)
        if not ancestors or info[0] != ancestors[0][0]:
            raise ValueError("cross-volume root")
        records.append(Entry("", True, *info))
        frames.append((selected_path, "", handle, info, _entries(selected_path)))
        while frames:
            path, relative, handle, before, iterator = frames[-1]
            try:
                name, is_directory = next(iterator)
            except StopIteration:
                if api.inspect(handle, directory=True) != before:
                    raise ValueError("directory changed during scan")
                frames.pop()
                api.close(handles.pop())
                continue
            if len(records) >= MAX_ENTRIES:
                raise ValueError("entry limit exceeded")
            child_relative = ntpath.join(relative, name) if relative else name
            child = ntpath.join(path, name)
            obj = api.open(child, directory=is_directory)
            handles.append(obj)
            info = api.inspect(obj, directory=is_directory)
            if info[0] != ancestors[0][0]:
                raise ValueError("cross-volume entry")
            records.append(Entry(child_relative, is_directory, *info))
            if is_directory:
                if len(frames) >= MAX_DEPTH:
                    raise ValueError("directory depth exceeded")
                frames.append((child, child_relative, obj, info, _entries(child)))
            else:
                api.close(handles.pop())
        return records, tuple(ancestors), summarize(scope, records, ancestors)
    finally:
        for handle in reversed(handles):
            api.close(handle)
