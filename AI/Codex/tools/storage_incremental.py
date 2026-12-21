"""Conservative comparison primitives for verified inventory rows.

These functions provide review evidence only and never authorize file actions.
"""
import os


def source_key(source):
    """Bind a source to its normalized path, volume, and strong root identity."""
    identity = source.get("identity")
    path = source.get("path")
    if not isinstance(path, str) or not path or not isinstance(identity, list) or len(identity) != 8:
        raise ValueError("invalid source identity")
    if not isinstance(source.get("physical_volume"), str) or not source["physical_volume"]:
        raise ValueError("physical volume identity unavailable")
    if type(identity[0]) is not int or type(identity[1]) is not int or identity[0] <= 0 or identity[1] <= 0:
        raise ValueError("strong source identity unavailable")
    return (os.path.normcase(os.path.normpath(path)), source.get("physical_volume"), identity[0], identity[1])


def compare_rows(previous, current, *, trusted, probe):
    """Merge sorted rows for one bound source and revalidate each current row.

    `probe(path)` returns the current identity, None only when absence is
    safely established, or raises on uncertainty. Inputs must have completed
    whole-manifest validation; callers must exhaust all iterators and discard
    results if a validation, budget, or interruption error occurs.
    """
    old, new = iter(previous), iter(current)
    sentinel = object()
    a, b = next(old, sentinel), next(new, sentinel)
    last_a = last_b = None
    while a is not sentinel or b is not sentinel:
        if a is not sentinel and (last_a is not None and a["path"] <= last_a):
            raise ValueError("previous rows are not strictly ordered")
        if b is not sentinel and (last_b is not None and b["path"] <= last_b):
            raise ValueError("current rows are not strictly ordered")
        path = min(a["path"] if a is not sentinel else b["path"], b["path"] if b is not sentinel else a["path"])
        left = a if a is not sentinel and a["path"] == path else None
        right = b if b is not sentinel and b["path"] == path else None
        if left is not None:
            last_a, a = path, next(old, sentinel)
        if right is not None:
            last_b, b = path, next(new, sentinel)
        result = "unknown"
        if trusted and all(x is None or (x.get("kind") in ("file", "directory") and not x.get("hard_link", False) and x["identity"][0] > 0 and x["identity"][1] > 0) for x in (left, right)):
            try:
                observed = probe(path)
                if right is None:
                    if observed is None:
                        result = "missing"
                elif observed == right.get("identity"):
                    if right.get("kind") == "file" and (right.get("hard_link") or right["identity"][0] <= 0 or right["identity"][1] <= 0):
                        result = "unknown"
                    elif left is None:
                        result = "added"
                    elif left.get("kind") == "file" and left.get("hard_link"):
                        result = "unknown"
                    elif left.get("kind") == right.get("kind") and left.get("identity") == right.get("identity"):
                        result = "unchanged"
                    else:
                        result = "changed"
            except (OSError, ValueError):
                pass
        yield {"path": path, "status": result, "old_kind": left.get("kind") if left else None, "new_kind": right.get("kind") if right else None, "old_bytes": (left.get("size_bytes", 0) if left else 0) if result != "unknown" else None, "new_bytes": (right.get("size_bytes", 0) if right else 0) if result != "unknown" else None, "new_identity": right.get("identity") if right and right.get("kind") == "file" else None}


