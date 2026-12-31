"""Mock the Windows native boundary; never open or move real paths."""
from contextlib import contextmanager
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from AI.tools.storage import formal_windows_mover
from test_formal_approval import Guard
from test_formal_engine import fixture, observations


class Api:
    def __init__(self, info):
        self.info = info

    def inspect(self, handle, *, directory):
        return self.info


def setup_adapter():
    adapter = object.__new__(formal_windows_mover.WindowsMover)
    adapter.guard, adapter.manifest = Guard(), fixture()
    return adapter


class NativeMoverTest(unittest.TestCase):
    def test_rename_requires_distinct_keeper_and_absent_destination(self):
        adapter = setup_adapter()
        before = observations()[0]
        before["source"]["identity"] = "windows-volume-1234abcd:0000000000000001"
        before["retained"]["identity"] = "windows-volume-1234abcd:0000000000000002"
        parent = (0x1234abcd, 10, 0, 0, 0, 0, "acl")
        payload = (0x1234abcd, 1, 3, 0, 0, 0, "acl")
        keeper = (0x1234abcd, 2, 3, 0, 0, 0, "acl")
        calls = []

        @contextmanager
        def directory(path):
            yield Api(parent), path, ()

        @contextmanager
        def file(path, size, digest):
            info = keeper if "keeper" in path else payload
            yield Api(info), path, info

        class Rename:
            def rename(self, *args):
                calls.append(args)

        with patch.object(formal_windows_mover, "pinned_directory_chain", directory), \
             patch.object(formal_windows_mover, "exclusive_file", file), \
             patch.object(formal_windows_mover, "NativeRename", Rename), \
             patch.object(formal_windows_mover, "path_is_absent", return_value=True):
            adapter._held_move(0, before, "archive", False)
            self.assertEqual(calls, [])
            adapter._held_move(0, before, "archive", True)
            self.assertEqual(len(calls), 1)
            before["retained"]["identity"] = before["source"]["identity"]
            with self.assertRaises(ValueError):
                adapter._held_move(0, before, "archive", True)
            self.assertEqual(len(calls), 1)
        before["retained"]["identity"] = "windows-volume-1234abcd:0000000000000002"
        with patch.object(formal_windows_mover, "pinned_directory_chain", directory), \
             patch.object(formal_windows_mover, "exclusive_file", file), \
             patch.object(formal_windows_mover, "NativeRename", Rename), \
             patch.object(formal_windows_mover, "path_is_absent", return_value=False):
            with self.assertRaises(ValueError):
                adapter._held_move(0, before, "archive", True)
        self.assertEqual(len(calls), 1)

        # Important unique files may have no identical retained copy.
        adapter.manifest["entries"][0].pop("identicalRetainedPath")
        before.pop("retained")
        with patch.object(formal_windows_mover, "pinned_directory_chain", directory), \
             patch.object(formal_windows_mover, "exclusive_file", file), \
             patch.object(formal_windows_mover, "NativeRename", Rename), \
             patch.object(formal_windows_mover, "path_is_absent", return_value=True):
            adapter._held_move(0, before, "archive", True)
        self.assertEqual(len(calls), 2)


if __name__ == "__main__":
    unittest.main()
