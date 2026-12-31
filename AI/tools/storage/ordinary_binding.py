"""Validate minimal batch identity data; this is not a producer lease.

The trusted producer runner must establish ownership and completion before
calling this module. The live binding store and runner are separate components.
"""
import json
import re

from .project_policy import POLICY_VERSION, batch_id, scope_from_batch


def encode(scope, identity, summary):
    selector = batch_id(scope)
    if (not isinstance(identity, (list, tuple)) or len(identity) != 2 or
            any(type(value) is not int or value < 0 for value in identity) or not identity[1]):
        raise ValueError("invalid archived directory identity")
    if (not isinstance(summary, dict) or set(summary) != {"files", "dirs", "logical_bytes", "selection_sha256"}
            or any(type(summary[key]) is not int or summary[key] < 0 for key in ("files", "dirs", "logical_bytes"))
            or not isinstance(summary["selection_sha256"], str)
            or not re.fullmatch(r"[0-9a-f]{64}", summary["selection_sha256"])):
        raise ValueError("invalid scope summary")
    payload = {"schema": 1, "policy_version": POLICY_VERSION, "project": scope.project,
               "batch": selector, "root": scope.root, "archived_identity": list(identity),
               "producer": "owned-session-run-v1", "summary": summary}
    return json.dumps(payload, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii")


def decode(root, payload):
    if not isinstance(payload, bytes) or len(payload) > 4096:
        raise ValueError("invalid binding payload")
    try:
        value = json.loads(payload.decode("ascii"))
    except (UnicodeError, json.JSONDecodeError) as error:
        raise ValueError("invalid binding payload") from error
    if not isinstance(value, dict) or set(value) != {
            "schema", "policy_version", "project", "batch", "root", "archived_identity", "producer", "summary"}:
        raise ValueError("invalid binding fields")
    if (type(value["schema"]) is not int or value["schema"] != 1 or
            type(value["policy_version"]) is not int or value["policy_version"] != POLICY_VERSION or
            value["root"] != root or value["producer"] != "owned-session-run-v1"):
        raise ValueError("binding scope mismatch")
    scope = scope_from_batch(root, value["batch"])
    if value["project"] != scope.project:
        raise ValueError("binding project mismatch")
    identity = value["archived_identity"]
    if (not isinstance(identity, list) or len(identity) != 2 or
            any(type(number) is not int or number < 0 for number in identity) or not identity[1]):
        raise ValueError("invalid binding identity")
    if encode(scope, identity, value["summary"]) != payload:
        raise ValueError("noncanonical binding")
    return scope, tuple(identity), value["summary"]
