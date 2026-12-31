"""Immutable control records over a trusted, locked record backend.

The backend must enumerate completely, read with pinned handles and create
each record exclusively with durable flush. No filesystem implementation is
provided here; this class is not by itself a production trust boundary.
"""
import hashlib
import json
import re
import time

from . import formal_approval, formal_engine, formal_execution, formal_recovery

_SHA = re.compile(r"[0-9a-f]{64}\Z")
_EVENT = re.compile(r"[0-9]{12}\.json\Z")
_MAX = 1_000_000


def _parse(raw):
    if not isinstance(raw, bytes) or not raw or len(raw) > 16 * 1024 * 1024:
        raise ValueError("invalid_control_record")
    try:
        value = json.loads(raw.decode("ascii"))
        if formal_approval._encoded(value) != raw:
            raise ValueError("noncanonical_control_record")
        return value
    except (UnicodeError, TypeError, ValueError):
        raise ValueError("invalid_control_record") from None


class RecordStore:
    """Sequence immutable records for exactly one already-registered manifest."""
    def __init__(self, backend, manifest):
        self.backend = backend
        self.manifest = formal_engine.normalize_manifest(manifest)

    def _list(self, area, pattern):
        names = self.backend.list(area)
        if (not isinstance(names, list) or len(names) > _MAX
                or any(not isinstance(name, str) or not pattern.fullmatch(name) for name in names)
                or len(names) != len(set(names))):
            raise ValueError("incomplete_control_inventory")
        return sorted(names)

    def assert_registered(self, manifest):
        original = self.backend.read("original.bin")
        if (not isinstance(original, bytes) or hashlib.sha256(original).hexdigest() != self.manifest["sourceManifest"]["sha256"]
                or formal_engine.normalize_manifest(manifest) != self.manifest
                or self.backend.read("manifest.json") != formal_approval._encoded(self.manifest)):
            raise ValueError("registration_mismatch")

    def create_issued(self, digest, raw):
        self._check_claim(digest, raw)
        self.backend.create("issued/" + digest + ".json", raw)

    def read_issued(self, digest):
        if not isinstance(digest, str) or not _SHA.fullmatch(digest):
            raise ValueError("invalid_approval_digest")
        raw = self.backend.read("issued/" + digest + ".json")
        self._check_claim(digest, raw)
        return raw

    def consume_new(self, digest, raw):
        if self.read_issued(digest) != raw:
            raise ValueError("issued_control_changed")
        self.backend.create("consumed/" + digest + ".json", raw)

    def _check_claim(self, digest, raw):
        claim = _parse(raw)
        keys = {"protocol", "kind", "operation", "manifestDigest", "previewDigest", "observationsDigest",
                "controlBindingDigest", "created", "expires", "nonce"}
        if (not isinstance(digest, str) or not _SHA.fullmatch(digest) or not isinstance(claim, dict)
                or set(claim) != keys or formal_approval._hash(claim) != digest
                or claim["protocol"] != formal_engine.PROTOCOL or claim["kind"] != "formal-approval-claim-v1"
                or claim["operation"] not in ("archive", "restore")
                or claim["manifestDigest"] != formal_approval._hash(self.manifest)
                or any(not isinstance(claim[k], str) or not _SHA.fullmatch(claim[k])
                       for k in ("previewDigest", "observationsDigest", "controlBindingDigest"))
                or type(claim["created"]) is not int or type(claim["expires"]) is not int
                or claim["created"] < 0 or not 0 < claim["expires"] - claim["created"] <= formal_approval._TTL
                or not isinstance(claim["nonce"], str) or not formal_approval._NONCE.fullmatch(claim["nonce"])):
            raise ValueError("invalid_approval_claim")
        return claim

    def _finished_claim(self, claim, before, operation):
        if len(before) != len(self.manifest["entries"]):
            return False
        preview = formal_engine.plan(self.manifest, before, operation)
        return (preview["observationsDigest"] == claim["observationsDigest"]
                and preview["previewDigest"] == claim["previewDigest"]
                and preview["allObservedInExpectedState"])

    def _replay(self, pending_approval=None):
        self.assert_registered(self.manifest)
        pattern = re.compile(r"[0-9a-f]{64}\.json\Z")
        issued = set(self._list("issued", pattern))
        consumed = self._list("consumed", pattern)
        claims = {}
        for name in consumed:
            if name not in issued:
                raise ValueError("issued_control_missing")
            digest = name[:-5]
            raw = self.backend.read("consumed/" + name)
            if self.read_issued(digest) != raw:
                raise ValueError("consumption_mismatch")
            claims[digest] = self._check_claim(digest, raw)
        events = self._list("events", _EVENT)
        if events != ["%012d.json" % index for index in range(1, len(events) + 1)]:
            raise ValueError("incomplete_event_sequence")
        evidence, done, active, pending, before_items = {}, set(), None, None, []
        previous = "0" * 64
        for seq, name in enumerate(events, 1):
            event = _parse(self.backend.read("events/" + name))
            keys = {"protocol", "seq", "previous", "phase", "approval", "operation", "index", "observation"}
            if (not isinstance(event, dict) or set(event) != keys or event["protocol"] != formal_engine.PROTOCOL
                    or type(event["seq"]) is not int or event["seq"] != seq or event["previous"] != previous):
                raise ValueError("invalid_event_chain")
            approval, operation, phase = event["approval"], event["operation"], event["phase"]
            if approval not in claims or claims[approval]["operation"] != operation or approval in done:
                raise ValueError("invalid_event_approval")
            if active is None:
                if phase not in ("intent", "closure"):
                    raise ValueError("invalid_event_start")
                active, before_items = approval, []
            if approval != active:
                raise ValueError("interleaved_approvals")
            if phase == "closure":
                payload = event["observation"]
                if (event["index"] is not None or not isinstance(payload, dict)
                        or set(payload) != {"claim", "confirmation", "issued", "current", "closedAt"}
                        or type(payload["closedAt"]) is not int):
                    raise ValueError("invalid_recovery_closure")
                state = {"before": before_items, "pending": pending, "previous": previous}
                resolution = formal_recovery.validate(payload["claim"], payload["confirmation"], self.manifest,
                                                      claims[approval], approval, state, payload["issued"],
                                                      payload["current"], claims[approval]["controlBindingDigest"],
                                                      payload["closedAt"])
                if resolution["outcome"] == "moved":
                    index = resolution["pendingIndex"]
                    entry = self.manifest["entries"][index]
                    key = entry["sourceRelativePath"]
                    if operation == "archive":
                        evidence[key] = payload["current"][index]["destination"]
                    else:
                        del evidence[key]
                done.add(approval)
                active, pending, before_items = None, None, []
            elif phase == "finish":
                if (pending is not None or event["index"] is not None or event["observation"] is not None
                        or not self._finished_claim(claims[approval], before_items, operation)):
                    raise ValueError("invalid_finish")
                done.add(approval)
                active, before_items = None, []
            elif phase == "intent":
                index = event["index"]
                if (pending is not None or type(index) is not int or index != len(before_items)
                        or index >= len(self.manifest["entries"])):
                    raise ValueError("invalid_intent")
                entry = self.manifest["entries"][index]
                formal_execution._before(entry, event["observation"], operation, evidence.get(entry["sourceRelativePath"]))
                pending = event["observation"]
                before_items.append(pending)
            elif phase == "result":
                index = event["index"]
                if pending is None or type(index) is not int or index != len(before_items) - 1:
                    raise ValueError("invalid_result")
                entry = self.manifest["entries"][index]
                formal_execution._after(entry, pending, event["observation"], operation)
                key = entry["sourceRelativePath"]
                if operation == "archive":
                    evidence[key] = event["observation"]["destination"]
                else:
                    del evidence[key]
                pending = None
            else:
                raise ValueError("invalid_event_phase")
            previous = formal_approval._hash(event)
        unclosed = set(claims) - done
        allowed = {pending_approval} if pending_approval is not None else set()
        if unclosed - allowed or (active is not None and active != pending_approval):
            raise ValueError("unresolved_consumption_or_intent")
        return {"evidence": evidence, "seq": len(events), "previous": previous,
                "active": active, "pending": pending, "before": before_items, "claims": claims, "done": done}

    def assert_clean(self):
        self._replay()

    def move_evidence(self, manifest):
        self.assert_registered(manifest)
        return self._replay()["evidence"]

    def _append(self, manifest, approval, operation, phase, index, observation):
        self.assert_registered(manifest)
        replay = self._replay(approval)
        claim = replay["claims"].get(approval)
        if (claim is None or approval in replay["done"] or claim["operation"] != operation
                or replay["active"] not in (None, approval)):
            raise ValueError("invalid_event_approval")
        if phase == "intent":
            if int(time.time()) >= claim["expires"]:
                raise ValueError("approval_expired_before_intent")
            if replay["pending"] is not None or type(index) is not int or index != len(replay["before"]) or index >= len(manifest["entries"]):
                raise ValueError("invalid_intent")
            entry = manifest["entries"][index]
            formal_execution._before(entry, observation, operation, replay["evidence"].get(entry["sourceRelativePath"]))
        elif phase == "result":
            if replay["pending"] is None or type(index) is not int or index != len(replay["before"]) - 1:
                raise ValueError("invalid_result")
            formal_execution._after(manifest["entries"][index], replay["pending"], observation, operation)
        elif phase == "finish":
            if replay["pending"] is not None or not self._finished_claim(claim, replay["before"], operation):
                raise ValueError("invalid_finish")
        else:
            raise ValueError("invalid_event_phase")
        seq = replay["seq"] + 1
        event = {"protocol": formal_engine.PROTOCOL, "seq": seq, "previous": replay["previous"],
                 "phase": phase, "approval": approval, "operation": operation,
                 "index": index, "observation": observation}
        self.backend.create("events/%012d.json" % seq, formal_approval._encoded(event))

    def append_intent(self, manifest, approval, operation, index, before):
        self._append(manifest, approval, operation, "intent", index, before)

    def append_result(self, manifest, approval, operation, index, after):
        self._append(manifest, approval, operation, "result", index, after)

    def finish(self, manifest, approval, operation):
        self._append(manifest, approval, operation, "finish", None, None)

    def interrupted(self, approval):
        replay = self._replay(approval)
        if approval not in replay["claims"] or approval in replay["done"]:
            raise ValueError("interrupted_approval_unavailable")
        return replay

    def close_interrupted(self, manifest, approval, claim, confirmation, issued, current, binding_digest):
        self.assert_registered(manifest)
        replay = self.interrupted(approval)
        original = replay["claims"][approval]
        closed_at = int(time.time())
        resolution = formal_recovery.validate(claim, confirmation, manifest, original, approval,
                                              replay, issued, current, binding_digest, closed_at)
        event = {"protocol": formal_engine.PROTOCOL, "seq": replay["seq"] + 1,
                 "previous": replay["previous"], "phase": "closure", "approval": approval,
                 "operation": original["operation"], "index": None,
                 "observation": {"claim": claim, "confirmation": confirmation, "issued": issued,
                                 "current": current, "closedAt": closed_at}}
        self.backend.create("events/%012d.json" % event["seq"], formal_approval._encoded(event))
        return resolution
