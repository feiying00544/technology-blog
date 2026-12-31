"""Prepare offline migration evidence and execute an externally approved copy.

Execution requires a trusted provider and a separately issued, one-use approval;
it never activates the history domain. Offline proposals grant no authority.
"""
import hashlib
import json
import ntpath
import re
import time
from contextlib import contextmanager
from contextvars import ContextVar
from abc import ABC, abstractmethod

from .history_evidence import _records, digest_records, review
from .history_guard import HistoryPolicy, _policy
from .history_index import _path
from .history_relocation import verify as verify_relocation
from .history_windows import copy_verified, domain_lease


_OLD_MINI = r"f:\tmp\mini-game-archive\_workspace-archive-state"
_KEEP_GO = r"f:\code\go-tool\.local\archive\history\workspace-archive-2026.12.30"
_NEW_MINI = r"f:\code\mini-game\.local\archive\history"


_REVIEW_CACHE = ContextVar("history_operation_review_cache", default=None)


@contextmanager
def operation_review_cache():
    """Reuse only immutable review summaries during one synchronous operation."""
    if _REVIEW_CACHE.get() is not None:
        yield
        return
    token = _REVIEW_CACHE.set([])
    try:
        yield
    finally:
        _REVIEW_CACHE.reset(token)


def _review_summary(records, expected):
    ordered = tuple(_records(records))
    cache = _REVIEW_CACHE.get()
    if cache is not None:
        for previous, pin, summary in cache:
            if pin == expected and previous == ordered:
                return dict(summary)
    summary, _ = review(ordered, expected)
    if cache is not None:
        # The index is deliberately discarded; only scalar review results survive.
        if len(cache) >= 2:
            cache.pop(0)
        cache.append((ordered, expected, dict(summary)))
    return dict(summary)


def relocation_plan(records, independent_original_pin, destination_root, source_identities):
    """Build a reviewable exact mapping, with no filesystem access or authority.

    The original pin must come from an independent complete inventory. The
    caller must separately establish file and directory identities, absence of
    links, target nonexistence and independent approval before any execution.
    """
    destination = _path(destination_root)
    if not destination.startswith(_NEW_MINI + "\\"):
        raise ValueError("invalid_migration_destination")
    ordered = _records(records)
    _review_summary(ordered, independent_original_pin)
    if not isinstance(source_identities, dict) or set(source_identities) != {path for path, _ in ordered}:
        raise ValueError("source_identities_required")
    for identity in source_identities.values():
        if (not isinstance(identity, (list, tuple)) or len(identity) != 3
                or type(identity[0]) is not int or identity[0] <= 0
                or type(identity[1]) is not int or identity[1] <= 0
                or not isinstance(identity[2], str) or not re.fullmatch(r"[0-9a-f]{64}", identity[2])):
            raise ValueError("invalid_source_identity")
    rows, copies, keepers = [], 0, 0
    for old, raw in ordered:
        if ntpath.basename(old) != "manifest.json":
            raise ValueError("non_manifest_history_input")
        if old.startswith(_OLD_MINI + "\\"):
            relative = old[len(_OLD_MINI) + 1:]
            parts = relative.split("\\")
            if len(parts) != 3 or parts[0] not in ("minibattle", "mini-game"):
                raise ValueError("history_source_out_of_scope")
            new = ntpath.join(destination, relative)
            copies += 1
        elif old.startswith(_KEEP_GO + "\\"):
            new = old
            keepers += 1
        else:
            raise ValueError("history_source_out_of_scope")
        rows.append({"original": old, "current": new, "bytes": len(raw), "sourceIdentity": list(source_identities[old]),
                     "sha256": hashlib.sha256(raw).hexdigest()})
    if not copies or not keepers or len({row["current"] for row in rows}) != len(rows):
        raise ValueError("incomplete_or_ambiguous_history_scope")
    projected = [(row["current"], raw) for row, (_, raw) in zip(rows, ordered)]
    mappings = [{key: row[key] for key in ("original", "current", "sha256")} for row in rows]
    verify_relocation(projected, mappings, independent_original_pin)
    claim = {"schemaVersion": 1, "kind": "history-relocation-plan-v1",
             "originalDigest": independent_original_pin, "currentDigest": digest_records(projected),
             "destinationRoot": destination, "records": rows, "copies": copies, "retained": keepers}
    encoded = json.dumps(claim, sort_keys=True, ensure_ascii=True, separators=(",", ":"),
                         allow_nan=False).encode("ascii")
    return {"claim": claim, "reviewDigest": hashlib.sha256(encoded).hexdigest(),
            "authorization": "none", "canExecute": False,
            "requires": ["independent_complete_inventory", "independent_external_approval",
                         "one_use_exclusive_consumption", "domain_lease", "project_guard",
                         "pinned_identities_and_no_links", "absent_target", "native_copy_readback",
                         "separate_activation_approval"]}


