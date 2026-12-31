"""Synthetic in-memory 28-batch confirmation and execution scale check."""
from contextlib import contextmanager, nullcontext
import builtins
import io
import json
import ntpath
import os
from pathlib import Path
import sys
import time
from types import SimpleNamespace
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from storage import ordinary_execute, ordinary_manual
from storage.ordinary_scan import _ancestors
from storage.ordinary_snapshot import Entry, summarize
from storage.project_policy import batch_id, session_scope


@contextmanager
def no_file_writes():
    """Count and reject standard Python file-write and fsync attempts."""
    counts = {"file_write_open_attempts": 0, "os_write_calls": 0, "fsync_calls": 0}
    builtin_open, io_open, os_open = builtins.open, io.open, os.open

    def checked_open(original):
        def invoke(file, mode="r", *args, **kwargs):
            if isinstance(mode, str) and any(flag in mode for flag in "wax+"):
                counts["file_write_open_attempts"] += 1
                raise AssertionError("file write open attempted during synthetic test")
            return original(file, mode, *args, **kwargs)
        return invoke

    def checked_os_open(path, flags, *args, **kwargs):
        write_flags = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND
        if flags & write_flags:
            counts["file_write_open_attempts"] += 1
            raise AssertionError("os.open write attempted during synthetic test")
        return os_open(path, flags, *args, **kwargs)

    def reject_write(*args, **kwargs):
        counts["os_write_calls"] += 1
        raise AssertionError("os.write attempted during synthetic test")

    def reject_fsync(*args, **kwargs):
        counts["fsync_calls"] += 1
        raise AssertionError("os.fsync attempted during synthetic test")

    with mock.patch.object(builtins, "open", checked_open(builtin_open)), \
         mock.patch.object(io, "open", checked_open(io_open)), \
         mock.patch.object(os, "open", checked_os_open), \
         mock.patch.object(os, "write", reject_write), \
         mock.patch.object(os, "fsync", reject_fsync):
        yield counts


class Tty(io.StringIO):
    def __init__(self, value=""):
        super().__init__(value)
        self.reads = 0

    def isatty(self):
        return True

    def readline(self, *args):
        self.reads += 1
        return super().readline(*args)


class FakeGuard:
    def __init__(self):
        self.segments = 0

    def segment(self):
        self.segments += 1
        return nullcontext()


class FakeApi:
    def __init__(self, prepared):
        root = prepared.scope.archived
        self.items = {}
        self.children = {}
        self.enumerations = 0
        for item in prepared.records:
            path = ntpath.join(root, item.relative) if item.relative else root
            self.items[path] = item
            if item.directory:
                self.children[path] = {}
        for path, item in self.items.items():
            if path != root:
                self.children[ntpath.dirname(path)][ntpath.basename(path)] = item.directory

    def open(self, path, **kwargs):
        return path

    def close(self, handle):
        pass

    def ancestor_identity(self, handle):
        return 1, len(handle)

    def inspect(self, handle, *, directory):
        item = self.items[handle]
        return (item.volume, item.file_id, item.size, item.attributes,
                item.write_time, item.change_time, item.security_sha256)

    def entries(self, path):
        self.enumerations += 1
        return iter(list(self.children[path].items()))

    def dispose(self, path):
        self.items.pop(path)
        parent = ntpath.dirname(path)
        if parent in self.children:
            self.children[parent].pop(ntpath.basename(path))


class FakeBackend:
    def __init__(self, prepared):
        self.prepared = {batch_id(item.scope): item for item in prepared}
        self.active = None
        self.leases = 0
        self.enumerations = 0
        self.git_segments = 0

    def prepare(self, scope):
        self.leases += 1
        return nullcontext(self.prepared[batch_id(scope)])

    def execute(self, prepared, digest):
        self.active = FakeApi(prepared)
        guard = FakeGuard()
        result = ordinary_execute.execute(prepared.scope, prepared.records, prepared.ancestors,
                                          digest, self.active, guard)
        self.enumerations += self.active.enumerations
        self.git_segments += guard.segments
        self.active = None
        return result


