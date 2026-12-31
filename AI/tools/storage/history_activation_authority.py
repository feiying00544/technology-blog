"""Prepare and independently issue a reviewed activation candidate.

``candidate`` is read-only and non-authorizing. ``issue`` creates exactly two
staged files and one approval after the specified independent checks. The
operator must independently prove alias destinations and preserve historical
exceptions; a matching digest alone does not establish either fact.
"""
import hashlib
import json
import ntpath
import re
import time
from contextlib import ExitStack

from .history_bootstrap import proposal
from .formal_engine import _digest
from .history_guard import _policy
from .history_migration import (_KEEP_GO, _NEW_MINI, _OLD_MINI, preflight, relocation_plan,
                                verify_plan_readback, operation_review_cache)
from .history_native import _STATE, _HISTORY, _file_creation_parent, _identity, _valid_identity, WindowsMigrationProvider
from .history_windows import domain_lease
from .history_authority import _write_once, IssuanceUnconfirmed
from .independent_windows import existing_coordination_lock, exclusive_file, pinned_json
from .ordinary_windows import path_is_absent

_ORIGINAL = "9511b220cd5612e273b3bd312d86ea4c1fb9e12f013ed2a413d8db0d6e7ada3f"
_CURRENT = "ff9d140c8d164dbdadd74217ab40a8b7875c2532dbbc4fdb2ad537015b3c016d"
_PLAN = "8784e5113eaad5a6f65409af964123c34daae646011b0c366fae235b9125375a"
_DESTINATION = _NEW_MINI + r"\workspace-archive-2026.12.30"
_SHA = re.compile(r"[0-9a-f]{64}\Z")
_NONCE = re.compile(r"[0-9a-f]{32}\Z")
_ALIASES = "4a827481391018c9c6ab855a55fe370087eb6aa244c4af8001d65341fda8941b"
_ACT_ISSUED = _HISTORY + r"\activation-issued"
_ACT_CONSUMED = _HISTORY + r"\activation-consumed"
_STAGED = _HISTORY + r"\activation-staged"
_COPY_CONSUMED = _HISTORY + r"\migration-consumed"
_RECORD_PIN = "668c5568ccc47ca37415a6f6aefdfb1ab3787b2017a6f8ed7343a7645050f719"
_FILE_ACL = "8b138fca0af7820101f969c548ab2c2c3c911e43f6d0726121a50ea9ae88aa2b"


class _IssuanceStack(ExitStack):
    def __init__(self):
        super().__init__()
        self.attempted = False

    def __exit__(self, *args):
        try:
            return super().__exit__(*args)
        except BaseException as error:
            if self.attempted:
                raise IssuanceUnconfirmed("activation_issuance_unconfirmed") from error
            raise


def _encoded(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":"),
                      allow_nan=False).encode("ascii")


