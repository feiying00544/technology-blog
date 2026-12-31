"""Independently approved, one-use publication of a verified history domain.

Inputs, approvals and their independent pins must already exist. No function
here issues evidence, creates the control directories, or repairs partial work.
"""
from abc import ABC, abstractmethod
from contextlib import ExitStack, contextmanager
import ctypes
from ctypes import wintypes
import hashlib
import ntpath
import time
import re

from .history_bootstrap import proposal
from .history_ancestors import ancestor_identity
from . import formal_engine, formal_review
from .history_guard import _policy
from .history_index import _path
from .history_migration import (_KEEP_GO, _NEW_MINI, _OLD_MINI, relocation_plan,
                                verify_plan_readback, preflight, operation_review_cache)
from .history_native import (WindowsMigrationProvider, _file_creation_parent,
                             _identity, _STATE, _HISTORY, _valid_identity)
from .history_windows import copy_verified, domain_lease
from .history_registry import HistoryRegistryGuard
from .independent_registry import index_manifest
from .independent_registry_guard import _manifests
from .independent_windows import existing_coordination_lock, exclusive_file, pinned_json
from .ordinary_windows import WindowsHandles, path_is_absent

_ISSUED = _HISTORY + r"\activation-issued"
_CONSUMED = _HISTORY + r"\activation-consumed"
_STAGED = _HISTORY + r"\activation-staged"
_COPY_CONSUMED = _HISTORY + r"\migration-consumed"
_ANCHOR = _HISTORY + r"\history-policy-anchor.json"
_MARKER = _STATE + r"\history-active.json"
_SHA = re.compile(r"[0-9a-f]{64}\Z")
_NONCE = re.compile(r"[0-9a-f]{32}\Z")


class ActivationProvider(ABC):
    """Trusted native boundary; request data and test doubles are not trust."""
    @abstractmethod
    def project_guard(self): pass
    @abstractmethod
    def check(self, phase): pass
    @abstractmethod
    def state_identity(self): pass
    @abstractmethod
    def inventories(self): pass
    @abstractmethod
    def verify_inputs(self, claim, approval): pass
    @abstractmethod
    def check_conflicts(self, records): pass
    @abstractmethod
    def hold_records(self, original, identities, current): pass
    @abstractmethod
    def consume(self, claim): pass
    @abstractmethod
    def publish_anchor(self, claim): pass
    @abstractmethod
    def publish_marker(self, claim): pass


class ActivationUnconfirmed(RuntimeError):
    """A consumed approval or published file requires manual reconciliation."""
    def __init__(self, stage):
        super().__init__("history_activation_unconfirmed")
        self.stage = stage


@contextmanager
def _unconfirmed_after_attempt(attempt):
    try:
        yield
    except BaseException as error:
        if attempt[0] and not isinstance(error, ActivationUnconfirmed):
            raise ActivationUnconfirmed("guard_exit") from error
        raise


def _pin(value):
    if (not isinstance(value, dict) or set(value) != {"bytes", "sha256", "identity"}
            or type(value["bytes"]) is not int or not 0 < value["bytes"] <= 16 * 1024 * 1024
            or not isinstance(value["sha256"], str) or not _SHA.fullmatch(value["sha256"])
            or not _valid_identity(value["identity"])):
        raise ValueError("independent_activation_pin_required")
    return {**value, "identity": tuple(value["identity"])}


def _shared_file_identity(path):
    """Inspect security and identity while the pinned read handle is held."""
    api = WindowsHandles()
    api.check_volume(path)
    kernel = api.k
    kernel.GetFinalPathNameByHandleW.argtypes = [wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD]
    kernel.GetFinalPathNameByHandleW.restype = wintypes.DWORD
    handle = kernel.CreateFileW("\\\\?\\" + path, 0x20080, 7, None, 3, 0x00200000, None)
    if handle == ctypes.c_void_p(-1).value:
        raise ValueError("history_file_unavailable")
    try:
        info = api.inspect(handle, directory=False)
        name = ctypes.create_unicode_buffer(32768)
        length = kernel.GetFinalPathNameByHandleW(handle, name, len(name), 0)
        if (not length or length >= len(name) or not name.value.startswith("\\\\?\\")
                or _path(name.value[4:]) != path):
            raise ValueError("history_file_changed")
        return _identity(info)
    finally:
        api.close(handle)


