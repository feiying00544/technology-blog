"""Create only the fixed, inactive migration control skeleton on Windows.

The caller supplies separately observed parent identities and expected inherited
directory ACLs. This does not issue an approval or activate a history domain.
An interrupted attempt is never retried or repaired by this module.
"""
from contextlib import ExitStack
import ctypes
from ctypes import wintypes
import ntpath
import os

from .history_migration import _KEEP_GO, _NEW_MINI, _OLD_MINI
from .history_ancestors import ancestor_identity, chain_names
from .history_native import _HISTORY, _STATE, _identity, _valid_identity
from .history_windows import create_child, domain_lease
from .independent_windows import existing_coordination_lock, open_create_directory, pinned_directory_chain
from .ordinary_windows import WindowsHandles, path_is_absent

_ARCHIVE = ntpath.dirname(_STATE)
_MINI_LOCAL = ntpath.dirname(ntpath.dirname(_NEW_MINI))
_CONTROLS = ("migration-issued", "migration-consumed", "activation-issued",
             "activation-consumed", "activation-staged")


class InitializationUnconfirmed(RuntimeError):
    """Some skeleton objects may exist; inspect them before another action."""
    def __init__(self, stage, completed):
        super().__init__("history_initialization_unconfirmed")
        self.stage = stage
        self.completed = tuple(completed)


def observe_ancestors():
    """Return a non-authorizing, point-in-time identity and ACL observation."""
    result = {}
    for path in (_ARCHIVE, _HISTORY, _MINI_LOCAL, _KEEP_GO, _OLD_MINI):
        with pinned_directory_chain(path) as (api, _, chain):
            names = chain_names(path)
            if len(names) != len(chain):
                raise ValueError("directory_chain_changed")
            for name, (handle, _) in zip(names, chain):
                value = ancestor_identity(api, handle)
                if name in result and result[name] != value:
                    raise ValueError("ancestor_changed")
                result[name] = value
    return result


def _empty_lock(path):
    """Create one empty lock without replacement under an already pinned state."""
    api = WindowsHandles()
    api.check_volume(path)
    k = api.k
    k.FlushFileBuffers.argtypes = [wintypes.HANDLE]
    k.FlushFileBuffers.restype = wintypes.BOOL
    k.GetFinalPathNameByHandleW.argtypes = [wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD]
    k.GetFinalPathNameByHandleW.restype = wintypes.DWORD
    handle = k.CreateFileW("\\\\?\\" + path, 0xC0120081, 0, None, 1, 0x00200080, None)
    if handle == ctypes.c_void_p(-1).value:
        raise ValueError("coordination_creation_failed")
    try:
        info = api.inspect(handle, directory=False)
        actual = ctypes.create_unicode_buffer(32768)
        length = k.GetFinalPathNameByHandleW(handle, actual, len(actual), 0)
        if (info[2] != 0 or not length or length >= len(actual)
                or ntpath.normcase(actual.value) != ntpath.normcase("\\\\?\\" + path)
                or not k.FlushFileBuffers(handle)):
            raise ValueError("coordination_readback_failed")
        return _identity(info)
    finally:
        api.close(handle)


