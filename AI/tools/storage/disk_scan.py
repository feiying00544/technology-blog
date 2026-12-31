"""Bounded policy scans over an injected handle-relative filesystem."""
import contextlib
import fnmatch
import ntpath
import re
import time


_FILES = frozenset("gradle.properties|init.gradle|init.gradle.kts|cookies|cookies-journal|history|history-journal|login data|login data-journal|login data for account|web data|web data-journal|preferences|secure preferences|local state|bookmarks|bookmarks.bak|favicons|favicons-journal|top sites|shortcuts|network action predictor|affiliation database|trust tokens".split("|"))
_DIRS = frozenset("local storage|session storage|indexeddb|sync data|safe browsing|extension state|extension rules|extension scripts|local extension settings|managed extension settings|login data for account|webrtc logs".split("|"))
_WRITABLE = (r"%LOCALAPPDATA%", r"%TEMP%", r"%APPDATA%", r"%USERPROFILE%\.cache",
             r"%USERPROFILE%\.gradle", r"%USERPROFILE%\.m2", r"%USERPROFILE%\.npm",
             r"%ProgramData%\Microsoft\Windows\WER", r"%ProgramData%\Thunder Network")
_REPORT = (r"%SystemRoot%", r"%ProgramData%\Microsoft\Windows\DeliveryOptimization",
           r"%ProgramData%\Package Cache", r"%SystemDrive%\Windows.old", r"%SystemDrive%\$WINDOWS.~BT",
           r"%SystemDrive%\$WINDOWS.~WS", r"%SystemDrive%\$Recycle.Bin", r"%SystemDrive%\hiberfil.sys",
           r"%SystemDrive%\pagefile.sys", r"%SystemDrive%\swapfile.sys", r"%USERPROFILE%\Downloads")
_ENV = re.compile(r"%([^%]+)%")


def _expand(value, environment):
    values = {key.casefold(): val for key, val in environment.items()}
    return _ENV.sub(lambda match: values.get(match.group(1).casefold(), match.group(0)), value)


def _path(value):
    if not isinstance(value, str) or "%" in value or "/" in value or "\x00" in value:
        raise ValueError("unsafe_path")
    drive, tail = ntpath.splitdrive(value)
    if not re.fullmatch(r"[A-Za-z]:", drive) or not tail.startswith("\\") or ":" in tail:
        raise ValueError("unsafe_path")
    parts = tail.split("\\")[1:]
    if any(not part or part in (".", "..") or part.endswith((".", " ")) for part in parts):
        raise ValueError("unsafe_path")
    if ntpath.normpath(value).casefold() != value.casefold():
        raise ValueError("unsafe_path")
    return drive.upper() + "\\", parts


def _within(path, roots):
    value = ntpath.normcase(path)
    return any(value == ntpath.normcase(root) or value.startswith(ntpath.normcase(root).rstrip("\\") + "\\")
               for root in roots)


def _identity(info):
    return (info.index_high << 32) | info.index_low


