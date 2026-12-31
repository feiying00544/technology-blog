"""Admission for new V2 manual-cleanup supplement control files.

The caller owns the non-reentrant manual-cleanup operation lock and must use
exclusive creation, flush and fsync while this guard remains active.
"""
import contextlib
import ntpath
import os
import re
import shutil

_GIB = 1024 ** 3
_NAME = re.compile(
    r"directory-supplement-(plan|recovery|receipt)-([0-9a-f]{64}-[0-9a-f]{64})"
    r"\.(json|jsonl)\Z"
)


def _targets(core, targets):
    root = str(core.PROJECT / ".local" / "preserved" / "manual-cleanup-supplements")
    core.valid_path(root)
    if not isinstance(targets, (list, tuple)) or not targets:
        raise ValueError("At least one exact control target is required")
    names, kinds, stems = set(), set(), set()
    for target in targets:
        raw = os.fspath(target)
        core.valid_path(raw)
        if ntpath.dirname(raw) != root:
            raise ValueError("Control target must be a direct child of the exact root")
        name = ntpath.basename(raw)
        match = _NAME.fullmatch(name)
        if not match or (match[1] == "receipt") != (match[3] == "jsonl"):
            raise ValueError("Invalid supplement control filename")
        if name.casefold() in names or match[1] in kinds:
            raise ValueError("Duplicate control target")
        names.add(name.casefold())
        kinds.add(match[1])
        stems.add(match[2])
    if len(stems) != 1:
        raise ValueError("Control targets must share one identity")
    return root


def _identity(core, guard, path):
    handle = guard.dirs[core.key(path)]
    held = core.get_info(handle, True)[:2]
    probe, data = core.open_handle(path, directory=True)
    try:
        if data[:2] != held or core.get_info(probe, True)[:2] != held:
            raise ValueError("Control directory identity changed")
    finally:
        core.K.CloseHandle(probe)
    return held


@contextlib.contextmanager
def control_write_guard(core, targets, reserve_bytes, reserve_files, *, create_control_root=False):
    """Hold admission and parent handles for exclusive creation of exact controls.

    The reservation must cover all intended writes, including the complete
    future receipt. This function never creates or takes an operation lock.
    """
    root = _targets(core, targets)
    if type(create_control_root) is not bool:
        raise ValueError("Invalid control-root creation flag")
    if (type(reserve_bytes) is not int or reserve_bytes <= 0 or
            type(reserve_files) is not int or reserve_files < len(targets)):
        raise ValueError("Invalid control reservation")
    budget = core.budget_modules()
    parent = ntpath.dirname(root)
    guard = core.Guard()
    try:
        with budget.run_worktree_budget.shared_write_guard(
                core.PROJECT, reserve_bytes, reserve_files) as shared:
            guard.directory(parent)
            parent_id = _identity(core, guard, parent)
            exists = core.exists_checked(root)
            if not exists and not create_control_root:
                raise ValueError("Supplement control root is missing")
            if exists:
                guard.directory(root)
                root_id = _identity(core, guard, root)
                if root_id == parent_id:
                    raise ValueError("Aliased supplement control root")
            inventory = budget.inventory(root, exclude_test_runs=False, allow_missing=True)
            if (inventory.get("root") != root or inventory.get("complete") is not True or
                    inventory.get("skipped_links") != 0 or
                    inventory.get("missing", False) == exists):
                raise ValueError("Incomplete or changed supplement inventory")
            snapshot = shared["snapshot"]
            if snapshot.get("complete") is not True:
                raise ValueError("Incomplete shared inventory")
            totals = {"complete": True}
            for key in ("bytes", "files"):
                values = (snapshot.get(key), inventory.get(key))
                if any(type(value) is not int or value < 0 for value in values):
                    raise ValueError("Invalid inventory totals")
                totals[key] = sum(values)
            decision = budget.decide(totals, reserve_bytes, reserve_files)
            if decision.get("complete") is not True or decision.get("blocked") is not False:
                raise ValueError("Supplement control storage limit")
            threshold = max(10 * _GIB, 2 * reserve_bytes)
            for volume in ("C:\\", str(core.PROJECT)):
                if shutil.disk_usage(volume).free <= threshold:
                    raise ValueError("Insufficient free space for supplement controls")
            if _identity(core, guard, parent) != parent_id:
                raise ValueError("Control parent identity changed")
            if not exists:
                os.mkdir(core.extended(root))
                guard.directory(root)
                root_id = _identity(core, guard, root)
                if root_id == parent_id:
                    raise ValueError("Aliased supplement control root")
            if _identity(core, guard, root) != root_id:
                raise ValueError("Control directory identity changed")
            for target in targets:
                if core.exists_checked(os.fspath(target)):
                    raise ValueError("Supplement control target already exists")
            yield decision
    finally:
        guard.close()
