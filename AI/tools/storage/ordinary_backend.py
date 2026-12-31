"""Bind live ordinary-session inspection to its producer control record."""
from contextlib import contextmanager
from dataclasses import dataclass
import hmac
import subprocess

from . import ordinary_execute, ordinary_store
from .ordinary_git import GitIndexGuard
from .ordinary_scan import _ancestors, scan_tree
from .ordinary_windows import WindowsHandles, batch_lease
from .project_policy import batch_id, scope_from_batch


@dataclass(frozen=True)
class Prepared:
    scope: object
    records: list
    ancestors: tuple
    summary: dict
    guard: object
    api: object
    control_proof: tuple


class Backend:
    def __init__(self, api=None):
        self.api = api if api is not None else WindowsHandles()

    @contextmanager
    def prepare(self, scope):
        with batch_lease(scope):
            identity, signed, control_proof = ordinary_store.load(scope, self.api)
            guard = GitIndexGuard(scope, self.api)
            records, ancestors, current = scan_tree(scope, self.api)
            guard.check()
            if (not records or (records[0].volume, records[0].file_id) != identity or
                    any(current[key] != signed[key] for key in ("files", "dirs", "logical_bytes")) or
                    not hmac.compare_digest(current["selection_sha256"], signed["selection_sha256"])):
                raise ValueError("ordinary scope changed")
            yield Prepared(scope, records, ancestors, dict(current, state="ready"), guard, self.api, control_proof)

    def execute(self, prepared, digest):
        result = ordinary_execute.execute(prepared.scope, prepared.records, prepared.ancestors,
                                          digest, prepared.api, prepared.guard)
        if result["state"] == "completed":
            try:
                with prepared.guard.segment():
                    ordinary_store.consume(prepared.scope, prepared.control_proof, prepared.api)
            except (OSError, ValueError, RuntimeError):
                return {"state": "partial", "confirmed_removed": result["confirmed_removed"],
                        "reason": "binding_retained_or_unconfirmed"}
        return result

    def list(self, root):
        batches = []
        selectors, blocked = ordinary_store.list_selectors(root, self.api)
        for selector in selectors:
            scope = scope_from_batch(root, selector)
            entry = {"batch": batch_id(scope), "project": scope.project,
                     "area": scope.area, "task": scope.task, "path": scope.archived,
                     "files": 0, "dirs": 0, "logical_bytes": 0, "selection_sha256": "0" * 64,
                     "state": "blocked", "reason": "binding_unavailable"}
            try:
                with batch_lease(scope):
                    identity, signed, _ = ordinary_store.load(scope, self.api)
                    handles = []
                    try:
                        for parent in _ancestors(scope.archived):
                            handles.append(self.api.open(parent, directory=True, ancestor=True))
                        target = self.api.open(scope.archived, directory=True, ancestor=True)
                        handles.append(target)
                        if self.api.ancestor_identity(target) != identity:
                            entry.update(state="changed", reason="root_identity_changed")
                        else:
                            entry.update(signed, state="ready", reason="scope_rechecked_on_confirmation")
                    finally:
                        for handle in reversed(handles):
                            self.api.close(handle)
            except FileNotFoundError:
                entry.update(state="changed", reason="root_or_binding_missing")
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
                pass
            batches.append(entry)
        return {"schema": 1, "batches": batches, "blocked": blocked}
