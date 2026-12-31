"""Prepare a reviewable, non-overwriting local photo formal deployment.

The plan is not an authorization or a deployment pin. An independent authority
must review the output and provision the DPAPI record after deployment.
"""
import argparse
import ast
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys


PYTHON = Path(r"D:\Program\Python314")
STORAGE = Path(__file__).resolve().parent / "storage"
DESTINATION = Path(r"F:\code\technology-blog\AI\.local\runtime\python-formal-v1")
TAG = "python314"
EXCLUDED_DIRS = {"__pycache__", "site-packages", "test", "tests", "idlelib", "tkinter", "turtledemo", "ensurepip", "venv"}
PYTHON_FILES = ("python.exe", "python314.dll", "python3.dll", "vcruntime140.dll", "vcruntime140_1.dll", "LICENSE.txt")
DLL_FILES = ("_asyncio.pyd", "_bz2.pyd", "_ctypes.pyd", "_decimal.pyd", "_elementtree.pyd", "_hashlib.pyd", "_lzma.pyd", "_multiprocessing.pyd", "_overlapped.pyd", "_queue.pyd", "_socket.pyd", "_sqlite3.pyd", "_ssl.pyd", "_uuid.pyd", "_zoneinfo.pyd", "_zstd.pyd", "pyexpat.pyd", "select.pyd", "unicodedata.pyd", "winsound.pyd", "libcrypto-3.dll", "libffi-8.dll", "libssl-3.dll", "libtommath.dll", "sqlite3.dll", "zlib1.dll")
NAME = re.compile(r"^[A-Za-z0-9_./-]+$")


def checked(path, directory=False):
    """Reject linked or special files and linked ancestors before reading."""
    path = Path(path).absolute()
    for item in (*reversed(path.parents), path):
        info = item.lstat()
        if getattr(info, "st_file_attributes", 0) & 0x400 or stat.S_ISLNK(info.st_mode):
            raise ValueError(f"linked path: {item}")
        if item != path and not stat.S_ISDIR(info.st_mode):
            raise ValueError(f"not a directory: {item}")
    if directory and not stat.S_ISDIR(info.st_mode) or not directory and not stat.S_ISREG(info.st_mode):
        raise ValueError(f"unexpected file type: {path}")
    return path


def storage_closure(root):
    """Include static imports, including imports inside functions and branches."""
    todo = ["photo_bridge", "formal_service", "formal_runtime"]
    found = {"__init__"}
    while todo:
        name = todo.pop()
        if name in found:
            continue
        if not re.fullmatch(r"[a-z_]+", name):
            raise ValueError(f"unsupported storage import: {name}")
        path = checked(root / (name + ".py"))
        tree = ast.parse(path.read_bytes(), filename=str(path))
        found.add(name)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and ((isinstance(node.func, ast.Name) and node.func.id == "__import__") or
                                              (isinstance(node.func, ast.Attribute) and node.func.attr == "import_module")):
                raise ValueError(f"dynamic import requires review in {name}")
            if not isinstance(node, ast.ImportFrom):
                continue
            if node.level == 1 and node.module is None or node.level == 0 and node.module == "storage":
                todo.extend(alias.name for alias in node.names)
            elif node.level == 1 and node.module or node.level == 0 and node.module and node.module.startswith("storage."):
                todo.append(node.module.split(".")[-1])
            elif node.level > 1:
                raise ValueError(f"unsupported relative import in {name}")
    return sorted(found)


