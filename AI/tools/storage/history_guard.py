"""Lock-bound guard for an independently pinned history domain.

The policy is an external review input, not a declaration loaded from the state
it protects. Possible relocation prefixes are protected in their entirety;
their presence in policy does not certify that a relocation happened.
"""
from contextlib import ExitStack
from dataclasses import asdict, dataclass
import hashlib
import json
import ntpath
import os
import re

from . import formal_review
from .history_evidence import review
from .history_index import _path
from .history_relocation import verify as verify_relocation
from .history_windows import domain_lease
from .independent_registry import Index
from .history_registry import HistoryRegistryGuard
from .independent_registry_guard import _manifests
from .independent_windows import existing_coordination_lock, pinned_directory_chain, pinned_json


@dataclass(frozen=True)
class HistoryRoot:
    path: str
    identity: tuple  # volume serial, file ID, security descriptor digest


@dataclass(frozen=True)
class HistoryPolicy:
    project_root: str
    state_identity: tuple
    history_roots: tuple
    history_digest: str
    protected_aliases: tuple
    original_digest: str = ""
    relocation_mappings: tuple = ()
    record_policy_digest: str = ""


@dataclass(frozen=True)
class HistorySelection:
    index: Index
    policy: HistoryPolicy
    policy_pin: str
    self_registration: object = None


def _identity(api, handle):
    info = api.inspect(handle, directory=True)
    return (info[0], info[1], info[6])


def _valid_identity(value):
    return (isinstance(value, tuple) and len(value) == 3
            and type(value[0]) is int and value[0] > 0
            and type(value[1]) is int and value[1] > 0
            and isinstance(value[2], str) and re.fullmatch(r"[0-9a-f]{64}", value[2]))


