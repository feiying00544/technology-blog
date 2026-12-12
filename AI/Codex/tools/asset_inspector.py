#!/usr/bin/env python3
"""Inspect local media and an optional explicit asset manifest without modifying assets."""

import argparse
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import stat
import subprocess
import sys
import warnings
import wave


IMAGES = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tif", ".tiff"}
AUDIO = {".wav", ".mp3", ".m4a", ".aac", ".flac", ".ogg", ".opus"}
VIDEO = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v"}
EXTENSIONS = IMAGES | AUDIO | VIDEO
MAX_TRANSPARENCY_PIXELS = 16_000_000
MAX_HEADER_PIXELS = 120_000_000


class AssetError(Exception):
    pass


def is_link(path):
    return path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction())


def require_local(path):
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        absolute = Path(os.path.abspath(path))
        drive = absolute.drive
        if not drive or drive.startswith("\\\\"):
            raise AssetError("Network paths are not supported")
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.GetDriveTypeW.argtypes = [wintypes.LPCWSTR]
        kernel.GetDriveTypeW.restype = wintypes.UINT
        if kernel.GetDriveTypeW(drive + "\\") in (0, 1, 4):
            raise AssetError("Input or output must use a local drive")
        for component in reversed((absolute, *absolute.parents)):
            if is_link(component):
                raise AssetError("Linked input or output paths are not supported")


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise AssetError("Manifest contains a duplicate JSON key")
        result[key] = value
    return result


def relative_path(value):
    if not isinstance(value, str) or not value or "\x00" in value:
        raise AssetError("Manifest paths must be non-empty relative paths")
    value = value.replace("\\", "/")
    parts = value.split("/")
    if value.startswith("/") or PureWindowsPath(value).drive or any(part in ("", ".", "..") for part in parts):
        raise AssetError("Manifest paths must remain within the asset root")
    return "/".join(parts)


def load_manifest(path):
    require_local(path)
    try:
        if path.stat().st_size > 10 * 1024 * 1024:
            raise AssetError("Manifest exceeds 10 MiB")
        value = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique_object,
                           parse_constant=lambda _: (_ for _ in ()).throw(AssetError("Manifest contains an invalid number")))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise AssetError("Manifest could not be read as UTF-8 JSON") from exc
    if not isinstance(value, dict) or not isinstance(value.get("assets"), list):
        raise AssetError("Manifest must contain an assets array")
    result = []
    for row in value["assets"]:
        if not isinstance(row, dict):
            raise AssetError("Each asset must be an object")
        item = {"path": relative_path(row.get("path"))}
        for field in ("asset_id", "status", "version"):
            if field in row and not isinstance(row[field], str):
                raise AssetError(f"Manifest {field} must be a string")
            item[field] = row.get(field, "")
        if "original" in row and not isinstance(row["original"], bool):
            raise AssetError("Manifest original must be a boolean")
        item["original"] = row.get("original", False)
        item["original_declared"] = "original" in row
        if item["status"] == "official" and (not item["asset_id"].strip() or not item["version"].strip()):
            raise AssetError("Official assets require asset_id and version")
        refs = row.get("references", [])
        if not isinstance(refs, list):
            raise AssetError("Manifest references must be an array")
        item["references"] = [relative_path(ref) for ref in refs]
        result.append(item)
    return result


def entries(root):
    stack = [root]
    while stack:
        directory = stack.pop()
        try:
            if is_link(directory) or not directory.resolve(strict=True).is_relative_to(root):
                raise AssetError("A directory changed or escaped the asset root")
            before = directory.lstat()
            with os.scandir(directory) as iterator:
                children = sorted(iterator, key=lambda item: (item.name.casefold(), item.name))
            after = directory.lstat()
            if (is_link(directory) or not directory.resolve(strict=True).is_relative_to(root)
                    or (before.st_dev, before.st_ino, before.st_mtime_ns) != (after.st_dev, after.st_ino, after.st_mtime_ns)):
                raise AssetError("A directory changed during inspection")
        except OSError as exc:
            raise AssetError("A directory could not be inspected") from exc
        for child in children:
            path = Path(child.path)
            relative = path.relative_to(root).as_posix()
            if is_link(path):
                yield "link", relative, path
            elif child.is_dir(follow_symlinks=False):
                stack.append(path)
            elif child.is_file(follow_symlinks=False) and path.suffix.lower() in EXTENSIONS:
                yield "file", relative, path