def verify_plan_readback(plan, independent_plan_pin, records):
    """Compare complete supplied readback against an independently pinned plan.

    This in-memory check does not establish provenance, locks or permission to
    activate. Native callers must pin and revalidate the actual filesystem.
    """
    if not isinstance(plan, dict) or set(plan) != {"claim", "reviewDigest", "authorization", "canExecute", "requires"}:
        raise ValueError("invalid_relocation_plan")
    claim = plan["claim"]
    try:
        encoded = json.dumps(claim, sort_keys=True, ensure_ascii=True, separators=(",", ":"),
                             allow_nan=False).encode("ascii")
        if (not isinstance(independent_plan_pin, str) or hashlib.sha256(encoded).hexdigest() != independent_plan_pin
                or plan["reviewDigest"] != independent_plan_pin or plan["authorization"] != "none"
                or plan["canExecute"] is not False):
            raise ValueError("independent_plan_pin_mismatch")
        rows = claim["records"]
        current = dict(_records(records))
        if set(current) != {row["current"] for row in rows}:
            raise ValueError("relocation_readback_mismatch")
        original = [(row["original"], current[row["current"]]) for row in rows]
        identities = {row["original"]: row["sourceIdentity"] for row in rows}
        rebuilt = relocation_plan(original, claim["originalDigest"], claim["destinationRoot"], identities)
        if rebuilt["claim"] != claim or rebuilt["reviewDigest"] != independent_plan_pin:
            raise ValueError("relocation_readback_mismatch")
        if digest_records(records) != claim["currentDigest"]:
            raise ValueError("relocation_readback_mismatch")
    except (KeyError, TypeError, UnicodeError) as error:
        raise ValueError("invalid_relocation_plan") from error
    return {"status": "offline_readback_matched", "records": len(rows),
            "authorization": "none", "canActivate": False}


class MigrationProvider(ABC):
    """Trusted native bootstrap boundary, supplied by the deploying operator.

    This is not an approval verifier or a native backend implementation.
    Implementations are security-critical: they must authenticate an external
    approval, pin all ancestors without links, hold the shared project guard,
    independently inventory the whole scope, and exclusively and durably
    consume the approval. No caller-controlled mock is a production provider.
    """
    @abstractmethod
    def project_guard(self):
        """Return a context holding the preexisting shared project guard."""

    @abstractmethod
    def check(self):
        """Revalidate held guard, domain identities and absence of dual domains."""

    @abstractmethod
    def state_identity(self):
        """Return the independently pinned existing bootstrap state identity."""

    @abstractmethod
    def inventory_originals(self):
        """Return the complete, handle-pinned original manifest bytes."""

    @abstractmethod
    def source_identities(self):
        """Return independently observed volume, file ID and ACL for each source."""

    @abstractmethod
    def verify_external_approval(self, claim, approval):
        """Authenticate independently issued approval for exactly claim."""

    @abstractmethod
    def target_absent(self, destination):
        """Verify target is absent with its ancestors pinned and link-free."""

    @abstractmethod
    def consume_new(self, claim, approval):
        """Exclusively create and durably flush the one-use consumption record."""

    @abstractmethod
    def copy_parent(self, row):
        """Context yielding (parent handle, parent info, name, file ACL).

        Pin source ancestors and destination parents throughout. Create each
        absent directory only once with verified identities and ACLs. An error
        must preserve any partially created directories without retry.
        """

    @abstractmethod
    def inventory_current(self):
        """Return the complete, handle-pinned relocated and retained records."""


class MigrationUnconfirmed(RuntimeError):
    """Consumption was attempted; inspect state before any further action."""


