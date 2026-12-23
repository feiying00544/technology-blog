"""Sharded read-only inventory reports and strict verification."""
import gzip
import hashlib
import json
import ntpath
import os
from pathlib import Path
import stat

MAX_ROWS = 10000
MAX_LINE = 1024 * 1024
MAX_MANIFEST = 10 * 1024 * 1024
MAX_SHARD_BYTES = 32 * 1024 * 1024
MAX_COMPRESSED_BYTES = 33 * 1024 * 1024
WINDOWS_DEVICES = frozenset(("CON", "PRN", "AUX", "NUL", *("COM%d" % n for n in range(1, 10)), *("LPT%d" % n for n in range(1, 10))))


def _pairs(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("duplicate JSON key")
        obj[key] = value
    return obj


def _loads(data):
    return json.loads(data, object_pairs_hook=_pairs, parse_constant=lambda _: (_ for _ in ()).throw(ValueError("invalid number")))


def _encode(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode("utf-8")



def _require_local_drive(path):
    if os.name != "nt":
        return
    import ctypes
    drive = ntpath.splitdrive(str(path))[0]
    if len(drive) != 2 or not drive[0].isalpha() or drive[1] != ":":
        raise ValueError("network or invalid drive")
    kind = ctypes.windll.kernel32.GetDriveTypeW(drive + "\\")
    if kind not in (2, 3, 5, 6):
        raise ValueError("network or unknown drive")


def _ordinary(path, directory=False):
    path = Path(path).absolute()
    _require_local_drive(path)
    if ntpath.splitdrive(str(path))[0].startswith("\\"):
        raise ValueError("network report path")
    for item in (path, *path.parents):
        st = item.lstat()
        if stat.S_ISLNK(st.st_mode) or getattr(st, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0):
            raise ValueError("linked report path")
    if not (path.is_dir() if directory else path.is_file()):
        raise ValueError("invalid report path type")
    return path


def _identity(st):
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns


def _valid_identity(identity):
    return (isinstance(identity, list) and len(identity) == 8 and
            all(type(item) is int for item in identity) and
            all(identity[index] >= 0 for index in (0, 1, 2, 3, 6, 7)) and identity[6] >= 1)


def _metadata(value):
    if not isinstance(value, dict) or value.get("schema_version") != 2 or value.get("type") != "storage_inventory" or value.get("status") not in ("complete", "partial"):
        raise ValueError("invalid inventory metadata")
    if value.get("authority") != "review_only_no_move_or_delete" or value.get("measurement") != "logical_bytes_not_reclaimable":
        raise ValueError("invalid authority or measurement")
    checkpoint, changes = value.get("checkpoint"), value.get("changes")
    if not isinstance(checkpoint, dict) or type(checkpoint.get("processed")) is not int or checkpoint["processed"] < 0 or type(checkpoint.get("exhausted")) is not bool or not isinstance(changes, list):
        raise ValueError("invalid checkpoint or changes")
    if value["status"] == "complete" and (not checkpoint["exhausted"] or changes):
        raise ValueError("complete report has unfinished checkpoint or changes")
    if not isinstance(value.get("policy"), dict):
        raise ValueError("policy required")
    sources = value.get("sources")
    if not isinstance(sources, list) or not sources:
        raise ValueError("sources required")
    ids = []
    for source in sources:
        if not isinstance(source, dict) or not isinstance(source.get("root_id"), str) or not source["root_id"]:
            raise ValueError("invalid source")
        source_path = source.get("path")
        identity = source.get("identity")
        if not isinstance(source_path, str) or not source_path or source_path.startswith(("\\\\", "//")):
            raise ValueError("source must be a local absolute path")
        if os.name == "nt":
            drive = ntpath.splitdrive(source_path)[0]
            if not ntpath.isabs(source_path) or len(drive) != 2 or not drive[0].isalpha() or drive[1] != ":":
                raise ValueError("source must use a local drive")
            _require_local_drive(source_path)
        elif not os.path.isabs(source_path):
            raise ValueError("source must be absolute")
        if not _valid_identity(identity):
            raise ValueError("invalid source identity")
        ids.append(source["root_id"])
    normalized_ids = [s.casefold() if os.name == "nt" else s for s in ids]
    paths = [os.path.normcase(os.path.normpath(source["path"])) for source in sources]
    identities = [tuple(source["identity"][:2]) for source in sources]
    if len(ids) != len(set(normalized_ids)) or len(paths) != len(set(paths)) or len(identities) != len(set(identities)):
        raise ValueError("duplicate source identity or path")
    return set(ids)


def _row(row, ids, previous, aliases, status):
    if not isinstance(row, dict):
        raise ValueError("invalid row")
    root, path, kind = row.get("root_id"), row.get("path"), row.get("kind")
    if not isinstance(root, str) or root not in ids or not isinstance(path, str):
        raise ValueError("invalid row identity")
    if path and (path.startswith("/") or "\\" in path or ":" in path or "\x00" in path or any(part in ("", ".", "..") for part in path.split("/"))):
        raise ValueError("unsafe path")
    for part in (path.split("/") if path and os.name == "nt" else ()):
        base = part.split(".")[0].upper()
        if part.endswith((" ", ".")) or any(c in part for c in '<>"|?*') or base in WINDOWS_DEVICES:
            raise ValueError("ambiguous Windows path")
    key = root, path
    alias = (root.casefold(), path.casefold()) if os.name == "nt" else (root, path)
    if (previous is not None and key <= previous) or alias in aliases:
        raise ValueError("duplicate, aliased or unsorted row")
    aliases.add(alias)
    if kind in ("file", "directory"):
        identity = row.get("identity")
        if not _valid_identity(identity) or identity[7] & 0x400:
            raise ValueError("invalid or reparse identity")
        if kind == "file" and (not stat.S_ISREG(identity[2]) or row.get("size_bytes") != identity[3] or type(row.get("hard_link")) is not bool or row["hard_link"] != (identity[6] > 1)):
            raise ValueError("file identity mismatch")
        if kind == "directory" and not stat.S_ISDIR(identity[2]):
            raise ValueError("directory identity mismatch")
    if kind == "file":
        if not path or type(row.get("size_bytes")) is not int or row["size_bytes"] < 0:
            raise ValueError("invalid file size")
    elif kind == "directory":
        if any(row.get(key) != "unknown" for key in ("purpose", "retention", "review")):
            raise ValueError("directory classification must remain unknown")
    elif kind in ("error", "skipped"):
        if status == "complete" or not isinstance(row.get("reason"), str) or not row["reason"]:
            raise ValueError("invalid incomplete coverage")
    else:
        raise ValueError("invalid row kind")
    return key



class _Tree:
    def __init__(self, metadata):
        self.metadata = metadata
        self.directories = {}
        self.seen_roots = set()
        self.count = 0
        self.sources = {source["root_id"]: source for source in metadata["sources"]}

    def add(self, row):
        root, path, kind = row["root_id"], row["path"], row["kind"]
        self.count += 1
        if not path:
            if kind not in ("directory", "error"):
                raise ValueError("source root must be directory or error")
            if kind == "directory" and row["identity"][:2] != self.sources[root]["identity"][:2]:
                raise ValueError("source root identity mismatch")
            self.seen_roots.add(root)
        else:
            parts = path.split("/")
            parent = "/".join(parts[:-1])
            if (root, parent) not in self.directories:
                raise ValueError("orphan row or non-directory parent")
            if kind in ("file", "directory"):
                for depth in range(len(parts)):
                    summary = self.directories[(root, "/".join(parts[:depth]))][1]
                    direct = depth == len(parts) - 1
                    if kind == "file":
                        summary["subtree_files"] += 1
                        summary["subtree_logical_bytes"] += row["size_bytes"]
                        if direct:
                            summary["direct_files"] += 1
                            summary["direct_logical_bytes"] += row["size_bytes"]
                    else:
                        summary["subtree_directories"] += 1
                        if direct:
                            summary["direct_directories"] += 1
        if kind == "directory":
            totals = {"direct_files": 0, "direct_directories": 0, "direct_logical_bytes": 0, "subtree_files": 0, "subtree_directories": 0, "subtree_logical_bytes": 0, "coverage": self.metadata["status"]}
            self.directories[(root, path)] = (row.get("summary"), totals)

    def finish(self):
        checkpoint = self.metadata["checkpoint"]
        if checkpoint["processed"] != self.count:
            raise ValueError("checkpoint count mismatch")
        if not self.count and (self.metadata["status"] != "partial" or checkpoint["exhausted"]):
            raise ValueError("empty report must be explicitly unstarted")
        roots = sorted(source["root_id"] for source in self.metadata["sources"])
        seen = sorted(self.seen_roots)
        if seen != roots[:len(seen)] or (self.metadata["status"] == "complete" and seen != roots):
            raise ValueError("missing root or non-prefix partial report")
        for supplied, calculated in self.directories.values():
            if supplied != calculated or not isinstance(supplied, dict) or any(type(supplied.get(k)) is not int for k in calculated if k != "coverage"):
                raise ValueError("directory summary mismatch")


def _manifest_digest(manifest):
    return hashlib.sha256(_encode({k: v for k, v in manifest.items() if k != "manifest_sha256"})).hexdigest()


def _stats(rows):
    return {"rows": len(rows), "files": sum(row["kind"] == "file" for row in rows), "logical_bytes": sum(row["size_bytes"] for row in rows if row["kind"] == "file")}


def _digest(handle):
    handle.seek(0)
    digest = hashlib.sha256()
    for block in iter(lambda: handle.read(1024 * 1024), b""):
        digest.update(block)
    return digest.hexdigest()


def write_report(report_dir, metadata, rows):
    root = _ordinary(report_dir, True)
    if any(root.iterdir()) or set(metadata) & {"shards", "totals", "manifest_sha256"}:
        raise ValueError("report directory must be empty and metadata must not use reserved keys")
    ids = _metadata(metadata)
    shards, batch, aliases = [], [], set()
    previous = None
    tree = _Tree(metadata)
    batch_bytes = 0
    totals = {"rows": 0, "files": 0, "logical_bytes": 0}
    def flush():
        nonlocal batch_bytes
        if not batch:
            return
        name = "shard-%06d.jsonl.gz" % (len(shards) + 1)
        with (root / name).open("x+b") as raw:
            with gzip.GzipFile(fileobj=raw, mode="wb", filename="", mtime=0) as stream:
                for row in batch:
                    stream.write(_encode(row))
            raw.flush()
            if raw.tell() > MAX_COMPRESSED_BYTES:
                raise ValueError("compressed shard too large")
            digest = _digest(raw)
        stats = _stats(batch)
        shards.append({"name": name, "sha256": digest, "first": [batch[0]["root_id"], batch[0]["path"]], "last": [batch[-1]["root_id"], batch[-1]["path"]], **stats})
        for key in totals:
            totals[key] += stats[key]
        batch.clear()
        batch_bytes = 0
    for row in rows:
        previous = _row(row, ids, previous, aliases, metadata["status"])
        tree.add(row)
        size = len(_encode(row))
        if size > MAX_LINE:
            raise ValueError("row too large")
        if batch and batch_bytes + size > MAX_SHARD_BYTES:
            flush()
        batch.append(row)
        batch_bytes += size
        if len(batch) == MAX_ROWS:
            flush()
    flush()
    tree.finish()
    manifest = {**metadata, "shards": shards, "totals": totals}
    manifest["manifest_sha256"] = _manifest_digest(manifest)
    encoded = _encode(manifest)
    if len(encoded) > MAX_MANIFEST:
        raise ValueError("manifest too large")
    with (root / "manifest.json").open("xb") as stream:
        stream.write(encoded)
    return manifest


def _manifest(path):
    path = _ordinary(path)
    if path.name != "manifest.json":
        raise ValueError("invalid manifest name")
    with path.open("rb") as stream:
        before = os.fstat(stream.fileno())
        data = stream.read(MAX_MANIFEST + 1)
        after = os.fstat(stream.fileno())
    if len(data) > MAX_MANIFEST or _identity(before) != _identity(after) or _identity(after) != _identity(path.stat()):
        raise ValueError("manifest changed or too large")
    value = _loads(data)
    ids = _metadata(value)
    if value.get("manifest_sha256") != _manifest_digest(value):
        raise ValueError("manifest digest mismatch; digest is not a signature")
    if not isinstance(value.get("shards"), list) or not isinstance(value.get("totals"), dict):
        raise ValueError("missing shards or totals")
    return path, value, ids


def _validated(path, emit=False, manifest_data=None, max_rows=None, max_bytes=None):
    if manifest_data is None:
        path, manifest, ids = _manifest(path)
    else:
        manifest, ids = manifest_data
    previous, aliases = None, set()
    tree = _Tree(manifest)
    totals = {"rows": 0, "files": 0, "logical_bytes": 0}
    total_bytes = 0
    for index, shard in enumerate(manifest["shards"], 1):
        if not isinstance(shard, dict) or shard.get("name") != "shard-%06d.jsonl.gz" % index:
            raise ValueError("invalid shard name or order")
        shard_path = _ordinary(path.parent / shard["name"])
        rows = []
        shard_bytes = 0
        with shard_path.open("rb") as raw:
            before = os.fstat(raw.fileno())
            if before.st_size > MAX_COMPRESSED_BYTES:
                raise ValueError("compressed shard too large")
            if _digest(raw) != shard.get("sha256"):
                raise ValueError("shard digest mismatch")
            raw.seek(0)
            with gzip.GzipFile(fileobj=raw, mode="rb") as stream:
                while True:
                    line = stream.readline(MAX_LINE + 1)
                    if not line:
                        break
                    shard_bytes += len(line)
                    total_bytes += len(line)
                    if max_bytes is not None and total_bytes > max_bytes:
                        raise ValueError("manifest byte budget exceeded")
                    if len(line) > MAX_LINE or shard_bytes > MAX_SHARD_BYTES or not line.endswith(b"\n") or len(rows) >= MAX_ROWS:
                        raise ValueError("invalid line or shard size")
                    row = _loads(line)
                    previous = _row(row, ids, previous, aliases, manifest["status"])
                    tree.add(row)
                    if max_rows is not None and tree.count > max_rows:
                        raise ValueError("manifest row budget exceeded")
                    rows.append(row)
            after = os.fstat(raw.fileno())
            if _identity(before) != _identity(after) or _identity(after) != _identity(shard_path.stat()):
                raise ValueError("shard changed during read")
        if not rows or shard.get("first") != [rows[0]["root_id"], rows[0]["path"]] or shard.get("last") != [rows[-1]["root_id"], rows[-1]["path"]]:
            raise ValueError("shard boundary mismatch")
        stats = _stats(rows)
        for key, value in stats.items():
            if type(shard.get(key)) is not int or shard[key] != value:
                raise ValueError("shard statistics mismatch")
            totals[key] += value
        if emit:
            yield from rows
    tree.finish()
    if set(manifest["totals"]) != set(totals) or any(type(manifest["totals"].get(key)) is not int or manifest["totals"][key] != value for key, value in totals.items()):
        raise ValueError("manifest totals mismatch")


def verify_report(manifest_path, max_rows=None, max_bytes=None):
    try:
        path, expected, ids = _manifest(manifest_path)
        for _ in _validated(path, manifest_data=(expected, ids), max_rows=max_rows, max_bytes=max_bytes):
            pass
        if _manifest(path)[1] != expected:
            raise ValueError("manifest changed during verification")
        return expected
    except (OSError, EOFError, UnicodeError) as exc:
        raise ValueError("report could not be safely verified") from exc


def load_report(manifest_path):
    """Fully validate before returning any rows; SHA-256 is not a signature."""
    try:
        path, expected, ids = _manifest(manifest_path)
        rows = list(_validated(path, emit=True, manifest_data=(expected, ids)))
        if _manifest(path)[1] != expected:
            raise ValueError("manifest changed during verification")
        return expected, rows
    except (OSError, EOFError, UnicodeError) as exc:
        raise ValueError("report could not be safely read") from exc


def iter_rows(manifest_path, max_rows=None, max_bytes=None, expected_manifest_sha256=None):
    """Verify first, then stream rows; consume completely to detect drift."""
    try:
        path, expected, ids = _manifest(manifest_path)
        if expected_manifest_sha256 is not None and expected["manifest_sha256"] != expected_manifest_sha256:
            raise ValueError("manifest changed since initial verification")
        for _ in _validated(path, manifest_data=(expected, ids), max_rows=max_rows, max_bytes=max_bytes):
            pass
        if _manifest(path)[1] != expected:
            raise ValueError("manifest changed during verification")
        yield from _validated(path, emit=True, manifest_data=(expected, ids), max_rows=max_rows, max_bytes=max_bytes)
        if _manifest(path)[1] != expected:
            raise ValueError("manifest changed during reading")
    except (OSError, EOFError, UnicodeError) as exc:
        raise ValueError("report could not be safely read") from exc
