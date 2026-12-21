"""Review explicitly supplied historical receipts without accessing recorded endpoints."""
import argparse
import collections
import csv
import gzip
import hashlib
import io
import json
import ntpath
import os
import re
import stat
import sys
from pathlib import Path


class ReviewError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise ReviewError(message)


MAX_INPUT = 512 * 1024 * 1024
MAX_EXPANDED = 512 * 1024 * 1024


def identity(st):
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns)


def safe_read(path):
    path = Path(os.path.abspath(path))
    require(not str(path).startswith(("\\\\", "//")), "network input rejected")
    if os.name == "nt":
        import ctypes
        drive = path.drive
        require(len(drive) == 2 and ctypes.windll.kernel32.GetDriveTypeW(drive + "\\") in (2, 3, 5, 6), "nonlocal input")
    for part in (path, *path.parents):
        st = part.lstat()
        require(not stat.S_ISLNK(st.st_mode) and not getattr(st, "st_file_attributes", 0) & 0x400, "linked input")
    before = path.lstat()
    require(stat.S_ISREG(before.st_mode) and before.st_nlink == 1 and before.st_size <= MAX_INPUT, "invalid input file")
    with path.open("rb") as f:
        opened = os.fstat(f.fileno())
        require(identity(before) == identity(opened), "input changed before open")
        data = f.read(MAX_INPUT + 1)
        after = os.fstat(f.fileno())
    require(len(data) == before.st_size and len(data) <= MAX_INPUT and identity(opened) == identity(after) == identity(path.lstat()), "input changed during read")
    return data


def unpack(data, name):
    if not name.lower().endswith(".gz"):
        require(len(data) <= MAX_EXPANDED, "input exceeds budget")
        return data
    with gzip.GzipFile(fileobj=io.BytesIO(data), mode="rb") as f:
        output = f.read(MAX_EXPANDED + 1)
    require(len(output) <= MAX_EXPANDED, "expanded input exceeds budget")
    return output


def digest(data):
    return hashlib.sha256(data).hexdigest()


def key(path):
    require(isinstance(path, str) and path and "\0" not in path, "invalid path")
    return ntpath.normcase(ntpath.normpath(path))


def relative(path):
    require(isinstance(path, str), "invalid relative path")
    p = path.replace("\\", "/")
    require(not p.startswith("/") and all(x not in ("", ".", "..") and ":" not in x for x in p.split("/")), "invalid relative path")
    return p


def read_members(data, name):
    reader = csv.DictReader(io.StringIO(unpack(data, name).decode("utf-8-sig"), newline=""))
    require(reader.fieldnames and len(set(reader.fieldnames)) == len(reader.fieldnames), "invalid member header")
    rows, sources, destinations = [], set(), set()
    for r in reader:
        require(None not in r, "malformed member row")
        rel = relative(r.get("relative_path") or r.get("source_relative_path"))
        dest = key(r["destination"])
        require(key(rel) not in sources and dest not in destinations, "duplicate member mapping")
        sources.add(key(rel)); destinations.add(dest)
        size, mtime = int(r["bytes"]), int(r["mtime_ns"])
        require(size >= 0 and mtime >= 0 and r["batch"], "invalid metadata")
        rows.append((rel, dest, r["batch"], size, mtime))
    require(rows, "empty manifest")
    return rows


def records(data, name):
    lines = unpack(data, name).decode("utf-8").splitlines()
    require(lines, "empty receipt")
    result = []
    for line in lines:
        obj = json.loads(line, object_pairs_hook=unique_object)
        require(isinstance(obj, dict) and isinstance(obj.get("event"), str), "invalid receipt record")
        result.append(obj)
    return result


def unique_object(pairs):
    obj = {}
    for k, v in pairs:
        require(k not in obj, "duplicate JSON field")
        obj[k] = v
    return obj