def scan(config, backend, environment, *, max_items=200000, seconds=30, cancelled=lambda: False,
         clock=time.monotonic, now=time.time):
    if type(max_items) is not int or not 1 <= max_items <= 200000 or type(seconds) is not int or not 1 <= seconds <= 300:
        raise ValueError("invalid_limit")
    if not isinstance(config, dict) or type(config.get("policyVersion")) is not int or config["policyVersion"] <= 0:
        raise ValueError("invalid_policy")
    defs = config.get("targets")
    if not isinstance(defs, list) or not isinstance(config.get("allowedRoots"), list):
        raise ValueError("invalid_policy")
    allowed, writable, reports = [], [], []
    for item, output in ((config["allowedRoots"], allowed), (_WRITABLE, writable), (_REPORT, reports)):
        for root in item:
            expanded = _expand(root, environment)
            if "%" not in expanded:
                _path(expanded)
                output.append(expanded)
    if any(not _within(root, writable + reports) for root in allowed):
        raise ValueError("invalid_policy")
    deadline, start_time = clock() + seconds, now()
    volume_roots = {row["root"].upper() for row in backend.volumes()}
    identities, paths, entries_seen = set(), set(), 0
    rows, complete = [], True
    names = {}

    def stopped():
        return cancelled() or clock() >= deadline

    for target in defs:
        if not isinstance(target, dict) or not isinstance(target.get("id"), str) or not isinstance(target.get("name"), str):
            raise ValueError("invalid_policy")
        identifier = target["id"]
        if not identifier or identifier in names:
            raise ValueError("invalid_policy")
        names[identifier] = target["name"]
        row = {"scan": {"id": identifier, "status": "ok", "candidateBytes": 0, "fileCount": 0},
               "processStatus": "unknown", "knownAllocatedBytes": 0, "allocatedBytes": None,
               "allocationErrors": 0, "duplicateHardlinkEntries": 0, "hardlinkedFiles": 0, "complete": False}
        rows.append(row)
        out = row["scan"]
        action, scope = target.get("action"), target.get("scope")
        if action not in ("permanent", "reportOnly") or scope not in ("self", "contents", "matchingFiles") or target.get("followReparsePoints") is not False:
            raise ValueError("invalid_policy")
        if stopped():
            out["status"] = "partial"
            complete = False
            continue
        if entries_seen >= max_items:
            out["status"], out["truncated"] = "truncated", True
            complete = False
            continue
        requires = target.get("requireIdle", [])
        if not isinstance(requires, list):
            raise ValueError("invalid_policy")
        if requires:
            row["processStatus"] = "idle"
            for probe in requires:
                state = backend.idle(probe)
                if state not in ("idle", "busy", "unavailable"):
                    state = "unavailable"
                if state != "idle":
                    row["processStatus"], row["blockedBy"], out["status"] = state, probe, "skipped-process"
                    break
            if out["status"] == "skipped-process":
                complete = False
                continue
        source = target.get("path") or target.get("pathGlob")
        if not isinstance(source, str) or bool(target.get("path")) == bool(target.get("pathGlob")):
            raise ValueError("invalid_policy")
        expanded = _expand(source, environment)
        if "%" in expanded:
            out["status"] = "unresolved"
            complete = False
            continue
        root, parts = _path(expanded)
        wildcard = [index for index, part in enumerate(parts) if "*" in part or "?" in part]
        if wildcard and (len(wildcard) != 1 or parts[wildcard[0]] != "*" or not target.get("pathGlob")):
            raise ValueError("invalid_policy")
        prefix = root + "\\".join(parts[:wildcard[0]] if wildcard else parts)
        if not _within(prefix, allowed) or (action == "permanent" and not _within(prefix, writable)):
            raise ValueError("unsafe_path")
        if root not in volume_roots:
            out["status"] = "error"
            complete = False
            continue
        include = target.get("includeSubdirs", [])
        if not isinstance(include, list) or any(not isinstance(p, str) or not p or any(x in ("", ".", "..") for x in p.split("\\")) or any(c in p for c in ":/*?") for p in include):
            raise ValueError("invalid_policy")
        found, inaccessible = 0, 0

        def record_error(exc, name, depth):
            if "errorKind" not in out:
                out["errorKind"] = "permission" if isinstance(exc, PermissionError) else "io"
                if name:
                    out["errorName"] = name
                if depth:
                    out["errorDepth"] = depth

        def walk(directory, path, depth):
            nonlocal entries_seen
            if depth > 128:
                raise ValueError("depth_limit")
            for entry in directory.entries():
                if stopped():
                    if out["status"] == "ok":
                        out["status"] = "partial"
                    return
                if entries_seen >= max_items:
                    if out["status"] == "ok":
                        out["status"] = "truncated"
                    out["truncated"] = True
                    return
                entries_seen += 1
                name, attrs = entry["name"], entry["attributes"]
                is_dir = bool(attrs & 0x10)
                if action == "permanent" and name.casefold() in (_DIRS if is_dir else _FILES):
                    out["protectedSkipped"] = out.get("protectedSkipped", 0) + 1
                    continue
                if attrs & 0x400:
                    out["reparseSkipped"] = out.get("reparseSkipped", 0) + 1
                    continue
                child_path = path + "\\" + name
                try:
                    with directory.open_child(name, is_dir) as child:
                        if entry["file_id"] and _identity(child.info()) != entry["file_id"]:
                            raise ValueError("entry_changed")
                        if is_dir:
                            walk(child, child_path, depth + 1)
                            directory_key = ntpath.normcase(child_path)
                            if (action == "permanent" and scope == "contents" and not stopped()
                                    and entries_seen < max_items and directory_key not in paths):
                                paths.add(directory_key)
                                out["dirCount"] = out.get("dirCount", 0) + 1
                            continue
                        patterns = target.get("match", [])
                        if scope == "matchingFiles" and patterns and not any(fnmatch.fnmatchcase(name, pattern) for pattern in patterns):
                            continue
                        created = entry["created"] / 10000000 - 11644473600
                        written = entry["written"] / 10000000 - 11644473600
                        if start_time - created < target.get("minAgeHours", 0) * 3600 or start_time - max(created, written) < target.get("protectRecentHours", 0) * 3600:
                            continue
                        key = ntpath.normcase(child_path)
                        if key in paths:
                            continue
                        if entry["size"] > 2**63 - 1 - out["candidateBytes"]:
                            out["status"] = "partial"
                            continue
                        paths.add(key)
                        out["candidateBytes"] += entry["size"]
                        out["fileCount"] += 1
                        try:
                            identity, allocated, links = child.allocation()
                            if identity in identities:
                                row["duplicateHardlinkEntries"] += 1
                            elif allocated > 2**63 - 1 - row["knownAllocatedBytes"]:
                                row["allocationErrors"] += 1
                            else:
                                identities.add(identity)
                                row["knownAllocatedBytes"] += allocated
                                row["hardlinkedFiles"] += links > 1
                        except (OSError, ValueError):
                            row["allocationErrors"] += 1
                except (OSError, ValueError) as exc:
                    record_error(exc, name, depth)
                    out["status"] = "partial"

        def visit(parts_to_open):
            nonlocal found, inaccessible, entries_seen
            if stopped():
                if out["status"] == "ok":
                    out["status"] = "partial"
                return
            if entries_seen >= max_items:
                if out["status"] == "ok":
                    out["status"] = "truncated"
                out["truncated"] = True
                return
            try:
                with contextlib.ExitStack() as stack:
                    current = stack.enter_context(backend.open_root(root))
                    for index, part in enumerate(parts_to_open):
                        directory = index < len(parts_to_open) - 1 or scope != "self"
                        current = stack.enter_context(current.open_child(part, directory))
                    found += 1
                    if scope == "self":
                        path_key = ntpath.normcase(root + "\\".join(parts_to_open))
                        if path_key in paths:
                            return
                        paths.add(path_key)
                        info = current.info()
                        entries_seen += 1
                        out["fileCount"] += 1
                        out["candidateBytes"] += (info.size_high << 32) | info.size_low
                        try:
                            identity, allocated, links = current.allocation()
                            if identity in identities:
                                row["duplicateHardlinkEntries"] += 1
                            elif allocated > 2**63 - 1 - row["knownAllocatedBytes"]:
                                row["allocationErrors"] += 1
                            else:
                                identities.add(identity)
                                row["knownAllocatedBytes"] += allocated
                                row["hardlinkedFiles"] += links > 1
                        except (OSError, ValueError):
                            row["allocationErrors"] += 1
                    else:
                        walk(current, root + "\\".join(parts_to_open), 1)
            except FileNotFoundError:
                return
            except (OSError, ValueError) as exc:
                inaccessible += 1
                record_error(exc, parts_to_open[-1] if parts_to_open else "", 0)

        suffixes = [sub.split("\\") for sub in include] if include else [[]]
        if stopped():
            out["status"] = "partial"
        elif wildcard:
            position = wildcard[0]
            try:
                with contextlib.ExitStack() as stack:
                    parent = stack.enter_context(backend.open_root(root))
                    for part in parts[:position]:
                        parent = stack.enter_context(parent.open_child(part, True))
                    for entry in parent.entries():
                        if stopped():
                            if out["status"] == "ok":
                                out["status"] = "partial"
                            break
                        if entries_seen >= max_items:
                            if out["status"] == "ok":
                                out["status"] = "truncated"
                            out["truncated"] = True
                            break
                        entries_seen += 1
                        if entry["attributes"] & 0x400:
                            out["reparseSkipped"] = out.get("reparseSkipped", 0) + 1
                            continue
                        if entry["attributes"] & 0x10 and not entry["attributes"] & 0x400:
                            for suffix in suffixes:
                                visit(parts[:position] + [entry["name"]] + parts[position + 1:] + suffix)
            except FileNotFoundError:
                pass
            except (OSError, ValueError) as exc:
                inaccessible += 1
                record_error(exc, parts[position - 1] if position else "", 0)
        else:
            for suffix in suffixes:
                visit(parts + suffix)
        if not found and out["status"] == "ok":
            out["status"] = ("permission" if out.get("errorKind") == "permission" else "error") if inaccessible else "not-found"
            if not inaccessible:
                out["errorKind"] = "notFound"
        elif inaccessible and out["status"] == "ok":
            out["status"] = "partial"
        if stopped() and out["status"] == "ok":
            out["status"] = "partial"
        if not row["allocationErrors"] and not out.get("reparseSkipped") and out["status"] in ("ok", "not-found"):
            row["allocatedBytes"] = row["knownAllocatedBytes"]
        row["complete"] = out["status"] == "ok" and not out.get("reparseSkipped") and not row["allocationErrors"] and row["processStatus"] == "idle"
        complete &= row["complete"]
    return {"schemaVersion": 1, "toolVersion": "1.0.0", "allocationScope": "default data stream allocation; sparse or compressed files, alternate streams, filesystem metadata and reclaimable bytes are unknown", "readOnly": True, "policyVersion": config["policyVersion"], "snapshotConsistency": "non-atomic", "complete": complete, "targets": rows, "targetNames": names}
