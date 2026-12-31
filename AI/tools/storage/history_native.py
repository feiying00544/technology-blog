"""Windows copy provider for one independently approved history migration.

The caller supplies independently retained directory and approval evidence,
ACL policy and limits. This module neither issues approvals nor activates a
domain. Provisioning its fixed approval directories is a separate operation.
"""
from contextlib import ExitStack, contextmanager
import ctypes
from ctypes import wintypes
import hashlib
import ntpath
import os
import re

from .history_index import _path
from .history_ancestors import ancestor_identity
from .history_migration import MigrationProvider, _KEEP_GO, _NEW_MINI, _OLD_MINI
from .history_windows import copy_verified, create_child
from .independent_registry_guard import _manifests
from .independent_windows import (existing_coordination_lock, exclusive_file,
                                  open_create_directory, pinned_directory_chain, pinned_json)
from .ordinary_windows import WindowsHandles, path_is_absent

_STATE = r"f:\code\go-tool\.local\archive\state"
_HISTORY = r"f:\code\go-tool\.local\archive\history"
_ISSUED = _HISTORY + r"\migration-issued"
_CONSUMED = _HISTORY + r"\migration-consumed"
_HASH = re.compile(r"[0-9a-f]{64}\Z")


def _identity(info):
    return (info[0], info[1], info[6])


def _valid_identity(value):
    return (isinstance(value, (tuple, list)) and len(value) == 3
            and all(type(i) is int and i > 0 for i in value[:2])
            and isinstance(value[2], str) and _HASH.fullmatch(value[2]))


@contextmanager
def _file_creation_parent(path, expected):
    """Reopen a pinned directory with FILE_ADD_FILE and verify its identity."""
    api = WindowsHandles()
    api.check_volume(path)
    kernel = api.k
    kernel.GetFinalPathNameByHandleW.argtypes = [wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD]
    kernel.GetFinalPathNameByHandleW.restype = wintypes.DWORD
    handle = kernel.CreateFileW("\\\\?\\" + path, 0x20087, 3, None, 3, 0x02200000, None)
    if handle == ctypes.c_void_p(-1).value:
        raise ValueError("directory_unavailable")
    try:
        info = api.inspect(handle, directory=True)
        actual = ctypes.create_unicode_buffer(32768)
        length = kernel.GetFinalPathNameByHandleW(handle, actual, len(actual), 0)
        if (not length or length >= len(actual) or not actual.value.startswith("\\\\?\\")
                or _path(actual.value[4:]) != path or _identity(info) != expected):
            raise ValueError("directory_pin_mismatch")
        yield api, handle, info
    finally:
        api.close(handle)


