"""Read-only compatibility checks for the historical cleanup implementation."""
import contextlib
import importlib.util
import inspect
import io
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[3]
LEGACY = ROOT / "AI" / "tools" / "storage" / "legacy"
GO_TOOL = ROOT.parent / "go-tool"
NAMES = (
    "manual_cleanup", "manual_cleanup_flow", "manual_cleanup_directories",
    "manual_cleanup_supplement", "manual_cleanup_supplement_adapter",
    "manual_cleanup_supplement_budget", "manual_cleanup_supplement_status",
)


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class LegacyCompatibilityTest(unittest.TestCase):
    def test_all_old_entries_execute_central_source(self):
        for name in NAMES:
            with self.subTest(name=name):
                module = load("compat_" + name, GO_TOOL / "build" / (name + ".py"))
                self.assertEqual(Path(module.__file__), LEGACY / (name + ".py"))
                functions = [value for value in vars(module).values()
                             if callable(value) and hasattr(value, "__code__")
                             and value.__module__ == module.__name__]
                self.assertTrue(functions)
                self.assertTrue(all(Path(inspect.unwrap(fn).__code__.co_filename) == LEGACY / (name + ".py")
                                    for fn in functions))

    def test_project_and_generated_command_remain_on_go_tool(self):
        core = load("compat_core_paths", GO_TOOL / "build" / "manual_cleanup.py")
        self.assertEqual(core.PROJECT, GO_TOOL)
        self.assertEqual(core.VERIFY, GO_TOOL / "verify")
        self.assertIn(str(GO_TOOL / "build" / "manual_cleanup.py"), core.command_line("--manual"))
        with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as exit_code:
            core.main(["--help"])
        self.assertEqual(exit_code.exception.code, 0)

    def test_lazy_modules_and_budget_resolve_to_reviewed_paths(self):
        core = load("compat_core_dependencies", GO_TOOL / "build" / "manual_cleanup.py")
        _, flow, directories = core.directory_services()
        engine = core.supplement_engine_ready()
        adapter = core.supplement_adapter()
        status = core.supplement_status_service()
        supplement_budget = engine._budget_module(core)
        for module, name in ((flow, "manual_cleanup_flow"),
                             (directories, "manual_cleanup_directories"),
                             (engine, "manual_cleanup_supplement"),
                             (adapter, "manual_cleanup_supplement_adapter"),
                             (status, "manual_cleanup_supplement_status"),
                             (supplement_budget, "manual_cleanup_supplement_budget")):
            self.assertEqual(Path(module.__file__), LEGACY / (name + ".py"))
        old_path = sys.path[:]
        try:
            budget = core.budget_modules()
            for module in (budget, budget.budget, budget.test_cache_seed, budget.run_worktree_budget):
                self.assertEqual(Path(module.__file__).resolve().parent, GO_TOOL / "tests")
        finally:
            sys.path[:] = old_path

    def test_error_source_includes_central_budget_and_rejects_other_paths(self):
        core = load("compat_core_errors", GO_TOOL / "build" / "manual_cleanup.py")
        engine = core.supplement_engine_ready()
        budget = engine._budget_module(core)
        fake_core = SimpleNamespace(PROJECT=GO_TOOL, valid_path=lambda path: None)
        try:
            budget._targets(fake_core, [])
        except ValueError as exc:
            location = core.supplement_failure_source(exc)
        self.assertEqual(location["module"], "manual_cleanup_supplement_budget")
        self.assertEqual(location["function"], "_targets")
        try:
            exec(compile("raise ValueError()", "untrusted/manual_cleanup_supplement_budget.py", "exec"), {})
        except ValueError as exc:
            self.assertIsNone(core.supplement_failure_source(exc))

    def test_unrelated_cached_budget_module_is_rejected(self):
        core = load("compat_core_wrong_budget", GO_TOOL / "build" / "manual_cleanup.py")
        for name in ("run_verify_budget", "run_storage_budget", "test_cache_seed", "run_worktree_budget"):
            with self.subTest(name=name), patch.dict(sys.modules, {name: SimpleNamespace(__file__="untrusted.py")}):
                with self.assertRaisesRegex(RuntimeError, "Unexpected storage budget module location"):
                    core.budget_modules()


if __name__ == "__main__":
    unittest.main()
