#!/usr/bin/env python3
"""Copy generated outputs without overwriting and verify their SHA-256 hashes."""

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys


def sha256_file(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def prepare_pairs(raw_pairs):
    pairs = []
    destinations = set()
    for source_text, destination_text in raw_pairs:
        source = Path(source_text).expanduser().resolve(strict=True)
        destination = Path(destination_text).expanduser().resolve()
        if not source.is_file():
            raise ValueError(f"Source is not a file: {source}")
        if destination in destinations:
            raise ValueError(f"Duplicate destination: {destination}")
        if destination.exists():
            raise FileExistsError(f"Destination already exists: {destination}")
        ancestor = destination.parent
        while not ancestor.exists():
            ancestor = ancestor.parent
        if not ancestor.is_dir():
            raise ValueError(f"Destination parent is not a directory: {ancestor}")
        destinations.add(destination)
        pairs.append((source, destination))
    return pairs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pair", nargs=2, action="append", required=True,
                        metavar=("SOURCE", "DESTINATION"))
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    try:
        pairs = prepare_pairs(args.pair)
        for source, destination in pairs:
            if args.dry_run:
                print(json.dumps({"source": str(source), "destination": str(destination),
                                  "dry_run": True}, ensure_ascii=False))
                continue
            destination.parent.mkdir(parents=True, exist_ok=True)
            with source.open("rb") as reader, destination.open("xb") as writer:
                shutil.copyfileobj(reader, writer)
            digest = sha256_file(destination)
            if digest != sha256_file(source):
                raise RuntimeError(f"SHA-256 mismatch: {destination}")
            print(json.dumps({"saved": str(destination), "bytes": destination.stat().st_size,
                              "sha256": digest, "verified": True}, ensure_ascii=False))
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        print("No existing files were overwritten. If copying had started, inspect "
              "the reported destinations for completed or partial outputs before retrying.",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