class WindowsMigrationProvider(MigrationProvider):
    """Native provider; construction requires independent, trusted inputs.

    directory_pins maps every existing ancestor traversed to (volume, file ID,
    ACL digest). acl_policy contains directory and file ACL digests for newly
    created objects. approval_pin contains the exact issued file's size, digest
    and identity, obtained independently; it is never computed as authority.
    budget has positive max_records and max_bytes. All inputs are mandatory.
    """
    def __init__(self, *, directory_pins, acl_policy, approval_pin, budget):
        if (not isinstance(directory_pins, dict) or not directory_pins
                or any(_path(k) != k or not _valid_identity(v) for k, v in directory_pins.items())):
            raise ValueError("independent_directory_pins_required")
        if (not isinstance(acl_policy, dict) or set(acl_policy) != {"directory", "file", "consumedFile"}
                or any(not isinstance(v, str) or not _HASH.fullmatch(v) for v in acl_policy.values())):
            raise ValueError("independent_acl_policy_required")
        if (not isinstance(approval_pin, dict) or set(approval_pin) != {"bytes", "sha256", "identity"}
                or type(approval_pin["bytes"]) is not int or not 0 < approval_pin["bytes"] <= 65536
                or not isinstance(approval_pin["sha256"], str) or not _HASH.fullmatch(approval_pin["sha256"])
                or not _valid_identity(approval_pin["identity"])):
            raise ValueError("independent_approval_pin_required")
        if (not isinstance(budget, dict) or set(budget) != {"max_records", "max_bytes"}
                or any(type(v) is not int or v <= 0 for v in budget.values())):
            raise ValueError("independent_budget_required")
        self.pins = {k: tuple(v) for k, v in directory_pins.items()}
        self.acl = dict(acl_policy)
        self.approval_pin = {**approval_pin, "identity": tuple(approval_pin["identity"])}
        self.budget = dict(budget)
        self.stack = None
        self.held = {}
        self.created = {}
        self.records = None
        self.identities = None
        self.destination = None
        self.approved = None
        self.consumed = False

    def _pin(self, path):
        path = _path(path)
        if path in self.held:
            return self.held[path]
        api, handle, chain = self.stack.enter_context(pinned_directory_chain(path))
        names, cursor = [], path
        while True:
            names.append(cursor)
            parent = ntpath.dirname(cursor)
            if parent == cursor:
                break
            cursor = parent
        if len(names) != len(chain):
            raise ValueError("directory_chain_changed")
        for name, (item, _) in zip(reversed(names), chain):
            if name not in self.pins or ancestor_identity(api, item) != self.pins[name]:
                raise ValueError("directory_pin_mismatch")
        if _identity(api.inspect(handle, directory=True)) != self.pins[path]:
            raise ValueError("directory_pin_mismatch")
        self.held[path] = (api, handle, chain, tuple(reversed(names)))
        return self.held[path]

    @contextmanager
    def project_guard(self):
        if self.stack is not None or self.consumed:
            raise ValueError("provider_already_used")
        with ExitStack() as stack:
            self.stack = stack
            try:
                stack.enter_context(existing_coordination_lock(_STATE))
                for path in (_STATE, _OLD_MINI, _KEEP_GO, _NEW_MINI, _ISSUED, _CONSUMED):
                    self._pin(path)
                self.check()
                yield self
            finally:
                self.stack = None
                self.held = {}
                self.created = {}

    def check(self):
        if self.stack is None:
            raise ValueError("migration_guard_not_held")
        for api, handle, chain, names in self.held.values():
            for name, (handle, _) in zip(names, chain):
                if ancestor_identity(api, handle) != self.pins[name]:
                    raise ValueError("directory_pin_mismatch")
            if _identity(api.inspect(chain[-1][0], directory=True)) != self.pins[names[-1]]:
                raise ValueError("directory_pin_mismatch")
        for api, handle, info in self.created.values():
            if _identity(api.inspect(handle, directory=True)) != _identity(info):
                raise ValueError("created_directory_changed")
        for path in (ntpath.join(_STATE, "history-active.json"),
                     ntpath.join(_HISTORY, "history-policy-anchor.json"),
                     r"f:\code\go-tool\output\workspace-archive",
                     r"f:\code\go-tool\verify\workspace-archive"):
            if not path_is_absent(path):
                raise ValueError("history_domain_already_present")

    def state_identity(self):
        self.check()
        return self.pins[_STATE]

    def _inventory(self, roots):
        paths = sorted(_path(p) for root in roots for p in _manifests(root))
        if not paths or len(paths) != len(set(paths)) or len(paths) > self.budget["max_records"]:
            raise ValueError("history_inventory_invalid")
        records, identities, total = [], {}, 0
        for path in paths:
            self._pin(ntpath.dirname(path))
            with pinned_json(path, min(self.budget["max_bytes"], 512 * 1024 * 1024)):
                with open(path, "rb") as file:
                    raw = file.read(self.budget["max_bytes"] + 1)
            total += len(raw)
            if total > self.budget["max_bytes"]:
                raise ValueError("history_budget_exceeded")
            digest = hashlib.sha256(raw).hexdigest()
            with exclusive_file(path, len(raw), digest) as (_, __, info):
                identities[path] = _identity(info)
            records.append((path, raw))
        return records, identities

    def inventory_originals(self):
        self.check()
        records, identities = self._inventory((_OLD_MINI, _KEEP_GO))
        old = [p for p, _ in records if p.startswith(_OLD_MINI + "\\")]
        if len(old) != 32 or any(len(p[len(_OLD_MINI) + 1:].split("\\")) != 3
                                 or p[len(_OLD_MINI) + 1:].split("\\")[0] not in ("minibattle", "mini-game")
                                 for p in old):
            raise ValueError("mini_manifest_scope_mismatch")
        self.records, self.identities = records, identities
        return records

    def source_identities(self):
        if self.identities is None:
            raise ValueError("inventory_required")
        return dict(self.identities)

    def verify_external_approval(self, claim, approval):
        self.check()
        self.approved = None
        if approval != {"sha256": self.approval_pin["sha256"]}:
            return False
        path = ntpath.join(_ISSUED, claim["nonce"] + ".json")
        with pinned_json(path, 65536) as value:
            with open(path, "rb") as file:
                raw = file.read(65537)
            if value != claim or len(raw) != self.approval_pin["bytes"] or hashlib.sha256(raw).hexdigest() != self.approval_pin["sha256"]:
                return False
        with exclusive_file(path, len(raw), self.approval_pin["sha256"]) as (_, __, info):
            if _identity(info) != self.approval_pin["identity"]:
                return False
        self.approved = (dict(claim), path)
        return True

    def target_absent(self, destination):
        self.check()
        destination = _path(destination)
        if ntpath.dirname(destination) != _NEW_MINI:
            raise ValueError("invalid_migration_destination")
        self.destination = destination
        return path_is_absent(destination)

    def consume_new(self, claim, approval):
        self.check()
        if self.approved is None or self.approved[0] != claim or approval != {"sha256": self.approval_pin["sha256"]}:
            raise ValueError("external_approval_required")
        api, pinned, _, _ = self._pin(_CONSUMED)
        with _file_creation_parent(_CONSUMED, self.pins[_CONSUMED]) as (write_api, parent, info):
            if _identity(write_api.inspect(parent, directory=True)) != self.pins[_CONSUMED] or api.ancestor_identity(pinned) != (info[0], info[1]):
                raise ValueError("consumption_directory_changed")
            name = claim["nonce"] + ".json"
            copy_verified(self.approved[1], self.approval_pin["bytes"], self.approval_pin["sha256"],
                          parent, info, name, self.acl["consumedFile"], source_identity=self.approval_pin["identity"])
        with pinned_json(ntpath.join(_CONSUMED, name), 65536) as value:
            if value != claim:
                raise ValueError("consumption_readback_mismatch")
        self.consumed = True

    @contextmanager
    def copy_parent(self, row):
        self.check()
        if not self.consumed or self.destination is None or self.records is None:
            raise ValueError("migration_not_consumed")
        original, current = row["original"], row["current"]
        if (not original.startswith(_OLD_MINI + "\\")
                or current != ntpath.join(self.destination, original[len(_OLD_MINI) + 1:])
                or original not in dict(self.records)):
            raise ValueError("migration_row_out_of_scope")
        relative = current[len(_NEW_MINI) + 1:].split("\\")
        parent_path = _NEW_MINI
        api, pinned, _, _ = self._pin(parent_path)
        with ExitStack() as local:
            writer, parent, info = local.enter_context(open_create_directory(parent_path))
            if _identity(info) != self.pins[parent_path] or api.ancestor_identity(pinned) != (info[0], info[1]):
                raise ValueError("destination_parent_changed")
            for part in relative[:-1]:
                parent_path = ntpath.join(parent_path, part)
                if parent_path not in self.created:
                    self.created[parent_path] = self.stack.enter_context(create_child(parent, part, info, self.acl["directory"]))
                writer, parent, info = self.created[parent_path]
            _, writable, writable_info = local.enter_context(_file_creation_parent(parent_path, _identity(info)))
            yield writable, writable_info, relative[-1], self.acl["file"]

    def inventory_current(self):
        self.check()
        if not self.consumed or self.destination is None:
            raise ValueError("migration_not_consumed")
        # Created directories are held from creation and checked above; their
        # chain cannot be re-pinned against pre-creation identities.
        for path, (api, handle, info) in self.created.items():
            self.pins[path] = _identity(info)
        records, _ = self._inventory((self.destination, _KEEP_GO))
        return records