def execute_copy(plan, independent_plan_pin, claim, approval, provider=None):
    """Execute a single externally approved copy, never activating the domain.

    Provider is trusted code, not untrusted request data. Omitting it fails
    before acquiring a lock or writing.
    External approval verification and durable one-use storage are separate
    obligations; a matching digest alone is never sufficient.
    """
    if not isinstance(provider, MigrationProvider):
        raise ValueError("trusted_migration_provider_required")
    if (not isinstance(claim, dict)
            or set(claim) != {"kind", "planDigest", "stateIdentity", "expires", "nonce"}
            or claim["kind"] != "history-copy-approval-v1"
            or claim["planDigest"] != independent_plan_pin
            or not isinstance(independent_plan_pin, str)
            or not re.fullmatch(r"[0-9a-f]{64}", independent_plan_pin)
            or type(claim["expires"]) is not int or claim["expires"] <= int(time.time())
            or not isinstance(claim["nonce"], str) or not re.fullmatch(r"[0-9a-f]{32}", claim["nonce"])
            or not isinstance(claim["stateIdentity"], list) or len(claim["stateIdentity"]) != 3):
        raise ValueError("invalid_migration_approval_claim")
    with domain_lease(r"F:\code\go-tool"), provider.project_guard():
        provider.check()
        if list(provider.state_identity()) != claim["stateIdentity"]:
            raise ValueError("migration_state_identity_changed")
        original = provider.inventory_originals()
        try:
            expected = relocation_plan(original, plan["claim"]["originalDigest"], plan["claim"]["destinationRoot"],
                                       provider.source_identities())
        except (KeyError, TypeError) as error:
            raise ValueError("invalid_relocation_plan") from error
        if expected != plan or expected["reviewDigest"] != independent_plan_pin:
            raise ValueError("independent_plan_pin_mismatch")
        if provider.verify_external_approval(claim, approval) is not True:
            raise ValueError("external_approval_required")
        if not provider.target_absent(plan["claim"]["destinationRoot"]):
            raise ValueError("migration_target_exists")
        provider.check()
        if claim["expires"] <= int(time.time()):
            raise ValueError("migration_approval_expired")
        try:
            provider.consume_new(claim, approval)
            provider.check()
            for row in plan["claim"]["records"]:
                if row["original"] == row["current"]:
                    continue
                provider.check()
                with provider.copy_parent(row) as (parent, info, name, acl):
                    if name != ntpath.basename(row["current"]):
                        raise ValueError("migration_target_name_mismatch")
                    copy_verified(row["original"], row["bytes"], row["sha256"], parent, info, name, acl,
                                  source_identity=tuple(row["sourceIdentity"]))
                provider.check()
            verify_plan_readback(plan, independent_plan_pin, provider.inventory_current())
            provider.check()
            if relocation_plan(provider.inventory_originals(), plan["claim"]["originalDigest"],
                               plan["claim"]["destinationRoot"], provider.source_identities()) != plan:
                raise ValueError("original_history_changed")
            provider.check()
        except BaseException as error:
            raise MigrationUnconfirmed("migration_consumption_or_copy_unconfirmed") from error
    return {"status": "copied_readback_matched", "canActivate": False,
            "activationRequiresSeparateApproval": True}


def describe_policy(state_root, policy):
    """Return the exact policy and digest for independent review and retention."""
    document, digest = _policy(policy, state_root)
    return {"policy": json.loads(json.dumps(document, ensure_ascii=False)), "policyDigest": digest,
            "authorization": "none", "canExecute": False}


def preflight(state_root, policy, independent_policy_pin, records):
    """Check a pinned proposed policy and complete supplied manifest bytes.

    The caller must independently retain both pins and verify the scope that
    produced them. This does not observe roots, locks, ACL suitability, other
    control domains, payload relocations, or the provenance of the pins.
    """
    if not isinstance(policy, HistoryPolicy):
        raise ValueError("invalid_history_policy")
    proposal = describe_policy(state_root, policy)
    if independent_policy_pin != proposal["policyDigest"]:
        raise ValueError("independent_policy_pin_mismatch")
    summary = _review_summary(records, policy.history_digest)
    rows = [{"original": old, "current": new, "sha256": digest}
            for old, new, digest in proposal["policy"]["relocationMappings"]]
    if rows:
        relocation = verify_relocation(records, rows, policy.original_digest)
    else:
        relocation = None
    anchor = {"schemaVersion": 1, "policyDigest": proposal["policyDigest"], "policy": proposal["policy"]}
    marker = {"schemaVersion": 1, "stateRoot": proposal["policy"]["stateRoot"], "status": "active",
              "policyDigest": proposal["policyDigest"]}
    return {"status": "offline_preflight_only", "historyRecords": summary["records"],
            "historyDigest": summary["digest"], "historyConflictingRecords": summary["conflicting_records"],
            "relocation": relocation, "anchorProposal": anchor, "markerProposal": marker,
            "rootIdentityVerified": False, "lockDomainVerified": False, "aclSuitabilityVerified": False,
            "authorization": "none", "canExecute": False}
