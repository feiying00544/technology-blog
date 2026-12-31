"""Guarded direct archive engine for a separately confirmed build selection.

The adapter must bind the build receipt to the current user and source lease,
revalidate its inventory, and authenticate the transient confirmation before
calling this engine. The engine writes no control, selection, or progress files.
"""
from contextlib import ExitStack
import ntpath
import os
import re
import shutil

from .independent_registry import index_manifest, _relative
from .history_guard import HistorySelection, guard
from .history_loader import load as load_history_policy
from .independent_windows import (DirectoryCreationUnconfirmed, EndpointUnconfirmed, NativeRename,
                                  create_pinned_child, exclusive_file, executable_short_basename,
                                  open_create_directory,
                                  pinned_directory_chain, require_executable_idle)


_RUN = re.compile(r"wb-[0-9a-f]{32}\Z")
_SESSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")
_HASH = re.compile(r"[0-9a-f]{64}\Z")
_CACHE = re.compile(r"gocache/([0-9a-f]{2})/([0-9a-f]{64})-[ad]\Z")
_TMP = re.compile(r"tmp/go-build[0-9]+/b[0-9]+/(_pkg_\.a|[A-Za-z0-9_.-]+\.o|importcfg(?:\.link)?)\Z")
_SENSITIVE = re.compile(r"(?:^|[._-])(credentials?|secrets?|tokens?|passwords?|private[._-]?keys?)(?:$|[._-])")


def _protected(name):
    names = {".git", ".ssh", ".aws", ".gnupg", ".codex", ".config", ".env", "id_rsa", "id_ed25519", "data", "recovery", "backups"}
    suffixes = (".key", ".pem", ".p12", ".pfx", ".crt", ".cer", ".dpapi", ".kdbx", ".db", ".sqlite", ".sqlite3")
    return any(part in names or part.startswith(".env.") or part.endswith(suffixes) or _SENSITIVE.search(part)
               for part in name.casefold().split("/"))


def _key(path):
    return ntpath.normcase(path).casefold()


def _same_directory(left, right):
    return (left[0], left[1], left[3], left[6]) == (right[0], right[1], right[3], right[6])


def _abs(path):
    if (not isinstance(path, str) or not re.fullmatch(r"[A-Za-z]:\\.*", path)
            or ntpath.normpath(path) != path):
        raise ValueError("invalid_direct_path")
    return path


def validate_plan(plan):
    if not isinstance(plan, dict) or plan.get("schemaVersion") != 1 or type(plan.get("schemaVersion")) is not int:
        raise ValueError("invalid_direct_plan")
    source, destination, state = (_abs(plan.get(key)) for key in ("sourceRoot", "destinationRoot", "stateRoot"))
    repo = ntpath.dirname(ntpath.dirname(ntpath.dirname(state)))
    if _key(state) != _key(ntpath.join(repo, ".local", "archive", "state")):
        raise ValueError("invalid_state_root")
    batch = ntpath.basename(source)
    source_parent = ntpath.basename(ntpath.dirname(source))
    prefix = "go-tool-session-build-"
    if (not source_parent.startswith(prefix) or not _RUN.fullmatch(batch)
            or not _SESSION.fullmatch(source_parent[len(prefix):]) or source_parent.endswith(".")
            or _key(ntpath.dirname(ntpath.dirname(source))) != _key(ntpath.join(repo, "output", "independent"))
            or _key(destination) != _key(ntpath.join(repo, "output", "archived", "go-tool-archive",
                                                     source_parent[len(prefix):], batch))):
        raise ValueError("invalid_batch_binding")
    entries = plan.get("entries")
    attested = plan.get("attestExecutable")
    if not isinstance(entries, list) or not 0 < len(entries) <= 100000 or type(attested) is not bool:
        raise ValueError("invalid_direct_selection")
    seen = set()
    for index, item in enumerate(entries):
        if not isinstance(item, dict):
            raise ValueError("invalid_direct_selection")
        name, dest = item.get("sourceRelativePath"), item.get("destinationRelativePath")
        if (not isinstance(name, str) or name != dest or _relative(name).replace("\\", "/") != name
                or name.casefold() in seen or _protected(name)):
            raise ValueError("invalid_direct_selection")
        seen.add(name.casefold())
        size, digest, category = item.get("bytes"), item.get("sha256"), item.get("category")
        if type(size) is not int or size < 0 or not isinstance(digest, str) or not _HASH.fullmatch(digest):
            raise ValueError("invalid_direct_selection")
        cache = _CACHE.fullmatch(name)
        if category == "gocache" and cache and cache.group(1) == cache.group(2)[:2]:
            continue
        if category == "tmp" and _TMP.fullmatch(name):
            continue
        if category == "executable" and name == "out/go-tool.exe" and attested and index == len(entries) - 1:
            continue
        raise ValueError("invalid_direct_selection")
    return repo