def compare_manifests(previous_path, current_path, *, probe, max_rows=1000000, expected_previous=None, expected_current=None):
    """Yield review evidence; discard all results if iteration fails.

    Rows are merged as sorted streams; current rows are replayed for final
    verification. Bookkeeping is bounded by one million rows and 256 MiB per input.
    """
    import itertools
    import v2_manifest
    if type(max_rows) is not int or max_rows < 1 or max_rows > 1000000:
        raise ValueError("max_rows must be between 1 and 1000000")
    old = v2_manifest.verify_report(previous_path, max_rows=max_rows, max_bytes=256 * 1024 * 1024)
    new = v2_manifest.verify_report(current_path, max_rows=max_rows, max_bytes=256 * 1024 * 1024)
    if (expected_previous is not None and old["manifest_sha256"] != expected_previous) or (expected_current is not None and new["manifest_sha256"] != expected_current):
        raise ValueError("manifest changed since initial validation")
    def sources(manifest):
        by_id = {s["root_id"]: s for s in manifest["sources"]}
        keys = {key: os.path.normcase(os.path.normpath(value["path"])) for key, value in by_id.items()}
        ordered = [keys[key] for key in sorted(keys)]
        if ordered != sorted(ordered):
            raise ValueError("source order cannot be streamed safely")
        return by_id, keys
    old_sources, old_keys = sources(old)
    new_sources, new_keys = sources(new)
    def grouped(path, manifest, keys):
        rows = v2_manifest.iter_rows(path, max_rows=max_rows, max_bytes=256 * 1024 * 1024,
                                      expected_manifest_sha256=manifest["manifest_sha256"])
        return iter(itertools.groupby(rows, key=lambda row: keys[row["root_id"]]))
    a = grouped(previous_path, old, old_keys)
    b = grouped(current_path, new, new_keys)
    left, right = next(a, None), next(b, None)
    old_by_path = {old_keys[k]: v for k, v in old_sources.items()}
    new_by_path = {new_keys[k]: v for k, v in new_sources.items()}
    trusted_reports = old["status"] == new["status"] == "complete" and old["policy"] == new["policy"]
    trusted_roots = set()
    while left is not None or right is not None:
        key = min(left[0] if left else right[0], right[0] if right else left[0])
        left_group = left[1] if left and left[0] == key else iter(())
        right_group = right[1] if right and right[0] == key else iter(())
        old_source, new_source = old_by_path.get(key), new_by_path.get(key)
        trusted = False
        if trusted_reports and old_source and new_source:
            try:
                trusted = source_key(old_source) == source_key(new_source) and probe(new_source["root_id"], "") == new_source["identity"]
            except (OSError, ValueError):
                trusted = False
        if trusted:
            trusted_roots.add(new_source["root_id"])
        for item in compare_rows(left_group, right_group, trusted=trusted,
                                 probe=lambda rel: probe(new_source["root_id"], rel)):
            yield {"source": key, **item}
        if trusted:
            try:
                if probe(new_source["root_id"], "") != new_source["identity"]:
                    raise ValueError("source root changed during comparison")
            except OSError as exc:
                raise ValueError("source root unavailable during comparison") from exc
        if left and left[0] == key:
            left = next(a, None)
        if right and right[0] == key:
            right = next(b, None)
    for row in v2_manifest.iter_rows(current_path, max_rows=max_rows, max_bytes=256 * 1024 * 1024,
                                     expected_manifest_sha256=new["manifest_sha256"]):
        if row["root_id"] in trusted_roots and row["kind"] in ("file", "directory"):
            try:
                if probe(row["root_id"], row["path"]) != row["identity"]:
                    raise ValueError("source changed during final revalidation")
            except OSError as exc:
                raise ValueError("source unavailable during final revalidation") from exc


def local_probe(roots):
    """Build a metadata-only probe; absence is accepted only after parent checks."""
    import storage_inventory_v2 as inventory
    provider = inventory.LocalProvider(roots)
    def probe(root_id, rel):
        path = provider.path(root_id, rel)
        if rel:
            parent = rel.rpartition("/")[0]
            provider.check_parents(root_id, parent)
            if provider.path(root_id, parent).lstat().st_dev != roots[root_id].lstat().st_dev:
                raise ValueError("cross-volume parent")
        try:
            st = path.lstat()
        except FileNotFoundError:
            if not rel:
                raise
            provider.check_parents(root_id, parent)
            return None
        provider.check_parents(root_id, rel)
        if inventory.is_reparse(st) or st.st_dev != roots[root_id].lstat().st_dev:
            raise ValueError("link or cross-volume source")
        signature = inventory.signature(st)
        if inventory.signature(path.lstat()) != signature:
            raise ValueError("source changed during probe")
        return signature
    return probe


def _absolute_path(value):
    from pathlib import Path
    import ntpath
    raw = str(value)
    path = Path(raw)
    if not path.is_absolute():
        raise ValueError("absolute path required")
    if os.name == "nt":
        drive = ntpath.splitdrive(raw)[0]
        if len(drive) != 2 or not drive[0].isalpha() or drive[1] != ":":
            raise ValueError("local drive path required")
    return Path(os.path.normpath(raw))


