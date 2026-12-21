#!/usr/bin/env python3
"""Capture and compare read-only Git workspace state without emitting file contents."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import zlib


class InspectionError(Exception):
    pass


def git(root, *args, allow_failure=False):
    try:
        result = subprocess.run(
            ["git", "--no-optional-locks", "-C", str(root), "-c", "core.fsmonitor=false", *args],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=False,
        )
    except OSError as exc:
        raise InspectionError("Git could not be started") from exc
    if result.returncode and not allow_failure:
        raise InspectionError("Git could not inspect this repository")
    return result


def text(raw):
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise InspectionError("Git returned a path that is not UTF-8") from exc


def repository(path):
    root = Path(path).resolve(strict=True)
    if not root.is_dir():
        raise InspectionError("Repository must be a directory")
    if git(root, "rev-parse", "--is-inside-work-tree").stdout.strip() != b"true":
        raise InspectionError("Repository must have a worktree")
    actual = Path(text(git(root, "rev-parse", "--show-toplevel").stdout).strip()).resolve()
    if root != actual:
        raise InspectionError("--repo must be the actual repository root")
    head = git(root, "rev-parse", "--verify", "HEAD^{commit}", allow_failure=True)
    if head.returncode:
        raise InspectionError("Repository has no valid HEAD commit")
    return root, text(head.stdout).strip()


def selections(args):
    chosen = list(args.path or [])
    if args.paths_file:
        try:
            data = json.loads(Path(args.paths_file).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise InspectionError("Could not read the JSON paths file") from exc
        if not isinstance(data, list) or any(not isinstance(x, str) for x in data):
            raise InspectionError("Paths file must be a JSON array of strings")
        chosen.extend(data)
    clean = []
    for item in chosen:
        value = item.replace("\\", "/") if os.name == "nt" else item
        parts = value.split("/")
        if not value or value.startswith("/") or any(p in ("", ".", "..") for p in parts) or (os.name == "nt" and ":" in value):
            raise InspectionError("Paths must be non-empty repository-relative paths")
        clean.append(value)
    return sorted(set(clean)) if chosen else None


def includes(path, selected):
    return selected is None or any(path == p or path.startswith(p + "/") for p in selected)


def tree(root):
    out = {}
    for record in git(root, "ls-tree", "-r", "-z", "--full-tree", "HEAD").stdout.split(b"\0"):
        if not record:
            continue
        meta, name = record.split(b"\t", 1)
        mode, kind, oid = meta.split(b" ")
        out[text(name)] = {"mode": text(mode), "kind": text(kind), "oid": text(oid)}
    return out


def index(root):
    out = {}
    for record in git(root, "ls-files", "--stage", "-z").stdout.split(b"\0"):
        if not record:
            continue
        meta, name = record.split(b"\t", 1)
        mode, oid, stage = meta.split(b" ")
        out.setdefault(text(name), []).append({"mode": text(mode), "oid": text(oid), "stage": int(stage)})
    return out


def status(root):
    records = git(root, "status", "--porcelain=v1", "-z", "--untracked-files=all", "--find-renames").stdout.split(b"\0")
    out = {}
    position = 0
    while position < len(records) and records[position]:
        record = records[position]
        position += 1
        xy, name = text(record[:2]), text(record[3:])
        item = {"index": xy[0], "worktree": xy[1]}
        if "R" in xy or "C" in xy:
            if position >= len(records) or not records[position]:
                raise InspectionError("Malformed Git rename status")
            item["original_path"] = text(records[position])
            position += 1
            out[item["original_path"]] = {"index": xy[0], "worktree": xy[1], "renamed_to": name}
        out[name] = item
    return out


def worktree(root, name, algorithm, is_submodule):
    path = root.joinpath(*name.split("/"))
    try:
        parent = root
        for part in name.split("/")[:-1]:
            parent = parent / part
            parent_mode = parent.lstat().st_mode
            if (not stat.S_ISDIR(parent_mode) or parent.is_symlink()
                    or (hasattr(parent, "is_junction") and parent.is_junction())
                    or not parent.resolve().is_relative_to(root)):
                return None
        before = path.lstat()
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise InspectionError("A workspace path could not be inspected") from exc
    if is_submodule:
        return {"kind": "submodule", "oid": None, "mode": "160000"}
    if stat.S_ISLNK(before.st_mode):
        data = os.fsencode(os.readlink(path))
        digest = hashlib.new(algorithm)
        digest.update(b"blob " + str(len(data)).encode("ascii") + b"\0" + data)
        return {"kind": "symlink", "oid": digest.hexdigest(), "mode": "120000"}
    if stat.S_ISDIR(before.st_mode):
        return {"kind": "directory", "oid": None, "mode": None}
    if not stat.S_ISREG(before.st_mode):
        raise InspectionError("A workspace path is not a regular file or symlink")
    digest = hashlib.new(algorithm)
    digest.update(b"blob " + str(before.st_size).encode("ascii") + b"\0")
    try:
        with path.open("rb") as handle:
            for block in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(block)
        after = path.lstat()
    except OSError as exc:
        raise InspectionError("A workspace file could not be read") from exc
    if (before.st_size, before.st_mtime_ns, before.st_ino) != (after.st_size, after.st_mtime_ns, after.st_ino):
        raise InspectionError("A workspace file changed while it was being read; retry")
    mode = "100755" if before.st_mode & stat.S_IXUSR and os.name != "nt" else "100644"
    return {"kind": "blob", "oid": digest.hexdigest(), "mode": mode}


def snapshot(repo, chosen):
    root, head = repository(repo)
    algo = text(git(root, "rev-parse", "--show-object-format").stdout).strip()
    if algo not in ("sha1", "sha256"):
        raise InspectionError("Unsupported Git object format")
    branch_result = git(root, "symbolic-ref", "--quiet", "--short", "HEAD", allow_failure=True)
    branch = text(branch_result.stdout).strip() if branch_result.returncode == 0 else None
    before_status = status(root)
    before_index = index(root)
    head_tree = tree(root)
    names = set(head_tree) | set(before_index) | set(before_status)
    files = {}
    for name in sorted(names):
        if not includes(name, chosen):
            continue
        h, idx = head_tree.get(name), before_index.get(name, [])
        is_submodule = (h and h["mode"] == "160000") or any(x["mode"] == "160000" for x in idx)
        inspected = chosen is not None or name in before_status
        working = worktree(root, name, algo, is_submodule) if inspected else {"kind": "uninspected", "oid": None, "mode": None}
        files[name] = {"head": h, "index": idx, "worktree": working, "status": before_status.get(name)}
    if git(root, "rev-parse", "--verify", "HEAD^{commit}").stdout.strip() != head.encode() or index(root) != before_index or status(root) != before_status:
        raise InspectionError("Repository state changed during inspection; retry")
    staged = sorted(name for name, value in before_status.items() if value["index"] not in (" ", "?"))
    index_digest = hashlib.sha256(json.dumps(before_index, sort_keys=True, ensure_ascii=True).encode("utf-8")).hexdigest()
    missing = [path for path in chosen or [] if not any(includes(name, [path]) for name in names)]
    return {"schema_version": 1, "type": "workspace_snapshot", "repository": str(root), "head": head,
            "branch": branch, "object_format": algo, "coverage": chosen, "staged_paths": staged,
            "unmatched_selections": missing,
            "index_fingerprint": index_digest,
            "consistency": "best_effort_non_atomic", "files": files}


def absent():
    return {"head": None, "index": [], "worktree": None, "status": None}


def equivalent(old, now):
    if old == now:
        return True
    old_worktree, now_worktree = old.get("worktree"), now.get("worktree")
    has_uninspected = any(isinstance(value, dict) and value.get("kind") == "uninspected"
                          for value in (old_worktree, now_worktree))
    return (has_uninspected and not old.get("status") and not now.get("status")
            and old.get("head") == now.get("head") and old.get("index") == now.get("index"))


def compare(repo, baseline_path, chosen):
    try:
        baseline = json.loads(Path(baseline_path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise InspectionError("Could not read baseline snapshot") from exc
    if not isinstance(baseline, dict) or baseline.get("schema_version") != 1 or baseline.get("type") != "workspace_snapshot" or not isinstance(baseline.get("files"), dict) or not isinstance(baseline.get("staged_paths"), list) or not (baseline.get("coverage") is None or isinstance(baseline.get("coverage"), list)):
        raise InspectionError("Baseline is not a supported workspace snapshot")
    coverage = baseline["coverage"]
    effective = chosen if chosen is not None else coverage
    current = snapshot(repo, effective)
    if current["repository"] != baseline.get("repository") or current["object_format"] != baseline.get("object_format"):
        raise InspectionError("Baseline belongs to a different repository or object format")
    head_changed = current["head"] != baseline.get("head")
    out = {}
    ignored_artifacts = []
    names = set(baseline["files"]) | set(current["files"])
    for name in sorted(names):
        if not includes(name, effective):
            continue
        old, now = baseline["files"].get(name, absent()), current["files"].get(name, absent())
        if (name == baseline.get("snapshot_artifact") and name not in baseline["files"]
                and now.get("status") == {"index": "?", "worktree": "?"}):
            ignored_artifacts.append(name)
            continue
        covered = includes(name, coverage)
        same = equivalent(old, now)
        if same and not now.get("status"):
            continue
        if head_changed or not covered:
            attribution = "undetermined"
        elif same:
            attribution = "pre_existing"
        elif old.get("status"):
            attribution = "mixed"
        else:
            attribution = "new_since_baseline"
        out[name] = {"attribution": attribution, "baseline": old, "current": now,
                     "index_changed": old.get("index") != now.get("index")}
    staged_before, staged_now = set(baseline["staged_paths"]), set(current["staged_paths"])
    return {"schema_version": 1, "type": "workspace_comparison", "repository": current["repository"],
            "baseline_head": baseline.get("head"), "head": current["head"], "branch": current["branch"],
            "head_changed": head_changed, "coverage": effective, "baseline_coverage": coverage,
            "unmatched_selections": [name for name in effective or [] if not any(includes(p, [name]) for p in names)],
            "baseline_staged_paths": sorted(staged_before), "current_staged_paths": sorted(staged_now),
            "staged_paths_changed": staged_before != staged_now,
            "index_changed": baseline.get("index_fingerprint") != current["index_fingerprint"],
            "staging_review_required": bool(staged_before or staged_now),
            "ignored_generated_paths": ignored_artifacts,
            "consistency": current["consistency"], "files": out}


def _path_key(path):
    return os.path.normcase(os.path.normpath(path))


def _overlapping_paths(left, right):
    try:
        common = os.path.commonpath((left, right))
    except ValueError:
        return False
    return common == left or common == right


def _source_map(manifest):
    """Validate source identities independently of mutable directory timestamps."""
    sources = manifest.get("sources")
    result, paths = {}, []
    for source in sources:
        root = source["root_id"]
        path = _path_key(source["path"])
        ident = source.get("identity")
        volume = source.get("volume")
        if (not isinstance(ident, list) or len(ident) != 8
                or any(type(v) is not int for v in ident)
                or any(ident[i] < 0 for i in (0, 1, 2, 3, 6, 7))
                or not ident[0] or not ident[1] or not stat.S_ISDIR(ident[2])
                or ident[7] & 0x400 or not isinstance(volume, str) or not volume
                or volume != manifest.get("volume")):
            raise InspectionError("Unknown or invalid source identity")
        physical = source.get("physical_volume")
        if "physical_volume" in source and (not isinstance(physical, str) or not physical):
            raise InspectionError("Unknown physical volume")
        if any(_overlapping_paths(path, old) for old in paths):
            raise InspectionError("Aliased or overlapping source roots")
        paths.append(path)
        result[root] = (path, volume, ident[0], ident[1], physical)
    return result


def _counts():
    return {"baseline_files": 0, "baseline_bytes": 0, "current_files": 0, "current_bytes": 0,
            "added_files": 0, "added_bytes": 0, "missing_files": 0, "missing_bytes": 0,
            "resized_files": 0, "resized_bytes_delta": 0, "replaced_files": 0,
            "replaced_old_bytes": 0, "replaced_new_bytes": 0}


def inventory_compare_data(baseline, old_rows, current, new_rows):
    """Compare already validated V2 reports; no file content or ownership inference."""
    old_sources, new_sources = _source_map(baseline), _source_map(current)
    if old_sources != new_sources or baseline.get("policy") != current.get("policy"):
        raise InspectionError("Source identity or policy mismatch")
    boundaries = {}
    for label, rows in (("baseline", old_rows), ("current", new_rows)):
        boundaries[label] = {"protected": 0, "excluded": 0, "error": 0, "other_skipped": 0}
        for row in rows:
            if row["kind"] == "error":
                boundaries[label]["error"] += 1
            elif row["kind"] == "skipped":
                reason = row.get("reason")
                boundaries[label][reason if reason in ("protected", "excluded") else "other_skipped"] += 1
    if (baseline.get("status") != "complete" or current.get("status") != "complete"
            or any(sum(v.values()) for v in boundaries.values())):
        return {"status": "incomplete", "reason": "coverage_unknown", "boundaries": boundaries,
                "authority": "review_only_no_move_or_delete"}
    roots = {root: _counts() for root in old_sources}
    def files(rows, sources):
        output = {}
        seen_roots = set()
        for row in rows:
            root, path, kind = row["root_id"], row["path"], row["kind"]
            if not path:
                ident = row.get("identity", [])
                if kind != "directory" or len(ident) != 8 or tuple(ident[:2]) != sources[root][2:4]:
                    raise InspectionError("Root row identity mismatch")
                seen_roots.add(root)
            if kind == "file":
                ident = row["identity"]
                if not ident[0] or not ident[1]:
                    raise InspectionError("Unknown file identity")
                key = (root, _path_key(path))
                if key in output:
                    raise InspectionError("Aliased file path")
                output[key] = row
        if seen_roots != set(sources):
            raise InspectionError("Missing root row")
        return output
    old, new = files(old_rows, old_sources), files(new_rows, new_sources)
    for root, path in old.keys() | new.keys():
        a, b, count = old.get((root, path)), new.get((root, path)), roots[root]
        if a:
            count["baseline_files"] += 1
            count["baseline_bytes"] += a["size_bytes"]
        if b:
            count["current_files"] += 1
            count["current_bytes"] += b["size_bytes"]
        if not a:
            count["added_files"] += 1
            count["added_bytes"] += b["size_bytes"]
        elif not b:
            count["missing_files"] += 1
            count["missing_bytes"] += a["size_bytes"]
        elif a["identity"][:2] != b["identity"][:2]:
            count["replaced_files"] += 1
            count["replaced_old_bytes"] += a["size_bytes"]
            count["replaced_new_bytes"] += b["size_bytes"]
        elif a["size_bytes"] != b["size_bytes"]:
            count["resized_files"] += 1
            count["resized_bytes_delta"] += b["size_bytes"] - a["size_bytes"]
    total = _counts()
    for count in roots.values():
        if (count["current_files"] != count["baseline_files"] + count["added_files"] - count["missing_files"]
                or count["current_bytes"] != count["baseline_bytes"] + count["added_bytes"] - count["missing_bytes"]
                + count["resized_bytes_delta"] + count["replaced_new_bytes"] - count["replaced_old_bytes"]):
            raise InspectionError("Reconciliation mismatch")
        for key in total:
            total[key] += count[key]
    return {"status": "complete", "authority": "review_only_no_move_or_delete",
            "measurement": "logical_bytes_not_reclaimable", "missing_is_not_archived": True,
            "git_new_does_not_establish_ownership": True, "identity_is_not_content_hash": True,
            "boundaries": boundaries, "totals": total, "roots": roots}


def inventory_compare(baseline_path, current_path):
    import v2_manifest
    baseline, old_rows = v2_manifest.load_report(baseline_path)
    current, new_rows = v2_manifest.load_report(current_path)
    return inventory_compare_data(baseline, old_rows, current, new_rows)


def inventory_main(args):
    try:
        result = inventory_compare(args.baseline, args.current)
        code = 0 if result["status"] == "complete" else 3
    except (InspectionError, OSError, ValueError, TypeError, KeyError, zlib.error, EOFError, RecursionError) as exc:
        result = {"status": "error", "error": str(exc)[:1000]}
        code = 1
    payload = (json.dumps(result, ensure_ascii=True, separators=(",", ":")) + "\n").encode("utf-8")
    if len(payload) > 8192:
        payload = b'{"status":"error","error":"summary exceeds stdout limit"}\n'
        code = 1
    sys.stdout.buffer.write(payload)
    return code


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("snapshot", "compare"):
        command = commands.add_parser(name)
        command.add_argument("--repo", required=True, help="Actual Git worktree root")
        command.add_argument("--path", action="append", help="Repository-relative path; may be repeated")
        command.add_argument("--paths-file", help="UTF-8 JSON array of repository-relative paths")
        command.add_argument("--output", help="Create a new UTF-8 JSON file; preferably outside the repository")
        if name == "compare":
            command.add_argument("--baseline", required=True, help="JSON snapshot created by snapshot")
    inventory = commands.add_parser("inventory-compare")
    inventory.add_argument("--baseline", required=True)
    inventory.add_argument("--current", required=True)
    args = parser.parse_args(argv)
    if args.command == "inventory-compare":
        return inventory_main(args)
    try:
        chosen = selections(args)
        result = snapshot(args.repo, chosen) if args.command == "snapshot" else compare(args.repo, args.baseline, chosen)
        incomplete = bool(result["unmatched_selections"])
        if args.command == "compare":
            incomplete = incomplete or result["head_changed"] or any(
                item["attribution"] == "undetermined" for item in result["files"].values())
        result["status"] = "incomplete" if incomplete else "complete"
        if args.output:
            output = Path(args.output).resolve()
            if args.command == "snapshot":
                try:
                    result["snapshot_artifact"] = output.relative_to(Path(result["repository"])).as_posix()
                except ValueError:
                    result["snapshot_artifact"] = None
            payload = (json.dumps(result, ensure_ascii=False) + "\n").encode("utf-8")
            try:
                with output.open("xb") as handle:
                    handle.write(payload)
            except FileExistsError as exc:
                raise InspectionError("Output already exists; choose a new path") from exc
    except (InspectionError, OSError, ValueError, TypeError, KeyError) as exc:
        result = {"schema_version": 1, "type": "error", "error": str(exc) if isinstance(exc, InspectionError) else "Inspection failed"}
        sys.stdout.buffer.write((json.dumps(result, ensure_ascii=False) + "\n").encode("utf-8"))
        return 1
    sys.stdout.buffer.write((json.dumps(result, ensure_ascii=False) + "\n").encode("utf-8"))
    return 3 if incomplete else 0


if __name__ == "__main__":
    raise SystemExit(main())