@operation_review_cache()
def candidate(*, plan, policy, policy_pin, record_policy, originals, source_identities,
              current, copy_receipt, copy_receipt_pin, nonce, expires):
    """Produce reviewable exact bytes; inputs require independent native checks.

    The original copy receipt must be separately authenticated by file identity,
    bytes and SHA-256. This pure function does not observe those properties.
    """
    if (not isinstance(policy_pin, str) or not _SHA.fullmatch(policy_pin)
            or not isinstance(copy_receipt_pin, str) or not _SHA.fullmatch(copy_receipt_pin)
            or not isinstance(copy_receipt, bytes) or not 0 < len(copy_receipt) <= 65536
            or hashlib.sha256(copy_receipt).hexdigest() != copy_receipt_pin
            or not isinstance(nonce, str) or not _NONCE.fullmatch(nonce)
            or type(expires) is not int or expires <= 0):
        raise ValueError("invalid_activation_candidate")
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate_receipt_key")
            result[key] = value
        return result
    try:
        receipt = json.loads(copy_receipt.decode("utf-8"), object_pairs_hook=unique,
                             parse_constant=lambda _: (_ for _ in ()).throw(ValueError("invalid_constant")))
    except (UnicodeError, json.JSONDecodeError) as error:
        raise ValueError("invalid_copy_receipt") from error
    keys = {"kind", "nonce", "planDigest", "stateIdentity", "expires"}
    if (not isinstance(receipt, dict) or set(receipt) != keys
            or receipt["kind"] != "history-copy-approval-v1" or receipt["planDigest"] != _PLAN
            or not isinstance(receipt["nonce"], str) or not _NONCE.fullmatch(receipt["nonce"])
            or receipt["nonce"] == nonce or not isinstance(receipt["stateIdentity"], list)
            or not _valid_identity(receipt["stateIdentity"]) or type(receipt["expires"]) is not int
            or tuple(receipt["stateIdentity"]) != policy.state_identity):
        raise ValueError("invalid_copy_receipt")
    rebuilt = relocation_plan(originals, _ORIGINAL, _DESTINATION, source_identities)
    if (rebuilt != plan or plan["reviewDigest"] != _PLAN or plan["claim"]["currentDigest"] != _CURRENT
            or plan["claim"]["copies"] != 32 or plan["claim"]["retained"] != 47):
        raise ValueError("activation_plan_mismatch")
    document, actual_policy_pin = _policy(policy, _STATE)
    mappings = {(row["original"], row["current"], row["sha256"]) for row in plan["claim"]["records"]}
    if (actual_policy_pin != policy_pin or document["projectRoot"] != r"f:\code\go-tool"
            or {path for path, _ in document["historyRoots"]} != {_KEEP_GO, _DESTINATION}
            or set(document["relocationMappings"]) != mappings
            or tuple(document["stateIdentity"]) != tuple(receipt["stateIdentity"])):
        raise ValueError("activation_policy_mismatch")
    verify_plan_readback(plan, _PLAN, current)
    checked = preflight(_STATE, policy, policy_pin, current)
    if checked["historyRecords"] != 79 or checked["historyConflictingRecords"]:
        raise ValueError("activation_history_conflict")
    review = proposal(_STATE, policy, policy_pin, record_policy, current)
    anchor, marker = _encoded(checked["anchorProposal"]), _encoded(checked["markerProposal"])
    claim = {"kind": "history-activation-approval-v1", "planDigest": _PLAN,
             "policyDigest": policy_pin, "stateIdentity": receipt["stateIdentity"],
             "anchorSha256": hashlib.sha256(anchor).hexdigest(),
             "markerSha256": hashlib.sha256(marker).hexdigest(),
             "copyNonce": receipt["nonce"], "nonce": nonce, "expires": expires}
    return {"claim": claim, "anchor": anchor, "marker": marker,
            "reviewDigest": review["reviewDigest"], "authorization": "none", "canIssue": False,
            "requires": ["independent_copy_receipt_identity", "independent_live_directory_and_file_pins",
                         "verified_alias_targets_and_exception_evidence", "independent_policy_pin",
                         "separate_review_and_single_use_issuance"]}