def run32(rows, logs, verification, manifest_hash):
    require(verification.get("manifest_sha256") == manifest_hash and verification.get("failures") == [], "verification mismatch")
    expected = verification.get("receipts_sha256")
    require(isinstance(expected, dict) and expected == {name: digest(data) for name, data in logs.items()}, "receipt digests mismatch")
    sets = [records(data, name) for name, data in logs.items()]
    repairs = [x for x in sets if x[0].get("event") == "start" and "seq" in x[0]]
    runs = [x for x in sets if x not in repairs]
    require(len(repairs) <= 1 and len(runs) in (1, 2), "unknown receipt chain")
    require(all(x[0].get("event") == "start" and x[0].get("manifest_sha256") == manifest_hash and x[0].get("tag") == verification.get("tag") for x in runs), "start identity mismatch")
    complete = [x for x in runs if x[-1].get("event") == "complete"]
    require(len(complete) == 1, "missing or duplicate completion")
    final = complete[0]; prior = [x for x in runs if x is not final]
    done = {}; pending = {}; fatal = None
    def intent(e):
        seq = e.get("seq")
        require(type(seq) is int and 1 <= seq <= len(rows) and seq not in done and seq not in pending, "invalid or duplicate sequence")
        row = rows[seq - 1]
        require(type(e.get("bytes")) is int and type(e.get("mtime_ns")) is int and (e.get("batch"), e.get("bytes"), e.get("mtime_ns")) == row[2:], "intent metadata mismatch")
        require(re.fullmatch(r"[0-9a-f]{64}", str(e.get("sha256", ""))) is not None and type(e.get("file_id")) is int and type(e.get("volume_id")) is int, "invalid intent identity")
        pending[seq] = e
    if prior:
        require(len(prior) == 1 and len(repairs) == 1 and prior[0][-1].get("event") == "STOPPED", "unclosed interruption")
        for e in prior[0][1:-1]:
            t = e["event"]; seq = e.get("seq")
            require(type(seq) is int, "invalid sequence type")
            if t == "intent": intent(e)
            elif t == "moved":
                require(seq in pending and e.get("batch") == pending[seq]["batch"] and e.get("acl") == "inherited_verified", "invalid moved")
                done[seq] = pending.pop(seq)
            elif t == "FATAL_RENAME_OR_POST_RENAME":
                require(fatal is None and seq in pending and e.get("batch") == pending[seq]["batch"], "invalid fatal")
                fatal = seq
            else: raise ValueError("unknown interrupted event")
        require(fatal is not None and set(pending) == {fatal}, "invalid interrupted state")
        repair = repairs[0]
        require([e["event"] for e in repair] == ["start", "acl_intent", "acl_verified", "rename_intent", "renamed", "verified"], "invalid repair chain")
        a, b, c, v = repair[0], repair[1], repair[3], repair[5]
        incident = pending[fatal]; dest = rows[fatal - 1][1]
        require(a.get("manifest_sha256") == manifest_hash and type(a.get("seq")) is int and a.get("seq") == fatal and key(a.get("destination")) == dest and key(c.get("from")) == key(a.get("bad")) and key(c.get("to")) == dest, "repair mapping mismatch")
        require(b.get("sha256") == c.get("sha256") == v.get("sha256") == incident["sha256"] and b.get("file_id") == v.get("file_id") == incident["file_id"] and v.get("acl") == "inherited_verified", "repair identity mismatch")
        done[fatal] = pending.pop(fatal)
        resumed = final[0].get("resumed_verified_sequences")
        require(isinstance(resumed, list) and all(type(x) is int for x in resumed) and len(resumed) == len(set(resumed)) and set(resumed) == set(done), "resume mismatch")
        chain = final[0].get("resume_receipts")
        require(isinstance(chain, dict) and len(chain) == len(logs) - 1 and all(name in logs and digest(logs[name]) == h for name, h in chain.items()) and all(records(logs[name], name)[-1].get("event") != "complete" for name in chain), "resume digest mismatch")
    else:
        require(not repairs and final[0].get("resumed_verified_sequences", []) == [] and final[0].get("resume_receipts", {}) == {}, "unexpected resume")
    totals = collections.Counter()
    for e in final[1:-1]:
        t, seq = e["event"], e.get("seq")
        require(type(seq) is int, "invalid sequence type")
        if t == "intent": intent(e)
        elif t == "moved":
            require(seq in pending and e.get("batch") == pending[seq]["batch"] and e.get("acl") == "inherited_verified", "invalid moved")
            done[seq] = pending.pop(seq); totals[e["batch"] + " moved"] += 1
        else: raise ValueError("failed or unknown event")
    require(all(type(v) is int for v in final[-1].get("totals", {}).values()) and not pending and len(done) == len(rows) and dict(totals) == final[-1].get("totals"), "incomplete or inconsistent receipt")
    batches = collections.defaultdict(lambda: [0, 0])
    for seq in done:
        row = rows[seq - 1]; batches[row[2]][0] += 1; batches[row[2]][1] += row[3]
    actual = {k: {"verified": v[0], "verified_bytes": v[1]} for k, v in batches.items()}
    require(type(verification.get("members")) is int and all(type(x.get("verified")) is int and type(x.get("verified_bytes")) is int for x in verification.get("batches", {}).values()) and verification.get("members") == len(rows) and verification.get("batches") == actual, "verification totals mismatch")
    return len(done)


