"""Read-only, conservative Git protection for validated V2 inventory rows."""
import os
from pathlib import Path
import stat
import subprocess


def _key(path):
    return path.casefold() if os.name == "nt" else path


def _relative(path):
    if not isinstance(path, str) or "\\" in path or ":" in path or "\0" in path or path.startswith("/"):
        raise ValueError("unsafe relative path")
    if path and any(part in ("", ".", "..") for part in path.split("/")):
        raise ValueError("unsafe relative path")
    if os.name == "nt" and any(part.endswith((".", " ")) for part in path.split("/")):
        raise ValueError("ambiguous relative path")
    return _key(path)


def _prefixes(path):
    parts = path.split("/") if path else []
    return ["/".join(parts[:i]) for i in range(len(parts) + 1)]


def _add_boundary(boundaries, ancestors, path):
    boundaries.add(path)
    ancestors.update(_prefixes(path))


def _inside(path, boundaries, ancestors):
    return path in ancestors or any(prefix in boundaries for prefix in _prefixes(path))


def _ordinary(path):
    p = Path(path)
    if not p.is_absolute() or str(p).startswith(("\\\\", "//")):
        raise ValueError("not an absolute local path")
    p = Path(os.path.abspath(p))
    if os.name == "nt":
        import ctypes
        drive = p.drive
        if len(drive) != 2 or ctypes.windll.kernel32.GetDriveTypeW(drive + "\\") not in (2, 3, 5, 6):
            raise ValueError("unknown or network drive")
    for item in (p, *p.parents):
        s = item.lstat()
        if stat.S_ISLNK(s.st_mode) or getattr(s, "st_file_attributes", 0) & 0x400:
            raise ValueError("reparse path")
    if not p.is_dir():
        raise ValueError("not a directory")
    return p


def _git(repo, *args, input_data=None, allow_no_match=False):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
               GIT_TERMINAL_PROMPT="0", GIT_ALLOW_PROTOCOL="")
    result = subprocess.run(["git", "--no-optional-locks", "-C", str(repo),
                             "-c", "core.fsmonitor=false", "-c", "core.excludesFile=" + os.devnull, *args], env=env,
                            input=input_data, stdin=subprocess.DEVNULL if input_data is None else None, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, timeout=60, check=False)
    if result.returncode and not (allow_no_match and result.returncode == 1):
        raise ValueError("Git inspection failed")
    return result.stdout


def _text(data):
    return data.decode("utf-8", "strict")


def _identity(path):
    s = path.stat()
    return s.st_dev, s.st_ino


