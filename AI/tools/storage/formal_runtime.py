"""Guarded new-protocol entry points for an already registered batch.

Import requires pre-provisioned empty control directories. Historical Go
approvals are never accepted here.
"""
import base64
import binascii
import ntpath

from . import formal_approval, formal_engine, formal_execution, formal_import, formal_recovery, photo_formal
from .formal_store import RecordStore
from .formal_windows_mover import WindowsMover
from .formal_windows_records import NativeRecordBackend
from .history_guard import HistoryPolicy, HistoryRoot, HistorySelection, guard
from .history_registry import SelfRegistration
from .independent_registry import index_manifest


def _tuple(value, size):
    if not isinstance(value, list) or len(value) != size:
        raise ValueError("invalid_policy")
    return tuple(value)


def _selection(request, manifest, *, registration=True):
    state = request["stateRoot"]
    if (not isinstance(state, str) or not ntpath.isabs(state) or ntpath.normpath(state) != state):
        raise ValueError("invalid_state_root")
    state_key = ntpath.normcase(state)
    for root in (manifest["sourceRoot"], manifest["destinationRoot"]):
        if formal_engine._overlap(state_key, ntpath.normcase(root["canonicalPath"])):
            raise ValueError("control_payload_overlap")
    value = request["historyPolicy"]
    keys = {"projectRoot", "stateIdentity", "historyRoots", "historyDigest", "protectedAliases",
            "originalDigest", "relocationMappings", "recordPolicyDigest"}
    if not isinstance(value, dict) or set(value) != keys:
        raise ValueError("invalid_policy")
    if not isinstance(value["historyRoots"], list) or not isinstance(value["protectedAliases"], list) or not isinstance(value["relocationMappings"], list):
        raise ValueError("invalid_policy")
    roots = []
    for root in value["historyRoots"]:
        if not isinstance(root, dict) or set(root) != {"path", "identity"}:
            raise ValueError("invalid_policy")
        roots.append(HistoryRoot(root["path"], _tuple(root["identity"], 3)))
    policy = HistoryPolicy(project_root=value["projectRoot"], state_identity=_tuple(value["stateIdentity"], 3),
                           history_roots=tuple(roots), history_digest=value["historyDigest"],
                           protected_aliases=tuple(_tuple(x, 2) for x in value["protectedAliases"]),
                           original_digest=value["originalDigest"],
                           relocation_mappings=tuple(_tuple(x, 3) for x in value["relocationMappings"]),
                           record_policy_digest=value["recordPolicyDigest"])
    if not registration:
        return HistorySelection(index_manifest(manifest), policy, request["policyPin"], None)
    receipt = request["selfRegistration"]
    receipt_keys = {"relativePath", "sha256", "profileId", "batchId", "manifestDigest"}
    if not isinstance(receipt, dict) or set(receipt) != receipt_keys:
        raise ValueError("independent_registration_required")
    own = SelfRegistration(receipt["relativePath"], receipt["sha256"], receipt["profileId"],
                           receipt["batchId"], receipt["manifestDigest"])
    if (own.profile_id != manifest["profileId"] or own.batch_id != manifest["batchId"]
            or own.manifest_digest != formal_engine._digest(manifest)
            or own.relative_path.replace("\\", "/") != own.profile_id + "/" + own.batch_id + "/manifest.json"):
        raise ValueError("registration_binding_mismatch")
    return HistorySelection(index_manifest(manifest), policy, request["policyPin"], own)


def perform(request):
    action = request["action"]
    admission = {"protocol", "action", "stateRoot", "manifest", "historyPolicy", "policyPin", "recordPolicy"}
    common = admission | {"selfRegistration"}
    expected = {"issue": common | {"operation", "ttlSeconds"},
                "archive": common | {"approvalDigest", "observations"},
                "restore": common | {"approvalDigest", "observations"},
                "verify": common,
                "recovery-plan": common | {"approvalDigest", "issuedObservations", "ttlSeconds"},
                "recover": common | {"approvalDigest", "issuedObservations", "recoveryPlan", "confirmationDigest", "observations"},
                "import-plan": admission | {"originalBase64", "ttlSeconds"},
                "import": admission | {"originalBase64", "importPlan", "confirmationDigest", "observations"}}
    if action not in expected or set(request) != expected[action]:
        raise ValueError("invalid_request")
    manifest = formal_engine.normalize_manifest(request["manifest"])
    selection = _selection(request, manifest, registration=action not in ("import-plan", "import"))
    with guard(request["stateRoot"], selection) as held:
        with NativeRecordBackend(held, manifest, request["recordPolicy"]) as backend:
            store, mover = RecordStore(backend, manifest), WindowsMover(held, manifest)
            if action in ("import-plan", "import"):
                return _import(request, manifest, held, backend, mover)
            store.assert_registered(manifest)
            photo = (photo_formal.authenticated_selection(manifest, backend.read("original.bin"))
                     if manifest["profileId"] == "photo-dedup" else None)
            if action in ("recovery-plan", "recover"):
                return _recover(request, manifest, held, store, mover, photo)
            store.assert_clean()
            if action == "verify":
                current = mover.observe(manifest)
                if photo is not None:
                    photo_formal.check_observations(photo, current)
                result = formal_engine.reconcile(manifest, current)
                evidence = store.move_evidence(manifest)
                matched = True
                for entry, observed, row in zip(manifest["entries"], current, result["results"]):
                    operation = {"pending": "archive", "archived": "restore"}.get(row["state"])
                    try:
                        if operation is None:
                            raise ValueError("observation_conflict")
                        formal_execution._before(entry, observed, operation, evidence.get(entry["sourceRelativePath"]))
                    except ValueError:
                        matched = False
                return {"status": "ok" if matched else "conflict", **result,
                        "observations": current, "sameBatchEvidenceMatched": matched}
            if action == "issue":
                operation = request["operation"]
                observations = mover.observe(manifest)
                if photo is not None:
                    photo_formal.check_observations(photo, observations, operation)
                preview = formal_engine.plan(manifest, observations, operation)
                evidence = store.move_evidence(manifest)
                for entry, observed in zip(manifest["entries"], observations):
                    formal_execution._before(entry, observed, operation, evidence.get(entry["sourceRelativePath"]))
                mover.preflight(manifest, observations, operation)
                confirmation = formal_approval.issue(held, store, manifest, observations, operation, request["ttlSeconds"])
                return {"status": "ok", "protocol": formal_engine.PROTOCOL, "preview": preview,
                        "approvalDigest": confirmation, "observations": observations,
                        "canExecute": False, "authorization": "independent_confirmation_required"}
            if photo is not None:
                photo_formal.check_observations(photo, request["observations"], action)
            return formal_execution.execute(held, store, mover, manifest, request["observations"],
                                            action, request["approvalDigest"])


