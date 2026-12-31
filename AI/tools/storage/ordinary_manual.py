"""Interactive selection and single confirmation for ordinary-session batches.

The caller supplies a trusted backend. This module does not discover a producer,
persist a selection, or establish that a batch is eligible for cleanup.
"""
from contextlib import ExitStack
import sys

from .ordinary_selection import MAX_BATCHES, select
from .project_policy import scope_from_batch


def run(root, requested, backend):
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise RuntimeError("interactive terminal required")
    if not isinstance(requested, (list, tuple)) or not 1 <= len(requested) <= MAX_BATCHES:
        raise ValueError("invalid selection count")
    with ExitStack() as leases:
        prepared = {}
        for pair in requested:
            if (not isinstance(pair, (tuple, list)) or len(pair) != 2 or
                    not isinstance(pair[0], str) or pair[0] in prepared):
                raise ValueError("invalid or duplicate selection")
            scope = scope_from_batch(root, pair[0])
            prepared[pair[0]] = leases.enter_context(backend.prepare(scope))
        selected = select(root, requested, {key: value.summary for key, value in prepared.items()})
        print("本次确认范围：")
        for item in selected:
            print(f"- {item.scope.project} | {item.scope.archived} | "
                  f"文件 {item.files} | 目录 {item.dirs} | 逻辑字节 {item.logical_bytes}")
        print(f"合计：批次 {len(selected)} | 文件 {sum(item.files for item in selected)} | "
              f"目录 {sum(item.dirs for item in selected)} | "
              f"逻辑字节 {sum(item.logical_bytes for item in selected)}")
        print("批次全部完成后，仅回收该批次未变化的普通绑定；中断或异常时保留待核对。")
        print("确认永久删除上述批次？输入 DELETE 确认，其他输入取消：", end="", flush=True)
        if sys.stdin.readline().strip() != "DELETE":
            return {"state": "cancelled", "confirmed_removed": 0}
        total = 0
        for item in selected:
            result = backend.execute(prepared[item.batch], item.selection_sha256)
            count = result.get("confirmed_removed")
            if type(count) is not int or count < 0:
                raise ValueError("invalid execution result")
            total += count
            if result.get("state") != "completed":
                outcome = {"state": "partial" if total or result.get("state") == "partial" else "blocked",
                           "confirmed_removed": total}
                for key in ("reason", "error_type"):
                    if isinstance(result.get(key), str):
                        outcome[key] = result[key]
                return outcome
        return {"state": "completed", "confirmed_removed": total}
