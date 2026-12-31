#!/usr/bin/env python3
"""Build a deterministic, offline AI Toolbox from repository-owned resources."""

import argparse
import ast
from collections import defaultdict
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import time
from urllib.parse import quote
import webbrowser

from skill_manager import CLIENTS, deployment


ROOT = Path(__file__).resolve().parents[2]
CATEGORIES = {"协作与交付", "代码与版本", "运行与验证", "设计与素材", "工具管理"}
SCRIPT_EXTENSIONS = {".py", ".sh", ".ps1", ".cmd", ".bat", ".js", ".mjs", ".cjs", ".ts"}


class CatalogError(Exception):
    pass


def read_text(path):
    try:
        return path.read_text(encoding="utf-8").replace("\r\n", "\n").replace("\r", "\n")
    except (OSError, UnicodeError) as exc:
        raise CatalogError(f"Cannot read UTF-8 source: {path.name}") from exc


def within(path, root):
    try:
        return path.resolve().is_relative_to(root.resolve())
    except OSError:
        return False


def is_link(path):
    return path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction())


def duplicate_safe_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise CatalogError("Metadata contains a duplicate JSON key")
        result[key] = value
    return result


def read_metadata(path):
    try:
        data = json.loads(read_text(path), object_pairs_hook=duplicate_safe_pairs,
                          parse_constant=lambda _: (_ for _ in ()).throw(CatalogError("Invalid JSON number")))
    except json.JSONDecodeError as exc:
        raise CatalogError(f"Invalid metadata JSON: {path.name}") from exc
    if not isinstance(data, dict):
        raise CatalogError(f"Metadata must be an object: {path.name}")
    for key, item in data.items():
        if not isinstance(key, str) or not isinstance(item, dict):
            raise CatalogError(f"Invalid metadata entry: {path.name}")
        for field in ("title", "category", "summary"):
            if not isinstance(item.get(field), str) or not item[field].strip():
                raise CatalogError(f"Missing {field} in {path.name}: {key}")
        if item["category"] not in CATEGORIES:
            raise CatalogError(f"Invalid category in {path.name}: {key}")
        for field in ("keywords", "usage", "notes", "related"):
            if field in item and (not isinstance(item[field], list) or any(not isinstance(x, str) for x in item[field])):
                raise CatalogError(f"Invalid {field} in {path.name}: {key}")
        for field, fields in (("examples", ("label", "text")), ("params", ("name", "description"))):
            if field in item and (not isinstance(item[field], list) or
                    any(not isinstance(x, dict) or any(not isinstance(x.get(f), str) for f in fields) for x in item[field])):
                raise CatalogError(f"Invalid {field} in {path.name}: {key}")
    return data


def description_from_skill(content):
    lines = content.splitlines()
    if not lines or lines[0].strip() != "---":
        return ""
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), len(lines))
    for pos, line in enumerate(lines[1:end], 1):
        match = re.match(r"^description:\s*(.*?)\s*$", line)
        if not match:
            continue
        value = match.group(1)
        if value in ("|", ">", "|-", ">-", "|+", ">+"):
            pieces = []
            for following in lines[pos + 1:end]:
                if following and not following[0].isspace():
                    break
                pieces.append(following.strip())
            value = " ".join(pieces)
        elif value.startswith('"') and value.endswith('"'):
            try:
                value = json.loads(value)
            except json.JSONDecodeError:
                value = value.strip('"')
        else:
            value = value.strip("'")
        return " ".join(value.split())
    return ""


def describe_script(path, content):
    if path.suffix.lower() != ".py":
        return "", []
    try:
        node = ast.parse(content, filename=path.name)
    except SyntaxError:
        return "", []
    doc = " ".join((ast.get_docstring(node) or "").split())
    flags = set()
    for element in ast.walk(node):
        if isinstance(element, ast.Call) and isinstance(element.func, ast.Attribute) and element.func.attr == "add_argument":
            flags.update(arg.value for arg in element.args if isinstance(arg, ast.Constant)
                         and isinstance(arg.value, str) and arg.value.startswith("--"))
    return doc, sorted(flags)


def script_files(folder, root):
    if not folder.is_dir() or not within(folder, root):
        return
    for base, dirs, files in os.walk(folder, followlinks=False):
        base_path = Path(base)
        dirs[:] = sorted(name for name in dirs if not is_link(base_path / name) and within(base_path / name, root))
        for name in sorted(files):
            path = base_path / name
            if path.suffix.lower() in SCRIPT_EXTENSIONS and path.is_file() and within(path, root):
                yield path