def _output_name(path):
    import ntpath
    import v2_manifest
    tail = ntpath.splitdrive(str(path))[1] if os.name == "nt" else str(path)
    for part in tail.replace("\\", "/").split("/"):
        if not part:
            continue
        if ":" in part or part.endswith((" ", ".")) or any(c in part for c in '<>"|?*') or part.split(".")[0].upper() in v2_manifest.WINDOWS_DEVICES:
            raise ValueError("ambiguous or device output path")


def _load_cache(path, previous, selected):
    """Check report digest and provenance; a checksum is not a signature."""
    import hashlib
    import re
    import v2_manifest
    path = v2_manifest._ordinary(path)
    digester = hashlib.sha256()
    found = {}
    with path.open("rb") as stream:
        before = os.fstat(stream.fileno())
        if before.st_size > 256 * 1024 * 1024:
            raise ValueError("cache byte budget exceeded")
        count = 0
        bytes_read = 0
        footer = None
        while True:
            line = stream.readline(1024 * 1024 + 1)
            if not line:
                break
            bytes_read += len(line)
            if bytes_read > 256 * 1024 * 1024:
                raise ValueError("cache byte budget exceeded")
            if len(line) > 1024 * 1024 or not line.endswith(b"\n"):
                raise ValueError("invalid cache line")
            count += 1
            if count > 1000002:
                raise ValueError("cache row budget exceeded")
            try:
                value = v2_manifest._loads(line)
            except RecursionError as exc:
                raise ValueError("cache JSON nesting exceeded") from exc
            if not isinstance(value, dict) or footer is not None:
                raise ValueError("invalid cache record")
            if count == 1:
                if value.get("type") != "incremental_review" or value.get("current_manifest_sha256") != previous["manifest_sha256"] or value.get("policy") != previous["policy"] or value.get("sources") != previous["sources"] or value.get("inventory_status") != "complete":
                    raise ValueError("cache provenance mismatch")
            elif value.get("type") == "footer":
                footer = value
                if value.get("status") != "complete" or value.get("content_sha256") != digester.hexdigest():
                    raise ValueError("cache footer or digest invalid")
                continue
            else:
                source, rel = value.get("source"), value.get("path")
                if not isinstance(source, str) or not isinstance(rel, str):
                    raise ValueError("invalid cache row identity")
                key = (source, rel)
                if key in selected and value.get("hash_status") in ("computed", "reused"):
                    digest = value.get("sha256")
                    identity = value.get("new_identity")
                    if key in found or not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest) or not v2_manifest._valid_identity(identity):
                        raise ValueError("invalid or duplicate cached digest")
                    found[key] = (identity, digest)
            digester.update(line)
        after = os.fstat(stream.fileno())
    if footer is None or v2_manifest._identity(before) != v2_manifest._identity(after) or v2_manifest._identity(after) != v2_manifest._identity(path.stat()):
        raise ValueError("cache changed or incomplete")
    return found


def _hash_file(roots, root_id, rel, expected, budget):
    """Hash one explicitly selected ordinary file after handle validation."""
    import hashlib
    import asset_inspector as asset
    import storage_inventory_v2 as inventory
    if len(expected) != 8 or expected[0] <= 0 or expected[1] <= 0 or expected[6] != 1 or expected[3] > budget[0]:
        raise ValueError("hash identity or byte budget unavailable")
    provider = inventory.LocalProvider(roots)
    probe = local_probe(roots)
    if probe(root_id, rel) != expected:
        raise ValueError("file changed before hashing")
    path, root = provider.path(root_id, rel), roots[root_id]
    budget[0] -= expected[3]
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        asset.verify_open_handle(stream, root, path)
        if inventory.signature(os.fstat(stream.fileno())) != expected:
            raise ValueError("opened file identity changed")
        left = expected[3]
        while left:
            block = stream.read(min(left, 1024 * 1024))
            if not block:
                raise ValueError("file shortened while hashing")
            digest.update(block)
            budget[1] += len(block)
            left -= len(block)
        if inventory.signature(os.fstat(stream.fileno())) != expected or probe(root_id, rel) != expected:
            raise ValueError("file changed during hashing")
    return digest.hexdigest()