def verify_open_handle(handle, root, path):
    if os.name == "nt":
        import ctypes
        import msvcrt
        from ctypes import wintypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        function = kernel.GetFinalPathNameByHandleW
        function.argtypes = [wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD]
        function.restype = wintypes.DWORD
        file_handle = msvcrt.get_osfhandle(handle.fileno())
        length = function(file_handle, None, 0, 0)
        if not length or length > 32768:
            raise AssetError("File handle target could not be verified")
        buffer = ctypes.create_unicode_buffer(length + 1)
        if not function(file_handle, buffer, len(buffer), 0):
            raise AssetError("File handle target could not be verified")
        final = buffer.value
        if final.startswith("\\\\?\\UNC\\"):
            final = "\\\\" + final[8:]
        elif final.startswith("\\\\?\\"):
            final = final[4:]
        resolved = Path(final).resolve()
    elif Path("/proc/self/fd").is_dir():
        resolved = Path(os.path.realpath(f"/proc/self/fd/{handle.fileno()}"))
    else:
        resolved = path.resolve(strict=True)
    if not resolved.is_relative_to(root):
        raise AssetError("File target is outside the asset root")


def probe_duration(handle, ffprobe):
    if ffprobe is None:
        return {"status": "not_measured"}
    try:
        handle.seek(0)
        result = subprocess.run([str(ffprobe), "-v", "error", "-protocol_whitelist", "pipe",
                                 "-show_entries", "format=duration", "-of", "json", "-i", "pipe:0"],
                                stdin=handle, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                timeout=15, check=False, shell=False)
        if result.returncode or len(result.stdout) > 65536:
            return {"status": "not_measured"}
        duration = float(json.loads(result.stdout.decode("utf-8"))["format"]["duration"])
        if duration < 0 or duration != duration or duration == float("inf"):
            return {"status": "not_measured"}
        return {"status": "measured", "seconds": round(duration, 6)}
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired):
        return {"status": "not_measured"}


def inspect_file(root, relative, path, ffprobe):
    try:
        before = path.lstat()
        if is_link(path) or not stat.S_ISREG(before.st_mode) or not path.resolve(strict=True).is_relative_to(root):
            raise AssetError("File is not a regular in-root file")
        with path.open("rb") as handle:
            verify_open_handle(handle, root, path)
            opened = os.fstat(handle.fileno())
            digest = hashlib.sha256()
            for block in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(block)
            suffix = path.suffix.lower()
            kind = "image" if suffix in IMAGES else "audio" if suffix in AUDIO else "video"
            item = {"path": relative, "kind": kind, "size_bytes": opened.st_size, "sha256": digest.hexdigest()}
            if kind == "image":
                try:
                    from PIL import Image
                    handle.seek(0)
                    old_pixel_limit = Image.MAX_IMAGE_PIXELS
                    try:
                        Image.MAX_IMAGE_PIXELS = MAX_HEADER_PIXELS
                        with warnings.catch_warnings():
                            warnings.simplefilter("error", Image.DecompressionBombWarning)
                            with Image.open(handle) as image:
                                has_alpha = "A" in image.getbands() or "transparency" in image.info
                                if getattr(image, "n_frames", 1) != 1:
                                    transparency = {"status": "not_measured", "reason": "animated"}
                                elif image.width * image.height > MAX_TRANSPARENCY_PIXELS:
                                    transparency = {"status": "not_measured", "reason": "pixel_limit"}
                                else:
                                    low, high = image.convert("RGBA").getchannel("A").getextrema() if has_alpha else (255, 255)
                                    alpha_kind = "opaque" if low == 255 else "fully_transparent" if high == 0 else "partially_transparent"
                                    transparency = {"status": "measured", "kind": alpha_kind, "alpha_min": low, "alpha_max": high}
                                item["image"] = {"status": "measured", "format": image.format,
                                                 "width": image.width, "height": image.height,
                                                 "has_alpha_channel": has_alpha, "transparency": transparency}
                    finally:
                        Image.MAX_IMAGE_PIXELS = old_pixel_limit
                except ImportError:
                    item["image"] = {"status": "not_measured", "reason": "Pillow unavailable"}
                except (Image.DecompressionBombWarning, Image.DecompressionBombError):
                    item["image"] = {"status": "not_measured", "reason": "header_pixel_limit"}
                except (OSError, ValueError, Warning) as exc:
                    raise AssetError("Image metadata could not be read") from exc
            elif suffix == ".wav":
                try:
                    handle.seek(0)
                    with wave.open(handle, "rb") as audio:
                        rate = audio.getframerate()
                        if rate <= 0:
                            raise ValueError
                        item["duration"] = {"status": "measured", "seconds": round(audio.getnframes() / rate, 6)}
                except (OSError, ValueError, EOFError, wave.Error) as exc:
                    raise AssetError("WAV metadata could not be read") from exc
            else:
                item["duration"] = probe_duration(handle, ffprobe)
            after = os.fstat(handle.fileno())
        current = path.lstat()
        key = lambda value: (value.st_dev, value.st_ino, value.st_size, value.st_mtime_ns)
        if key(before) != key(opened) or key(opened) != key(after) or key(after) != key(current) or is_link(path):
            raise AssetError("File changed during inspection")
        return item
    except OSError as exc:
        raise AssetError("File could not be inspected") from exc