def _policy(policy, state_root):
    if not isinstance(policy, HistoryPolicy) or not _valid_identity(policy.state_identity):
        raise ValueError("invalid_history_policy")
    project = _path(policy.project_root)
    state = _path(state_root)
    if state != ntpath.join(project, ".local", "archive", "state"):
        raise ValueError("invalid_history_domain")
    if (not isinstance(policy.history_digest, str)
            or not re.fullmatch(r"[0-9a-f]{64}", policy.history_digest)
            or not isinstance(policy.history_roots, tuple) or not policy.history_roots
            or not isinstance(policy.protected_aliases, tuple)):
        raise ValueError("invalid_history_policy")
    roots = []
    for root in policy.history_roots:
        if not isinstance(root, HistoryRoot) or not _valid_identity(root.identity):
            raise ValueError("invalid_history_policy")
        roots.append((_path(root.path), root.identity))
    if len({root[0] for root in roots}) != len(roots):
        raise ValueError("duplicate_history_root")
    if project == r"f:\code\go-tool":
        allowed = (ntpath.join(project, ".local", "archive", "history"),
                   r"f:\code\mini-game\.local\archive\history",
                   r"f:\tmp\mini-game-archive\_workspace-archive-state")
        if (len(roots) != 2 or not all(any(root == prefix or root.startswith(prefix + "\\")
                                               for prefix in allowed) for root, _ in roots)
                or not any(root.startswith(allowed[0] + "\\") for root, _ in roots)
                or not any(root in (allowed[1], allowed[2]) or root.startswith(allowed[1] + "\\")
                           for root, _ in roots)
                or not re.fullmatch(r"[0-9a-f]{64}", policy.original_digest)
                or not isinstance(policy.relocation_mappings, tuple) or not policy.relocation_mappings):
            raise ValueError("required_history_roots_or_proof_missing")
    for left, _ in roots:
        for right, _ in roots:
            if left != right and (left.startswith(right + "\\") or right.startswith(left + "\\")):
                raise ValueError("overlapping_history_roots")
    aliases = []
    for pair in policy.protected_aliases:
        if not isinstance(pair, tuple) or len(pair) != 2:
            raise ValueError("invalid_history_alias")
        old, new = map(_path, pair)
        if ntpath.dirname(old) == old or ntpath.dirname(new) == new:
            raise ValueError("invalid_history_alias")
        aliases.append((old, new))
    if len({old for old, _ in aliases}) != len(aliases):
        raise ValueError("duplicate_history_alias")
    mappings = []
    if not isinstance(policy.relocation_mappings, tuple):
        raise ValueError("invalid_relocation_mapping")
    for item in policy.relocation_mappings:
        if (not isinstance(item, tuple) or len(item) != 3 or not isinstance(item[2], str)
                or not re.fullmatch(r"[0-9a-f]{64}", item[2])):
            raise ValueError("invalid_relocation_mapping")
        mappings.append((_path(item[0]), _path(item[1]), item[2]))
    document = {"projectRoot": project, "stateRoot": state, "stateIdentity": policy.state_identity,
                "historyRoots": sorted(roots), "historyDigest": policy.history_digest,
                "protectedAliases": sorted(aliases), "originalDigest": policy.original_digest,
                "relocationMappings": sorted(mappings)}
    if policy.record_policy_digest:
        if not isinstance(policy.record_policy_digest, str) or not re.fullmatch(r"[0-9a-f]{64}", policy.record_policy_digest):
            raise ValueError("invalid_record_policy_digest")
        document["recordPolicyDigest"] = policy.record_policy_digest
    elif not isinstance(policy.record_policy_digest, str):
        raise ValueError("invalid_record_policy_digest")
    raw = json.dumps(document, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return document, hashlib.sha256(raw).hexdigest()


class _Guard:
    def __init__(self, state_root, selection):
        if not isinstance(selection, HistorySelection) or not isinstance(selection.index, Index):
            raise ValueError("independent_history_policy_required")
        self.selection = selection
        self.document, self.policy_digest = _policy(selection.policy, state_root)
        if selection.policy_pin != self.policy_digest:
            raise ValueError("independent_policy_pin_mismatch")
        self.state = self.document["stateRoot"]
        self.stack = ExitStack()
        self.opened = False

    def __enter__(self):
        try:
            self.stack.enter_context(domain_lease(self.document["projectRoot"]))
            self.stack.enter_context(existing_coordination_lock(self.state))
            api, handle, _ = self.stack.enter_context(pinned_directory_chain(self.state))
            if _identity(api, handle) != self.selection.policy.state_identity:
                raise ValueError("history_state_changed")
            self.state_api, self.state_handle = api, handle
            marker = self.stack.enter_context(pinned_json(ntpath.join(self.state, "history-active.json"), 64 * 1024))
            expected = {"schemaVersion": 1, "stateRoot": self.state, "status": "active",
                        "policyDigest": self.policy_digest}
            if marker != expected:
                raise ValueError("history_domain_not_active")
            anchor_dir = ntpath.join(self.document["projectRoot"], ".local", "archive", "history")
            self.stack.enter_context(pinned_directory_chain(anchor_dir))
            anchor = self.stack.enter_context(pinned_json(ntpath.join(anchor_dir, "history-policy-anchor.json"),
                                                           16 * 1024 * 1024))
            normalized_policy = json.loads(json.dumps(self.document, ensure_ascii=False))
            if anchor != {"schemaVersion": 1, "policyDigest": self.policy_digest,
                          "policy": normalized_policy}:
                raise ValueError("independent_history_anchor_mismatch")
            self.roots = []
            records, paths = [], []
            for root, expected_identity in self.document["historyRoots"]:
                api, handle, _ = self.stack.enter_context(pinned_directory_chain(root))
                if _identity(api, handle) != tuple(expected_identity):
                    raise ValueError("history_root_changed")
                self.roots.append((root, api, handle, tuple(expected_identity)))
                paths.extend(_manifests(root))
            if len({_path(path) for path in paths}) != len(paths):
                raise ValueError("history_records_ambiguous")
            for path in paths:
                self.stack.enter_context(pinned_directory_chain(ntpath.dirname(path)))
                self.stack.enter_context(pinned_json(path, 512 * 1024 * 1024))
                with open(path, "rb") as source:
                    records.append((path, source.read(512 * 1024 * 1024 + 1)))
                if len(records[-1][1]) > 512 * 1024 * 1024:
                    raise ValueError("history_record_too_large")
            result, self.history = review(records, self.selection.policy.history_digest)
            if self.document["relocationMappings"]:
                rows = [{"original": old, "current": new, "sha256": sha}
                        for old, new, sha in self.document["relocationMappings"]]
                verify_relocation(records, rows, self.document["originalDigest"])
                if self.document["projectRoot"] == r"f:\code\go-tool":
                    originals = [row["original"] for row in rows]
                    expected = (r"f:\code\go-tool\.local\archive\history\workspace-archive-2026.12.30",
                                r"f:\tmp\mini-game-archive\_workspace-archive-state")
                    if (not all(any(path.startswith(root + "\\") for root in expected) for path in originals)
                            or not all(any(path.startswith(root + "\\") for path in originals) for root in expected)):
                        raise ValueError("original_history_roots_missing")
            self.destination_roots = []
            for _, raw in records:
                manifest = formal_review.decode_json(raw)
                destination = manifest["destinationRoot"]
                old = _path(destination["canonicalPath"])
                if any(old == ntpath.join(self.document["projectRoot"], area)
                       or old.startswith(ntpath.join(self.document["projectRoot"], area) + "\\")
                       for area in ("output", "verify")):
                    self.destination_roots.append(old)
            for old, new in self.document["protectedAliases"]:
                self.history.add_keeper(old)
                self.history.add_keeper(new)
            self.paths = frozenset(_path(path) for path in paths)
            self.registry = HistoryRegistryGuard(self.state, self.selection.index, self.selection.self_registration)
            self.stack.callback(self.registry.close)
            self.opened = True
            self.check()
            self._binding = {"schemaVersion": 1, "stateRoot": self.state,
                             "stateIdentity": list(self.selection.policy.state_identity),
                             "policyDigest": self.policy_digest, "historyDigest": result["digest"],
                             "historyCount": result["records"],
                             "selfRegistration": (asdict(self.selection.self_registration)
                                                  if self.selection.self_registration is not None else None)}
            if "recordPolicyDigest" in self.document:
                self._binding["recordPolicyDigest"] = self.document["recordPolicyDigest"]
            return self
        except BaseException:
            self.opened = False
            self.stack.close()
            raise

    def __exit__(self, *args):
        self.opened = False
        self.stack.close()
        return False

    def check(self):
        if not self.opened:
            raise ValueError("history_guard_not_held")
        if _identity(self.state_api, self.state_handle) != self.selection.policy.state_identity:
            raise ValueError("history_state_changed")
        for area in ("verify", "output"):
            if os.path.lexists(ntpath.join(self.document["projectRoot"], area, "workspace-archive")):
                raise ValueError("legacy_history_domain_present")
        aliases = {old for old, _ in self.document["protectedAliases"]}
        for old in self.destination_roots:
            if not os.path.lexists(old) and old not in aliases:
                raise ValueError("unmapped_history_destination")
        seen = []
        for root, api, handle, expected in self.roots:
            if _identity(api, handle) != expected:
                raise ValueError("history_root_changed")
            seen.extend(_path(path) for path in _manifests(root))
        if len(set(seen)) != len(seen) or frozenset(seen) != self.paths:
            raise ValueError("history_records_changed")
        for _, path in self.selection.index.paths:
            if self.history.mapping_conflicts(path, path):
                raise ValueError("history_conflict")
        for _, path in self.selection.index.retained:
            if self.history.keeper_conflicts(path):
                raise ValueError("history_conflict")
        self.registry.check()

    def binding(self):
        if not self.opened:
            raise ValueError("history_guard_not_held")
        self.check()
        return dict(self._binding)


def guard(state_root, manifest_index):
    """Acquire the existing domain lock and validate its external policy."""
    return _Guard(state_root, manifest_index)
