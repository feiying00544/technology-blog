"""New-session producer handoff and no-overwrite same-volume archive."""
import ntpath
import os
from pathlib import Path
import subprocess

from archive_task import check_git
from . import ordinary_job, ordinary_store
from .ordinary_git import GitIndexGuard
from .ordinary_scan import _ancestors, scan_tree
from .ordinary_snapshot import Entry, summarize
from .ordinary_windows import batch_lease, path_is_absent
from .project_policy import batch_id


def produce(scope, argv, api, wait_seconds=ordinary_job.DEFAULT_PRODUCER_WAIT_SECONDS):
    """Create one fresh owned session, run its producer, and bind its archive."""
    batch_id(scope)
    ordinary_job.validate(argv, scope.source, wait_seconds)
    with batch_lease(scope):
        handles = []
        source_open = None
        moved = False
        try:
            guard = GitIndexGuard(scope, api)
            for path in _ancestors(scope.source):
                if ntpath.normcase(path).startswith(ntpath.normcase(scope.root + "\\")):
                    try:
                        os.mkdir(path)
                    except FileExistsError:
                        pass
                handles.append(api.open(path, directory=True, ancestor=True))
            if not path_is_absent(scope.archived):
                raise ValueError("archive destination occupied")
            os.mkdir(scope.source)
            source_open = api.open(scope.source, directory=True, ancestor=True)
            original_identity = api.ancestor_identity(source_open)
            ordinary_job.run(argv, scope.source, wait_seconds)
            if api.ancestor_identity(source_open) != original_identity:
                raise ValueError("source identity changed")
            api.close(source_open)
            source_open = None

            check_git(Path(scope.root), Path(scope.source), Path(scope.archived))
            records, _, _ = scan_tree(scope, api, source=True)
            guard.check()
            if not records or (records[0].volume, records[0].file_id) != original_identity:
                raise ValueError("source identity changed")

            destination_parent = ntpath.dirname(scope.archived)
            if ntpath.normcase(destination_parent) != ntpath.normcase(ntpath.dirname(scope.source)):
                try:
                    os.mkdir(destination_parent)
                except FileExistsError:
                    pass
            destination_guard = api.open(destination_parent, directory=True, ancestor=True)
            handles.append(destination_guard)
            if api.ancestor_identity(destination_guard)[0] != original_identity[0]:
                raise ValueError("cross-volume destination")
            target = api.open(scope.source, directory=True, delete=True)
            handles.append(target)
            current = api.inspect(target, directory=True)
            first = records[0]
            if current != (first.volume, first.file_id, first.size, first.attributes,
                           first.write_time, first.change_time, first.security_sha256):
                raise ValueError("source changed before archive")
            with guard.segment():
                api.rename_no_replace(target, scope.archived)
                moved = True
            api.close(handles.pop())
            if not path_is_absent(scope.source):
                raise ValueError("source endpoint not confirmed")
            target = api.open(scope.archived, directory=True)
            handles.append(target)
            archived_info = api.inspect(target, directory=True)
            if archived_info[:2] != original_identity:
                raise ValueError("destination identity changed")
            records[0] = Entry("", True, *archived_info)
            api.close(handles.pop())

            destination_ancestors = []
            for path in _ancestors(scope.archived):
                handle = api.open(path, directory=True, ancestor=True)
                handles.append(handle)
                destination_ancestors.append(api.ancestor_identity(handle))
            summary = summarize(scope, records, destination_ancestors)
            guard.check()
            ordinary_store.save(scope, original_identity, summary, api)
            return {"state": "archived", "batch": batch_id(scope), "path": scope.archived}
        except ordinary_job.ProducerIncomplete as error:
            return {"state": "producer_incomplete", "reason": "producer_may_be_running",
                    "source": scope.source, "producer_pid": error.producer_pid}
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
            return {"state": "archived_unbound" if moved else "blocked", "reason": type(error).__name__}
        finally:
            if source_open is not None:
                api.close(source_open)
            for handle in reversed(handles):
                api.close(handle)