@operation_review_cache()
def issue(*, reviewed, plan, policy, policy_pin, record_policy, directory_pins,
          current_pins, copy_receipt_pin, acl_policy, budget):
    """Issue one reviewed candidate after independent evidence review.

    The independent operator must establish writer quiescence and personally
    review the preserved exception evidence and alias destinations first. Any
    failure after an attempted create is unconfirmed and must not be retried.
    """
    if (not isinstance(reviewed, dict) or reviewed.get("canIssue") is not False
            or reviewed.get("authorization") != "none" or not isinstance(reviewed.get("claim"), dict)
            or not isinstance(copy_receipt_pin, dict)
            or set(copy_receipt_pin) != {"bytes", "sha256", "identity"}
            or not isinstance(acl_policy, dict) or set(acl_policy) != {"staged", "issued"}
            or any(not isinstance(x, str) or not _SHA.fullmatch(x) for x in acl_policy.values())
            or any(x != _FILE_ACL for x in acl_policy.values())
            or budget != {"max_records": 79, "max_bytes": 162836750}
            or not isinstance(current_pins, dict) or len(current_pins) != 79
            or any(not _valid_identity(v) for v in current_pins.values())):
        raise ValueError("invalid_issuance_evidence")
    if _digest(record_policy) != _RECORD_PIN:
        raise ValueError("independent_record_policy_pin_mismatch")
    claim = reviewed["claim"]
    now = int(time.time())
    if (not isinstance(claim.get("nonce"), str) or not _NONCE.fullmatch(claim["nonce"])
            or not isinstance(claim.get("copyNonce"), str) or not _NONCE.fullmatch(claim["copyNonce"])
            or type(claim.get("expires")) is not int or not now < claim["expires"] <= now + 900):
        raise ValueError("invalid_issuance_claim")
    aliases = sorted([list(pair) for pair in policy.protected_aliases])
    if len(aliases) != 12 or hashlib.sha256(_encoded(aliases)).hexdigest() != _ALIASES:
        raise ValueError("independent_alias_pin_mismatch")
    native = WindowsMigrationProvider(directory_pins=directory_pins,
             acl_policy={"directory": acl_policy["staged"], "file": acl_policy["issued"],
                         "consumedFile": acl_policy["issued"]}, approval_pin=copy_receipt_pin, budget=budget)
    nonce = claim["nonce"]
    receipt_path = ntpath.join(_COPY_CONSUMED, claim["copyNonce"] + ".json")
    paths = [(ntpath.join(_STAGED, nonce + ".anchor.json"), "anchor"),
             (ntpath.join(_STAGED, nonce + ".active.json"), "marker"),
             (ntpath.join(_ACT_ISSUED, nonce + ".json"), "approval")]
    absent = [x[0] for x in paths] + [ntpath.join(_ACT_CONSUMED, nonce + ".json"),
              ntpath.join(_STATE, "history-active.json"), ntpath.join(_HISTORY, "history-policy-anchor.json"),
              r"f:\code\go-tool\output\workspace-archive", r"f:\code\go-tool\verify\workspace-archive"]
    with _IssuanceStack() as stack:
        stack.enter_context(domain_lease(r"f:\code\go-tool"))
        for root in (_STATE, _KEEP_GO, _OLD_MINI):
            stack.enter_context(existing_coordination_lock(root))
        native.stack = stack
        for path in (_STATE, _KEEP_GO, _OLD_MINI, _NEW_MINI, _DESTINATION,
                     _ACT_ISSUED, _ACT_CONSUMED, _STAGED, _COPY_CONSUMED):
            native._pin(path)
        native.check()
        if any(not path_is_absent(path) for path in absent):
            raise ValueError("activation_issuance_target_present")
        # An initial activation is only supported before any batch exists.
        import os
        if os.listdir(_STATE) != ["coordination.lock"]:
            raise ValueError("activation_state_not_empty")
        with pinned_json(receipt_path, copy_receipt_pin["bytes"]):
            with open(receipt_path, "rb") as source:
                receipt = source.read(copy_receipt_pin["bytes"] + 1)
        _, __, info = stack.enter_context(exclusive_file(receipt_path, copy_receipt_pin["bytes"],
                                                        copy_receipt_pin["sha256"]))
        if _identity(info) != tuple(copy_receipt_pin["identity"]):
            raise ValueError("copy_receipt_identity_changed")
        originals, source_ids = native._inventory((_OLD_MINI, _KEEP_GO))
        current, actual_current_pins = native._inventory((_DESTINATION, _KEEP_GO))
        if actual_current_pins != {k: tuple(v) for k, v in current_pins.items()}:
            raise ValueError("activation_current_identity_changed")
        fresh = candidate(plan=plan, policy=policy, policy_pin=policy_pin, record_policy=record_policy,
                          originals=originals, source_identities=source_ids, current=current,
                          copy_receipt=receipt, copy_receipt_pin=copy_receipt_pin["sha256"],
                          nonce=nonce, expires=claim["expires"])
        if fresh != reviewed:
            raise ValueError("activation_candidate_changed")
        document, _ = _policy(policy, _STATE)
        if any(tuple(identity) != native.pins[path] for path, identity in document["historyRoots"]):
            raise ValueError("activation_history_root_identity_mismatch")
        native.check()
        if claim["expires"] <= int(time.time()) or any(not path_is_absent(p) for p in absent):
            raise ValueError("activation_issuance_preflight_changed")
        output = {}
        try:
            stack.attempted = True
            for path, label in paths:
                native.check()
                if claim["expires"] <= int(time.time()):
                    raise ValueError("activation_issuance_expired")
                directory = ntpath.dirname(path)
                raw = _encoded(claim) if label == "approval" else reviewed[label]
                with _file_creation_parent(directory, native.pins[directory]) as (_, handle, info):
                    pin = _write_once(handle, info, ntpath.basename(path), raw,
                                      acl_policy["issued" if label == "approval" else "staged"])
                with exclusive_file(path, pin["bytes"], pin["sha256"]) as (_, __, info):
                    if _identity(info) != pin["identity"]:
                        raise ValueError("activation_issuance_identity_changed")
                output[label] = pin
            native.check()
        except BaseException as error:
            raise IssuanceUnconfirmed("activation_issuance_unconfirmed") from error
    return output
