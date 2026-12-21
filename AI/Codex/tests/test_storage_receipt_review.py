"""Pure-memory checks for historical receipt consistency."""
import copy
import importlib.util
import json
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location("receipt_review", Path(__file__).parents[1] / "tools" / "storage_receipt_review.py")
r = importlib.util.module_from_spec(spec)
spec.loader.exec_module(r)


def wire(events):
    return ("\n".join(json.dumps(x) for x in events) + "\n").encode()


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.rows = [("a.txt", r.key(r"F:\archive\a.txt"), "A", 4, 7)]
        self.h = "a" * 64
        self.intent = {"event": "intent", "seq": 1, "batch": "A", "bytes": 4, "mtime_ns": 7, "sha256": "b" * 64, "file_id": 5, "volume_id": 6}
        self.events = [{"event": "start", "tag": "t", "manifest_sha256": self.h}, self.intent, {"event": "moved", "seq": 1, "batch": "A", "acl": "inherited_verified"}, {"event": "complete", "totals": {"A moved": 1}}]

    def sequence(self, events):
        logs = {"receipt.jsonl": wire(events)}
        v = {"tag": "t", "manifest_sha256": self.h, "receipts_sha256": {k: r.digest(v) for k, v in logs.items()}, "failures": [], "members": 1, "batches": {"A": {"verified": 1, "verified_bytes": 4}}}
        return r.run32(self.rows, logs, v, self.h)

    def test_sequence_and_failures(self):
        self.assertEqual(self.sequence(self.events), 1)
        for events in (self.events[:-2] + [self.events[-1]], self.events[:2] + self.events[1:], self.events[:-1], self.events[:2] + [{"event": "skip", "seq": 1}] + self.events[-1:]):
            with self.subTest(events=events), self.assertRaises(ValueError): self.sequence(events)
        events = copy.deepcopy(self.events); events[2]["seq"] = True
        with self.assertRaises(ValueError): self.sequence(events)
        events = copy.deepcopy(self.events); events[1]["mtime_ns"] = 8
        with self.assertRaises(ValueError): self.sequence(events)

    def test_repair_must_match(self):
        prior = [{"event": "start", "tag": "t", "manifest_sha256": self.h}, self.intent, {"event": "FATAL_RENAME_OR_POST_RENAME", "seq": 1, "batch": "A"}, {"event": "STOPPED"}]
        repair = [{"event": "start", "seq": 1, "manifest_sha256": self.h, "bad": r"F:\archive\bad", "destination": r"F:\archive\a.txt"}, {"event": "acl_intent", "sha256": "b" * 64, "file_id": 5}, {"event": "acl_verified"}, {"event": "rename_intent", "from": r"F:\archive\bad", "to": r"F:\archive\a.txt", "sha256": "b" * 64}, {"event": "renamed"}, {"event": "verified", "sha256": "b" * 64, "file_id": 5, "acl": "inherited_verified"}]
        logs = {"prior": wire(prior), "repair": wire(repair)}
        final = [{"event": "start", "tag": "t", "manifest_sha256": self.h, "resumed_verified_sequences": [1], "resume_receipts": {k: r.digest(v) for k, v in logs.items()}}, {"event": "complete", "totals": {}}]
        logs["final"] = wire(final)
        v = {"tag": "t", "manifest_sha256": self.h, "receipts_sha256": {k: r.digest(v) for k, v in logs.items()}, "failures": [], "members": 1, "batches": {"A": {"verified": 1, "verified_bytes": 4}}}
        self.assertEqual(r.run32(self.rows, logs, v, self.h), 1)
        repair[-1]["file_id"] = 99; logs["repair"] = wire(repair); v["receipts_sha256"]["repair"] = r.digest(logs["repair"])
        with self.assertRaises(ValueError): r.run32(self.rows, logs, v, self.h)

    def test_chunk_and_failures(self):
        src, dst = r"F:\source\a.txt", r"F:\archive\a.txt"
        item = {"source": src, "destination": dst, "batch": "A", "bytes": 4, "mtime_ns": 7}
        result = {"status": "verified", "source": src, "destination": dst, "restore_from": dst, "restore_to": src, "bytes": 4, "mtime_ns": 7, "acl": "inherited_verified", "file_id": 5, "device_id": 6}
        events = [{"event": "start", "manifest_sha256": self.h, "skip_count": 0}, {"event": "intent", "sequence": 0, "items": [item]}, {"event": "results", "sequence": 0, "items": [result]}, {"event": "complete", "totals": {"A": {"moved_files": 1, "moved_bytes": 4, "skipped_files": 0}}}]
        self.assertEqual(r.run34(self.rows, events, self.h, r"F:\source"), 1)
        for change in ("status", "destination", "bytes"):
            bad = copy.deepcopy(events); bad[2]["items"][0][change] = "bad"
            with self.subTest(change=change), self.assertRaises(ValueError): r.run34(self.rows, bad, self.h, r"F:\source")
        with self.assertRaises(ValueError): r.run34(self.rows, events[:2] + events[-1:], self.h, r"F:\source")
        with self.assertRaises(ValueError): r.run34(self.rows, events[:3] + events[1:], self.h, r"F:\source")

    def test_malformed_and_duplicates(self):
        with self.assertRaises(ValueError): r.records(b'{"event":"x","event":"y"}\n', 'x')
        with self.assertRaises(ValueError): r.records(b'{broken', 'x')
        raw = b'batch,relative_path,destination,bytes,mtime_ns\nA,a,F:/d/a,1,2\nA,a,F:/d/b,1,2\n'
        with self.assertRaises(ValueError): r.read_members(raw, 'x')
        raw = b'batch,relative_path,destination,bytes,mtime_ns\nA,a,F:/d/a,1,2\nA,b,F:/d/a,1,2\n'
        with self.assertRaises(ValueError): r.read_members(raw, 'x')


if __name__ == "__main__": unittest.main()