def inventory(python=PYTHON, storage=STORAGE):
    entries = {}
    def add(name, data, source):
        if not NAME.fullmatch(name) or name.lower() in {n.lower() for n in entries}:
            raise ValueError(f"invalid or duplicate name: {name}")
        entries[name] = (data, source)
    for name in PYTHON_FILES:
        path = checked(python / name)
        add("python/" + name, path.read_bytes(), str(path))
    for name in DLL_FILES:
        path = checked(python / "DLLs" / name)
        add("python/DLLs/" + name, path.read_bytes(), str(path))
    lib = checked(python / "Lib", directory=True)
    for base, dirs, files in os.walk(lib, followlinks=False):
        checked(base, directory=True)
        dirs[:] = sorted(d for d in dirs if d.lower() not in EXCLUDED_DIRS)
        for name in sorted(files):
            if not name.endswith(".py"):
                continue
            path = checked(Path(base) / name)
            rel = path.relative_to(lib).as_posix()
            add("python/Lib/" + rel, path.read_bytes(), str(path))
    if "python/Lib/os.py" not in entries:
        raise ValueError("standard library missing")
    add("python/" + TAG + "._pth", b"Lib\nDLLs\n.\n", "generated: isolated path")
    for name in storage_closure(storage):
        path = checked(storage / (name + ".py"))
        add("storage/" + name + ".py", path.read_bytes(), str(path))
    if len(entries) > 8192:
        raise ValueError("deployment tree exceeds contract")
    return entries


def plan(entries):
    files = {name: {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(), "source": source}
             for name, (data, source) in sorted(entries.items())}
    payload = {"schema": "photo-deployment-plan-v1", "root": str(DESTINATION), "pythonTag": TAG, "files": files}
    encoded = json.dumps(payload, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii")
    return {**payload, "count": len(files), "bytes": sum(x["bytes"] for x in files.values()),
            "planSha256": hashlib.sha256(encoded).hexdigest()}


def deploy(entries, expected):
    actual = plan(entries)
    if not re.fullmatch(r"[0-9a-f]{64}", expected) or actual["planSha256"] != expected:
        raise ValueError("plan digest mismatch")
    checked(DESTINATION.parent, directory=True)
    # mkdir and xb are deliberately exclusive. A failure leaves partial output
    # for review; this tool never deletes or repairs an existing tree.
    DESTINATION.mkdir()
    for name, (data, _) in sorted(entries.items()):
        path = DESTINATION.joinpath(*name.split("/"))
        path.parent.mkdir(parents=True, exist_ok=True)
        checked(path.parent, directory=True)
        with path.open("xb") as stream:
            stream.write(data)
        if hashlib.sha256(checked(path).read_bytes()).hexdigest() != actual["files"][name]["sha256"]:
            raise ValueError(f"output verification failed: {name}")
    return actual


def verify(entries, expected):
    actual = plan(entries)
    if not re.fullmatch(r"[0-9a-f]{64}", expected) or actual["planSha256"] != expected:
        raise ValueError("plan digest mismatch")
    checked(DESTINATION, directory=True)
    found = set()
    for base, dirs, files in os.walk(DESTINATION, followlinks=False):
        checked(base, directory=True)
        for name in dirs:
            checked(Path(base) / name, directory=True)
        for name in files:
            path = checked(Path(base) / name)
            relative = path.relative_to(DESTINATION).as_posix()
            if relative not in actual["files"]:
                raise ValueError(f"unexpected deployment file: {relative}")
            data = path.read_bytes()
            if len(data) != actual["files"][relative]["bytes"] or hashlib.sha256(data).hexdigest() != actual["files"][relative]["sha256"]:
                raise ValueError(f"deployment mismatch: {relative}")
            found.add(relative)
    if found != set(actual["files"]):
        raise ValueError("deployment files missing")
    return actual


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("plan", "deploy", "verify"))
    parser.add_argument("--expected-plan-sha256")
    args = parser.parse_args()
    if os.name != "nt":
        parser.error("Windows required")
    if args.mode != "verify" and os.path.lexists(DESTINATION):
        raise ValueError("deployment target already exists")
    entries = inventory()
    if args.mode == "plan":
        if args.expected_plan_sha256:
            parser.error("digest is only valid for deploy or verify")
        result = plan(entries)
    elif args.mode == "verify":
        result = verify(entries, args.expected_plan_sha256 or "")
    else:
        result = deploy(entries, args.expected_plan_sha256 or "")
    print(json.dumps(result, ensure_ascii=True, sort_keys=True, separators=(",", ":")))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, SyntaxError) as exc:
        print(f"deployment refused: {exc}", file=sys.stderr)
        sys.exit(2)
