"""Synthetic, memory-only history exit boundary checks."""
import copy
import ctypes
import hashlib
import io
import json
import stat
import sys
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from AI.tools.storage import history_exit_review as review
from AI.tools.storage import formal_gojson as gojson
from AI.tools.storage.history_index import ConflictIndex
from test_formal_review import fixture


def decision():
    return {"version": 1, "targets": [{"path": r"f:\archive\target.exe",
        "volume": 17, "file_id": 42, "size": 3, "sha256": "a" * 64,
        "loss": "Original historical binary is lost", "legacy_refs": [],
        "history_refs": []}]}


def raw(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True,
        separators=(",", ":"), allow_nan=False).encode("ascii")


def pin(value):
    return hashlib.sha256(raw(value)).hexdigest()


def archived_history():
    manifest = fixture()
    manifest["toolVersion"] = "1.7.1"
    manifest["sourceManifest"].update(importedAt="2026-01-01T00:00:00Z", inputPath="F:\\source.csv")
    entry = manifest["entries"][0]
    identity = "windows-volume-00000011:000000000000002a"
    source = {"path": "dir/a.txt", "kind": "file", "bytes": 3, "sha256": "a" * 64, "identity": identity}
    source_missing = {"path": "dir/a.txt", "kind": "missing", "bytes": 0}
    dest_missing = {"path": "saved/a.txt", "kind": "missing", "bytes": 0}
    destination = {"path": "saved/a.txt", "kind": "file", "bytes": 3, "sha256": "a" * 64, "identity": identity}
    prior = {"entry": entry, "state": "pending", "source": source, "destination": dest_missing}
    after = {"entry": entry, "state": "archived", "source": source_missing, "destination": destination}
    snapshot = {"root": manifest["sourceRoot"], "digest": "", "files": None, "bytes": 0,
                "excludedFiles": 0, "excludedBytes": 0, "deniedCount": 0, "reparseCount": 0}
    receipt = {"schemaVersion": 2, "profileId": "p", "batchId": "b", "operation": "archive",
               "manifestDigest": gojson.digest(manifest, gojson.MANIFEST),
               "issuerStateDigest": gojson.digest("f:\\state", "str"), "approvalDigest": "",
               "createdAt": "2026-01-01T00:00:00Z", "expiresAt": "2026-01-01T00:15:00Z",
               "entries": [prior], "counts": {"pending": 1}, "conflictCount": 0, "totalBytes": 3,
               "canExecute": True, "sourceSnapshot": snapshot, "destinationSnapshot": snapshot,
               "retainedBaseline": None, "baselineDigest": "a" * 64}
    aid = receipt["approvalDigest"] = gojson.approval_digest(receipt)
    proof = {"schemaVersion": 1, "approvalDigest": aid, "issuerStateDigest": receipt["issuerStateDigest"],
             "manifestDigest": receipt["manifestDigest"], "operation": "archive",
             "receiptDigest": gojson.digest(receipt, gojson.RECEIPT)}
    intent = {"schemaVersion": 2, "time": "2026-01-01T00:01:00Z", "approval": aid,
              "operation": "archive", "phase": "intent", "result": prior}
    done = {**intent, "time": "2026-01-01T00:01:01Z", "phase": "result", "result": after}
    line = gojson.encode(done, gojson.JOURNAL)
    journal = gojson.encode(intent, gojson.JOURNAL) + b"\n" + line + b"\n"
    success = {"schemaVersion": 2, "index": 0, "operation": "archive", "identity": identity,
               "bytes": 3, "sha256": "a" * 64, "resultDigest": hashlib.sha256(line).hexdigest()}
    return dict(manifest=manifest, saved_manifest=copy.deepcopy(manifest), original=b"a,b\n",
                restore_map=copy.deepcopy(manifest["entries"]), journal=journal, mirrors={aid: journal},
                approvals={aid: receipt}, proofs={aid: proof}, indexes={aid: raw(success) + b"\n"},
                state_root="F:\\state", issued={aid: receipt}, consumed={aid: receipt})


class Guard:
    def __init__(self):
        self.opened = True
        self.selection = type("Selection", (), {"index": review._EMPTY})()
        self.state = r"f:\state"
        self.checks = 0

    def check(self):
        self.checks += 1


