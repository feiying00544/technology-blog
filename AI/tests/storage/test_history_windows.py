"""Memory-only identity comparison checks; no native calls are made."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from AI.tools.storage import history_windows


class WindowsIdentityTest(unittest.TestCase):
    def test_copy_rejects_unpinned_acl_before_opening_any_handle(self):
        with patch.object(history_windows, "WindowsHandles") as handles:
            with self.assertRaisesRegex(ValueError, "invalid_file_acl"):
                history_windows.copy_verified(r"F:\source", 1, "a" * 64, 1, (), "target", "invalid")
            handles.assert_not_called()

    def test_mutex_name_is_canonical_for_the_project(self):
        self.assertEqual(history_windows.domain_mutex_name(r"F:\Project"),
                         history_windows.domain_mutex_name(r"f:/project"))
        self.assertNotEqual(history_windows.domain_mutex_name(r"F:\Project"),
                            history_windows.domain_mutex_name(r"F:\Project2"))
        with self.assertRaises(ValueError):
            history_windows.domain_mutex_name(r"F:\project\..\other")

    def test_stable_identity_allows_directory_timestamp_changes_only(self):
        initial = (1, 2, 0, 16, 100, 101, "acl")
        self.assertEqual(history_windows._stable(initial), history_windows._stable((1, 2, 0, 16, 200, 201, "acl")))
        self.assertNotEqual(history_windows._stable(initial), history_windows._stable((1, 3, 0, 16, 100, 101, "acl")))
        self.assertNotEqual(history_windows._stable(initial), history_windows._stable((1, 2, 0, 16, 100, 101, "other")))

    def test_busy_abandoned_and_reentrant_mutex_fail_closed(self):
        class Fn:
            def __init__(self, value): self.value = value; self.calls = []
            def __call__(self, *args): self.calls.append(args); return self.value
        class Kernel:
            def __init__(self, status):
                self.CreateMutexW = Fn(1)
                self.WaitForSingleObject = Fn(status)
                self.ReleaseMutex = Fn(1)
                self.CloseHandle = Fn(1)
        for status, error in ((258, "history_domain_busy"), (128, "history_domain_lease_abandoned")):
            kernel = Kernel(status)
            with patch.object(history_windows.ctypes, "WinDLL", return_value=kernel):
                with self.assertRaisesRegex(ValueError, error):
                    with history_windows.domain_lease(r"F:\project"): pass
            self.assertEqual(kernel.WaitForSingleObject.calls[0][1], 0)
            self.assertEqual(len(kernel.ReleaseMutex.calls), int(status == 128))
        kernel = Kernel(0)
        with patch.object(history_windows.ctypes, "WinDLL", return_value=kernel):
            with history_windows.domain_lease(r"F:\project"):
                with self.assertRaisesRegex(ValueError, "history_domain_busy"):
                    with history_windows.domain_lease(r"F:\PROJECT"): pass


if __name__ == "__main__":
    unittest.main()
