"""Retire one confirmed, finished, exclusively owned disposable Windows task directory."""
import argparse
import json
import os
from pathlib import Path
import re
import stat
import subprocess


AREAS = {
    "go-tool": ("output", "verify"),
    "education_project": ("output", "verify"),
    "mini-game": ("resource/verify",),
}


def endpoints(root, area, task):
    if area not in AREAS.get(root.name, ()) or not re.fullmatch(
            r"session-[a-z0-9][a-z0-9_-]{0,95}", task):
        raise ValueError("unsupported area or task identifier")
    base = root / area
    if area == "resource/verify":
        return base / task, base / ("archived-" + task)
    return base / "active" / task, base / "archived" / task


def directory(path, optional=False):
    try:
        info = path.lstat()
    except FileNotFoundError:
        if optional:
            return None
        raise
    if (not stat.S_ISDIR(info.st_mode) or info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or not info.st_ino):
        raise ValueError("expected ordinary directory with stable identity")
    return info.st_dev, info.st_ino


def check_git(root, source, destination):
    command = ["git", "--no-optional-locks", "-c", "core.fsmonitor=false"]
    paths = [str(p.relative_to(root)) for p in (source, destination)]
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR"):
        if name in os.environ:
            raise ValueError("alternate Git workspace")
    def git(*args):
        return subprocess.run(command + list(args), cwd=root, check=True, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, timeout=10).stdout
    if git("--literal-pathspecs", "ls-files", "-z", "--", *paths):
        raise ValueError("tracked task content")
    for path in paths:
        git("check-ignore", "-q", "--", path)


def retire(root, area, task):
    if os.name != "nt" or not re.fullmatch(r"[a-zA-Z]:", root.drive) or not root.is_absolute():
        raise ValueError("requires a local Windows project root")
    source, destination = endpoints(root, area, task)
    for parent in reversed(source.parents):
        directory(parent)
    directory(root / ".git")
    parent_id = directory(destination.parent, optional=True)
    source_id = directory(source, optional=True)
    target_id = directory(destination, optional=True)
    if source_id is None:
        if target_id is not None:
            return "source_absent_destination_present"
        raise ValueError("both endpoints absent")
    if target_id is not None:
        raise ValueError("destination occupied")
    if any(os.path.lexists(source / name) for name in (
            ".git", ".run-tests-owned", "marker.dpapi", "coordination.lock", "build.dpapi")):
        raise ValueError("protected workspace or run")
    check_git(root, source, destination)
    if parent_id is None:
        destination.parent.mkdir(exist_ok=True)
        parent_id = directory(destination.parent)
    if (directory(source) != source_id or directory(destination.parent) != parent_id
            or source_id[0] != parent_id[0]):
        raise ValueError("changed or cross-volume endpoints")
    # Windows rename fails on collision. Never replace, copy, delete or retry.
    os.rename(source, destination)
    if directory(destination) != source_id or directory(source, optional=True) is not None:
        raise ValueError("rename requires endpoint reconciliation")
    return "archived"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--area", required=True, choices=("verify", "output", "resource/verify"))
    parser.add_argument("--task", required=True, help="Exact session-<id> under the current project")
    parser.add_argument("--archive-owned-disposable", action="store_true", required=True,
                        help="Execute only for an approved, idle, disposable, single-owner task")
    args = parser.parse_args()
    try:
        state = retire(Path.cwd(), args.area, args.task)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        reason = str(error) if isinstance(error, ValueError) else type(error).__name__
        print(json.dumps({"state": "check_endpoints", "reason": reason}))
        return 2
    print(json.dumps({"state": state}))
    return 0 if state == "archived" else 1


if __name__ == "__main__":
    raise SystemExit(main())
