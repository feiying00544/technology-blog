"""Registry guard tests with fake directory entries and in-memory records."""
from contextlib import contextmanager, nullcontext
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.storage import independent_registry_guard as subject


class FormalTests(unittest.TestCase):
    def test_pins_new_record_once_and_rejects_disappearance(self):
        closed = []
        @contextmanager
        def record(*args, **kwargs):
            try:
                yield {"synthetic": True}, (7, 9)
            finally:
                closed.append(True)
        names = [[r"F:\state\batch\manifest.json"], [r"F:\state\batch\manifest.json"], []]
        with mock.patch.object(subject, "_manifests", side_effect=names), \
             mock.patch.object(subject, "pinned_directory_chain", return_value=nullcontext()), \
             mock.patch.object(subject, "pinned_json", side_effect=record) as opened, \
             mock.patch.object(subject, "_identity", return_value=(7, 9)), \
             mock.patch.object(subject, "index_manifest", return_value="other"), \
             mock.patch.object(subject, "conflicts", return_value=False):
            with subject.RegistryGuard(r"F:\state", "selection") as guard:
                guard._formal()
                guard._formal()
                self.assertEqual(opened.call_count, 1)
                self.assertEqual(closed, [])
                with self.assertRaisesRegex(ValueError, "registry_changed"):
                    guard._formal()
            self.assertEqual(closed, [True])

    def test_registered_conflict_refuses(self):
        with mock.patch.object(subject, "_manifests", return_value=[r"F:\state\manifest.json"]), \
             mock.patch.object(subject, "pinned_directory_chain", return_value=nullcontext()), \
             mock.patch.object(subject, "pinned_json", return_value=nullcontext(({}, (7, 9)))), \
             mock.patch.object(subject, "_identity", return_value=(7, 9)), \
             mock.patch.object(subject, "index_manifest", return_value="other"), \
             mock.patch.object(subject, "conflicts", return_value=True):
            with subject.RegistryGuard(r"F:\state", "selection") as guard:
                with self.assertRaisesRegex(ValueError, "registry_conflict"):
                    guard._formal()


class ActiveTests(unittest.TestCase):
    def test_completed_is_inactive_but_partial_conflicts(self):
        digest = "a" * 64
        entry = SimpleNamespace(name=digest, path=r"F:\state\.ordinary-active" + "\\" + digest)
        info = SimpleNamespace(st_mode=0o040000, st_file_attributes=0)
        for state in ("completed", "partial"):
            active = {"schemaVersion": 1, "digest": digest, "manifest": {}}
            result = {"schemaVersion": 1, "approvalDigest": digest, "state": state}
            fake_os = SimpleNamespace(lstat=lambda path: info,
                                      scandir=lambda path: nullcontext(iter([entry])))
            def record(path, *args, **kwargs):
                return nullcontext(active if path.endswith("active.json") else result)
            with mock.patch.object(subject, "os", fake_os), \
                 mock.patch.object(subject, "_entry_info", return_value=info), \
                 mock.patch.object(subject, "pinned_directory_chain", return_value=nullcontext()), \
                 mock.patch.object(subject, "pinned_json", side_effect=record), \
                 mock.patch.object(subject, "index_manifest", return_value="other"), \
                 mock.patch.object(subject, "conflicts", return_value=True):
                guard = subject.RegistryGuard(r"F:\state", "selection")
                if state == "completed":
                    guard._active()
                else:
                    with self.assertRaisesRegex(ValueError, "active_registry_conflict"):
                        guard._active()


if __name__ == "__main__":
    unittest.main()