def skill_documents(folder, root):
    for base, dirs, files in os.walk(folder, followlinks=False):
        base_path = Path(base)
        dirs[:] = sorted(name for name in dirs if not is_link(base_path / name) and within(base_path / name, root))
        for name in sorted(files):
            path = base_path / name
            if path.suffix.lower() in {".md", ".txt", ".yaml", ".yml"} and path.is_file() and within(path, root):
                yield path


def discover(root, metadata, tools):
    sources = []
    skills = root / "AI" / "skills"
    if is_link(skills) or not within(skills, root):
        raise CatalogError("Invalid skills root")
    if skills.is_dir():
        for folder in sorted(skills.iterdir(), key=lambda p: (p.name.casefold(), p.name)):
            skill = folder / "SKILL.md"
            if (is_link(folder) or is_link(skill) or not within(skill, root)
                    or not folder.is_dir() or not skill.is_file()):
                continue
            try:
                clients = [CLIENTS[key] for key in deployment(metadata.get(folder.name, {}))]
            except ValueError as exc:
                raise CatalogError(f"Invalid deployment metadata for {folder.name}") from exc
            sources.append(("skill", folder.name, clients, skill))
            for subfolder in ("scripts", "hooks", "bin"):
                for script in script_files(folder / subfolder, root):
                    declared = tools.get(script.name, {}).get("clients")
                    labels = clients
                    if declared is not None:
                        try:
                            labels = [CLIENTS[key] for key in deployment({"clients": declared, "scope": "user"})]
                        except ValueError as exc:
                            raise CatalogError(f"Invalid tool clients for {script.name}") from exc
                        if not set(labels).issubset(clients):
                            raise CatalogError(f"Tool clients exceed skill clients for {script.name}")
                    sources.append(("tool", script.name, labels, script))
    common = root / "AI" / "tools"
    if common.is_dir() and within(common, root):
        for script in sorted(common.glob("*.py")):
            if script.is_file() and within(script, root):
                sources.append(("tool", script.name, ["通用"], script))
        storage = common / "storage"
        if (not any(is_link(path) for path in (root / "AI", common, storage))
                and storage.is_dir() and within(storage, root)):
            for name in ("cli.py", "disk_cli.py", "formal_cli.py"):
                script = storage / name
                if not is_link(script) and script.is_file() and within(script, root):
                    sources.append(("tool", name, ["通用"], script))
    return sources