def run_cli(args):
    import json
    import hashlib
    from pathlib import Path
    import asset_inspector as asset
    import storage_inventory_v2 as inventory
    import v2_manifest
    if type(args.max_rows) is not int or not 1 <= args.max_rows <= 1000000:
        raise ValueError("max_rows must be between 1 and 1000000")
    current_path = v2_manifest._ordinary(_absolute_path(args.current))
    previous_path = v2_manifest._ordinary(_absolute_path(args.previous))
    current = v2_manifest.verify_report(current_path, max_rows=args.max_rows, max_bytes=256 * 1024 * 1024)
    previous = v2_manifest.verify_report(previous_path, max_rows=args.max_rows, max_bytes=256 * 1024 * 1024)
    sources = current["sources"]
    def key(path):
        return os.path.normcase(os.path.normpath(str(_absolute_path(path))))
    supplied = {_absolute_path(value) for value in args.root}
    requested = {key(path): path for path in supplied}
    if len(requested) != len(args.root) or set(requested) != {key(source["path"]) for source in sources}:
        raise ValueError("explicit roots must exactly match current manifest sources")
    roots = {s["root_id"]: inventory._ordinary_directory(requested[key(s["path"])]) for s in sources}
    for source in sources:
        root = roots[source["root_id"]]
        if inventory._physical_volume(root) != source.get("physical_volume"):
            raise ValueError("source physical volume changed or unavailable")
    for i, root in enumerate(roots.values()):
        if any(inventory._overlap(root, other) for other in list(roots.values())[:i]):
            raise ValueError("source roots overlap")
    hash_values = getattr(args, "hash_file", [])
    hash_budget = getattr(args, "hash_max_bytes", None)
    cache_arg = getattr(args, "hash_cache", None)
    if len(hash_values) > 100 or (hash_values and (type(hash_budget) is not int or not 1 <= hash_budget <= 1024 * 1024 * 1024)):
        raise ValueError("hash requests require 1..100 files and a 1..1073741824 byte budget")
    if not hash_values and (hash_budget is not None or cache_arg is not None):
        raise ValueError("hash budget and cache require explicit hash files")
    if hash_values and not args.output:
        raise ValueError("hash requests require a detailed output report")
    source_by_id = {s["root_id"]: key(s["path"]) for s in sources}
    selected = {}
    for value in hash_values:
        root_id, sep, rel = value.partition("=")
        if not sep or root_id not in roots or not rel:
            raise ValueError("hash-file requires ROOT_ID=RELATIVE_PATH")
        rel = inventory.safe_relative(rel)
        item_key = (source_by_id[root_id], rel)
        if item_key in selected:
            raise ValueError("duplicate hash file")
        selected[item_key] = root_id
    cache_path = _absolute_path(cache_arg) if cache_arg else None
    cache, cache_error = {}, None
    if cache_path:
        try:
            cache = _load_cache(cache_path, previous, selected)
        except (OSError, ValueError, UnicodeError, EOFError) as exc:
            cache_error = str(exc) or type(exc).__name__
    output = None
    if args.output:
        candidate = _absolute_path(args.output)
        _output_name(candidate)
        all_source_paths = []
        for manifest in (previous, current):
            all_sources = manifest.get("all_sources", [])
            if not isinstance(all_sources, list):
                raise ValueError("invalid all_sources")
            for source in manifest["sources"] + all_sources:
                if not isinstance(source, dict) or not isinstance(source.get("path"), str):
                    raise ValueError("invalid all_sources path")
                all_source_paths.append(Path(os.path.normpath(str(_absolute_path(source["path"])))))
        if any(inventory._overlap(candidate, root) for root in all_source_paths) or any(inventory._overlap(candidate, path.parent) for path in (previous_path, current_path)) or (cache_path is not None and inventory._overlap(candidate, cache_path)):
            raise ValueError("output overlaps source or input report")
        parent = inventory._ordinary_directory(candidate.parent)
        output = parent / candidate.name
        if any(inventory._overlap(output, root) for root in all_source_paths) or any(inventory._overlap(output, path.parent) for path in (previous_path, current_path)) or (cache_path is not None and inventory._overlap(output, cache_path)):
            raise ValueError("resolved output overlaps source or input report")
        if output.suffix.lower() != ".jsonl":
            raise ValueError("output must be a new .jsonl file")
        volumes = {inventory._physical_volume(root) for root in roots.values()}
        if len(volumes) != 1 or inventory._physical_volume(parent) not in volumes:
            raise ValueError("output must be on the sole source physical volume")
    counts = {name: 0 for name in ("added", "changed", "missing", "unchanged", "unknown")}
    net_bytes = net_files = 0
    added_bytes = removed_bytes = added_files = removed_files = 0
    handle = output.open("xb") if output is not None else None
    written = 0
    content_digest = hashlib.sha256()
    hash_counts = {"computed": 0, "reused": 0, "unknown": 0}
    hash_budget_state = [hash_budget or 0, 0]
    pending = set(selected)
    def write(value, track=True):
        nonlocal written
        if handle:
            data = (json.dumps(value, ensure_ascii=True, separators=(",", ":")) + "\n").encode("ascii")
            written += len(data)
            if written > 256 * 1024 * 1024:
                raise ValueError("output byte budget exceeded; report incomplete")
            handle.write(data)
            if track:
                content_digest.update(data)
    try:
        write({"type": "incremental_review", "status": "incomplete", "current_manifest_sha256": current["manifest_sha256"], "inventory_status": current["status"], "policy": current["policy"], "sources": sources})
        for item in compare_manifests(previous_path, current_path, probe=local_probe(roots), max_rows=args.max_rows,
                                      expected_previous=previous["manifest_sha256"], expected_current=current["manifest_sha256"]):
            counts[item["status"]] += 1
            if item["status"] != "unknown":
                byte_change = item["new_bytes"] - item["old_bytes"]
                file_change = int(item["new_kind"] == "file") - int(item["old_kind"] == "file")
                net_bytes += byte_change
                net_files += file_change
                added_bytes += max(0, byte_change)
                removed_bytes += max(0, -byte_change)
                added_files += max(0, file_change)
                removed_files += max(0, -file_change)
            item_key = (item["source"], item["path"])
            if item_key in selected:
                pending.discard(item_key)
                hash_status, reason, digest = "unknown", None, None
                if cache_error:
                    reason = "cache_invalid"
                elif item["status"] not in ("unchanged", "changed", "added") or item["new_kind"] != "file":
                    reason = "file_or_coverage_unknown"
                else:
                    try:
                        identity = item["new_identity"]
                        cached = cache.get(item_key)
                        if item["status"] == "unchanged" and cached and cached[0] == identity:
                            digest, hash_status = cached[1], "reused"
                        else:
                            digest = _hash_file(roots, selected[item_key], item["path"], identity, hash_budget_state)
                            hash_status = "computed"
                    except (OSError, ValueError, asset.AssetError) as exc:
                        reason = str(exc) or type(exc).__name__
                hash_counts[hash_status] += 1
                item.update(hash_status=hash_status, sha256=digest, hash_reason=reason)
            write(item)
        for source, rel in sorted(pending):
            hash_counts["unknown"] += 1
            write({"type": "hash_request", "source": source, "path": rel, "hash_status": "unknown", "hash_reason": "not_observed"})
        complete = previous["status"] == current["status"] == "complete" and not counts["unknown"] and not hash_counts["unknown"]
        unexplained_bytes = current["totals"]["logical_bytes"] - previous["totals"]["logical_bytes"] - net_bytes if complete else None
        unexplained_files = current["totals"]["files"] - previous["totals"]["files"] - net_files if complete else None
        if unexplained_bytes not in (None, 0) or unexplained_files not in (None, 0):
            complete = False
        response = {"status": "complete" if complete else "partial", "counts": counts,
                    "known_net_logical_bytes": net_bytes, "known_net_files": net_files,
                    "known_increased_logical_bytes": added_bytes, "known_decreased_logical_bytes": removed_bytes,
                    "known_added_files": added_files, "known_removed_files": removed_files,
                    "unexplained_logical_bytes": unexplained_bytes, "unexplained_files": unexplained_files,
                    "hash_counts": hash_counts, "hash_bytes_read": hash_budget_state[1],
                    "hash_cache_status": "invalid" if cache_error else ("validated" if cache_path else "not_provided"),
                    "authority": "review_only_no_move_or_delete", "output": str(output) if output else None}
        write({"type": "footer", **response, "content_sha256": content_digest.hexdigest()}, track=False)
    finally:
        if handle:
            handle.close()
    return response