class ScaleTests(unittest.TestCase):
    def test_write_interception_rejects_synthetic_attempts(self):
        with no_file_writes() as counts:
            with self.assertRaises(AssertionError):
                open("synthetic", "w")
            with self.assertRaises(AssertionError):
                Path("synthetic").open("w")
            with self.assertRaises(AssertionError):
                os.open("synthetic", os.O_WRONLY | os.O_CREAT)
            with self.assertRaises(AssertionError):
                os.write(123, b"synthetic")
            with self.assertRaises(AssertionError):
                os.fsync(123)
        self.assertEqual(counts, {"file_write_open_attempts": 3, "os_write_calls": 1, "fsync_calls": 1})

    def test_28_batches_one_confirmation(self):
        with no_file_writes() as counts:
            statistics = self.run_synthetic_scale()
        self.assertEqual(counts, {"file_write_open_attempts": 0, "os_write_calls": 0, "fsync_calls": 0})
        statistics.update(counts)
        print(json.dumps(statistics))

    def run_synthetic_scale(self):
        start = time.perf_counter()
        batch_count, total_files, total_dirs = 28, 131411, 10000
        total_bytes = int(14.49 * (1024 ** 3))
        file_base, file_extra = divmod(total_files, batch_count)
        dir_base, dir_extra = divmod(total_dirs, batch_count)
        byte_base, byte_extra = divmod(total_bytes, total_files)
        prepared = []
        file_number = 0
        for number in range(batch_count):
            scope = session_scope(r"F:\code\go-tool", "verify", f"session-scale-{number:02d}")
            files = file_base + (number < file_extra)
            dirs = dir_base + (number < dir_extra)
            origin = number * 200000 + 1
            records = [Entry("", True, 1, origin, 0, 16, 1, 1, "a" * 64)]
            for index in range(dirs - 1):
                records.append(Entry(f"d{index:04d}", True, 1, origin + index + 1, 0, 16, 1, 1, "a" * 64))
            for index in range(files):
                size = byte_base + (file_number < byte_extra)
                relative = f"d{index % (dirs - 1):04d}\\f{index:05d}"
                records.append(Entry(relative, False, 1, origin + dirs + index, size, 0, 2, 2, "b" * 64))
                file_number += 1
            ancestors = tuple((1, len(path)) for path in _ancestors(scope.archived))
            summary = dict(summarize(scope, records, ancestors), state="ready")
            prepared.append(SimpleNamespace(scope=scope, records=records, ancestors=ancestors, summary=summary))
        preview_done = time.perf_counter()
        backend = FakeBackend(prepared)
        requested = [(batch_id(item.scope), item.summary["selection_sha256"]) for item in prepared]
        terminal, output = Tty("DELETE\n"), Tty()
        with mock.patch.object(ordinary_manual.sys, "stdin", terminal), \
             mock.patch.object(ordinary_manual.sys, "stdout", output), \
             mock.patch.object(ordinary_execute, "_entries", side_effect=lambda path: backend.active.entries(path)), \
             mock.patch.object(ordinary_execute, "path_is_absent", return_value=True):
            result = ordinary_manual.run(r"F:\code\go-tool", requested, backend)
        end = time.perf_counter()
        self.assertEqual(result, {"state": "completed", "confirmed_removed": total_files + total_dirs})
        self.assertEqual(terminal.reads, 1)
        self.assertEqual(backend.leases, batch_count)
        self.assertEqual(backend.enumerations, 2 * total_dirs)
        observed_files = sum(item.summary["files"] for item in prepared)
        observed_dirs = sum(item.summary["dirs"] for item in prepared)
        observed_bytes = sum(item.summary["logical_bytes"] for item in prepared)
        self.assertEqual((len(prepared), observed_files, observed_dirs, observed_bytes),
                         (batch_count, total_files, total_dirs, total_bytes))
        return {"batches": len(prepared), "files": observed_files, "dirs": observed_dirs,
                "logical_bytes": observed_bytes, "preview_seconds": round(preview_done - start, 3),
                "execution_seconds": round(end - preview_done, 3), "total_seconds": round(end - start, 3),
                "confirmations": terminal.reads, "batch_leases_simulated": backend.leases,
                "directory_enumerations_simulated": backend.enumerations,
                "git_index_segments_simulated": backend.git_segments}


if __name__ == "__main__":
    unittest.main()