def _missing(path):
    try:
        os.lstat(path)
    except FileNotFoundError:
        return True
    return False


def _capacity(repo, count):
    minimum = max(10 * 1024**3, 2 * (16 * 1024**2 + count * 4096))
    for root in ("C:\\", repo):
        if shutil.disk_usage(root).free <= minimum:
            raise ValueError("direct_capacity_unavailable")


def _nearest_existing(directory, repo):
    current = directory
    while _missing(current):
        if _key(current) == _key(repo):
            raise ValueError("destination_ancestor_missing")
        parent = ntpath.dirname(current)
        if parent == current:
            raise ValueError("destination_ancestor_missing")
        current = parent
    if ntpath.commonpath((repo, current)).casefold() != repo.casefold():
        raise ValueError("destination_outside_repository")
    return current


def _selected_index(plan, volume):
    root = lambda path: {"canonicalPath": path, "volumeId": "windows-volume-%08x" % volume}
    return index_manifest({"schemaVersion": 1, "profileId": "direct", "batchId": "selection", "batchMode": "archive",
                           "sourceRoot": root(plan["sourceRoot"]), "destinationRoot": root(plan["destinationRoot"]),
                           "entries": plan["entries"]})


def _preflight(plan, repo, executable_handle, executable_info, executable):
    observed = []
    for item in plan["entries"]:
        source = ntpath.join(plan["sourceRoot"], _relative(item["sourceRelativePath"]))
        destination = ntpath.join(plan["destinationRoot"], _relative(item["destinationRelativePath"]))
        anchor = _nearest_existing(ntpath.dirname(destination), repo)
        with pinned_directory_chain(ntpath.dirname(source)) as (left_api, left, left_chain), \
             pinned_directory_chain(anchor) as (right_api, right, right_chain), ExitStack() as stack:
            left_info = left_api.inspect(left, directory=True)
            right_info = right_api.inspect(right, directory=True)
            if item["category"] == "executable":
                if item["bytes"] != executable["bytes"] or item["sha256"] != executable["sha256"]:
                    raise ValueError("executable_evidence_changed")
                handle, file_info = executable_handle, executable_info
            else:
                _, handle, file_info = stack.enter_context(exclusive_file(source, item["bytes"], item["sha256"]))
            if (not handle or file_info[0] != left_info[0] or file_info[0] != right_info[0]
                    or left_info[6] != right_info[6] or not _missing(destination)):
                raise ValueError("direct_preflight_conflict")
            observed.append((file_info, left_info, anchor, right_info,
                             tuple(identity for _, identity in left_chain),
                             tuple(identity for _, identity in right_chain)))
    return observed


def _destination_parent(destination, evidence, created, stack):
    anchor, anchor_info = evidence[2], evidence[3]
    _, _, chain = stack.enter_context(pinned_directory_chain(anchor))
    if tuple(identity for _, identity in chain) != evidence[5]:
        raise ValueError("destination_ancestor_changed")
    api, handle, current = stack.enter_context(open_create_directory(anchor))
    if not _same_directory(current, anchor_info):
        raise ValueError("destination_ancestor_changed")
    relative = ntpath.relpath(ntpath.dirname(destination), anchor)
    if relative == ".":
        return api, handle, current
    if relative.startswith("..\\") or relative == ".." or ntpath.isabs(relative):
        raise ValueError("destination_ancestor_changed")
    current_path = anchor
    for part in relative.split("\\"):
        current_path = ntpath.join(current_path, part)
        known = created.get(_key(current_path))
        if known is None:
            api, handle, current = stack.enter_context(create_pinned_child(handle, part, current))
            created[_key(current_path)] = current
        else:
            api, handle, current = stack.enter_context(open_create_directory(current_path))
            if not _same_directory(current, known):
                raise ValueError("created_directory_changed")
    return api, handle, current


def _verify_endpoints(source, destination, item, expected):
    if not _missing(source):
        raise EndpointUnconfirmed("source_not_missing")
    with exclusive_file(destination, item["bytes"], item["sha256"]) as (_, _, current):
        if ((current[0], current[1], current[2], current[3], current[6]) !=
                (expected[0], expected[1], expected[2], expected[3], expected[6])):
            raise EndpointUnconfirmed("destination_evidence_changed")


