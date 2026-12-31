"""Issue one reviewed migration claim; never copy or activate history.

The independent issuer supplies the previously reviewed plan and directory pins.
The caller must establish that all non-cooperating writers are stopped. Failures
after file creation are unconfirmed and must not be retried automatically.
"""
from contextlib import ExitStack
import ctypes
from ctypes import wintypes
import hashlib
import json
import ntpath
import re
import time

from .history_ancestors import ancestor_identity, chain_names
from .history_index import _path
from .history_migration import _KEEP_GO, _NEW_MINI, _OLD_MINI, relocation_plan
from .history_native import _CONSUMED, _HISTORY, _ISSUED, _STATE, _file_creation_parent, _identity, _valid_identity
from .history_windows import domain_lease
from .independent_registry_guard import _manifests
from .independent_windows import (existing_coordination_lock, exclusive_file, pinned_directory_chain,
                                  pinned_json, _IoStatus, _ObjectAttributes, _UnicodeString)
from .ordinary_windows import WindowsHandles, path_is_absent

_ORIGINAL = "9511b220cd5612e273b3bd312d86ea4c1fb9e12f013ed2a413d8db0d6e7ada3f"
_DESTINATION = _NEW_MINI + r"\workspace-archive-2026.12.30"
_BYTES = 162836750
_SHA = re.compile(r"[0-9a-f]{64}\Z")
_NONCE = re.compile(r"[0-9a-f]{32}\Z")


class IssuanceUnconfirmed(RuntimeError):
    """A claim may exist and requires inspection; never retry automatically."""


def _hold(stack, path, pins, held):
    if path in held:
        return held[path]
    api, handle, chain = stack.enter_context(pinned_directory_chain(path))
    names = chain_names(path)
    if len(names) != len(chain):
        raise ValueError("directory_chain_changed")
    for name, (item, _) in zip(names, chain):
        if name not in pins or ancestor_identity(api, item) != tuple(pins[name]):
            raise ValueError("directory_pin_mismatch")
    if _identity(api.inspect(handle, directory=True)) != tuple(pins[path]):
        raise ValueError("directory_pin_mismatch")
    held[path] = api, handle, chain, names
    return held[path]


def _check(held, pins):
    for api, handle, chain, names in held.values():
        for name, (item, _) in zip(names, chain):
            if ancestor_identity(api, item) != tuple(pins[name]):
                raise ValueError("directory_pin_mismatch")
        if _identity(api.inspect(handle, directory=True)) != tuple(pins[names[-1]]):
            raise ValueError("directory_pin_mismatch")


def _review_originals(stack, pins, held, plan, plan_pin):
    roots = (_OLD_MINI, _KEEP_GO)
    paths = sorted(_path(p) for root in roots for p in _manifests(root))
    if (len(paths) != 79 or len(set(paths)) != 79
            or sum(p.startswith(_OLD_MINI + "\\") for p in paths) != 32):
        raise ValueError("history_inventory_invalid")
    records, identities, total = [], {}, 0
    for path in paths:
        _hold(stack, ntpath.dirname(path), pins, held)
        with pinned_json(path, _BYTES):
            with open(path, "rb") as source:
                raw = source.read(_BYTES + 1)
        total += len(raw)
        if total > _BYTES:
            raise ValueError("history_inventory_invalid")
        with exclusive_file(path, len(raw), hashlib.sha256(raw).hexdigest()) as (_, __, info):
            identities[path] = _identity(info)
        records.append((path, raw))
    if total != _BYTES or sorted(_path(p) for root in roots for p in _manifests(root)) != paths:
        raise ValueError("history_inventory_changed")
    expected = relocation_plan(records, _ORIGINAL, _DESTINATION, identities)
    if expected != plan or expected["reviewDigest"] != plan_pin:
        raise ValueError("independent_plan_pin_mismatch")


