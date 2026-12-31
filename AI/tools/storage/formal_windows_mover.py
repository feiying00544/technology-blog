"""Windows handle-bound mover for a deliberately narrow formal selection.

The caller must hold the verified history/control guard for this object's whole
lifetime, and must perform approval consumption and durable journaling.  No
directory is created; any declared identical retained file is pinned during
the move. This adapter alone does not authorize or journal a move.
"""
from contextlib import ExitStack
import ntpath
import os

from . import formal_engine
from .formal_observe import WindowsObserver, _identity
from .independent_windows import NativeRename, exclusive_file, pinned_directory_chain
from .ordinary_windows import path_is_absent


class WindowsMover:
    def __init__(self, guard, manifest):
        if os.name != "nt":
            raise RuntimeError("windows_required")
        self.guard = guard
        self.manifest = formal_engine.normalize_manifest(manifest)
        if self.manifest["retainedPaths"]:
            raise ValueError("unsupported_retained_baseline")
        self.observer = WindowsObserver(64 * 1024**3)
        self.guard.check()
        if not self.guard.binding():
            raise ValueError("invalid_guard")
        self.baseline = None

    def _same_manifest(self, manifest):
        if formal_engine.normalize_manifest(manifest) != self.manifest:
            raise ValueError("manifest_changed")
        self.guard.check()

    def _paths(self, entry, operation):
        source = ntpath.join(self.manifest["sourceRoot"]["canonicalPath"],
                             entry["sourceRelativePath"].replace("/", "\\"))
        destination = ntpath.join(self.manifest["destinationRoot"]["canonicalPath"],
                                  entry["destinationRelativePath"].replace("/", "\\"))
        retained = entry.get("identicalRetainedPath", "")
        keeper = ntpath.join(self.manifest["sourceRoot"]["canonicalPath"],
                             retained.replace("/", "\\")) if retained else None
        return (source, destination, keeper) if operation == "archive" else (destination, source, keeper)

    def observe(self, manifest):
        self._same_manifest(manifest)
        left, right = manifest["sourceRoot"], manifest["destinationRoot"]
        items = []
        with self.observer.roots((left, right)):
            for entry in manifest["entries"]:
                items.append(self._observe_item(left, right, entry))
        self.guard.check()
        return items

    def observe_one(self, manifest, index):
        self._same_manifest(manifest)
        left, right = manifest["sourceRoot"], manifest["destinationRoot"]
        with self.observer.roots((left, right)):
            item = self._observe_item(left, right, manifest["entries"][index])
        self.guard.check()
        return item

    def _observe_item(self, left, right, entry):
        item = {"source": self.observer.file(left, entry["sourceRelativePath"]),
                "destination": self.observer.file(right, entry["destinationRelativePath"])}
        if entry.get("identicalRetainedPath"):
            item["retained"] = self.observer.file(left, entry["identicalRetainedPath"])
        return item

    def _held_move(self, index, before, operation, perform):
        entry = self.manifest["entries"][index]
        source, destination, keeper = self._paths(entry, operation)
        active = before["source" if operation == "archive" else "destination"]
        with ExitStack() as stack:
            left_api, left, _ = stack.enter_context(pinned_directory_chain(ntpath.dirname(source)))
            right_api, right, _ = stack.enter_context(pinned_directory_chain(ntpath.dirname(destination)))
            if keeper:
                stack.enter_context(pinned_directory_chain(ntpath.dirname(keeper)))
            left_info = left_api.inspect(left, directory=True)
            right_info = right_api.inspect(right, directory=True)
            file_api, file_handle, file_info = stack.enter_context(
                exclusive_file(source, entry["bytes"], entry["sha256"]))
            volume = self.manifest["sourceRoot"]["volumeId"]
            if (_identity(file_info) != (volume, active.get("identity")) or left_info[0] != right_info[0]
                    or left_info[6] != right_info[6] or not path_is_absent(destination)):
                raise ValueError("move_preflight_conflict")
            if keeper:
                keeper_api, keeper_handle, keeper_info = stack.enter_context(
                    exclusive_file(keeper, entry["bytes"], entry["sha256"]))
                if (_identity(keeper_info) != (volume, before["retained"].get("identity"))
                        or file_info[1] == keeper_info[1]):
                    raise ValueError("retained_conflict")
            self.guard.check()
            if perform:
                NativeRename().rename(file_handle, left, right, ntpath.basename(source),
                                      ntpath.basename(destination), file_info, left_info, right_info)
                if keeper and keeper_api.inspect(keeper_handle, directory=False) != keeper_info:
                    raise ValueError("retained_changed")
            self.guard.check()

    def preflight(self, manifest, current, operation):
        self._same_manifest(manifest)
        if self.observe(manifest) != current:
            raise ValueError("observation_changed")
        for index, observation in enumerate(current):
            self._held_move(index, observation, operation, False)
        self.baseline = [item.get("retained") for item in current]

    def preflight_one(self, manifest, index, before, operation):
        self._same_manifest(manifest)
        self._held_move(index, before, operation, False)

    def move_one(self, manifest, index, before, operation):
        self._same_manifest(manifest)
        self._held_move(index, before, operation, True)

    def verify_one(self, manifest, index):
        return self.observe_one(manifest, index)

    def verify_retained(self, manifest):
        if self.baseline is None or [item.get("retained") for item in self.observe(manifest)] != self.baseline:
            raise ValueError("retained_changed")
