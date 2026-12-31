"""Synthetic strict tests for the original 1.4 archive evidence format."""
import copy
import hashlib
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from AI.tools.storage import formal_gojson as gj, history_v14_review as subject
from test_history_exit_review import archived_history, decision


def fixture():
    old = archived_history()
    manifest = old["manifest"]
    manifest["toolVersion"] = "1.4.0"
    approval = next(iter(old["approvals"].values()))
    approval["schemaVersion"] = 1
    approval.pop("issuerStateDigest")
    approval["manifestDigest"] = gj.digest(manifest, gj.MANIFEST)
    approval["baselineDigest"] = gj.digest(None, ("list", gj.FILE))
    approval["sidecar"] = r"F:\archive\.workspace-archive-b"
    approval["snapshotMode"] = "manifest-files"
    approval["destinationSnapshot"] = copy.deepcopy(approval["destinationSnapshot"])
    approval["destinationSnapshot"]["root"] = manifest["destinationRoot"]
    for key, record in (("sourceSnapshot", approval["entries"][0]["source"]),
                        ("destinationSnapshot", approval["entries"][0]["destination"])):
        snapshot = approval[key]
        snapshot["files"], snapshot["bytes"] = [record], record["bytes"]
        snapshot["digest"] = gj.digest({"Root": snapshot["root"], "Files": snapshot["files"]}, gj.SNAPSHOT_DIGEST)
    aid = approval["approvalDigest"] = gj.approval_digest(approval)
    planned = approval["entries"][0]
    after = {"entry": manifest["entries"][0], "state": "archived",
             "source": {"path": "dir/a.txt", "kind": "missing", "bytes": 0},
             "destination": {"path": "saved/a.txt", "kind": "file", "bytes": 3,
                             "sha256": "a" * 64, "identity": "windows-volume-00000011:000000000000002a"}}
    intent = {"time": "2026-01-01T00:01:00Z", "approval": aid, "operation": "archive",
              "phase": "intent", "result": planned}
    result = {"time": "2026-01-01T00:01:01Z", "approval": aid, "operation": "archive",
              "phase": "result", "result": after}
    journal = gj.encode(intent, subject._JOURNAL) + b"\n" + gj.encode(result, subject._JOURNAL) + b"\n"
    final = copy.deepcopy(approval)
    final.update(entries=[after], counts={"archived": 1}, canExecute=False)
    for key, root, record in (("sourceSnapshot", manifest["sourceRoot"], after["source"]),
                              ("destinationSnapshot", manifest["destinationRoot"], after["destination"])):
        snapshot = {"root": root, "files": [record], "bytes": record["bytes"], "excludedFiles": 0,
                    "excludedBytes": 0, "deniedCount": 0, "reparseCount": 0}
        snapshot["digest"] = gj.digest({"Root": root, "Files": snapshot["files"]}, gj.SNAPSHOT_DIGEST)
        final[key] = snapshot
    target = decision()["targets"][0]
    target["path"] = r"f:\archive\saved\a.txt"
    return dict(manifest=manifest, saved_manifest=copy.deepcopy(manifest), original=b"a,b\n",
                restore_map=copy.deepcopy(manifest["entries"]), approval=approval,
                issued=copy.deepcopy(approval), consumed=copy.deepcopy(approval), journal=journal,
                mirror=journal, final=final, final_mirror=copy.deepcopy(final), target=target)


class V14HistoryTest(unittest.TestCase):
    def test_complete_pair_is_evidence_not_authority(self):
        result = subject.review(**fixture())
        self.assertEqual(result["entry_index"], 0)
        self.assertFalse(result["canExecute"])

    def test_unpaired_mirror_changed_or_wrong_target_is_rejected(self):
        value = fixture(); value["journal"] = value["journal"].splitlines(keepends=True)[0]
        with self.assertRaises(ValueError): subject.review(**value)
        value = fixture(); value["mirror"] += b"{}\n"
        with self.assertRaises(ValueError): subject.review(**value)
        value = fixture(); value["target"]["file_id"] = 99
        with self.assertRaisesRegex(ValueError, "legacy_target_identity_mismatch"): subject.review(**value)

    def test_consumption_final_and_restore_map_drift_are_rejected(self):
        value = fixture(); value["consumed"]["batchId"] = "other"
        with self.assertRaises(ValueError): subject.review(**value)
        value = fixture(); value["final"]["conflictCount"] = 1
        with self.assertRaises(ValueError): subject.review(**value)
        value = fixture(); value["restore_map"][0]["bytes"] = 4
        with self.assertRaises(ValueError): subject.review(**value)

    def test_malformed_journal_cannot_substitute_another_source(self):
        value = fixture()
        bad = value["journal"].replace(b"dir/a.txt", b"dir/b.txt")
        value["journal"] = value["mirror"] = bad
        with self.assertRaises(ValueError): subject.review(**value)

    def test_error_and_inconsistent_missing_observations_fail_closed(self):
        self.assertFalse(subject._clean_observation({"path": "x", "kind": "missing", "bytes": 0, "identity": "id"}))
        self.assertFalse(subject._clean_observation({"path": "x", "kind": "missing", "bytes": 1}))
        self.assertFalse(subject._clean_observation({"path": "x", "kind": "file", "bytes": 1, "error": "denied"}))
        value = fixture()
        snapshot = value["final"]["destinationSnapshot"]
        snapshot["files"].append({"path": "extra", "kind": "missing", "bytes": 0, "error": "denied"})
        snapshot["digest"] = gj.digest({"Root": snapshot["root"], "Files": snapshot["files"]}, gj.SNAPSHOT_DIGEST)
        value["final_mirror"] = copy.deepcopy(value["final"])
        with self.assertRaisesRegex(ValueError, "legacy_snapshot_observation_error"):
            subject.review(**value)


if __name__ == "__main__":
    unittest.main()