def run34(rows, log, manifest_hash, root):
    require(log[0].get("event") == "start" and log[0].get("manifest_sha256") == manifest_hash and type(log[0].get("skip_count")) is int and log[0].get("skip_count") == 0 and log[-1].get("event") == "complete", "invalid boundaries")
    require(ntpath.isabs(root), "source root must be absolute")
    members = {key(ntpath.join(root, rel.replace("/", "\\"))): (dest, batch, size, mt) for rel, dest, batch, size, mt in rows}
    require(len(members) == len(rows), "duplicate source mapping")
    done = set(); totals = collections.defaultdict(lambda: [0, 0]); seq = 0
    body = log[1:-1]
    require(len(body) % 2 == 0, "unclosed chunk")
    for i in range(0, len(body), 2):
        a, b = body[i:i+2]
        require(a.get("event") == "intent" and b.get("event") == "results" and type(a.get("sequence")) is int and type(b.get("sequence")) is int and a.get("sequence") == b.get("sequence") == seq, "invalid chunk sequence")
        x, y = a.get("items"), b.get("items")
        require(isinstance(x, list) and isinstance(y, list) and 0 < len(x) <= 128 and len(x) == len(y), "invalid chunk size")
        for item, result in zip(x, y):
            src = key(item.get("source")); dest = key(item.get("destination"))
            require(type(item.get("bytes")) is int and type(item.get("mtime_ns")) is int and src in members and src not in done and (dest, item.get("batch"), item.get("bytes"), item.get("mtime_ns")) == members[src], "intent mapping mismatch")
            require(result.get("status") == "verified" and key(result.get("source")) == src and key(result.get("destination")) == dest and key(result.get("restore_from")) == dest and key(result.get("restore_to")) == src and type(result.get("bytes")) is int and type(result.get("mtime_ns")) is int and result.get("bytes") == item["bytes"] and result.get("mtime_ns") == item["mtime_ns"] and result.get("acl") == "inherited_verified" and type(result.get("file_id")) is int and type(result.get("device_id")) is int, "failed or mismatched result")
            done.add(src); totals[item["batch"]][0] += 1; totals[item["batch"]][1] += item["bytes"]
        seq += 1
    expected = {k: {"moved_files": v[0], "moved_bytes": v[1], "skipped_files": 0} for k, v in totals.items()}
    require(all(type(v.get(k)) is int for v in log[-1].get("totals", {}).values() for k in ("moved_files", "moved_bytes", "skipped_files")) and len(done) == len(rows) and log[-1].get("totals") == expected, "incomplete or inconsistent results")
    return len(done)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--format", choices=("sequence", "chunk"), required=True)
    p.add_argument("--members", required=True)
    p.add_argument("--manifest-sha256", required=True, help="independently supplied original compressed-file SHA256")
    p.add_argument("--receipt", action="append", required=True)
    p.add_argument("--verification")
    p.add_argument("--verification-sha256", help="independent verification index digest")
    p.add_argument("--receipt-sha256", help="independent chunk receipt digest")
    p.add_argument("--source-root", help="lexical source root for chunk receipts; never opened")
    a = p.parse_args()
    try:
        require(len(a.receipt) in ((1, 3) if a.format == "sequence" else (1,)), "invalid receipt count")
        raw = safe_read(a.members); h = digest(raw)
        require(re.fullmatch(r"[0-9a-f]{64}", a.manifest_sha256) and h == a.manifest_sha256, "manifest digest mismatch")
        rows = read_members(raw, a.members)
        logs = {}
        for path in a.receipt:
            name = Path(path).name
            require(name not in logs, "duplicate receipt name")
            logs[name] = safe_read(path)
        if a.format == "sequence":
            require(a.verification and not a.source_root, "verification required")
            require(not a.receipt_sha256, "unexpected receipt digest")
            vraw = safe_read(a.verification)
            if a.verification_sha256:
                require(re.fullmatch(r"[0-9a-f]{64}", a.verification_sha256) and digest(vraw) == a.verification_sha256, "verification digest mismatch")
            v = json.loads(unpack(vraw, a.verification).decode("utf-8"), object_pairs_hook=unique_object)
            count = run32(rows, logs, v, h)
            coverage = "historical verification evidence; endpoints not rescanned"
            anchor = "verification index independently anchored" if a.verification_sha256 else "verification index not independently anchored"
        else:
            require(len(logs) == 1 and a.source_root and not a.verification, "one receipt and source root required")
            name, data = next(iter(logs.items()))
            require(not a.verification_sha256, "unexpected verification digest")
            if a.receipt_sha256:
                require(re.fullmatch(r"[0-9a-f]{64}", a.receipt_sha256) and digest(data) == a.receipt_sha256, "receipt digest mismatch")
            anchor = "receipt independently anchored" if a.receipt_sha256 else "receipt not independently anchored"
            count = run34(rows, records(data, name), h, a.source_root)
            coverage = "historical results only; endpoints not rescanned"
        print(json.dumps({"status": "consistent", "confirmed": count, "manifest_members": len(rows), "confirmed_bytes": sum(row[3] for row in rows), "batches": len({row[2] for row in rows}), "repair_count": len(logs) - 2 if a.format == "sequence" and len(logs) > 1 else 0, "coverage": coverage, "anchor": anchor, "authorization": "none"}))
    except ReviewError as exc:
        print(json.dumps({"status": "blocked", "reason": str(exc), "authorization": "none"}))
        return 1
    except Exception:
        print(json.dumps({"status": "blocked", "reason": "invalid, inconsistent, unavailable or oversized evidence", "authorization": "none"}))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
