#!/usr/bin/env python3
"""Review a local directory and explicit asset relationships without moving files."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import sys

import asset_inspector as asset


class ReviewError(Exception):
    pass


def is_link(path):
    if asset.is_link(path):
        return True
    if os.name != "nt":
        return False
    try:
        return bool(getattr(path.lstat(), "st_file_attributes", 0) & 0x400)
    except FileNotFoundError:
        return False


def require_local(path):
    asset.require_local(path)
    if os.name == "nt" and any(is_link(part) for part in (path, *path.parents)):
        raise ReviewError("Linked input or output paths are not supported")


def read_input(path):
    require_local(path)
    if any(is_link(part) for part in (path, *path.parents)):
        raise ReviewError("Linked input is not supported")
    before = path.stat()
    if before.st_size > 10 * 1024 * 1024 or not stat.S_ISREG(before.st_mode):
        raise ReviewError("Input must be a regular file at most 10 MiB")
    data = path.read_bytes()
    after = path.stat()
    if (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns) != (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns):
        raise ReviewError("Input changed during reading")
    return hashlib.sha256(data).hexdigest()


def load_policy(path):
    if path is None:
        return {"protect": [], "exclude": []}
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=asset.unique_object,
                           parse_constant=lambda _: (_ for _ in ()).throw(ReviewError("Invalid JSON number")))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ReviewError("Policy must be UTF-8 JSON") from exc
    if not isinstance(value, dict) or set(value) - {"protect", "exclude"}:
        raise ReviewError("Policy accepts only protect and exclude arrays")
    result = {}
    for key in ("protect", "exclude"):
        rows = value.get(key, [])
        if not isinstance(rows, list):
            raise ReviewError("Policy paths must be arrays")
        result[key] = sorted({asset.relative_path(row) for row in rows})
    return result


def under(path, boundary):
    a = os.path.normcase(path.replace("/", os.sep))
    b = os.path.normcase(boundary.replace("/", os.sep))
    return a == b or a.startswith(b + os.sep)


def identity(st):
    return [st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_nlink]


def scan(root, policy, scopes):
    files, skipped, errors, stack = [], [], [], [root]
    boundaries = [(p, kind) for kind in ("protect", "exclude") for p in policy[kind]]
    while stack:
        directory = stack.pop()
        try:
            if is_link(directory) or not directory.resolve(strict=True).is_relative_to(root):
                raise ReviewError("Directory escaped root")
            before = directory.lstat()
            with os.scandir(directory) as iterator:
                entries = sorted(iterator, key=lambda e: (e.name.casefold(), e.name))
            after = directory.lstat()
            if is_link(directory) or identity(before) != identity(after) or not directory.resolve(strict=True).is_relative_to(root):
                raise ReviewError("Directory changed during scan")
            for entry in entries:
                try:
                    path = Path(entry.path)
                    rel = path.relative_to(root).as_posix()
                    matching = sorted((kind for p, kind in boundaries if under(rel, p)))
                    if matching:
                        skipped.append({"path": rel, "reason": "protected" if "protect" in matching else "excluded"})
                        continue
                    if is_link(path):
                        skipped.append({"path": rel, "reason": "link"})
                    elif entry.is_dir(follow_symlinks=False):
                        stack.append(path)
                    elif entry.is_file(follow_symlinks=False):
                        st = path.lstat()
                        if not stat.S_ISREG(st.st_mode) or is_link(path) or is_link(directory) or not directory.resolve(strict=True).is_relative_to(root):
                            raise ReviewError("File or parent changed during inspection")
                        row = {"path": rel, "size_bytes": st.st_size, "identity": identity(st), "hard_link": st.st_nlink > 1}
                        if any(under(rel, scope) for scope in scopes):
                            with path.open("rb") as handle:
                                asset.verify_open_handle(handle, root, path)
                                opened = os.fstat(handle.fileno())
                                digest = hashlib.sha256()
                                for block in iter(lambda: handle.read(1024 * 1024), b""):
                                    digest.update(block)
                                final = os.fstat(handle.fileno())
                            if identity(st) != identity(opened) or identity(opened) != identity(final) or identity(final) != identity(path.lstat()) or is_link(path):
                                raise ReviewError("File changed during hashing")
                            row["sha256"] = digest.hexdigest()
                        files.append(row)
                    else:
                        skipped.append({"path": rel, "reason": "special_file"})
                except (OSError, ReviewError, asset.AssetError) as exc:
                    errors.append({"path": Path(entry.path).relative_to(root).as_posix(), "reason": str(exc)})
        except (OSError, ReviewError, asset.AssetError) as exc:
            errors.append({"path": directory.relative_to(root).as_posix(), "reason": str(exc)})
    return sorted(files, key=lambda x: x["path"]), sorted(skipped, key=lambda x: x["path"]), errors


def review(root, manifest, manifest_complete, policy, scopes, input_hashes, control_paths):
    initial_root = root.stat()
    files, skipped, errors = scan(root, policy, scopes)
    by_path = {os.path.normcase(row["path"]): row for row in files}
    issues, policy_issues, blockers, candidates = [], [], [], []
    if manifest is None:
        blockers.append("manifest_not_provided")
    elif not manifest_complete:
        blockers.append("manifest_not_declared_complete")
    if skipped:
        blockers.append("coverage_skipped")
    if errors:
        blockers.append("scan_errors")
    for kind in ("protect", "exclude"):
        for path in policy[kind]:
            if not any(under(path, item["path"]) for item in skipped if item["reason"] in ("protected", "excluded")):
                policy_issues.append({"kind": "policy_path_unobserved", "path": path})
    if policy_issues:
        blockers.append("policy_conflicts")
    rows, incoming, official = {}, {}, {}
    if manifest is not None:
        versions, id_variants = {}, {}
        for item in manifest:
            key = os.path.normcase(item["path"])
            if key in rows:
                issues.append({"kind": "duplicate_manifest_path", "path": item["path"]})
            rows[key] = item
            if key not in by_path:
                issues.append({"kind": "unverified_manifest_path", "path": item["path"]})
            if item["status"] == "official":
                official.setdefault(item["asset_id"], []).append(item)
            if item["status"] == "superseded" and (not item["asset_id"].strip() or not item["version"].strip()):
                issues.append({"kind": "superseded_missing_identity", "path": item["path"]})
            if item["asset_id"]:
                id_variants.setdefault(item["asset_id"].strip().casefold(), set()).add(item["asset_id"])
            if item["status"] in ("official", "superseded"):
                if item["asset_id"] != item["asset_id"].strip() or item["version"] != item["version"].strip():
                    issues.append({"kind": "identity_whitespace", "path": item["path"]})
                key_version = (item["asset_id"].strip().casefold(), item["version"].strip().casefold())
                versions.setdefault(key_version, []).append(item["path"])
            for ref in item["references"]:
                refkey = os.path.normcase(ref)
                incoming.setdefault(refkey, []).append(item["path"])
                if refkey not in by_path:
                    issues.append({"kind": "unverified_reference", "path": item["path"], "reference": ref})
        for asset_id, group in official.items():
            if len(group) != 1:
                issues.append({"kind": "conflicting_official", "asset_id": asset_id})
        for variants in id_variants.values():
            if len(variants) > 1:
                issues.append({"kind": "ambiguous_asset_id"})
        for paths in versions.values():
            if len(paths) > 1:
                issues.append({"kind": "duplicate_asset_version", "paths": sorted(paths)})
        for item in manifest:
            if item["status"] == "superseded":
                group = official.get(item["asset_id"], [])
                if len(group) != 1 or not item["version"].strip() or group[0]["version"].strip().casefold() == item["version"].strip().casefold():
                    issues.append({"kind": "invalid_superseded_version", "path": item["path"]})
        unlisted = sorted(row["path"] for row in files if os.path.normcase(row["path"]) not in rows and os.path.normcase(row["path"]) not in control_paths)
        if unlisted:
            blockers.append("unlisted_files")
        # A reference cycle cannot establish a clear provenance chain.
        colors = {}
        def visit(start):
            stack = [(start, False)]
            while stack:
                key, leave = stack.pop()
                if leave:
                    colors[key] = 2
                    continue
                if colors.get(key) == 1:
                    issues.append({"kind": "reference_cycle", "path": rows[key]["path"]})
                    continue
                if colors.get(key) == 2:
                    continue
                colors[key] = 1
                stack.append((key, True))
                stack.extend((os.path.normcase(ref), False) for ref in rows[key]["references"] if os.path.normcase(ref) in rows)
        for key in rows:
            if not colors.get(key):
                visit(key)
        if issues:
            blockers.append("manifest_conflicts")
        for row in files:
            item = rows.get(os.path.normcase(row["path"]))
            reasons = []
            if os.path.normcase(row["path"]) in control_paths: reasons.append("control_file")
            if item is None:
                reasons.append("not_in_manifest")
            else:
                if item["original"] or item["status"] == "original": reasons.append("original")
                if not item["original_declared"] and item["status"] == "superseded": reasons.append("original_unknown")
                if item["status"] == "official": reasons.append("official")
                if os.path.normcase(row["path"]) in incoming: reasons.append("referenced")
                if item["status"] != "superseded": reasons.append("not_superseded")
                if item["status"] not in ("official", "superseded", "original", "draft", "pending", "rejected", "archived"):
                    reasons.append("status_unknown")
                group = official.get(item["asset_id"], [])
                if item["status"] == "superseded" and (len(group) != 1 or not item["version"].strip() or group[0]["version"].strip().casefold() == item["version"].strip().casefold()):
                    reasons.append("no_unique_different_official")
            if row["hard_link"]: reasons.append("hard_link")
            row["review_blockers"] = reasons
            if item and not reasons:
                candidates.append({"path": row["path"], "official_path": group[0]["path"], "asset_id": item["asset_id"]})
    if blockers:
        candidates = []
    size_groups, hash_groups = {}, {}
    for row in files:
        size_groups.setdefault(row["size_bytes"], []).append(row["path"])
        if "sha256" in row:
            hash_groups.setdefault((row["size_bytes"], row["sha256"]), []).append(row["path"])
    sizes = [{"size_bytes": k, "paths": v} for k, v in sorted(size_groups.items()) if len(v) > 1]
    hashes = [{"size_bytes": k[0], "sha256": k[1], "paths": v} for k, v in sorted(hash_groups.items()) if len(v) > 1]
    status = "incomplete" if errors or skipped or "unlisted_files" in blockers or "manifest_not_declared_complete" in blockers else "findings" if issues or policy_issues else "complete"
    root_st = root.stat()
    if (initial_root.st_dev, initial_root.st_ino) != (root_st.st_dev, root_st.st_ino) or is_link(root):
        raise ReviewError("Root identity changed during scan")
    return {"schema_version": 1, "type": "storage_review", "status": status,
            "root": str(root), "root_identity": [root_st.st_dev, root_st.st_ino], "input_sha256": input_hashes,
            "policy": policy, "manifest_declared_complete": manifest_complete, "hash_scopes": scopes, "files": files, "skipped": skipped, "errors": errors,
            "manifest_issues": issues, "policy_issues": policy_issues, "candidate_blockers": sorted(set(blockers)), "review_candidates": candidates,
            "same_size_groups": sizes, "same_content_groups": hashes,
            "authority": "review_only_no_move_or_delete", "measurement": "logical_bytes_not_reclaimable"}


def main(argv=None):
    if argv is None:
        argv = sys.argv[1:]
    if argv and argv[0] == "--v2":
        import storage_inventory_v2
        return storage_inventory_v2.main(argv[1:])
    parser = argparse.ArgumentParser(description=__doc__, epilog="Exit: 0 complete, 1 findings, 2 invalid or incomplete, 4 verification mismatch.")
    parser.add_argument("root", type=Path)
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--policy", type=Path)
    parser.add_argument("--hash-scope", action="append", default=[])
    parser.add_argument("--verify", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    try:
        require_local(args.root)
        if is_link(args.root) or not args.root.is_dir(): raise ReviewError("Root must be an ordinary directory")
        root = args.root.resolve(strict=True)
        for path in (args.manifest, args.policy, args.verify, args.output):
            if path: require_local(path)
        if args.output:
            if args.output.resolve().is_relative_to(root): raise ReviewError("Output must be outside the inspected root")
            if args.output.exists() or is_link(args.output): raise ReviewError("Output already exists")
        if args.verify and args.verify.resolve().is_relative_to(root):
            raise ReviewError("Verification report must be outside the inspected root")
        hashes = {"manifest": read_input(args.manifest) if args.manifest else None,
                  "policy": read_input(args.policy) if args.policy else None}
        manifest = asset.load_manifest(args.manifest) if args.manifest else None
        manifest_complete = False
        if args.manifest:
            manifest_data = json.loads(args.manifest.read_text(encoding="utf-8-sig"), object_pairs_hook=asset.unique_object)
            if not isinstance(manifest_data, dict): raise ReviewError("Manifest changed during reading")
            manifest_complete = manifest_data.get("complete", False)
            if not isinstance(manifest_complete, bool): raise ReviewError("Manifest complete must be a boolean")
        policy = load_policy(args.policy)
        scopes = sorted({asset.relative_path(value) for value in args.hash_scope})
        for scope in scopes:
            if any(under(scope, p) or under(p, scope) for kind in policy.values() for p in kind):
                raise ReviewError("Hash scope overlaps a protected or excluded path")
            target = root.joinpath(*scope.split("/"))
            for component in (target, *target.parents):
                if component == root: break
                if is_link(component): raise ReviewError("Hash scope contains a link")
            if not target.exists() or not target.resolve(strict=True).is_relative_to(root):
                raise ReviewError("Hash scope must be an existing child of root")
        control_paths = set()
        for path in (args.manifest, args.policy):
            if path and path.resolve().is_relative_to(root):
                control_paths.add(os.path.normcase(path.resolve().relative_to(root).as_posix()))
        result = review(root, manifest, manifest_complete, policy, scopes, hashes, control_paths)
        if hashes != {"manifest": read_input(args.manifest) if args.manifest else None,
                      "policy": read_input(args.policy) if args.policy else None}:
            raise ReviewError("Manifest or policy changed during scan")
        code = {"complete": 0, "findings": 1, "incomplete": 2}[result["status"]]
        if args.verify:
            read_input(args.verify)
            prior = json.loads(args.verify.read_text(encoding="utf-8-sig"), object_pairs_hook=asset.unique_object)
            if not isinstance(prior, dict): raise ReviewError("Verification report must be an object")
            prior.pop("verification", None)
            matched = json.dumps(prior, sort_keys=True, ensure_ascii=False, separators=(",", ":")) == json.dumps(result, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
            result["verification"] = "matched" if matched else "mismatch"
            if not matched: code = 4
        data = (json.dumps(result, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8")
        if args.output:
            with args.output.open("xb") as stream: stream.write(data)
        sys.stdout.buffer.write(data)
        return code
    except (OSError, UnicodeError, ValueError, asset.AssetError, ReviewError, RecursionError) as exc:
        sys.stdout.buffer.write((json.dumps({"schema_version": 1, "type": "storage_review", "status": "error", "error": str(exc)}, ensure_ascii=False) + "\n").encode("utf-8"))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