class Registry:
    instances = []

    def __init__(self, _state, index):
        self.index, self.checks, self.closed = index, 0, False
        self.instances.append(self)

    def check(self):
        self.checks += 1

    def close(self):
        self.closed = True


class API:
    instances = []

    def __init__(self):
        self.closed = []
        self.info = (17, 42, 3, 32, 12, 13, "f" * 64)
        self.instances.append(self)

    def open_index_readonly(self, path):
        return path

    def inspect(self, _handle, *, directory):
        assert not directory
        return self.info

    def close(self, handle):
        self.closed.append(handle)


@contextmanager
def directory(_path):
    yield


class HistoryExitReviewTest(unittest.TestCase):
    def setUp(self):
        self.guard, self.index = Guard(), ConflictIndex()
        for item in (patch.object(review.history_guard, "_Guard", Guard),
                     patch.object(review, "HistoryRegistryGuard", Registry),
                     patch.object(review, "WindowsHandles", API),
                     patch.object(review, "pinned_directory_chain", directory),
                     patch.object(review, "_historical_index", lambda _: self.index),
                     patch.object(review, "_hash_handle", return_value="a" * 64)):
            item.start()
            self.addCleanup(item.stop)

    def test_pin_binds_entire_decision(self):
        original = decision()
        changed = copy.deepcopy(original)
        changed["targets"][0]["loss"] = "changed"
        with self.assertRaisesRegex(ValueError, "retirement_decision_pin_mismatch"):
            review._decision(raw(changed), pin(original))

    def test_duplicate_identity_or_path_is_rejected(self):
        value = decision()
        value["targets"].append(copy.deepcopy(value["targets"][0]))
        with self.assertRaises(ValueError):
            review._decision(raw(value), pin(value))
        value["targets"][1]["path"] = r"f:\archive\other.exe"
        with self.assertRaises(ValueError):
            review._decision(raw(value), pin(value))

    def test_invalid_pin_or_target_type_is_rejected(self):
        value = decision()
        with self.assertRaises(ValueError):
            review._decision(raw(value), "not-a-pin")
        value["targets"][0]["file_id"] = True
        with self.assertRaises(ValueError):
            review._decision(raw(value), pin(value))

    def test_canonical_bytes_and_unknown_fields_fail(self):
        value = decision()
        encoded = raw(value) + b"\n"
        with self.assertRaisesRegex(ValueError, "noncanonical_retirement_decision"):
            review._decision(encoded, hashlib.sha256(encoded).hexdigest())
        value["targets"][0]["unexpected"] = True
        with self.assertRaises(ValueError):
            review._decision(raw(value), pin(value))

    def test_target_released_before_yield_but_registry_held(self):
        value = decision()
        with review.hold_no_history_references(self.guard, raw(value), pin(value)) as result:
            self.assertFalse(result["canExecute"])
            self.assertTrue(result["requires_target_recheck"])
            self.assertIn(("windows-volume-00000011", r"f:\archive\target.exe"), Registry.instances[-1].index.paths)
            self.assertFalse(Registry.instances[-1].closed)
            self.assertEqual(API.instances[-1].closed, [r"f:\archive\target.exe"])
        self.assertTrue(Registry.instances[-1].closed)
        self.assertGreaterEqual(self.guard.checks, 3)
        self.assertGreaterEqual(Registry.instances[-1].checks, 2)

    def test_historical_conflicts_remain_blocked(self):
        self.index.add_keeper(r"f:\archive")
        value = decision()
        with self.assertRaisesRegex(ValueError, "history_reference_closure_unavailable"):
            with review.hold_no_history_references(self.guard, raw(value), pin(value)):
                self.fail("history conflict was admitted")
        self.assertTrue(Registry.instances[-1].closed)

    def test_changed_identity_fails_and_releases(self):
        value = decision()
        value["targets"][0]["file_id"] = 43
        with self.assertRaisesRegex(ValueError, "exit_target_changed"):
            with review.hold_no_history_references(self.guard, raw(value), pin(value)):
                self.fail("changed target was admitted")
        self.assertEqual(API.instances[-1].closed, [r"f:\archive\target.exe"])

    def test_caller_error_releases_registry(self):
        value = decision()
        with self.assertRaisesRegex(RuntimeError, "caller"):
            with review.hold_no_history_references(self.guard, raw(value), pin(value)):
                raise RuntimeError("caller")
        self.assertTrue(Registry.instances[-1].closed)

    def test_archived_reference_requires_complete_matching_evidence(self):
        history = archived_history()
        target = decision()["targets"][0]
        target["path"] = r"f:\archive\saved\a.txt"
        result = review.review_archived_history_reference(history, target)
        self.assertEqual(result["entry_index"], 0)
        self.assertEqual(result["source_path"], r"f:\source\dir\a.txt")
        self.assertFalse(result["canExecute"])
        changed = dict(target, file_id=43)
        with self.assertRaisesRegex(ValueError, "history_archived_identity_mismatch"):
            review.review_archived_history_reference(history, changed)
        history["consumed"].clear()
        with self.assertRaises(ValueError):
            review.review_archived_history_reference(history, target)

    def test_archived_reference_rejects_incomplete_journal_or_wrong_path(self):
        history = archived_history()
        target = decision()["targets"][0]
        target["path"] = r"f:\archive\saved\a.txt"
        with self.assertRaisesRegex(ValueError, "history_target_mapping_mismatch"):
            review.review_archived_history_reference(history, dict(target, path=r"f:\archive\other.txt"))
        first = history["journal"].splitlines(keepends=True)[0]
        history["journal"] = first
        aid = next(iter(history["mirrors"]))
        history["mirrors"][aid] = first
        history["indexes"] = {}
        with self.assertRaisesRegex(ValueError, "history_transaction_not_closed"):
            review.review_archived_history_reference(history, target)

    def test_control_inventory_binds_names_sizes_hashes_and_canonical_bytes(self):
        inventory = {"version": 1, "directories": [r"f:\control"],
                     "files": [{"path": r"f:\control\journal", "size": 3, "sha256": "a" * 64}]}
        data = raw(inventory)
        self.assertEqual(review._control_inventory(data, hashlib.sha256(data).hexdigest()), inventory)
        inventory["files"][0]["path"] = r"f:\other\journal"
        data = raw(inventory)
        with self.assertRaisesRegex(ValueError, "invalid_control_inventory"):
            review._control_inventory(data, hashlib.sha256(data).hexdigest())
        with self.assertRaisesRegex(ValueError, "control_inventory_pin_mismatch"):
            review._control_inventory(data, "0" * 64)

    def test_control_inventory_holds_and_releases_all_handles(self):
        root, path = r"f:\control", r"f:\control\journal"
        inventory = {"version": 1, "directories": [root],
                     "files": [{"path": path, "size": 0, "sha256": hashlib.sha256(b"").hexdigest()}]}
        data = raw(inventory)
        class Handles:
            def __init__(self):
                self.k, self.closed = self, []
            def open(self, path, **_kwargs): return path
            def open_index_readonly(self, path): return path
            def close(self, handle): self.closed.append(handle)
            def inspect(self, _handle, *, directory): return (17, 42, 0, 32, 12, 13, "f" * 64)
            def ReadFile(self, _handle, _buffer, _size, count, _overlapped):
                ctypes.cast(count, ctypes.POINTER(ctypes.c_ulong)).contents.value = 0
                return True
        class Entry:
            path = r"f:\control\journal"
            def stat(self, *, follow_symlinks):
                return type("Info", (), {"st_mode": stat.S_IFREG, "st_file_attributes": 0})()
            def is_symlink(self): return False
        @contextmanager
        def scan(_directory):
            yield iter([Entry()])
        handles = Handles()
        with patch.object(review, "WindowsHandles", return_value=handles), patch.object(review.os, "scandir", scan):
            with review.hold_control_inventory(data, hashlib.sha256(data).hexdigest()) as content:
                self.assertEqual(content, {path: b""})
                self.assertEqual(handles.closed, [])
            self.assertEqual(set(handles.closed), {root, path})

    def test_collect_references_preserves_manifest_provenance(self):
        manifest = fixture()
        target = decision()["targets"][0]
        target["path"] = r"f:\archive\saved\a.txt"
        path = r"f:\history\manifest.json"
        self.guard.history = self.index
        self.guard.paths = frozenset([path])
        self.guard.document = {"protectedAliases": [], "relocationMappings": [(path, path, "b" * 64)]}
        self.index.add_mapping(r"f:\source\dir\a.txt", target["path"])
        with patch("builtins.open", return_value=io.BytesIO(raw(manifest))):
            found = review.collect_history_references(self.guard, [target])
        self.assertEqual(len(found[target["path"]]), 1)
        self.assertEqual(found[target["path"]][0]["manifest_path"], path)
        self.assertEqual(found[target["path"]][0]["entry_index"], 0)
        self.guard.document["protectedAliases"] = [(r"f:\archive", r"f:\elsewhere")]
        with self.assertRaisesRegex(ValueError, "history_alias_protected"):
            review.collect_history_references(self.guard, [target])

    def test_reviewed_history_demands_every_exact_reference_and_releases(self):
        value = decision()
        target = value["targets"][0]
        reference = {"domain": "go-tool-archive-history-v1", "manifest_path": r"f:\history\manifest.json",
            "manifest_sha256": "b" * 64, "profile_id": "p", "batch_id": "b", "entry_index": 0,
            "role": "destination", "source_path": r"f:\source\target.exe", "destination_path": target["path"],
            "size": target["size"], "sha256": target["sha256"], "evidence_sha256": "c" * 64}
        base = {k: v for k, v in reference.items() if k != "evidence_sha256"}
        @contextmanager
        def controls(_raw, _digest):
            yield {}
        with patch.object(review, "collect_history_references", return_value={target["path"]: [base]}), \
             patch.object(review, "hold_control_inventory", controls), \
             patch.object(review, "review_control_bound_history", return_value=reference):
            with self.assertRaisesRegex(ValueError, "history_reference_mismatch"):
                with review.hold_reviewed_history_references(self.guard, raw(value), pin(value), {}):
                    self.fail("missing reference was admitted")
            target["history_refs"] = [reference]
            with review.hold_reviewed_history_references(self.guard, raw(value), pin(value), {"c" * 64: b"inventory"}) as result:
                self.assertFalse(result["canExecute"])
                self.assertEqual(API.instances[-1].closed, [target["path"]])
                self.assertFalse(Registry.instances[-1].closed)
            self.assertTrue(Registry.instances[-1].closed)
            target["history_refs"] = [dict(reference, entry_index=False)]
            with self.assertRaisesRegex(ValueError, "history_reference_mismatch"):
                with review.hold_reviewed_history_references(self.guard, raw(value), pin(value), {"c" * 64: b"inventory"}):
                    self.fail("boolean index was admitted")

    def test_history_postverify_returns_verified_refs_without_opening_target(self):
        value = decision(); target = value["targets"][0]
        reference = {"domain": "go-tool-archive-history-v1", "manifest_path": r"f:\history\manifest.json",
            "manifest_sha256": "b" * 64, "profile_id": "p", "batch_id": "b", "entry_index": 0,
            "role": "destination", "source_path": r"f:\source\target.exe", "destination_path": target["path"],
            "size": target["size"], "sha256": target["sha256"], "evidence_sha256": "c" * 64}
        base = {k: v for k, v in reference.items() if k != "evidence_sha256"}
        target["history_refs"] = [reference]
        @contextmanager
        def controls(_raw, _digest): yield {}
        before = len(API.instances)
        with patch.object(review, "collect_history_references", return_value={target["path"]: [base]}), \
             patch.object(review, "hold_control_inventory", controls), \
             patch.object(review, "review_control_bound_history", return_value=reference):
            with review.hold_reviewed_history_postverify(self.guard, raw(value), pin(value), {"c" * 64: b"inventory"}) as lease:
                self.assertEqual(lease["verified_history_refs"], [reference])
                self.assertFalse(lease["targets_observed"])
                self.assertFalse(lease["canExecute"])
                lease.recheck()
                self.assertEqual(len(API.instances), before)
            with self.assertRaisesRegex(ValueError, "history_review_not_held"):
                lease.recheck()


if __name__ == "__main__":
    unittest.main()
