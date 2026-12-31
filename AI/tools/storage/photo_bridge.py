"""Bounded photo bridge to the Python formal service.

This process does not authenticate its own executable or imports.  A caller
must establish the independent deployment and admission trust boundaries
before launching a guarded request.
"""
import json
from pathlib import Path
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from storage import formal_engine, formal_review, formal_service, photo_formal
else:
    from . import formal_engine, formal_review, formal_service, photo_formal


_LIMIT = 64 * 1024 * 1024


def dispatch(request):
    if not isinstance(request, dict) or request.get("protocol") != formal_engine.PROTOCOL:
        raise ValueError("invalid_request")
    if request.get("action") == "capabilities" and set(request) == {"protocol", "action"}:
        response = formal_service.dispatch(request)
        if (response.get("status") != "ok" or response.get("protocol") != formal_engine.PROTOCOL
                or response.get("canExecute") is not False or response.get("authorization") != "none"
                or "plan" not in response.get("actions", [])):
            raise ValueError("capabilities_unavailable")
        return {"protocol": formal_engine.PROTOCOL, "status": "ok",
                "actions": ["capabilities", "photo-plan", "photo-guarded"], "canExecute": False,
                "authorization": "none", "guardedRequiresIndependentAdmission": True}
    if request.get("action") == "photo-plan" and set(request) == {
            "protocol", "action", "selection", "observations", "operation"}:
        return photo_formal.review_selection(request["selection"], request["observations"], request["operation"])
    if request.get("action") == "photo-guarded" and set(request) == {
            "protocol", "action", "selection", "operation", "admission", "details"}:
        guarded = photo_formal.guarded_request(request["selection"], request["operation"],
                                               request["admission"], request["details"])
        try:
            response = formal_service.dispatch(guarded)
            if (not isinstance(response, dict) or response.get("protocol") != formal_engine.PROTOCOL
                    or response.get("status") not in ("ok", "completed", "partial", "conflict", "blocked")
                    or response.get("canExecute") is not False):
                raise ValueError("unexpected_guarded_response")
            return response
        except Exception:
            # A failure after dispatch may have written an intent or control.
            return {"protocol": formal_engine.PROTOCOL, "status": "blocked", "reason": "guarded_outcome_unconfirmed",
                    "recoveryRequired": True, "canExecute": False, "authorization": "none"}
    raise ValueError("unsupported_action")


def main(stdin=None, stdout=None):
    stdin = sys.stdin.buffer if stdin is None else stdin
    stdout = sys.stdout.buffer if stdout is None else stdout
    try:
        raw = stdin.read(_LIMIT + 1)
        if len(raw) > _LIMIT:
            raise ValueError("request_too_large")
        result = dispatch(formal_review.decode_json(raw))
        encoded = json.dumps(result, ensure_ascii=True, separators=(",", ":"), allow_nan=False).encode("ascii")
        if len(encoded) > _LIMIT:
            raise ValueError("response_too_large")
        code = 0 if result.get("status") in ("ok", "completed") else 2
    except Exception:
        encoded = b'{"protocol":"python-formal-v1","status":"blocked","reason":"photo_review_unavailable","canExecute":false,"authorization":"none"}'
        code = 2
    stdout.write(encoded + b"\n")
    stdout.flush()
    return code


if __name__ == "__main__":
    raise SystemExit(main())
