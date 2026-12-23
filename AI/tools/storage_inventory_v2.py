"""Read-only, budgeted inventory traversal. No removal or move operations."""

import math
import os
import stat
import time
from pathlib import Path

import asset_inspector as asset


def signature(st):
    return [st.st_dev, st.st_ino, st.st_mode, st.st_size, st.st_mtime_ns,
            st.st_ctime_ns, st.st_nlink, getattr(st, "st_file_attributes", 0) & 0x400]


def is_reparse(st):
    return bool(getattr(st, "st_file_attributes", 0) & 0x400) or stat.S_ISLNK(st.st_mode)


def safe_relative(value):
    if value == "":
        return value
    return asset.relative_path(value)


class LocalProvider:
    """Filesystem metadata only; never opens source file contents."""

    def __init__(self, roots):
        self.roots = roots

    def path(self, root_id, rel):
        safe_relative(rel)
        root = self.roots[root_id]
        return root if not rel else root.joinpath(*rel.split("/"))

    def check_parents(self, root_id, rel):
        root = self.roots[root_id]
        path = self.path(root_id, rel)
        for part in (path, *path.parents):
            if is_reparse(part.lstat()):
                raise ValueError("reparse point in source path")
            if part == root:
                break
        else:
            raise ValueError("path escaped root")
        if not path.resolve(strict=True).is_relative_to(root):
            raise ValueError("path escaped root")

    def inspect(self, root_id, rel):
        path = self.path(root_id, rel)
        st = path.lstat()
        if is_reparse(st):
            return "skipped", signature(st), None, "link"
        self.check_parents(root_id, rel)
        if stat.S_ISDIR(st.st_mode):
            before = signature(st)
            with os.scandir(path) as entries:
                names = sorted(entry.name for entry in entries)
            if signature(path.lstat()) != before:
                raise ValueError("directory changed during enumeration")
            self.check_parents(root_id, rel)
            return "directory", before, names, None
        if stat.S_ISREG(st.st_mode):
            return "file", signature(st), None, None
        return "skipped", signature(st), None, "special_file"

    def current_signature(self, root_id, rel):
        self.check_parents(root_id, rel)
        return signature(self.path(root_id, rel).lstat())


def _under(path, boundary):
    a, b = os.path.normcase(path).replace("\\", "/"), os.path.normcase(boundary).replace("\\", "/")
    return a == b or a.startswith(b + "/")


def enumerate_rows(provider, root_ids, protect, exclude):
    """Yield a deterministic preorder; entry failures do not stop siblings."""
    for root_id in sorted(root_ids):
        stack = [""]
        while stack:
            rel = stack.pop()
            row = {"root_id": root_id, "path": rel}
            matching = next((kind for kind, paths in (("protected", protect), ("excluded", exclude))
                             if rel and any(_under(rel, path) for path in paths)), None)
            if matching:
                row.update(kind="skipped", reason=matching)
                yield row
                continue
            try:
                kind, identity, children, reason = provider.inspect(root_id, rel)
                if kind == "directory" and any(not isinstance(name, str) or not name or name in (".", "..") or "/" in name or "\\" in name for name in children):
                    raise ValueError("invalid directory entry")
                row.update(kind=kind, identity=identity)
                if kind == "directory":
                    row.update(purpose="unknown", retention="unknown", review="unknown")
                elif kind == "file":
                    row.update(size_bytes=identity[3], hard_link=identity[6] > 1)
                else:
                    row["reason"] = reason
                yield row
                if kind == "directory":
                    for name in reversed(children):
                        stack.append(rel + "/" + name if rel else name)
            except (OSError, ValueError, asset.AssetError) as exc:
                row = {"root_id": root_id, "path": rel, "kind": "error", "reason": str(exc) or type(exc).__name__}
                yield row