def _recover(request, manifest, held, store, mover, photo=None):
    approval = request["approvalDigest"]
    replay = store.interrupted(approval)
    original = replay["claims"][approval]
    observed = mover.observe(manifest)
    if photo is not None:
        photo_formal.check_observations(photo, request["issuedObservations"], original["operation"])
        photo_formal.check_observations(photo, observed)
    binding_digest = formal_approval._hash(formal_approval._binding(held))
    if request["action"] == "recovery-plan":
        claim, digest = formal_recovery.plan(manifest, original, approval, replay, request["issuedObservations"],
                                             observed, binding_digest, request["ttlSeconds"])
        return {"protocol": formal_engine.PROTOCOL, "status": "ok", "recoveryPlan": claim,
                "approvalDigest": digest, "observations": observed,
                "canExecute": False, "authorization": "independent_confirmation_required"}
    if request["observations"] != observed:
        raise ValueError("observations_changed")
    import time
    formal_recovery.validate(request["recoveryPlan"], request["confirmationDigest"], manifest, original, approval,
                             replay, request["issuedObservations"], observed, binding_digest, int(time.time()))
    held.check()
    try:
        resolution = store.close_interrupted(manifest, approval, request["recoveryPlan"], request["confirmationDigest"],
                                             request["issuedObservations"], observed, binding_digest)
        held.check()
        store.assert_clean()
    except Exception:
        return {"protocol": formal_engine.PROTOCOL, "status": "partial", "reason": "recovery_closure_unconfirmed",
                "recoveryRequired": True, "canExecute": False}
    return {"protocol": formal_engine.PROTOCOL, "status": "completed", "resolution": resolution,
            "newApprovalRequired": True, "canExecute": False, "authorization": "none"}


def _import(request, manifest, held, backend, mover):
    try:
        original = base64.b64decode(request["originalBase64"], validate=True)
    except (ValueError, TypeError, binascii.Error):
        raise ValueError("invalid_original_input") from None
    photo = (photo_formal.authenticated_selection(manifest, original)
             if manifest["profileId"] == "photo-dedup" else None)
    backend.preflight_registration()
    observed = mover.observe(manifest)
    if photo is not None:
        photo_formal.check_observations(photo, observed, "archive")
    for entry, item in zip(manifest["entries"], observed):
        formal_execution._before(entry, item, "archive", None)
    mover.preflight(manifest, observed, "archive")
    binding = formal_approval._binding(held)
    if request["action"] == "import-plan":
        claim, digest = formal_import.plan(manifest, original, observed, binding, request["ttlSeconds"])
        return {"protocol": formal_engine.PROTOCOL, "status": "ok", "importPlan": claim,
                "approvalDigest": digest, "observations": observed,
                "canExecute": False, "authorization": "independent_confirmation_required"}
    if request["observations"] != observed:
        raise ValueError("observations_changed")
    formal_import.validate(request["importPlan"], request["confirmationDigest"], manifest, original, observed, binding)
    if formal_approval._binding(held) != binding:
        raise ValueError("control_binding_changed")
    try:
        backend.create_registration("original.bin", original)
        backend.create_registration("manifest.json", formal_approval._encoded(manifest))
    except Exception:
        return {"protocol": formal_engine.PROTOCOL, "status": "partial", "reason": "import_interrupted",
                "registrationState": "unconfirmed", "recoveryRequired": True, "canExecute": False}
    digest = formal_engine._digest(manifest)
    receipt = {"relativePath": manifest["profileId"] + "/" + manifest["batchId"] + "/manifest.json",
               "sha256": digest, "profileId": manifest["profileId"], "batchId": manifest["batchId"],
               "manifestDigest": digest}
    return {"protocol": formal_engine.PROTOCOL, "status": "completed", "selfRegistration": receipt,
            "importApprovalDigest": request["confirmationDigest"], "independentReceiptRequired": True,
            "canExecute": False, "authorization": "none"}
