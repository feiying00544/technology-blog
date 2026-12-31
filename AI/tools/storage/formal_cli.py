"""Inspect explicitly selected historical controls without writing or moving files."""
import argparse
import json
import re
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from storage import formal_review as review
    from storage.formal_observe import observe_manifest
    from storage_receipt_review import safe_read
else:
    from . import formal_review as review
    from .formal_observe import observe_manifest
    from ..storage_receipt_review import safe_read


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError("invalid_arguments")


def _assignments(values, parse_json=False):
    result = {}
    for item in values:
        digest, sep, path = item.partition("=")
        if not sep or not re.fullmatch(r"[0-9a-f]{64}", digest) or not path or digest in result:
            raise ValueError("invalid_evidence_assignment")
        data = safe_read(path)
        result[digest] = review.decode_json(data) if parse_json else data
    return result


def main(argv=None):
    parser = Parser(description=__doc__)
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--saved-manifest", required=True)
    parser.add_argument("--original", required=True)
    parser.add_argument("--restore-map", required=True)
    parser.add_argument("--journal")
    parser.add_argument("--mirror", action="append", default=[], metavar="DIGEST=PATH")
    parser.add_argument("--approval", action="append", default=[], metavar="DIGEST=PATH")
    parser.add_argument("--index", action="append", default=[], metavar="DIGEST=PATH")
    parser.add_argument("--verified-history", action="store_true")
    parser.add_argument("--state-root")
    parser.add_argument("--proof", action="append", default=[], metavar="DIGEST=PATH")
    parser.add_argument("--issued", action="append", default=[], metavar="DIGEST=PATH")
    parser.add_argument("--consumed", action="append", default=[], metavar="DIGEST=PATH")
    parser.add_argument("--closure-issued")
    parser.add_argument("--closure")
    parser.add_argument("--successor")
    parser.add_argument("--closure-digest")
    parser.add_argument("--successor-mirror", action="append", default=[], metavar="DIGEST=PATH")
    parser.add_argument("--successor-verified", action="store_true")
    parser.add_argument("--successor-approval", action="append", default=[], metavar="DIGEST=PATH")
    parser.add_argument("--successor-proof", action="append", default=[], metavar="DIGEST=PATH")
    parser.add_argument("--successor-issued", action="append", default=[], metavar="DIGEST=PATH")
    parser.add_argument("--successor-consumed", action="append", default=[], metavar="DIGEST=PATH")
    parser.add_argument("--successor-final", action="append", default=[], metavar="DIGEST=PATH")
    parser.add_argument("--successor-result", action="append", default=[], metavar="DIGEST=PATH")
    parser.add_argument("--successor-index", action="append", default=[], metavar="DIGEST=PATH")
    parser.add_argument("--observe", action="store_true")
    parser.add_argument("--file-byte-limit", type=int)
    parser.add_argument("--recovery-observations", metavar="PATH", help="Caller-supplied non-atomic observations; never execution authority")
    parser.add_argument("--recovery-baseline-approval", metavar="DIGEST", help="Explicit manifest-files history approval for baseline comparison")
    try:
        args = parser.parse_args(argv)
        if bool(args.recovery_observations) != bool(args.recovery_baseline_approval):
            raise ValueError("recovery_inputs_incomplete")
        if args.recovery_observations and (not args.verified_history or args.observe or args.closure or args.closure_issued
                                           or args.successor or args.successor_verified or args.closure_digest or args.successor_mirror):
            raise ValueError("unsupported_recovery_history")
        manifest = review.decode_json(safe_read(args.manifest))
        saved, original = review.decode_json(safe_read(args.saved_manifest)), safe_read(args.original)
        restore_map = review.decode_json(safe_read(args.restore_map))
        sidecar = review.review_sidecar(manifest, saved, original, restore_map)
        result = {"schema": 1, "sidecar": sidecar, "canExecute": False, "authorization": "none"}
        history = None
        if args.journal:
            journal, mirrors = safe_read(args.journal), _assignments(args.mirror)
            approvals, indexes = _assignments(args.approval, parse_json=True), _assignments(args.index)
            if args.verified_history:
                history = dict(manifest=manifest, saved_manifest=saved, original=original, restore_map=restore_map,
                               journal=journal, mirrors=mirrors, approvals=approvals,
                               proofs=_assignments(args.proof, parse_json=True), indexes=indexes, state_root=args.state_root,
                               issued=_assignments(args.issued, parse_json=True), consumed=_assignments(args.consumed, parse_json=True))
            else:
                result["journal"] = review.review_journal_structure(manifest, journal, mirrors, approvals, indexes)
        elif args.mirror or args.approval or args.index:
            raise ValueError("journal_required")
        if not args.verified_history and (args.state_root or args.proof or args.issued or args.consumed):
            raise ValueError("verified_history_required")
        if args.verified_history and not args.journal:
            raise ValueError("journal_required")
        if args.closure_issued or args.closure:
            if history is None or not args.closure_issued or not args.closure:
                raise ValueError("closure_evidence_incomplete")
            closure_issued, closure_bytes = safe_read(args.closure_issued), safe_read(args.closure)
            if not args.successor_verified:
                result["closure"] = review.review_closure(history, closure_issued, closure_bytes)
                result["journal"] = result["closure"].pop("history")
        elif history is not None and not args.recovery_observations:
            result["journal"] = review.review_verified_history(**history)
        successor_controls = (args.successor_approval, args.successor_proof, args.successor_issued,
                              args.successor_consumed, args.successor_final, args.successor_result, args.successor_index)
        if not args.successor_verified and any(successor_controls):
            raise ValueError("successor_verified_required")
        if args.successor:
            if args.successor_verified:
                if history is None or not args.closure_issued or not args.closure:
                    raise ValueError("closure_evidence_incomplete")
                if __package__ in (None, ""):
                    from storage.formal_successor import review_successor
                else:
                    from .formal_successor import review_successor
                result["successor"] = review_successor(
                    history, closure_issued, closure_bytes, safe_read(args.successor), _assignments(args.successor_mirror),
                    _assignments(args.successor_approval, True), _assignments(args.successor_proof, True),
                    _assignments(args.successor_issued, True), _assignments(args.successor_consumed, True),
                    _assignments(args.successor_final, True), _assignments(args.successor_result, True),
                    _assignments(args.successor_index))
                result["closure"] = result["successor"].pop("closure")
                result["journal"] = result["closure"].pop("history")
                if args.closure_digest and args.closure_digest != result["closure"]["closure_digest"]:
                    raise ValueError("successor_closure_mismatch")
            else:
                if "closure" in result and args.closure_digest != result["closure"]["closure_digest"]:
                    raise ValueError("successor_closure_mismatch")
                result["successor"] = review.review_successor_structure(
                    args.closure_digest, safe_read(args.successor), _assignments(args.successor_mirror))
        elif args.closure_digest or args.successor_mirror:
            raise ValueError("successor_required")
        elif args.successor_verified:
            raise ValueError("successor_required")
        if args.recovery_observations:
            if __package__ in (None, ""):
                from storage.recovery_review import compare
            else:
                from .recovery_review import compare
            result["recovery_comparison"] = compare(history, args.recovery_baseline_approval,
                                                    review.decode_json(safe_read(args.recovery_observations)))
            result["journal"] = result["recovery_comparison"].pop("history")
        if args.observe:
            result["endpoints"] = observe_manifest(manifest, args.file_byte_limit)
        elif args.file_byte_limit is not None:
            raise ValueError("observe_required")
        code = 0
    except Exception:
        result = {"schema": 1, "status": "blocked", "reason": "invalid_or_unavailable_evidence",
                  "canExecute": False, "authorization": "none"}
        code = 2
    print(json.dumps(result, ensure_ascii=True, separators=(",", ":")))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
