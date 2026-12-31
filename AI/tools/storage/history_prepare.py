"""Prepare one empty formal batch under the existing verified history guard.

The caller must have independent authorization for the exact batch. This
module issues no approval, writes no records, and never repairs partial output.
"""
from contextlib import ExitStack
import ntpath
import os
import re

from . import formal_engine
from .history_guard import HistorySelection, guard
from .history_windows import create_child
from .independent_registry import index_manifest
from .independent_windows import _component, open_create_directory, pinned_directory_chain


class PreparationUnconfirmed(RuntimeError):
    """A directory may have been created; inspect before any further action."""

    def __init__(self, stage, completed):
        super().__init__("batch_preparation_unconfirmed")
        self.stage = stage
        self.completed = tuple(completed)


def _acl_policy(value):
    if (not isinstance(value, dict) or set(value) != {"file", "directories"}
            or not isinstance(value["directories"], dict)
            or set(value["directories"]) != {"", "issued", "consumed", "events"}):
        raise ValueError("invalid_control_acl_policy")
    hashes = [value["file"], *value["directories"].values()]
    if any(not isinstance(item, str) or not re.fullmatch(r"[0-9a-f]{64}", item) for item in hashes):
        raise ValueError("invalid_control_acl_policy")
    return {"file": value["file"], "directories": dict(value["directories"])}


def prepare(state_root, selection, manifest, record_policy):
    """Create exactly one batch and three empty children under a held guard."""
    if not isinstance(selection, HistorySelection) or selection.self_registration is not None:
        raise ValueError("invalid_new_batch_selection")
    value = formal_engine.normalize_manifest(manifest)
    if index_manifest(value) != selection.index:
        raise ValueError("batch_selection_mismatch")
    policy = _acl_policy(record_policy)
    profile, batch = _component(value["profileId"]), _component(value["batchId"])
    completed, stage = [], "batch"
    with guard(state_root, selection) as held:
        binding = held.binding()
        if binding.get("recordPolicyDigest") != formal_engine._digest(policy):
            raise ValueError("unbound_control_acl_policy")
        state = binding["stateRoot"]
        profile_path = ntpath.join(state, profile)
        batch_path = ntpath.join(profile_path, batch)
        with ExitStack() as stack:
            chain_api, profile_handle, _ = stack.enter_context(pinned_directory_chain(profile_path))
            api, parent, info = stack.enter_context(open_create_directory(profile_path))
            if chain_api.ancestor_identity(profile_handle) != (info[0], info[1]):
                raise ValueError("profile_directory_changed")
            try:
                held.check()
                _, batch_handle, batch_info = stack.enter_context(create_child(parent, batch, info, policy["directories"][""]))
                completed.append("")
                for stage in ("issued", "consumed", "events"):
                    held.check()
                    stack.enter_context(create_child(batch_handle, stage, batch_info, policy["directories"][stage]))
                    completed.append(stage)
                stage = "readback"
                if set(os.listdir(batch_path)) != {"issued", "consumed", "events"}:
                    raise ValueError("unexpected_batch_content")
                for area in ("issued", "consumed", "events"):
                    if os.listdir(ntpath.join(batch_path, area)):
                        raise ValueError("unexpected_batch_content")
                held.check()
            except BaseException as error:
                raise PreparationUnconfirmed(stage, completed) from error
    return {"status": "prepared", "profileId": profile, "batchId": batch,
            "directories": ["", "issued", "consumed", "events"], "recordsCreated": 0}
