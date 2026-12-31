"""Guarded per-object operations for one confirmed ordinary-session snapshot.

This module is not a public entry point. The caller must authenticate producer
handoff, perform the interactive confirmation, and hold the per-batch lease.
"""
import hmac
import ntpath
import sys
import time
from contextlib import ExitStack

from .ordinary_scan import _ancestors, _entries
from .ordinary_snapshot import summarize
from .ordinary_windows import path_is_absent


def _metadata(item):
    return (item.volume, item.file_id, item.size, item.attributes,
            item.write_time, item.change_time, item.security_sha256)


def _same_directory(info, item):
    return (info[0], info[1], info[3], info[6]) == (
        item.volume, item.file_id, item.attributes, item.security_sha256)


def _children(path):
    observed = list(_entries(path))
    result = {ntpath.normcase(name): directory for name, directory in observed}
    if len(result) != len(observed):
        raise ValueError("duplicate directory entries")
    return result


def execute(scope, records, ancestors, expected_digest, api, git_guard):
    """Process only the confirmed snapshot, stopping at the first conflict."""
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise RuntimeError("interactive terminal required")
    summary = summarize(scope, records, ancestors)
    if not isinstance(expected_digest, str) or not hmac.compare_digest(summary["selection_sha256"], expected_digest):
        raise ValueError("snapshot changed")
    by_path = {ntpath.normcase(item.relative): item for item in records}
    children = {key: [] for key, item in by_path.items() if item.directory}
    for key, item in by_path.items():
        if key:
            children[ntpath.normcase(ntpath.dirname(item.relative))].append(item)
    for items in children.values():
        items.sort(key=lambda item: (item.directory, ntpath.normcase(item.relative)))
    handles, frames = [], []
    completed = 0
    attempted = False
    failure = None
    segment = None
    segment_count = 0
    segment_started = 0.0

    def close_segment():
        nonlocal segment
        if segment is not None:
            current, segment = segment, None
            current.close()

    def mutation_segment():
        nonlocal segment, segment_count, segment_started
        if segment is not None and (segment_count >= 64 or time.monotonic() - segment_started >= 1.0):
            close_segment()
        if segment is None:
            current = ExitStack()
            current.enter_context(git_guard.segment())
            segment = current
            segment_count = 0
            segment_started = time.monotonic()

    def enter(item):
        close_segment()
        path = ntpath.join(scope.archived, item.relative) if item.relative else scope.archived
        handle = api.open(path, directory=True, delete=True)
        handles.append(handle)
        if api.inspect(handle, directory=True) != _metadata(item):
            raise ValueError("directory changed")
        expected = {ntpath.normcase(ntpath.basename(child.relative)): child.directory
                    for child in children[ntpath.normcase(item.relative)]}
        if _children(path) != expected:
            raise ValueError("directory contents changed")
        frames.append((path, item, handle, iter(children[ntpath.normcase(item.relative)])))

    try:
        outer = _ancestors(scope.archived)
        if len(outer) != len(ancestors):
            raise ValueError("ancestor chain changed")
        for path, expected in zip(outer, ancestors):
            handle = api.open(path, directory=True, ancestor=True)
            handles.append(handle)
            if api.ancestor_identity(handle) != tuple(expected):
                raise ValueError("ancestor changed")
        enter(by_path[""])
        while frames:
            path, directory, parent_handle, iterator = frames[-1]
            if not _same_directory(api.inspect(parent_handle, directory=True), directory):
                raise ValueError("parent changed")
            try:
                item = next(iterator)
            except StopIteration:
                close_segment()
                if _children(path):
                    raise ValueError("directory is not empty")
                mutation_segment()
                attempted = True
                api.dispose(parent_handle)
                api.close(handles.pop())
                if not path_is_absent(path):
                    raise ValueError("endpoint not confirmed")
                frames.pop()
                completed += 1
                attempted = False
                segment_count += 1
                continue
            if item.directory:
                enter(item)
                continue
            target = ntpath.join(scope.archived, item.relative)
            handle = api.open(target, directory=False, delete=True)
            handles.append(handle)
            if api.inspect(handle, directory=False) != _metadata(item):
                raise ValueError("file changed")
            mutation_segment()
            attempted = True
            api.dispose(handle)
            api.close(handles.pop())
            if not path_is_absent(target):
                raise ValueError("endpoint not confirmed")
            completed += 1
            attempted = False
            segment_count += 1
        close_segment()
    except (OSError, ValueError, KeyError, RuntimeError) as error:
        failure = type(error).__name__
    finally:
        try:
            close_segment()
        except (OSError, ValueError, RuntimeError):
            failure = failure or "GitIndexChanged"
        for handle in reversed(handles):
            try:
                api.close(handle)
            except OSError:
                failure = failure or "CloseHandleError"
    if failure:
        result = {"state": "partial" if completed or attempted else "blocked", "confirmed_removed": completed,
                  "reason": "endpoint_unconfirmed" if attempted else failure}
        if attempted:
            result["error_type"] = failure
        return result
    return {"state": "completed", "confirmed_removed": completed}
