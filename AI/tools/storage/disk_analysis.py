"""Bounded handle-relative volume analysis; sizes are logical bytes only."""
import time


def _stats():
    return {"logicalBytes": 0, "fileCount": 0, "entryCount": 0, "complete": True,
            "truncated": False, "errorCount": 0, "permissionErrorCount": 0,
            "skippedReparseCount": 0}


def analyze(root, limit=100000, seconds=30, cancelled=lambda: False, clock=time.monotonic):
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 100000:
        raise ValueError("invalid_limit")
    if not isinstance(seconds, (int, float)) or isinstance(seconds, bool) or not 1 <= seconds <= 30:
        raise ValueError("invalid_limit")
    deadline, seen, stop = clock() + seconds, 0, ""

    def stopped():
        nonlocal stop
        if not stop:
            if cancelled():
                stop = "cancelled"
            elif clock() >= deadline:
                stop = "timeLimit"
            elif seen >= limit:
                stop = "entryLimit"
        return bool(stop)

    def error(stats, exc):
        stats["errorCount"] += 1
        if isinstance(exc, PermissionError):
            stats["permissionErrorCount"] += 1
        stats["complete"] = False

    def walk(directory, stats, depth, group_limit):
        nonlocal seen
        try:
            entries = iter(directory.entries())
            while not stopped() and stats["entryCount"] < group_limit:
                try:
                    entry = next(entries)
                except StopIteration:
                    return
                seen += 1
                stats["entryCount"] += 1
                attrs = entry["attributes"]
                if attrs & 0x400:
                    stats["skippedReparseCount"] += 1
                    stats["complete"] = False
                elif not attrs & 0x10:
                    stats["fileCount"] += 1
                    stats["logicalBytes"] += max(0, entry["size"])
                elif depth >= 128:
                    stats["errorCount"] += 1
                    stats["complete"] = False
                else:
                    try:
                        with directory.open_child(entry["name"], True) as child:
                            info = child.info()
                            if entry["file_id"] and ((info.index_high << 32) | info.index_low) != entry["file_id"]:
                                raise ValueError("entry_changed")
                            walk(child, stats, depth + 1, group_limit)
                    except (OSError, ValueError) as exc:
                        error(stats, exc)
            stats["complete"], stats["truncated"] = False, True
        except (OSError, ValueError) as exc:
            error(stats, exc)

    groups = [{"name": "", "kind": "rootFiles", "status": "partial", "stopReason": "", **_stats()}]
    root_stats = groups[0]
    try:
        entries = iter(root.entries())
        while not stopped():
            try:
                entry = next(entries)
            except StopIteration:
                break
            seen += 1
            root_stats["entryCount"] += 1
            attrs = entry["attributes"]
            if attrs & 0x400:
                root_stats["skippedReparseCount"] += 1
                root_stats["complete"] = False
            elif attrs & 0x10:
                groups.append({"name": entry["name"], "kind": "directory", "status": "notStarted",
                               "stopReason": "", **{**_stats(), "complete": False}, "_file_id": entry["file_id"]})
            else:
                root_stats["fileCount"] += 1
                root_stats["logicalBytes"] += max(0, entry["size"])
    except (OSError, ValueError) as exc:
        error(root_stats, exc)
    if stop:
        root_stats["complete"], root_stats["truncated"] = False, True
    if root_stats["complete"]:
        root_stats["status"] = "complete"
    for index in range(1, len(groups)):
        group = groups[index]
        file_id = group.pop("_file_id")
        if stopped():
            continue
        group["status"], group["complete"] = "partial", True
        share = max(1, (limit - seen) // (len(groups) - index))
        try:
            with root.open_child(group["name"], True) as child:
                info = child.info()
                if file_id and ((info.index_high << 32) | info.index_low) != file_id:
                    raise ValueError("entry_changed")
                walk(child, group, 1, share)
        except (OSError, ValueError) as exc:
            error(group, exc)
        if group["truncated"]:
            group["stopReason"] = stop or "groupEntryLimit"
        if group["complete"]:
            group["status"] = "complete"
    total = _stats()
    for group in groups:
        for key in ("logicalBytes", "fileCount", "entryCount", "errorCount", "permissionErrorCount", "skippedReparseCount"):
            total[key] += group[key]
        total["complete"] &= group["complete"]
        total["truncated"] |= group["truncated"]
    if stop:
        total["complete"], total["truncated"] = False, True
    return {"groups": groups, "total": total, "complete": total["complete"], "truncated": total["truncated"],
            "stopReason": stop or ("groupEntryLimit" if total["truncated"] else ""),
            "errorCount": total["errorCount"], "permissionErrorCount": total["permissionErrorCount"],
            "skippedReparseCount": total["skippedReparseCount"]}