class WindowsActivationProvider(ActivationProvider):
    """Use preexisting pinned directories and externally pinned exact files.

    input_pins has approval, copyReceipt, anchor and marker entries, each with
    bytes, sha256 and (volume, file ID, ACL) identity independently retained.
    acl_policy pins inherited ACLs of the three newly created output files.
    Directory pins cover every existing ancestor of each inventory and control.
    """
    def __init__(self, *, destination, directory_pins, current_pins, input_pins, acl_policy, budget):
        destination = _path(destination)
        if ntpath.dirname(destination) != _NEW_MINI:
            raise ValueError("invalid_migration_destination")
        if not isinstance(input_pins, dict) or set(input_pins) != {"approval", "copyReceipt", "anchor", "marker"}:
            raise ValueError("independent_activation_pin_required")
        self.inputs = {key: _pin(value) for key, value in input_pins.items()}
        if (not isinstance(current_pins, dict) or not current_pins
                or any(_path(path) != path or not _valid_identity(identity)
                       for path, identity in current_pins.items())):
            raise ValueError("independent_current_pins_required")
        self.current_pins = {path: tuple(identity) for path, identity in current_pins.items()}
        if (not isinstance(acl_policy, dict) or set(acl_policy) != {"anchor", "marker", "consumed"}
                or any(not isinstance(v, str) or not _SHA.fullmatch(v) for v in acl_policy.values())):
            raise ValueError("independent_acl_policy_required")
        # Reuse only its read-only pin and inventory primitives, never its guard.
        self.native = WindowsMigrationProvider(directory_pins=directory_pins,
                    acl_policy={"directory": acl_policy["anchor"], "file": acl_policy["marker"],
                                "consumedFile": acl_policy["consumed"]},
                    approval_pin=self.inputs["approval"], budget=budget)
        self.destination, self.acl = destination, dict(acl_policy)
        self.stack, self.approved, self.anchor_identity, self.marker_identity = None, None, None, None
        self.used = False

    @contextmanager
    def project_guard(self):
        if self.stack is not None or self.used:
            raise ValueError("activation_provider_already_used")
        with ExitStack() as stack:
            self.stack = self.native.stack = stack
            try:
                for root in (_STATE, _KEEP_GO, _OLD_MINI):
                    stack.enter_context(existing_coordination_lock(root))
                for path in (_STATE, _OLD_MINI, _KEEP_GO, _NEW_MINI, self.destination,
                             _ISSUED, _CONSUMED, _STAGED, _COPY_CONSUMED):
                    self.native._pin(path)
                self.check("initial")
                yield self
            finally:
                self.stack = self.native.stack = None
                self.native.held = {}

    def _read(self, path, pin):
        with pinned_json(path, pin["bytes"]) as value:
            with open(path, "rb") as file:
                raw = file.read(pin["bytes"] + 1)
            if len(raw) != pin["bytes"] or hashlib.sha256(raw).hexdigest() != pin["sha256"]:
                raise ValueError("activation_input_changed")
        with exclusive_file(path, len(raw), pin["sha256"]) as (_, __, info):
            if _identity(info) != pin["identity"]:
                raise ValueError("activation_input_changed")
        return value

    def check(self, phase):
        if self.stack is None or phase not in ("initial", "anchor", "active"):
            raise ValueError("activation_guard_not_held")
        for api, _, chain, names in self.native.held.values():
            for name, (handle, _) in zip(names, chain):
                if ancestor_identity(api, handle) != self.native.pins[name]:
                    raise ValueError("directory_pin_mismatch")
            if _identity(api.inspect(chain[-1][0], directory=True)) != self.native.pins[names[-1]]:
                raise ValueError("directory_pin_mismatch")
        for path in (r"f:\code\go-tool\output\workspace-archive",
                     r"f:\code\go-tool\verify\workspace-archive"):
            if not path_is_absent(path):
                raise ValueError("history_domain_already_present")
        if phase == "initial":
            if not path_is_absent(_ANCHOR) or not path_is_absent(_MARKER):
                raise ValueError("history_domain_already_present")
        else:
            if self.anchor_identity is None:
                raise ValueError("activation_anchor_unconfirmed")
            pin = {**self.inputs["anchor"], "identity": self.anchor_identity}
            if self._read(_ANCHOR, pin) != self.expected_anchor:
                raise ValueError("activation_anchor_changed")
            if phase == "anchor":
                if not path_is_absent(_MARKER):
                    raise ValueError("history_domain_already_present")
            else:
                if self.marker_identity is None:
                    raise ValueError("activation_marker_unconfirmed")
                pin = {**self.inputs["marker"], "identity": self.marker_identity}
                if self._read(_MARKER, pin) != self.expected_marker:
                    raise ValueError("activation_marker_changed")

    def state_identity(self):
        return self.native.pins[_STATE]

    def inventories(self):
        original, identities = self.native._inventory((_OLD_MINI, _KEEP_GO))
        current, observed = self.native._inventory((self.destination, _KEEP_GO))
        if observed != self.current_pins:
            raise ValueError("activation_current_identity_changed")
        return original, identities, current

    def check_conflicts(self, records):
        for _, raw in records:
            value = formal_review.decode_json(raw)
            if value.get("protocol") == "python-formal-v1":
                value = formal_engine.normalize_manifest(value)
            elif value.get("protocol") is not None:
                raise ValueError("unsupported_manifest_protocol")
            guard = HistoryRegistryGuard(_STATE, index_manifest(value))
            try:
                guard.check()
            finally:
                guard.close()

    @contextmanager
    def hold_records(self, original, identities, current):
        """Keep all inventoried files immutable through final publication."""
        combined = {}
        for path, raw in original + current:
            if path in combined and combined[path] != raw:
                raise ValueError("history_record_mismatch")
            combined[path] = raw
        with ExitStack() as stack:
            for path, raw in combined.items():
                _, identity = stack.enter_context(pinned_json(path, max(1, len(raw)), with_identity=True))
                with open(path, "rb") as file:
                    if file.read(len(raw) + 1) != raw:
                        raise ValueError("history_record_changed")
                expected = tuple(identities[path]) if path in identities else self.current_pins[path]
                if identity != expected[:2] or _shared_file_identity(path) != expected:
                    raise ValueError("history_record_changed")
            original_paths = {_path(p) for root in (_OLD_MINI, _KEEP_GO) for p in _manifests(root)}
            current_paths = {_path(p) for root in (self.destination, _KEEP_GO) for p in _manifests(root)}
            if original_paths != {p for p, _ in original} or current_paths != {p for p, _ in current}:
                raise ValueError("history_inventory_changed")
            yield

    def verify_inputs(self, claim, approval):
        self.approved = None
        if approval != {"sha256": self.inputs["approval"]["sha256"]}:
            raise ValueError("external_activation_approval_required")
        nonce, copy_nonce = claim["nonce"], claim["copyNonce"]
        paths = {"approval": ntpath.join(_ISSUED, nonce + ".json"),
                 "copyReceipt": ntpath.join(_COPY_CONSUMED, copy_nonce + ".json"),
                 "anchor": ntpath.join(_STAGED, nonce + ".anchor.json"),
                 "marker": ntpath.join(_STAGED, nonce + ".active.json")}
        values = {key: self._read(path, self.inputs[key]) for key, path in paths.items()}
        receipt = values["copyReceipt"]
        if (values["approval"] != claim or not isinstance(receipt, dict)
                or set(receipt) != {"kind", "nonce", "planDigest", "stateIdentity", "expires"}
                or receipt.get("kind") != "history-copy-approval-v1"
                or receipt.get("nonce") != copy_nonce or receipt.get("planDigest") != claim["planDigest"]
                or receipt.get("stateIdentity") != claim["stateIdentity"]
                or self.inputs["anchor"]["sha256"] != claim["anchorSha256"]
                or self.inputs["marker"]["sha256"] != claim["markerSha256"]):
            raise ValueError("activation_evidence_mismatch")
        self.approved = (dict(claim), paths)
        return values["anchor"], values["marker"]

    def _copy(self, source, source_pin, directory, name, acl):
        with _file_creation_parent(directory, self.native.pins[directory]) as (_, parent, info):
            result = copy_verified(source, source_pin["bytes"], source_pin["sha256"], parent, info, name,
                                   acl, source_identity=source_pin["identity"])
        return (result["identity"][0], result["identity"][1], acl)

    def consume(self, claim):
        if self.approved is None or self.approved[0] != claim:
            raise ValueError("external_activation_approval_required")
        self.used = True
        path = ntpath.join(_CONSUMED, claim["nonce"] + ".json")
        identity = self._copy(self.approved[1]["approval"], self.inputs["approval"], _CONSUMED,
                              claim["nonce"] + ".json", self.acl["consumed"])
        if self._read(path, {**self.inputs["approval"], "identity": identity}) != claim:
            raise ValueError("activation_consumption_mismatch")

    def publish_anchor(self, claim):
        if not self.used or self.approved is None or self.approved[0] != claim:
            raise ValueError("activation_not_consumed")
        self.anchor_identity = self._copy(self.approved[1]["anchor"], self.inputs["anchor"], _HISTORY,
                                          "history-policy-anchor.json", self.acl["anchor"])

    def publish_marker(self, claim):
        if not self.used or self.anchor_identity is None or self.approved[0] != claim:
            raise ValueError("activation_anchor_unconfirmed")
        self.marker_identity = self._copy(self.approved[1]["marker"], self.inputs["marker"], _STATE,
                                          "history-active.json", self.acl["marker"])


