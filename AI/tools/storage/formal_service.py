"""Versioned stdin interface for the Python formal archive protocol.

Guarded actions require an independently pinned active history domain. Import
requires pre-provisioned empty directories; closure never moves payload.
"""
import json
from pathlib import Path
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from storage import formal_engine, formal_review
    from storage.formal_approval import ApprovalConsumedUnconfirmed
    from storage.formal_windows_records import ControlWriteUnconfirmed
else:
    from . import formal_engine, formal_review
    from .formal_approval import ApprovalConsumedUnconfirmed
    from .formal_windows_records import ControlWriteUnconfirmed


_LIMIT = 64 * 1024 * 1024
_UNAVAILABLE = ()
_GUARDED = ("import-plan", "import", "issue", "verify", "archive", "restore", "recovery-plan", "recover")


def dispatch(request):
    """Handle one request with the selected action's explicit safeguards."""
    if not isinstance(request, dict) or request.get("protocol") != formal_engine.PROTOCOL:
        raise ValueError("invalid_request")
    action = request.get("action")
    if action == "capabilities":
        if set(request) != {"protocol", "action"}:
            raise ValueError("invalid_request")
        return {"protocol": formal_engine.PROTOCOL, "status": "ok",
                "actions": ["capabilities", "reconcile", "plan", *_GUARDED],
                "unavailable": list(_UNAVAILABLE), "canExecute": False,
                "authorization": "none", "guardedWritesRequireActiveState": True,
                "requiresPreexistingRegistration": True,
                "importRequiresProvisionedEmptyDirectories": True,
                "executionPlatform": "windows",
                "importFormats": ["python-formal-selection-v1"],
                "generalRetainedPaths": "unsupported",
                "recovery": "explicit_closure_new_approval_required",
                "historicalGoApprovals": "not_accepted",
                "powerLossDirectoryEntryDurability": "not_claimed"}
    if action in _UNAVAILABLE:
        return {"protocol": formal_engine.PROTOCOL, "status": "blocked",
                "reason": "formal_execution_unavailable", "canExecute": False,
                "authorization": "none"}
    if action == "reconcile" and set(request) == {"protocol", "action", "manifest", "observations"}:
        return {"status": "ok", **formal_engine.reconcile(request["manifest"], request["observations"])}
    if action == "plan" and set(request) == {"protocol", "action", "manifest", "observations", "operation"}:
        return {"status": "ok", **formal_engine.plan(request["manifest"], request["observations"], request["operation"])}
    if action in _GUARDED:
        if __package__ in (None, ""):
            from storage.formal_runtime import perform
        else:
            from .formal_runtime import perform
        return perform(request)
    raise ValueError("invalid_request")


def main(stdin=None, stdout=None):
    stdin = sys.stdin.buffer if stdin is None else stdin
    stdout = sys.stdout if stdout is None else stdout
    try:
        data = stdin.read(_LIMIT + 1)
        if len(data) > _LIMIT:
            raise ValueError("request_too_large")
        request = formal_review.decode_json(data)
        result = dispatch(request)
        code = 0 if result["status"] in ("ok", "completed") else 2
    except (ControlWriteUnconfirmed, ApprovalConsumedUnconfirmed):
        result = {"protocol": formal_engine.PROTOCOL, "status": "blocked",
                  "reason": "control_write_unconfirmed", "recoveryRequired": True,
                  "canExecute": False, "authorization": "none"}
        code = 2
    except Exception:
        result = {"protocol": formal_engine.PROTOCOL, "status": "blocked",
                  "reason": "invalid_or_unavailable_evidence", "canExecute": False, "authorization": "none"}
        code = 2
    stdout.write(json.dumps(result, ensure_ascii=True, separators=(",", ":")) + "\n")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