def scan(provider, root_ids, protect=(), exclude=(), max_entries=None, previous=(), max_seconds=None, clock=time.monotonic):
    """Replay prior prefix, then collect at most max_entries new rows.

    A report is not authority: replay checks every prior row against a fresh
    deterministic enumeration. Callers must independently bind roots and policy.
    """
    if max_entries is not None and (type(max_entries) is not int or max_entries < 1):
        raise ValueError("max_entries must be a positive integer")
    if max_seconds is not None and (not isinstance(max_seconds, (int, float)) or isinstance(max_seconds, bool) or not math.isfinite(max_seconds) or max_seconds <= 0):
        raise ValueError("max_seconds must be positive and finite")
    started = clock() if max_seconds is not None else None
    protect = tuple(safe_relative(p) for p in protect)
    exclude = tuple(safe_relative(p) for p in exclude)
    if any(not p for p in protect + exclude):
        raise ValueError("policy may not cover the entire root")
    old = {(r["root_id"], safe_relative(r["path"])): {k: v for k, v in r.items() if k != "summary"} for r in previous}
    if len(old) != len(previous):
        raise ValueError("duplicate previous row")
    found = set()
    rows = []
    iterator = iter(enumerate_rows(provider, root_ids, protect, exclude))
    for _ in range(len(old)):
        try:
            row = next(iterator)
        except StopIteration as exc:
            raise ValueError("previous coverage is no longer present") from exc
        key = row["root_id"], row["path"]
        if key in found or old.get(key) != row:
            raise ValueError("previous prefix changed or is incomplete")
        found.add(key)
        rows.append(row)
    taken = 0
    while True:
        if taken and ((max_entries is not None and taken >= max_entries) or
                      (max_seconds is not None and clock() - started >= max_seconds)):
            try:
                next(iterator)
            except StopIteration:
                return _finish(provider, rows, True)
            return _finish(provider, rows, False)
        try:
            row = next(iterator)
        except StopIteration:
            return _finish(provider, rows, True)
        key = row["root_id"], row["path"]
        if key in found:
            raise ValueError("duplicate traversed path")
        found.add(key)
        rows.append(row)
        taken += 1



def _finish(provider, rows, exhausted):
    changes = []
    for row in rows if exhausted else ():
        if row["kind"] in ("file", "directory"):
            try:
                if provider.current_signature(row["root_id"], row["path"]) != row["identity"]:
                    changes.append({"root_id": row["root_id"], "path": row["path"], "reason": "identity_changed"})
            except (OSError, ValueError, asset.AssetError):
                changes.append({"root_id": row["root_id"], "path": row["path"], "reason": "identity_unavailable"})
    status = "complete" if exhausted and not changes and all(r["kind"] in ("directory", "file") for r in rows) else "partial"
    directories = {(r["root_id"], r["path"]): r for r in rows if r["kind"] == "directory"}
    for directory in directories.values():
        directory["summary"] = {"direct_files": 0, "direct_directories": 0, "direct_logical_bytes": 0,
                                "subtree_files": 0, "subtree_directories": 0, "subtree_logical_bytes": 0,
                                "coverage": status}
    for row in rows:
        if not row["path"] or row["kind"] not in ("file", "directory"):
            continue
        parts = row["path"].split("/")
        for depth in range(len(parts)):
            parent = directories.get((row["root_id"], "/".join(parts[:depth])))
            if parent is None:
                continue
            summary = parent["summary"]
            is_direct = depth == len(parts) - 1
            if row["kind"] == "file":
                summary["subtree_files"] += 1
                summary["subtree_logical_bytes"] += row["size_bytes"]
                if is_direct:
                    summary["direct_files"] += 1
                    summary["direct_logical_bytes"] += row["size_bytes"]
            else:
                summary["subtree_directories"] += 1
                if is_direct:
                    summary["direct_directories"] += 1
    return {"status": status, "exhausted": exhausted, "changes": changes,
            "rows": sorted(rows, key=lambda row: (row["root_id"], row["path"]))}


def _mapping(values):
    result = {}
    for value in values:
        key, sep, path = value.partition("=")
        key = os.path.normcase(key)
        if not sep or not key or not path or key in result:
            raise ValueError("expected unique VOLUME=PATH mappings")
        result[key] = Path(path).absolute()
    return result


def _volume(path, st):
    return os.path.normcase(path.drive if os.name == "nt" else str(st.st_dev))


def _physical_volume(path):
    if os.name != "nt":
        return str(path.stat().st_dev)
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetVolumePathNameW.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD]
    kernel.GetVolumePathNameW.restype = wintypes.BOOL
    kernel.GetVolumeNameForVolumeMountPointW.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD]
    kernel.GetVolumeNameForVolumeMountPointW.restype = wintypes.BOOL
    mount = ctypes.create_unicode_buffer(32768)
    guid = ctypes.create_unicode_buffer(32768)
    if not kernel.GetVolumePathNameW(str(path), mount, len(mount)) or not kernel.GetVolumeNameForVolumeMountPointW(mount.value, guid, len(guid)):
        raise ValueError("cannot determine source or report physical volume")
    return guid.value.casefold()