def initialize(parent_pins, directory_acls, ancestor_pins):
    """Initialize the exact skeleton once, holding both existing historical locks.

    parent_pins covers the three existing writable parents and two historic
    roots. directory_acls has keys go and mini and pins inherited child ACLs.
    The operator must separately establish that no other writer is active.
    """
    parents = (_ARCHIVE, _HISTORY, _MINI_LOCAL, _KEEP_GO, _OLD_MINI)
    if (not isinstance(parent_pins, dict) or set(parent_pins) != set(parents)
            or any(not _valid_identity(value) for value in parent_pins.values())):
        raise ValueError("parent_pins_required")
    if (not isinstance(directory_acls, dict) or set(directory_acls) != {"go", "mini"}
            or any(not isinstance(v, str) or len(v) != 64 or any(c not in "0123456789abcdef" for c in v)
                   for v in directory_acls.values())):
        raise ValueError("directory_acl_pins_required")
    ancestor_names = {name for path in parents for name in chain_names(path)}
    if (not isinstance(ancestor_pins, dict) or set(ancestor_pins) != ancestor_names
            or any(not _valid_identity(value) for value in ancestor_pins.values())):
        raise ValueError("ancestor_pins_required")
    targets = [_STATE, *[ntpath.join(_HISTORY, x) for x in _CONTROLS],
               ntpath.join(_MINI_LOCAL, "archive")]
    forbidden = (ntpath.join(_HISTORY, "history-policy-anchor.json"),
                 r"f:\code\go-tool\output\workspace-archive",
                 r"f:\code\go-tool\verify\workspace-archive")
    completed, identities, stage = [], {}, "preflight"
    with ExitStack() as stack:
        stack.enter_context(domain_lease(r"f:\code\go-tool"))
        for root in (_KEEP_GO, _OLD_MINI):
            stack.enter_context(existing_coordination_lock(root))
        held, chains = {}, []
        for path in parents:
            api, handle, chain = stack.enter_context(pinned_directory_chain(path))
            names = chain_names(path)
            if len(names) != len(chain):
                raise ValueError("directory_chain_changed")
            chains.append((api, names, chain))
            for name, (item, _) in zip(names, chain):
                observed = ancestor_identity(api, item)
                if observed != tuple(ancestor_pins[name]):
                    raise ValueError("ancestor_identity_changed")
            if _identity(api.inspect(handle, directory=True)) != tuple(parent_pins[path]):
                raise ValueError("parent_identity_changed")
            held[path] = (api, handle)
        if any(not path_is_absent(path) for path in targets + list(forbidden)):
            raise ValueError("initialization_target_present")
        writers = {}
        for path in (_ARCHIVE, _HISTORY, _MINI_LOCAL):
            api, handle, info = stack.enter_context(open_create_directory(path))
            if _identity(info) != tuple(parent_pins[path]):
                raise ValueError("parent_identity_changed")
            writers[path] = (api, handle, info)

        def check():
            for api, names, chain in chains:
                for name, (item, _) in zip(names, chain):
                    observed = ancestor_identity(api, item)
                    if observed != tuple(ancestor_pins[name]):
                        raise ValueError("ancestor_identity_changed")
            for path, (api, handle) in held.items():
                if _identity(api.inspect(handle, directory=True)) != tuple(parent_pins[path]):
                    raise ValueError("parent_identity_changed")
            if any(not path_is_absent(path) for path in forbidden):
                raise ValueError("history_domain_already_present")

        def create(parent, name, acl, full):
            check()
            _, handle, info = parent
            result = stack.enter_context(create_child(handle, name, info, acl))
            completed.append(full)
            identities[full] = _identity(result[2])
            return result

        try:
            stage = _STATE
            state = create(writers[_ARCHIVE], "state", directory_acls["go"], _STATE)
            stage = ntpath.join(_STATE, "coordination.lock")
            check()
            identities[stage] = _empty_lock(stage)
            completed.append(stage)
            with existing_coordination_lock(_STATE):
                for name in _CONTROLS:
                    stage = ntpath.join(_HISTORY, name)
                    create(writers[_HISTORY], name, directory_acls["go"], stage)
                stage = ntpath.join(_MINI_LOCAL, "archive")
                mini = create(writers[_MINI_LOCAL], "archive", directory_acls["mini"], stage)
                stage = _NEW_MINI
                create(mini, "history", directory_acls["mini"], stage)
                check()
                if os.listdir(_STATE) != ["coordination.lock"]:
                    raise ValueError("unexpected_state_content")
        except BaseException as error:
            raise InitializationUnconfirmed(stage, completed) from error
    return {"status": "inactive_skeleton_created", "identities": identities,
            "active": False, "authorization": "none"}