def execute(plan, source_lease, validate_source, progress):
    """Perform one confirmed plan; no retries or automatic recovery occur."""
    repo = validate_plan(plan)
    policy = load_history_policy(repo, plan.get("policyPin"))
    entries = plan["entries"]
    result = {"kind": "result", "state": "failed", "verifiedMoved": 0,
              "total": len(entries), "endpointUnconfirmed": False}
    created = {}
    # Both callbacks are required adapter bindings; neither may perform moves.
    if not callable(source_lease) or not callable(validate_source) or not callable(progress):
        raise ValueError("missing_source_binding")
    exe_path = ntpath.join(plan["sourceRoot"], "out", "go-tool.exe")
    with source_lease(), ExitStack() as held:
        executable = validate_source(plan)
        if not isinstance(executable, dict) or executable.get("path") != "out/go-tool.exe":
            raise ValueError("invalid_executable_evidence")
        if not _missing(plan["destinationRoot"]):
            raise ValueError("destination_exists")
        _capacity(repo, len(entries))
        held.enter_context(pinned_directory_chain(ntpath.dirname(exe_path)))
        alias = executable_short_basename(exe_path)
        exe_stack = held.enter_context(ExitStack())
        _, exe_handle, exe_info = exe_stack.enter_context(exclusive_file(exe_path, executable.get("bytes"), executable.get("sha256")))
        require_executable_idle(exe_path, (exe_info[0], exe_info[1]), alias)
        evidence = _preflight(plan, repo, exe_handle, exe_info, executable)
        selected_index = _selected_index(plan, exe_info[0])
        with guard(plan["stateRoot"], HistorySelection(selected_index, policy, plan["policyPin"])) as registry:
            start = 0
            while start < len(entries):
                end, total_bytes = start, 0
                while end < len(entries) and end - start < 128:
                    size = entries[end]["bytes"]
                    if end > start and (size > 64 * 1024**2 or total_bytes > 64 * 1024**2 - size):
                        break
                    total_bytes += size
                    end += 1
                index, phase = start, "capacity"
                try:
                    _capacity(repo, len(entries))
                    phase = "candidate"
                    registry.check()
                    for index in range(start, end):
                        item, expected = entries[index], evidence[index]
                        source = ntpath.join(plan["sourceRoot"], _relative(item["sourceRelativePath"]))
                        destination = ntpath.join(plan["destinationRoot"], _relative(item["destinationRelativePath"]))
                        with ExitStack() as item_stack:
                            left_api, left, left_chain = item_stack.enter_context(pinned_directory_chain(ntpath.dirname(source)))
                            left_info = left_api.inspect(left, directory=True)
                            if (tuple(identity for _, identity in left_chain) != expected[4]
                                    or not _same_directory(left_info, expected[1])):
                                raise ValueError("source_parent_changed")
                            if item["category"] == "executable":
                                file_handle, file_info = exe_handle, exe_info
                            else:
                                file_stack = item_stack.enter_context(ExitStack())
                                _, file_handle, file_info = file_stack.enter_context(exclusive_file(source, item["bytes"], item["sha256"]))
                            if file_info != expected[0]:
                                raise ValueError("source_changed")
                            _, right, right_info = _destination_parent(destination, expected, created, item_stack)
                            NativeRename().rename(file_handle, left, right, ntpath.basename(source),
                                                  ntpath.basename(destination), file_info, left_info, right_info)
                            try:
                                if item["category"] == "executable":
                                    exe_stack.close()
                                else:
                                    file_stack.close()
                                _verify_endpoints(source, destination, item, file_info)
                            except Exception as error:
                                raise EndpointUnconfirmed("endpoint_observation_failed") from error
                            result["verifiedMoved"] += 1
                except Exception as error:
                    unconfirmed = isinstance(error, (EndpointUnconfirmed, DirectoryCreationUnconfirmed))
                    result.update(state="partial" if result["verifiedMoved"] or unconfirmed or created else "failed",
                                  endpointUnconfirmed=unconfirmed,
                                  errorCode=("endpoint_unconfirmed" if unconfirmed else
                                             "direct_capacity_unavailable" if phase == "capacity" else
                                             "coordination_unavailable" if phase == "coordination" else
                                             "candidate_or_registry_conflict"),
                                  failureIndex=index + 1)
                    return result
                try:
                    progress({"kind": "progress", "state": "running", "verifiedMoved": result["verifiedMoved"],
                              "total": len(entries), "endpointUnconfirmed": False})
                except Exception:
                    result.update(state="partial", errorCode="progress_unavailable")
                    return result
                start = end
    result["state"] = "completed"
    return result