@operation_review_cache()
def activate(plan, plan_pin, policy, policy_pin, record_policy, claim, approval, provider=None):
    """Publish last, only after exact external evidence and complete readback."""
    if not isinstance(provider, ActivationProvider):
        raise ValueError("trusted_activation_provider_required")
    keys = {"kind", "planDigest", "policyDigest", "stateIdentity", "anchorSha256", "markerSha256",
            "copyNonce", "nonce", "expires"}
    if (not isinstance(claim, dict) or set(claim) != keys or claim["kind"] != "history-activation-approval-v1"
            or claim["planDigest"] != plan_pin or claim["policyDigest"] != policy_pin
            or any(not isinstance(claim[k], str) or not _SHA.fullmatch(claim[k])
                   for k in ("planDigest", "policyDigest", "anchorSha256", "markerSha256"))
            or any(not isinstance(claim[k], str) or not _NONCE.fullmatch(claim[k]) for k in ("nonce", "copyNonce"))
            or claim["nonce"] == claim["copyNonce"] or type(claim["expires"]) is not int
            or claim["expires"] <= int(time.time()) or not isinstance(claim["stateIdentity"], list)
            or not _valid_identity(claim["stateIdentity"])):
        raise ValueError("invalid_activation_approval_claim")
    attempt = [False]
    with _unconfirmed_after_attempt(attempt), domain_lease(r"F:\code\go-tool"), provider.project_guard():
        provider.check("initial")
        if tuple(claim["stateIdentity"]) != provider.state_identity():
            raise ValueError("activation_state_identity_changed")
        original, identities, current = provider.inventories()
        expected = relocation_plan(original, plan["claim"]["originalDigest"], plan["claim"]["destinationRoot"], identities)
        if expected != plan or expected["reviewDigest"] != plan_pin or plan["claim"]["copies"] != 32:
            raise ValueError("activation_plan_mismatch")
        verify_plan_readback(plan, plan_pin, current)
        doc, digest = _policy(policy, _STATE)
        if digest != policy_pin or doc["projectRoot"] != r"f:\code\go-tool":
            raise ValueError("activation_policy_pin_mismatch")
        if {path for path, _ in doc["historyRoots"]} != {_KEEP_GO, plan["claim"]["destinationRoot"]}:
            raise ValueError("activation_history_roots_mismatch")
        if any(tuple(identity) != provider.native.pins[path] for path, identity in doc["historyRoots"]):
            raise ValueError("activation_history_root_identity_mismatch")
        mappings = {(row["original"], row["current"], row["sha256"]) for row in plan["claim"]["records"]}
        if set(doc["relocationMappings"]) != mappings or tuple(doc["stateIdentity"]) != provider.state_identity():
            raise ValueError("activation_policy_mapping_mismatch")
        proof = preflight(_STATE, policy, policy_pin, current)
        proposal(_STATE, policy, policy_pin, record_policy, current)
        if proof["historyConflictingRecords"]:
            raise ValueError("activation_history_conflict")
        provider.check_conflicts(current)
        anchor, marker = provider.verify_inputs(claim, approval)
        if anchor != proof["anchorProposal"] or marker != proof["markerProposal"]:
            raise ValueError("activation_staged_content_mismatch")
        provider.expected_anchor, provider.expected_marker = anchor, marker
        provider.check("initial")
        if claim["expires"] <= int(time.time()):
            raise ValueError("activation_approval_expired")
        stage = "consume"
        try:
            attempt[0] = True
            provider.consume(claim)
            provider.check("initial")
            stage = "anchor"
            provider.publish_anchor(claim)
            provider.check("anchor")
            # Repeat readback before the sole publication step.
            original2, identities2, current2 = provider.inventories()
            if relocation_plan(original2, plan["claim"]["originalDigest"], plan["claim"]["destinationRoot"], identities2) != plan:
                raise ValueError("original_history_changed")
            verify_plan_readback(plan, plan_pin, current2)
            provider.check_conflicts(current2)
            with provider.hold_records(original2, identities2, current2):
                provider.check("anchor")
                if claim["expires"] <= int(time.time()):
                    raise ValueError("activation_approval_expired")
                stage = "marker"
                provider.publish_marker(claim)
                stage = "active_readback"
                provider.check("active")
        except BaseException as error:
            raise ActivationUnconfirmed(stage) from error
    return {"status": "active_readback_matched", "policyDigest": policy_pin}
