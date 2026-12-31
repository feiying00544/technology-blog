"""Synthetic checks for deployment planning; no deployment or fixture writes."""
import sys
from pathlib import Path
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import storage_deploy as deploy


class DeploymentPlanTests(unittest.TestCase):
    def test_digest_binds_file_bytes_name_and_source(self):
        base = {"storage/a.py": (b"one", "source-a")}
        digest = deploy.plan(base)["planSha256"]
        for altered in ({"storage/a.py": (b"two", "source-a")},
                        {"storage/b.py": (b"one", "source-a")},
                        {"storage/a.py": (b"one", "source-b")}):
            self.assertNotEqual(digest, deploy.plan(altered)["planSha256"])

    def test_changed_plan_refuses_before_filesystem_writes(self):
        with mock.patch.object(deploy, "checked") as checked:
            with self.assertRaisesRegex(ValueError, "digest mismatch"):
                deploy.deploy({"storage/a.py": (b"changed", "source")}, "0" * 64)
            checked.assert_not_called()

    def test_static_import_closure_includes_function_imports(self):
        modules = {
            "photo_bridge.py": b"from . import first\n",
            "first.py": b"def f():\n    from .second import value\n",
            "second.py": b"value = 1\n",
            "formal_service.py": b"from storage import first\n",
            "formal_runtime.py": b"from storage.second import value\n",
        }
        with mock.patch.object(deploy, "checked", side_effect=lambda path: path), \
             mock.patch.object(Path, "read_bytes", lambda path: modules[path.name]):
            self.assertEqual(deploy.storage_closure(Path("synthetic")),
                             ["__init__", "first", "formal_runtime", "formal_service", "photo_bridge", "second"])

    def test_dynamic_import_refused(self):
        with mock.patch.object(deploy, "checked", side_effect=lambda path: path), \
             mock.patch.object(Path, "read_bytes", return_value=b"__import__('unknown')\n"):
            with self.assertRaisesRegex(ValueError, "dynamic import"):
                deploy.storage_closure(Path("synthetic"))


if __name__ == "__main__":
    unittest.main()
