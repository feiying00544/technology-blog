"""Compare supplied non-successor history and observations without authority.

Inputs are caller-supplied. This module does not open files or establish the
completeness, provenance, freshness or trust of any control or observation.
"""
import ntpath

from . import formal_gojson as gojson
from . import formal_review as review


def compare(history, baseline_approval, sample):
    checked, evidence = review._verified_history_projection(**history)
    review._require(checked["status"] == "matching_integrity_evidence", "interrupted_history")
    for line in history["journal"].splitlines():
        record = review.decode_json(line)
        review._require(record["phase"] != "result" or record["result"]["state"] not in ("conflict", "unknown"),
                        "uncertain_history")
    manifest = history["manifest"]
    review._require(manifest["batchMode"] == "archive", "reconcile_only")
    review._require(all(not item.get("recoveryDigest") for item in history["approvals"].values()), "successor_history_unsupported")
    roots = (manifest["sourceRoot"], manifest["destinationRoot"])
    review._require(all(root.get("fileId") for root in roots)
                    and roots[0]["volumeId"] == roots[1]["volumeId"], "unbound_roots")
    approval = history["approvals"].get(baseline_approval)
    review._require(isinstance(approval, dict) and approval.get("snapshotMode") == "manifest-files"
                    and not approval.get("snapshotScope"), "unsupported_baseline_approval")
    review._require(isinstance(sample, dict) and set(sample) == {"sourceRoot", "destinationRoot", "entries", "retainedBaseline"},
                    "invalid_sample")
    for name, expected in zip(("sourceRoot", "destinationRoot"), roots):
        review._require(gojson.encode(sample[name], gojson.ROOT) == gojson.encode(expected, gojson.ROOT), "sample_root_mismatch")
    baseline = approval["retainedBaseline"]
    current = sample["retainedBaseline"]
    review._require(isinstance(baseline, list) and isinstance(current, list)
                    and gojson.digest(baseline, ("list", gojson.FILE)) == approval["baselineDigest"]
                    and gojson.encode(current, ("list", gojson.FILE)) == gojson.encode(baseline, ("list", gojson.FILE)),
                    "baseline_mismatch")
    keepers = {review._key(review.relative(path)) for path in manifest.get("retainedPaths", [])}
    keepers.update(review._key(review.relative(entry["identicalRetainedPath"])) for entry in manifest["entries"]
                   if entry.get("identicalRetainedPath"))
    actual = {}
    for record in current:
        key = review._key(review.relative(record["path"]))
        review._require(key not in actual and record["kind"] in ("file", "directory")
                        and bool(record.get("identity")) and record["bytes"] >= 0 and not record.get("error")
                        and (record["kind"] != "file" or bool(review._SHA.fullmatch(record.get("sha256", "")))),
                        "invalid_baseline_record")
        actual[key] = record
    review._require(set(actual) == keepers, "baseline_coverage_mismatch")
    observations = sample["entries"]
    review._require(isinstance(observations, list) and len(observations) == len(manifest["entries"]), "incomplete_sample")
    matching, pending = [], 0
    for entry, obs in zip(manifest["entries"], observations):
        review._require(isinstance(obs, dict) and set(obs) == {"source", "destination"}, "invalid_sample_entry")
        source, destination = obs["source"], obs["destination"]
        for record, path in ((source, entry["sourceRelativePath"]), (destination, entry["destinationRelativePath"])):
            gojson.encode(record, gojson.FILE)
            review._require(record["path"] == review.relative(path) and not record.get("error") and record["bytes"] >= 0
                            and (record["kind"] != "missing" or record["bytes"] == 0), "sample_path_mismatch")
        keeper = entry.get("identicalRetainedPath")
        if keeper:
            review._require(review._matches(actual[review._key(review.relative(keeper))], entry), "keeper_mismatch")
        key = review._key(entry["sourceRelativePath"])
        proof = evidence.get(key)
        if review._matches(source, entry) and source.get("identity") and destination["kind"] == "missing":
            review._require(proof is None, "pending_with_archive_evidence")
            pending += 1
        elif source["kind"] == "missing" and review._matches(destination, entry):
            review._require(isinstance(proof, dict) and proof.get("identity")
                            and all(proof.get(field) == destination.get(field) for field in ("identity", "bytes", "sha256")),
                            "archive_evidence_mismatch")
            matching.append({"from": ntpath.join(roots[1]["canonicalPath"], review.relative(entry["destinationRelativePath"]).replace("/", "\\")),
                             "to": ntpath.join(roots[0]["canonicalPath"], review.relative(entry["sourceRelativePath"]).replace("/", "\\")),
                             "identity": destination["identity"], "bytes": destination["bytes"], "sha256": destination["sha256"]})
        else:
            raise ValueError("endpoint_conflict")
    return {"status": "supplied_evidence_comparison_only", "matching_mappings": matching, "pending_count": pending, "history": checked,
            "observations": "caller_supplied_unverified_non_atomic", "baseline_approval": baseline_approval,
            "control_inventory_complete": False, "control_acl_validated": False, "active_root_verified": False,
            "retained_directory_contents_verified": False,
            "forgery_resistant": False, "authorization": "none", "canExecute": False}