def _write_once(parent, parent_info, name, raw, expected_acl):
    """Create a relative child once, flush it and return exact readback pin."""
    api = WindowsHandles()
    k = api.k
    nt = ctypes.WinDLL("ntdll", use_last_error=True)
    nt.NtCreateFile.argtypes = [ctypes.POINTER(wintypes.HANDLE), wintypes.DWORD,
                                ctypes.POINTER(_ObjectAttributes), ctypes.POINTER(_IoStatus),
                                ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
                                wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
    nt.NtCreateFile.restype = wintypes.LONG
    k.FlushFileBuffers.argtypes = [wintypes.HANDLE]
    k.FlushFileBuffers.restype = wintypes.BOOL
    k.SetFilePointerEx.argtypes = [wintypes.HANDLE, ctypes.c_longlong, ctypes.POINTER(ctypes.c_longlong), wintypes.DWORD]
    k.SetFilePointerEx.restype = wintypes.BOOL
    namebuf = ctypes.create_unicode_buffer(name)
    size = len(name.encode("utf-16-le"))
    string = _UnicodeString(size, size + 2, ctypes.cast(namebuf, wintypes.LPWSTR))
    attrs = _ObjectAttributes(ctypes.sizeof(_ObjectAttributes), parent, ctypes.pointer(string), 0, None, None)
    status, output = _IoStatus(), wintypes.HANDLE()
    result = nt.NtCreateFile(ctypes.byref(output), 0xC0120081, ctypes.byref(attrs), ctypes.byref(status),
                             None, 0, 0, 2, 0x00200060, None, 0)
    if result < 0:
        raise IssuanceUnconfirmed("issuance_target_unavailable")
    handle = output.value
    try:
        if not handle or status.information != 2:
            raise ValueError("issuance_handle_unavailable")
        before = api.inspect(handle, directory=False)
        if before[0] != parent_info[0] or before[6] != expected_acl or before[2] != 0:
            raise ValueError("issuance_acl_mismatch")
        buf = ctypes.create_string_buffer(raw)
        written = wintypes.DWORD()
        if (not k.WriteFile(handle, buf, len(raw), ctypes.byref(written), None)
                or written.value != len(raw) or not k.FlushFileBuffers(handle)
                or not k.SetFilePointerEx(handle, 0, None, 0)):
            raise ValueError("issuance_write_failed")
        readbuf, count = ctypes.create_string_buffer(len(raw) + 1), wintypes.DWORD()
        if (not k.ReadFile(handle, readbuf, len(readbuf), ctypes.byref(count), None)
                or count.value != len(raw) or readbuf.raw[:count.value] != raw):
            raise ValueError("issuance_readback_failed")
        after = api.inspect(handle, directory=False)
        if after[:2] != before[:2] or after[2] != len(raw) or after[6] != expected_acl:
            raise ValueError("issuance_identity_changed")
        return {"bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest(), "identity": _identity(after)}
    except BaseException as error:
        raise IssuanceUnconfirmed("issuance_unconfirmed") from error
    finally:
        if handle:
            api.close(handle)


def issue_copy(plan, plan_pin, claim, directory_pins, file_acl):
    """Issue only the exact separately reviewed historical copy claim."""
    now = int(time.time())
    if (not isinstance(plan_pin, str) or not _SHA.fullmatch(plan_pin)
            or not isinstance(file_acl, str) or not _SHA.fullmatch(file_acl)
            or not isinstance(directory_pins, dict) or not directory_pins
            or any(_path(k) != k or not _valid_identity(v) for k, v in directory_pins.items())
            or not isinstance(claim, dict) or set(claim) != {"kind", "planDigest", "stateIdentity", "expires", "nonce"}
            or claim["kind"] != "history-copy-approval-v1" or claim["planDigest"] != plan_pin
            or not isinstance(claim["stateIdentity"], list) or not _valid_identity(claim["stateIdentity"])
            or type(claim["expires"]) is not int
            or not now < claim["expires"] <= now + 900
            or not isinstance(claim["nonce"], str) or not _NONCE.fullmatch(claim["nonce"])):
        raise ValueError("invalid_issuance_request")
    raw = json.dumps(claim, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")
    name = claim["nonce"] + ".json"
    with ExitStack() as stack:
        stack.enter_context(domain_lease(r"f:\code\go-tool"))
        for root in (_STATE, _KEEP_GO, _OLD_MINI):
            stack.enter_context(existing_coordination_lock(root))
        held = {}
        for path in (_STATE, _KEEP_GO, _OLD_MINI, _NEW_MINI, _ISSUED, _CONSUMED):
            _hold(stack, path, directory_pins, held)
        if tuple(claim["stateIdentity"]) != tuple(directory_pins[_STATE]):
            raise ValueError("issuance_state_mismatch")
        absent = (ntpath.join(_ISSUED, name), ntpath.join(_CONSUMED, name), _DESTINATION,
                  ntpath.join(_STATE, "history-active.json"), ntpath.join(_HISTORY, "history-policy-anchor.json"),
                  r"f:\code\go-tool\output\workspace-archive", r"f:\code\go-tool\verify\workspace-archive")
        if any(not path_is_absent(path) for path in absent):
            raise ValueError("issuance_target_present")
        _review_originals(stack, directory_pins, held, plan, plan_pin)
        _check(held, directory_pins)
        if claim["expires"] <= int(time.time()) or any(not path_is_absent(path) for path in absent):
            raise ValueError("issuance_preflight_changed")
        try:
            with _file_creation_parent(_ISSUED, tuple(directory_pins[_ISSUED])) as (_, parent, info):
                result = _write_once(parent, info, name, raw, file_acl)
            _check(held, directory_pins)
            with pinned_json(ntpath.join(_ISSUED, name), 65536) as value:
                if value != claim:
                    raise ValueError("issuance_readback_mismatch")
            with exclusive_file(ntpath.join(_ISSUED, name), result["bytes"], result["sha256"]) as (_, __, info):
                if _identity(info) != result["identity"]:
                    raise ValueError("issuance_identity_changed")
        except BaseException as error:
            raise IssuanceUnconfirmed("issuance_unconfirmed") from error
    return result