def _git_snapshot(repo):
    top = _ordinary(_text(_git(repo, "rev-parse", "--show-toplevel")).strip())
    git_dir = _ordinary(_text(_git(repo, "rev-parse", "--path-format=absolute", "--git-dir")).strip())
    common_dir = _ordinary(_text(_git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir")).strip())
    if os.path.normcase(str(top)) != os.path.normcase(str(repo)) or _identity(top) != _identity(repo) or _identity(git_dir) != _identity(common_dir):
        raise ValueError("not main worktree root")
    index = _git(repo, "ls-files", "--cached", "-z")
    head = _git(repo, "ls-tree", "-r", "--name-only", "-z", "HEAD")
    worktrees = _git(repo, "worktree", "list", "--porcelain", "-z")
    return index, head, worktrees


def build_guard(source, rows, repo=None, protected=()):
    """Return a conservative snapshot; it never authorizes a filesystem action."""
    guard = {"state": "unverified", "boundaries": set(), "ancestors": set(),
             "tracked": set(), "tracked_ancestors": set(), "ignored": set(), "invalid": False}
    try:
        root_id = source["root_id"]
        guard["root_id"] = root_id
        _add_boundary(guard["boundaries"], guard["ancestors"], _relative(".git"))
        for path in protected:
            _add_boundary(guard["boundaries"], guard["ancestors"], _relative(path))
        for row in rows:
            if row.get("root_id") != root_id:
                raise ValueError("row root mismatch")
            path = _relative(row["path"])
            parts = path.split("/") if path else []
            for i, part in enumerate(parts):
                if part.casefold() == ".git":
                    # Protect both the metadata and its containing worktree.
                    _add_boundary(guard["boundaries"], guard["ancestors"], "/".join(parts[:i]) if i else parts[0])
                    break
        if repo is None:
            return guard
        # Do not inspect a report-provided source until its lexical path matches the explicit root.
        if not os.path.isabs(str(repo)) or not os.path.isabs(source["path"]) or os.path.normcase(os.path.abspath(source["path"])) != os.path.normcase(os.path.abspath(repo)):
            raise ValueError("source does not match authorized root")
        repo_path = _ordinary(repo)
        source_path = _ordinary(source["path"])
        source_identity = source["identity"]
        before = _identity(source_path)
        if not before[0] or not before[1] or list(before) != source_identity[:2] or os.path.normcase(str(source_path)) != os.path.normcase(str(repo_path)) or before != _identity(repo_path):
            raise ValueError("source is not the verified main root")
        first = _git_snapshot(repo_path)
        second = _git_snapshot(repo_path)
        if first != second or before != _identity(_ordinary(source_path)) or before != _identity(_ordinary(repo_path)):
            raise ValueError("repository changed during inspection")
        for raw in (first[0], first[1]):
            for item in raw.split(b"\0"):
                if item:
                    path = _relative(_text(item))
                    guard["tracked"].add(path)
                    guard["tracked_ancestors"].update(_prefixes(path))
        for field in first[2].split(b"\0"):
            if field.startswith(b"worktree "):
                raw_path = _text(field[len(b"worktree "):])
                if not os.path.isabs(raw_path):
                    raise ValueError("invalid worktree path")
                # Registered worktrees outside the source are irrelevant: never stat them.
                worktree_key = os.path.normcase(os.path.abspath(raw_path))
                source_key = os.path.normcase(os.path.abspath(source_path))
                try:
                    if os.path.commonpath((worktree_key, source_key)) != source_key:
                        continue
                except ValueError:
                    continue
                if worktree_key == source_key:
                    continue
                worktree = _ordinary(raw_path)
                rel = os.path.relpath(worktree, source_path).replace(os.sep, "/")
                _add_boundary(guard["boundaries"], guard["ancestors"], _relative(rel))
        # Only query paths from the verified root, in bounded batches. Ignore is not ownership.
        candidates = [row["path"] for row in rows if row.get("path")
                      and not _inside(_relative(row["path"]), guard["boundaries"], guard["ancestors"])
                      and not _inside(_relative(row["path"]), guard["tracked"], guard["tracked_ancestors"])]
        for offset in range(0, len(candidates), 512):
            batch = candidates[offset:offset + 512]
            data = b"".join(path.encode("utf-8") + b"\0" for path in batch)
            result = _git(repo_path, "check-ignore", "--no-index", "--stdin", "-z",
                          input_data=data, allow_no_match=True)
            allowed = {_relative(path) for path in batch}
            found = {_relative(_text(item)) for item in result.split(b"\0") if item}
            if not found <= allowed:
                raise ValueError("unexpected ignore response")
            guard["ignored"].update(found)
        if first != _git_snapshot(repo_path) or before != _identity(_ordinary(repo_path)):
            raise ValueError("repository changed during ignore inspection")
        guard["state"] = "verified"
    except (OSError, ValueError, TypeError, KeyError, UnicodeError, subprocess.SubprocessError):
        guard["state"] = "unknown"
        guard["invalid"] = True
    return guard


def guard_row(row, guard):
    try:
        if row.get("root_id") != guard.get("root_id"):
            raise ValueError("row root mismatch")
        path = _relative(row["path"])
    except (KeyError, TypeError, ValueError):
        return {"git_state": "unknown", "guard_tier": "E", "guard_reason": "路径无法安全核实"}
    state = guard["state"]
    if _inside(path, guard["boundaries"], guard["ancestors"]):
        return {"git_state": state, "guard_tier": "D", "guard_reason": "Git 边界或显式受保护路径"}
    if state == "unknown":
        return {"git_state": "unknown", "guard_tier": "E", "guard_reason": "仓库路径、身份或状态无法安全核实"}
    if state == "unverified":
        return {"git_state": "unverified", "guard_tier": "", "guard_reason": "未提供仓库根；仅供只读提示"}
    if _inside(path, guard["tracked"], guard["tracked_ancestors"]):
        return {"git_state": "tracked", "guard_tier": "D", "guard_reason": "HEAD 或 index 包含此路径或其子项"}
    if path in guard["ignored"]:
        return {"git_state": "ignored", "guard_tier": "", "guard_reason": "Git 忽略不代表归属或执行授权"}
    return {"git_state": "untracked", "guard_tier": "D", "guard_reason": "仓库内未跟踪内容，保守保护"}
