"""Ordered formal move lifecycle over trusted, already-held native adapters.

This module supplies sequencing, not a production adapter or authorization.
The guard, store and mover must enforce the documented handle, durability,
historical coverage and observation contracts.  It must not be connected to a
public entry point until those contracts are implemented and verified.
"""
from . import formal_approval, formal_engine


def _file(record, entry):
    return (isinstance(record, dict) and record.get("kind") == "file"
            and record.get("bytes") == entry["bytes"]
            and record.get("sha256") == entry["sha256"]
            and isinstance(record.get("identity"), str) and bool(record["identity"]))


def _before(entry, observation, operation, proof):
    if not isinstance(observation, dict):
        raise ValueError("invalid_observation")
    source, destination = observation.get("source"), observation.get("destination")
    active, absent = (source, destination) if operation == "archive" else (destination, source)
    if not _file(active, entry) or not isinstance(absent, dict) or absent.get("kind") != "missing":
        raise ValueError("endpoint_conflict")
    if entry.get("identicalRetainedPath"):
        retained = observation.get("retained")
        if not _file(retained, entry) or retained["identity"] == active["identity"]:
            raise ValueError("retained_conflict")
    if operation == "archive":
        if proof is not None:
            raise ValueError("unexpected_archive_evidence")
    elif (not isinstance(proof, dict) or any(proof.get(k) != active.get(k)
                                              for k in ("identity", "bytes", "sha256"))):
        raise ValueError("restore_evidence_unavailable")


def _after(entry, before, after, operation):
    if not isinstance(after, dict):
        raise ValueError("endpoint_unconfirmed")
    old_side, new_side = ("source", "destination") if operation == "archive" else ("destination", "source")
    old = before[old_side]
    moved, missing = after.get(new_side), after.get(old_side)
    if (not _file(moved, entry) or not isinstance(missing, dict) or missing.get("kind") != "missing"
            or any(old.get(k) != moved.get(k) for k in ("identity", "bytes", "sha256"))):
        raise ValueError("endpoint_unconfirmed")
    if entry.get("identicalRetainedPath") and after.get("retained") != before.get("retained"):
        raise ValueError("retained_changed")


def execute(guard, store, mover, manifest, approved_observations, operation, confirmation):
    """Execute once through trusted adapters; stop at the first uncertain step.

    Required store contract: authenticated ``assert_registered`` and
    ``move_evidence``, ``assert_clean`` to reject unresolved intents, the
    formal_approval store methods, and exclusively created durable
    ``append_intent``/``append_result`` records and a durable ``finish``. Records must be bound to the
    manifest, approval, operation, index and exact observations.  The store must
    prove its full journal on every call that supplies evidence.

    Required mover contract: ``observe`` returns current independently measured
    manifest observations; ``preflight`` checks every selected endpoint,
    retained path, parent, volume and ACL; ``observe_one`` returns an item;
    ``move_one`` holds pinned parent and exclusive file handles and performs
    exactly one same-volume atomic no-replace rename; ``verify_one`` separately
    verifies the endpoints. ``verify_retained`` must check the full retained
    baseline. Guard must hold the fixed coordination lock.
    """
    manifest = formal_engine.normalize_manifest(manifest)
    preview = formal_engine.plan(manifest, approved_observations, operation)
    if not preview["allObservedInExpectedState"]:
        raise ValueError("approval_observation_conflict")
    guard.check()
    store.assert_registered(manifest)
    store.assert_clean()
    evidence = store.move_evidence(manifest)
    if not isinstance(evidence, dict):
        raise ValueError("move_evidence_unavailable")
    current = mover.observe(manifest)
    if current != approved_observations:
        raise ValueError("observations_changed")
    entries = manifest["entries"]
    for entry, observation in zip(entries, current):
        _before(entry, observation, operation, evidence.get(entry["sourceRelativePath"]))
    mover.preflight(manifest, current, operation)
    guard.check()
    formal_approval.consume(guard, store, manifest, current, operation, confirmation)

    result = {"protocol": formal_engine.PROTOCOL, "operation": operation,
              "status": "running", "verifiedMoved": 0, "total": len(entries),
              "endpointUnconfirmed": False, "recoveryRequired": False, "canExecute": False}
    verified = []
    for index, entry in enumerate(entries):
        intent_started = False
        try:
            guard.check()
            before = mover.observe_one(manifest, index)
            if before != current[index]:
                raise ValueError("observation_changed")
            _before(entry, before, operation, evidence.get(entry["sourceRelativePath"]))
            mover.preflight_one(manifest, index, before, operation)
            guard.check()
            # An uncertain intent write requires review even if no move began.
            intent_started = True
            store.append_intent(manifest, confirmation, operation, index, before)
            mover.move_one(manifest, index, before, operation)
            after = mover.verify_one(manifest, index)
            _after(entry, before, after, operation)
            guard.check()
            store.append_result(manifest, confirmation, operation, index, after)
            guard.check()
            result["verifiedMoved"] += 1
            verified.append(after)
        except Exception:
            result.update(status="partial", failureIndex=index, recoveryRequired=True,
                          endpointUnconfirmed=intent_started, reason="operation_interrupted")
            return result
    try:
        if mover.observe(manifest) != verified:
            raise ValueError("final_endpoints_changed")
        mover.verify_retained(manifest)
        guard.check()
        store.finish(manifest, confirmation, operation)
        guard.check()
    except Exception:
        result.update(status="partial", recoveryRequired=True, reason="final_verification_unavailable")
        return result
    result["status"] = "completed"
    return result
