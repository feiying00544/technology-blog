"""Read-only Git index check for an exact ordinary-session scope."""
import ntpath
import os
from pathlib import Path
import stat
import subprocess
from contextlib import contextmanager

from .project_policy import batch_id
from .ordinary_windows import path_is_absent


_GIT_ENV = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR")


def _index_identity(path):
    info = os.lstat(path)
    if (not stat.S_ISREG(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400
            or not info.st_ino or info.st_nlink != 1):
        raise ValueError("unsupported Git index")
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _directory_identity(path):
    info = os.lstat(path)
    if (not stat.S_ISDIR(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400
            or not info.st_ino):
        raise ValueError("unsupported Git ancestor")
    return info.st_dev, info.st_ino


def _parents_snapshot(path):
    from .ordinary_scan import _ancestors
    return tuple((parent, _directory_identity(parent)) for parent in _ancestors(path))


class GitIndexGuard:
    def __init__(self, scope, api=None):
        batch_id(scope)
        if any(name in os.environ for name in _GIT_ENV):
            raise ValueError("alternate Git workspace")
        self.root = scope.root
        self.api = api
        git_dir = Path(scope.root) / ".git"
        git_info = os.lstat(git_dir)
        if not stat.S_ISDIR(git_info.st_mode) or getattr(git_info, "st_file_attributes", 0) & 0x400:
            raise ValueError("unsupported Git directory")
        self.path = str(git_dir / "index")
        self.identity = _index_identity(self.path)
        command = ["git", "--no-optional-locks", "-c", "core.fsmonitor=false"]

        def git(*args):
            return subprocess.run(command + list(args), cwd=scope.root, check=True,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=10).stdout

        top = git("rev-parse", "--show-toplevel").decode("utf-8", errors="strict").strip()
        if ntpath.normcase(ntpath.normpath(top)) != ntpath.normcase(scope.root):
            raise ValueError("Git root mismatch")
        reported_index = git("rev-parse", "--git-path", "index").decode("utf-8", errors="strict").strip()
        if ntpath.normcase(ntpath.normpath(ntpath.join(scope.root, reported_index))) != ntpath.normcase(self.path):
            raise ValueError("alternate Git index")
        relative = ntpath.relpath(scope.archived, scope.root).replace("\\", "/")
        control = ".local/archive/ordinary-session-v1/" + batch_id(scope) + ".dpapi"
        if git("--literal-pathspecs", "ls-files", "-z", "--", relative, control):
            raise ValueError("tracked content in batch")
        self.check()
        self.parents = _parents_snapshot(self.path)

    def check(self):
        if _index_identity(self.path) != self.identity:
            raise ValueError("Git index changed")

    @contextmanager
    def segment(self):
        """Pin the existing index and its ancestors during a bounded mutation segment."""
        if self.api is None:
            raise ValueError("index handle provider required")
        handles = []
        volume = None
        try:
            for parent, expected in self.parents:
                if _directory_identity(parent) != expected:
                    raise ValueError("Git ancestor changed")
                handle = self.api.open(parent, directory=True, ancestor=True)
                handles.append(handle)
                parent_volume, parent_id = self.api.ancestor_identity(handle)
                if parent_id != expected[1] or _directory_identity(parent) != expected:
                    raise ValueError("Git ancestor handle changed")
                if volume is not None and parent_volume != volume:
                    raise ValueError("Git ancestor volume changed")
                volume = parent_volume
            if not path_is_absent(self.path + ".lock"):
                raise ValueError("Git index is busy")
            handle = self.api.open_index_readonly(self.path)
            handles.append(handle)
            file_volume, file_id = self.api.file_identity(handle)
            if file_volume != volume or file_id != self.identity[1]:
                raise ValueError("Git index handle identity changed")
            self.check()
            if not path_is_absent(self.path + ".lock"):
                raise ValueError("Git index is busy")
            yield
            self.check()
            if not path_is_absent(self.path + ".lock"):
                raise ValueError("Git index is busy")
        finally:
            for handle in reversed(handles):
                self.api.close(handle)