def present(root, relative):
    path = root
    try:
        for part in relative.split("/"):
            path = path / part
            if is_link(path):
                return False
        return path.is_file() and path.resolve(strict=True).is_relative_to(root)
    except OSError:
        return False


def check_manifest(root, manifest):
    issues, seen, official = [], {}, {}
    for item in manifest:
        path = item["path"]
        if path in seen:
            issues.append({"kind": "duplicate_manifest_path", "path": path})
        seen[path] = True
        if not present(root, path):
            issues.append({"kind": "missing_asset", "path": path})
        for ref in item["references"]:
            if not present(root, ref):
                issues.append({"kind": "missing_reference", "path": path, "reference": ref})
        if item["status"] == "official":
            official.setdefault(item["asset_id"], []).append(item)
    for asset_id, group in official.items():
        versions = {}
        for item in group:
            versions.setdefault(item["version"], []).append(item["path"])
        for version, paths in versions.items():
            if len(paths) > 1:
                issues.append({"kind": "duplicate_official_version", "asset_id": asset_id,
                               "version": version, "paths": sorted(paths)})
        if len(versions) > 1:
            issues.append({"kind": "multiple_official_versions", "asset_id": asset_id,
                           "versions": sorted(versions)})
    return issues


def inspect(root, manifest, ffprobe):
    files, skipped, errors = [], [], []
    for kind, relative, path in entries(root):
        if kind == "link":
            skipped.append(relative)
            continue
        try:
            files.append(inspect_file(root, relative, path, ffprobe))
        except AssetError as exc:
            errors.append({"path": relative, "error": str(exc)})
    files.sort(key=lambda item: item["path"])
    groups = {}
    for item in files:
        groups.setdefault((item["size_bytes"], item["sha256"]), []).append(item["path"])
    duplicates = [{"sha256": digest, "size_bytes": size, "paths": sorted(paths)}
                  for (size, digest), paths in sorted(groups.items()) if len(paths) > 1]
    issues = check_manifest(root, manifest) if manifest is not None else []
    status = "incomplete" if errors else "findings" if issues else "complete"
    return {"schema_version": 1, "type": "asset_inspection", "status": status, "root_scope": "explicit_directory",
            "files": files, "duplicate_content": duplicates, "skipped_links": sorted(skipped), "errors": errors,
            "manifest": {"provided": manifest is not None, "issues": issues,
                         "references_scope": "explicit_manifest_only"},
            "summary": {"files": len(files), "duplicate_groups": len(duplicates), "skipped_links": len(skipped),
                        "errors": len(errors), "manifest_issues": len(issues)}}


def emit(result, output=None):
    data = (json.dumps(result, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8")
    if output:
        try:
            require_local(output)
            with output.open("xb") as handle:
                handle.write(data)
        except OSError as exc:
            raise AssetError("Report could not be created exclusively") from exc
    sys.stdout.buffer.write(data)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, epilog="Exit: 0 complete, 1 manifest findings, 2 invalid input or incomplete scan.")
    parser.add_argument("root", type=Path, help="Explicit local media directory")
    parser.add_argument("--manifest", type=Path, help="Optional UTF-8 JSON manifest")
    parser.add_argument("--ffprobe", type=Path, help="Optional trusted absolute local ffprobe executable")
    parser.add_argument("--output", type=Path, help="Create a new UTF-8 JSON report")
    args = parser.parse_args(argv)
    try:
        require_local(args.root)
        if is_link(args.root) or not args.root.is_dir():
            raise AssetError("Root must be an ordinary local directory")
        root = args.root.resolve(strict=True)
        ffprobe = args.ffprobe
        if ffprobe is not None:
            require_local(ffprobe)
            if not ffprobe.is_absolute() or is_link(ffprobe) or not ffprobe.is_file():
                raise AssetError("ffprobe must be an explicit absolute local executable")
            if ffprobe.resolve().is_relative_to(root):
                raise AssetError("ffprobe must not be inside the inspected asset root")
            if os.name == "nt" and ffprobe.suffix.lower() not in (".exe", ".com"):
                raise AssetError("ffprobe must be a directly executable program")
            if os.name != "nt" and not os.access(ffprobe, os.X_OK):
                raise AssetError("ffprobe must be executable")
        manifest = load_manifest(args.manifest) if args.manifest else None
        result = inspect(root, manifest, ffprobe)
        emit(result, args.output)
        return {"complete": 0, "findings": 1, "incomplete": 2}[result["status"]]
    except (AssetError, OSError, ValueError, RecursionError) as exc:
        emit({"schema_version": 1, "type": "asset_inspection", "status": "error",
              "error": str(exc) if isinstance(exc, AssetError) else "Inspection failed"})
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