def build(root):
    catalog = root / "AI" / "catalog"
    paths = [catalog / "skills.json", catalog / "tools.json", catalog / "template.html",
             catalog / "style.css", catalog / "app.js"]
    if any(not within(p, root) for p in paths):
        raise CatalogError("Catalog input points outside the repository")
    skill_meta, tool_meta = read_metadata(paths[0]), read_metadata(paths[1])
    template, css, script = (read_text(path) for path in paths[2:])
    for marker in ("<!-- TOOLBOX_STYLE -->", "<!-- TOOLBOX_DATA -->", "<!-- TOOLBOX_SCRIPT -->"):
        if template.count(marker) != 1:
            raise CatalogError(f"Template must contain exactly one {marker}")
    contents = {}
    for path in paths:
        contents[path.relative_to(root).as_posix()] = read_text(path)
    groups = defaultdict(list)
    descriptions = {}
    flags_by_group = {}
    sources_found = discover(root, skill_meta, tool_meta)
    for kind, name, clients, path in sources_found:
        content = read_text(path)
        relative = path.relative_to(root).as_posix()
        contents[relative] = content
        digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
        key = (kind, name, digest)
        groups[key].append({"clients": clients, "path": relative,
                            "href": quote(path.relative_to(root / "AI").as_posix(), safe="/")})
        if kind == "skill":
            descriptions[key] = description_from_skill(content)
            flags_by_group[key] = []
        else:
            descriptions[key], flags_by_group[key] = describe_script(path, content)
    for kind, _, _, path in sources_found:
        if kind == "skill":
            for document in skill_documents(path.parent, root):
                contents[document.relative_to(root).as_posix()] = read_text(document)
    counts = defaultdict(int)
    for kind, name, _ in groups:
        counts[(kind, name)] += 1
    identifiers = {}
    ambiguous_sources = set()
    id_groups = defaultdict(list)
    for key, sources in groups.items():
        kind, name, _ = key
        clients = sorted({client.lower() for source in sources for client in source["clients"]})
        suffix = ":" + "+".join(clients) if counts[(kind, name)] > 1 else ""
        id_groups[f"{kind}:{name}{suffix}"].append(key)
    for base_id, keys in id_groups.items():
        for key in keys:
            source_paths = "\0".join(sorted(source["path"] for source in groups[key]))
            path_hash = hashlib.sha256(source_paths.encode("utf-8")).hexdigest()
            identifiers[key] = base_id + (":" + path_hash if len(keys) > 1 else "")
            if len(keys) > 1:
                ambiguous_sources.add(key)
    items = []
    for key in sorted(groups, key=lambda x: (x[0], x[1].casefold(), x[1], x[2])):
        kind, name, _ = key
        sources = sorted(groups[key], key=lambda item: (item["clients"], item["path"]))
        item_id = identifiers[key]
        metadata = (skill_meta if kind == "skill" else tool_meta).get(name, {})
        description = descriptions[key]
        items.append({"id": item_id, "kind": kind, "name": name,
                      "title": metadata.get("title", name),
                      "category": metadata.get("category", "协作与交付" if kind == "skill" else "工具管理"),
                      "summary": metadata.get("summary", description or "暂无说明，可打开源码查看。"),
                      "source_description": description, "keywords": metadata.get("keywords", []),
                      "variant_label": sources[0]["path"] if key in ambiguous_sources else "",
                      "usage": metadata.get("usage", []), "examples": metadata.get("examples", []),
                      "notes": metadata.get("notes", []), "related_keys": metadata.get("related", []),
                      "params": metadata.get("params", []), "detected_flags": flags_by_group[key], "sources": sources})
    by_name = defaultdict(list)
    for item in items:
        by_name[item["name"]].append(item["id"])
    warnings = []
    source_keys = {"skill": {item["name"] for item in items if item["kind"] == "skill"},
                   "tool": {item["name"] for item in items if item["kind"] == "tool"}}
    for label, metadata, kind in (("skills.json", skill_meta, "skill"), ("tools.json", tool_meta, "tool")):
        for name in sorted(set(metadata) - source_keys[kind]):
            warnings.append(f"Unused metadata in {label}: {name}")
    for item in items:
        for related in item["related_keys"]:
            if related not in by_name:
                warnings.append(f"Unresolved related entry for {item['name']}: {related}")
        item["related"] = sorted({target for name in item.pop("related_keys") for target in by_name.get(name, [])
                                  if target != item["id"]})
    fingerprint = hashlib.sha256()
    for name, content in sorted(contents.items()):
        fingerprint.update(name.encode("utf-8") + b"\0" + content.encode("utf-8") + b"\0")
    payload = {"schema_version": 2, "fingerprint": fingerprint.hexdigest(), "items": items}
    data = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    data = data.replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    html = template.replace("<!-- TOOLBOX_STYLE -->", "<style>\n" + css + "\n</style>")
    html = html.replace("<!-- TOOLBOX_DATA -->", '<script id="catalog-data" type="application/json">' + data + "</script>")
    html = html.replace("<!-- TOOLBOX_SCRIPT -->", "<script>\n" + script.replace("</script", "<\\/script") + "\n</script>")
    return html.encode("utf-8"), payload, sorted(set(warnings))


def write_atomic(path, data):
    name = None
    try:
        with tempfile.NamedTemporaryFile(mode="wb", dir=path.parent, prefix=".ai-toolbox-", suffix=".tmp", delete=False) as stream:
            name = stream.name
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        if name and os.path.exists(name):
            os.unlink(name)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--check", action="store_true", help="Check generated page without writing")
    group.add_argument("--watch", action="store_true", help="Poll for source changes and rebuild")
    parser.add_argument("--open", action="store_true", help="Open the generated page in the default browser")
    args = parser.parse_args(argv)
    if args.open and args.check:
        parser.error("--open cannot be combined with --check")
    output = ROOT / "AI" / "index.html"
    first = True
    previous_warnings = None
    while True:
        try:
            expected, payload, warnings = build(ROOT)
            if warnings != previous_warnings:
                for warning in warnings:
                    print(f"AI Toolbox warning: {warning}", file=sys.stderr, flush=True)
                previous_warnings = warnings
            if (output.exists() or is_link(output)) and not within(output, ROOT):
                raise CatalogError("Generated page points outside the repository")
            current = output.read_bytes() if output.is_file() else None
            if current is not None:
                current = current.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
            if args.check:
                if current != expected:
                    print("AI Toolbox page is stale or missing", file=sys.stderr)
                    return 1
                print("AI Toolbox page is up to date")
                return 0
            if current != expected:
                write_atomic(output, expected)
                print(f"Built AI Toolbox: {len(payload['items'])} resources", flush=True)
            elif first:
                print("AI Toolbox page is up to date", flush=True)
            if args.open and first:
                if not webbrowser.open(output.resolve().as_uri()):
                    raise CatalogError("Could not open the default browser")
        except (CatalogError, OSError) as exc:
            print(f"AI Toolbox: {exc}", file=sys.stderr, flush=True)
            if not args.watch:
                return 2
        first = False
        if not args.watch:
            return 0
        try:
            time.sleep(1)
        except KeyboardInterrupt:
            return 0


if __name__ == "__main__":
    raise SystemExit(main())