def _ordinary_directory(path):
    asset.require_local(path)
    for part in (path, *path.parents):
        if is_reparse(part.lstat()):
            raise ValueError("linked path is not supported")
    if not path.is_dir():
        raise ValueError("expected an ordinary directory")
    return path.resolve(strict=True)


def _overlap(left, right):
    return left == right or left.is_relative_to(right) or right.is_relative_to(left)


def main(argv=None):
    import argparse
    import json
    import sys
    import zlib
    import v2_manifest
    parser = argparse.ArgumentParser(description="Read-only V2 storage inventory")
    sub = parser.add_subparsers(dest="command", required=True)
    command = sub.add_parser("scan")
    command.add_argument("--root", action="append", required=True, type=Path)
    command.add_argument("--report-root", action="append", required=True, metavar="VOLUME=PATH")
    command.add_argument("--resume", action="append", default=[], metavar="MANIFEST")
    command.add_argument("--protect", action="append", default=[])
    command.add_argument("--exclude", action="append", default=[])
    command.add_argument("--max-entries", type=int)
    command.add_argument("--max-seconds", type=float, help="soft time budget; replay and an in-progress operation can exceed it")
    classify = sub.add_parser("classify", help="produce a read-only classification review")
    classify.add_argument("--manifest", required=True, type=Path)
    classify.add_argument("--profile", action="append", default=[], metavar="ROOT_ID=PROFILE")
    classify.add_argument("--repo", action="append", default=[], metavar="ROOT_ID=ABSOLUTE_PATH")
    classify.add_argument("--protect", action="append", default=[], metavar="ROOT_ID=RELATIVE_PATH")
    classify.add_argument("--output", type=Path, help="new absolute .jsonl.gz review report")
    verify = sub.add_parser("verify")
    verify.add_argument("--manifest", required=True, type=Path)
    incremental = sub.add_parser("incremental", help="compare validated inventories for review")
    incremental.add_argument("--previous", required=True, type=Path)
    incremental.add_argument("--current", required=True, type=Path)
    incremental.add_argument("--root", action="append", required=True, type=Path)
    incremental.add_argument("--max-rows", type=int, default=1000000)
    incremental.add_argument("--output", type=Path)
    incremental.add_argument("--hash-file", action="append", default=[], metavar="ROOT_ID=RELATIVE_PATH")
    incremental.add_argument("--hash-max-bytes", type=int)
    incremental.add_argument("--hash-cache", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "incremental":
            import storage_incremental
            response = storage_incremental.run_cli(args)
            code = 0 if response["status"] == "complete" else 2
        elif args.command == "classify":
            import storage_classification
            response = storage_classification.classify_cli(args)
            code = 0 if response["status"] == "complete" else 2
        elif args.command == "verify":
            result = v2_manifest.verify_report(args.manifest)
            response = {"status": "verified", "inventory_status": result["status"], "totals": result["totals"]}
            code = 0
        else:
            if args.max_entries is not None and args.max_entries < 1:
                raise ValueError("max-entries must be positive")
            if args.max_seconds is not None and (not math.isfinite(args.max_seconds) or args.max_seconds <= 0):
                raise ValueError("max-seconds must be positive and finite")
            roots = sorted({_ordinary_directory(p.absolute()) for p in args.root}, key=lambda p: os.path.normcase(str(p)))
            for i, root in enumerate(roots):
                if any(_overlap(root, other) for other in roots[:i]):
                    raise ValueError("source roots must not overlap")
            reports = _mapping(args.report_root)
            reports = {volume: _ordinary_directory(path) for volume, path in reports.items()}
            all_sources = []
            for i, root in enumerate(roots):
                st = root.lstat()
                all_sources.append({"root_id": "r%06d" % i, "path": str(root), "identity": signature(st), "volume": _volume(root, st), "physical_volume": _physical_volume(root)})
            for i, source in enumerate(all_sources):
                for other in all_sources[:i]:
                    if source["physical_volume"] == other["physical_volume"] and (source["identity"][1] == other["identity"][1] or source["volume"] != other["volume"]):
                        raise ValueError("duplicate source identity or ambiguous volume alias")
                    if source["volume"] == other["volume"] and source["physical_volume"] != other["physical_volume"]:
                        raise ValueError("one volume key resolves to multiple physical volumes")
            volumes = {source["volume"] for source in all_sources}
            if set(reports) != volumes:
                raise ValueError("exactly one report root is required per source volume")
            for i, (volume, report) in enumerate(reports.items()):
                source_volume = next(s["physical_volume"] for s in all_sources if s["volume"] == volume)
                if _physical_volume(report) != source_volume:
                    raise ValueError("report root must be on its source physical volume")
                if any(_overlap(report, root) for root in roots) or any(_overlap(report, other) for other in list(reports.values())[:i]):
                    raise ValueError("report and source roots must be separate")
                if any(report.iterdir()):
                    raise ValueError("report root must be empty")
            policy = {"protect": sorted({safe_relative(v) for v in args.protect}),
                      "exclude": sorted({safe_relative(v) for v in args.exclude})}
            old = []
            if args.resume:
                seen = set()
                expected_global = None
                for filename in args.resume:
                    manifest_path = Path(filename).absolute()
                    manifest, previous_rows = v2_manifest.load_report(manifest_path)
                    volume = manifest.get("volume")
                    if volume not in volumes or volume in seen or manifest.get("all_sources") != all_sources or manifest.get("policy") != policy or manifest.get("status") != "partial" or manifest.get("changes"):
                        raise ValueError("resume metadata does not match explicitly supplied sources and policy")
                    if any(_overlap(manifest_path.parent.resolve(), p) for p in roots) or any(_overlap(manifest_path.parent.resolve(), p) for p in reports.values()):
                        raise ValueError("resume report must be separate from sources and new reports")
                    seen.add(volume)
                    checkpoint = manifest.get("checkpoint", {})
                    if checkpoint.get("processed") != len(previous_rows):
                        raise ValueError("resume checkpoint count mismatch")
                    current_global = (checkpoint.get("global_processed"), checkpoint.get("exhausted"))
                    if expected_global is not None and current_global != expected_global:
                        raise ValueError("resume checkpoints disagree")
                    expected_global = current_global
                    old.extend(previous_rows)
                if expected_global is None or expected_global[0] != len(old):
                    raise ValueError("resume global count mismatch")
                if seen != volumes:
                    raise ValueError("resume requires exactly one previous report per volume")
            provider = LocalProvider({s["root_id"]: Path(s["path"]) for s in all_sources})
            result = scan(provider, provider.roots, policy["protect"], policy["exclude"], args.max_entries, old, max_seconds=args.max_seconds)
            checkpoint = {"processed": len(result["rows"]), "exhausted": result["exhausted"]}
            manifests = []
            for volume in sorted(volumes):
                sources = [s for s in all_sources if s["volume"] == volume]
                ids = {s["root_id"] for s in sources}
                local_rows = [r for r in result["rows"] if r["root_id"] in ids]
                local_checkpoint = {"processed": len(local_rows), "global_processed": len(result["rows"]), "exhausted": result["exhausted"]}
                metadata = {"schema_version": 2, "type": "storage_inventory", "status": result["status"],
                            "authority": "review_only_no_move_or_delete", "measurement": "logical_bytes_not_reclaimable",
                            "volume": volume, "sources": sources, "all_sources": all_sources,
                            "classification_note": "purpose, retention and review remain unknown until an owner checks usage and retention requirements",
                            "allocation_note": "allocated and physical bytes are unknown; logical bytes are not reclaimable capacity",
                            "snapshot_note": "metadata observations are not an atomic filesystem snapshot; identity includes only the reparse attribute bit; replay validates prior coverage",
                            "policy": policy, "checkpoint": local_checkpoint,
                            "changes": [change for change in result["changes"] if change["root_id"] in ids]}
                manifest = v2_manifest.write_report(reports[volume], metadata, local_rows)
                manifests.append({"volume": volume, "manifest": str(reports[volume] / "manifest.json"), "totals": manifest["totals"]})
            response = {"status": result["status"], "checkpoint": checkpoint, "reports": manifests}
            code = 0 if result["status"] == "complete" else 2
        data = (json.dumps(response, ensure_ascii=True, separators=(",", ":")) + "\n").encode("utf-8")
        if len(data) > 8192:
            data = b'{"status":"error","error":"summary exceeds stdout limit; inspect report roots"}\n'
            code = 2
        sys.stdout.buffer.write(data)
        return code
    except (OSError, ValueError, KeyError, TypeError, EOFError, zlib.error, asset.AssetError) as exc:
        message = str(exc)[:300]
        sys.stdout.buffer.write((json.dumps({"status": "error", "error": message}, ensure_ascii=True) + "\n").encode("utf-8"))
        return 2
