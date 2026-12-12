#!/usr/bin/env python3
"""Discover, check, and cautiously link repository-maintained agent skills."""

import argparse
import ast
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys


CLIENTS = ("Codex", "ClaudeCode", "Copilot")
NAME = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


def root_dir():
    return Path(__file__).resolve().parents[3]


def is_link(path):
    return path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction())


def locations(home, projects):
    items = [("user_agents", home / ".agents" / "skills", None), ("user_codex_legacy", home / ".codex" / "skills", None),
             ("user_claude", home / ".claude" / "skills", None), ("user_copilot", home / ".copilot" / "skills", None)]
    for project in projects:
        for prefix in ("skills", ".agents/skills", ".codex/skills", ".github/skills", ".claude/skills", ".copilot/skills"):
            items.append(("project:" + prefix, project / prefix, project))
    return items


def skill_dirs(folder):
    if not folder.is_dir():
        return []
    return sorted((p for p in folder.iterdir() if p.name != ".system" and p.is_dir() and (p / "SKILL.md").is_file()),
                  key=lambda p: p.name.casefold())


def installed_dirs(folder):
    if not folder.is_dir():
        return []
    return sorted((p for p in folder.iterdir() if p.name != ".system" and
                   (is_link(p) or (p.is_dir() and (p / "SKILL.md").is_file()))),
                  key=lambda p: p.name.casefold())


def source_skills(root):
    for client in CLIENTS:
        for path in skill_dirs(root / "AI" / client / "skills"):
            yield client, path


def tool_files(root):
    for client in CLIENTS:
        folder = root / "AI" / client / "tools"
        if folder.is_dir():
            for path in sorted(folder.glob("*.py")):
                if path.is_file():
                    yield client, path
    for client, skill in source_skills(root):
        if is_link(skill):
            continue
        for folder_name in ("scripts", "hooks", "bin"):
            folder = skill / folder_name
            if folder.is_dir():
                for path in sorted(folder.rglob("*")):
                    if path.is_file() and not is_link(path):
                        yield client, path


def inventory(root, home, projects):
    source = [{"client": client, "name": path.name, "path": str(path), "linked": is_link(path)}
              for client, path in source_skills(root)]
    installed = []
    for scope, folder, project in locations(home, projects):
        for path in installed_dirs(folder):
            installed.append({"scope": scope, "project": str(project) if project else None, "name": path.name,
                              "path": str(path), "linked": is_link(path)})
    tools = [{"client": client, "path": str(path)} for client, path in tool_files(root)]
    return {"schema_version": 1, "type": "skill_inventory", "projects": [str(p) for p in projects], "source_skills": source,
            "installed_skills": installed, "source_tools": tools}


def frontmatter(path):
    content = path.read_text(encoding="utf-8")
    lines = content.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, content
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    if end is None:
        return {}, content
    values = {}
    for pos, line in enumerate(lines[1:end], 1):
        match = re.match(r"^(name|description):\s*(.*?)\s*$", line)
        if not match:
            continue
        key, value = match.groups()
        if value in ("|", ">", "|-", ">-", "|+", ">+"):
            following = []
            for subline in lines[pos + 1:end]:
                if subline and not subline[0].isspace():
                    break
                following.append(subline.strip())
            value = " ".join(following).strip()
        values[key] = value.strip("\"'").strip()
    return values, "\n".join(lines[end + 1:])


def local_references(content):
    markdown = re.findall(r"\]\(([^)\s]+)(?:\s+[^)]*)?\)", content)
    code = re.findall(r"`((?:(?:\./|\.\./)*)(?:scripts|hooks|bin|references|assets|tools)/[^`\s]+)`", content)
    for value in markdown + code:
        value = value.split("#", 1)[0].split("?", 1)[0]
        if not value or re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", value) or value.startswith(("/", "#")):
            continue
        if any(char in value for char in "<>{}*$"):
            continue
        yield value


def digest(path):
    sha = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            sha.update(block)
    return sha.hexdigest()


def maintenance_paths(root, projects, declared):
    sources = list(source_skills(root))
    approved = set()
    for value in declared:
        if ".." in value.parts:
            raise ValueError("Maintenance source path cannot traverse parents")
        path = Path(os.path.abspath(value.expanduser()))
        for component in reversed((path, *path.parents)):
            mode = component.lstat().st_mode
            if is_link(component) or not stat.S_ISDIR(mode):
                raise ValueError("Maintenance source must use ordinary directories")
        if not any(path.parent == project / "skills" for project in projects):
            raise ValueError("Maintenance source must be under an explicit project skills directory")
        manifest = path / "SKILL.md"
        if is_link(manifest) or not stat.S_ISREG(manifest.lstat().st_mode):
            raise ValueError("Maintenance source must have an ordinary SKILL.md")
        if sum(folder.name == path.name for _, folder in sources) != 1:
            raise ValueError("Maintenance source must match one known source")
        approved.add(path)
    return approved


def compare_copy_file(source, installed, relative):
    current = installed
    parts = relative.parts
    for i, part in enumerate(parts):
        current = current / part
        try:
            mode = current.lstat().st_mode
        except FileNotFoundError:
            return False
        if is_link(current) or (i < len(parts) - 1 and not stat.S_ISDIR(mode)) or (i == len(parts) - 1 and not stat.S_ISREG(mode)):
            raise OSError("Installed copy contains an unsafe path")
    if not current.resolve().is_relative_to(installed.resolve()):
        raise OSError("Installed copy points outside its directory")
    return digest(source) == digest(current)


def source_copy_files(folder):
    stack = [folder]
    while stack:
        directory = stack.pop()
        with os.scandir(directory) as entries:
            children = sorted(entries, key=lambda entry: entry.name)
        for entry in children:
            path = Path(entry.path)
            mode = path.lstat().st_mode
            if is_link(path):
                raise OSError("Source contains a linked path")
            if stat.S_ISDIR(mode):
                stack.append(path)
            elif stat.S_ISREG(mode):
                yield path
            else:
                raise OSError("Source contains a non-regular path")


def check(root, home, projects, maintenance=None):
    issues, warnings, registry, reported = [], [], {}, []
    maintenance = maintenance or set()
    for client, folder in source_skills(root):
        if is_link(folder):
            issues.append({"kind": "linked_source", "path": str(folder)})
            continue
        try:
            values, body = frontmatter(folder / "SKILL.md")
            name = values.get("name", "")
            if not name:
                issues.append({"kind": "missing_name", "path": str(folder)})
            elif not NAME.fullmatch(name):
                issues.append({"kind": "invalid_name", "path": str(folder)})
            if not values.get("description"):
                issues.append({"kind": "missing_description", "path": str(folder)})
            if name:
                key = (client, name)
                if key in registry:
                    issues.append({"kind": "duplicate_name", "client": client, "name": name})
                registry[key] = folder
            for reference in sorted(set(local_references(body))):
                target = (folder / reference).resolve()
                if not target.is_relative_to(root.resolve()) or not target.is_file():
                    issues.append({"kind": "invalid_reference", "path": str(folder), "reference": reference})
        except (OSError, UnicodeError):
            issues.append({"kind": "unreadable_skill", "path": str(folder)})
    for _, path in tool_files(root):
        if path.suffix.lower() == ".py":
            try:
                ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            except (OSError, UnicodeError, SyntaxError):
                issues.append({"kind": "invalid_python", "path": str(path)})
    sources = {(client, folder.name): folder for client, folder in source_skills(root) if not is_link(folder)}
    for scope, parent, project in locations(home, projects):
        for installed in installed_dirs(parent):
            detail = {"scope": scope, "project": str(project) if project else None, "path": str(installed), "name": installed.name}
            if scope in ("user_claude", "project:.claude/skills"):
                client = "ClaudeCode"
            elif scope in ("user_copilot", "project:.copilot/skills", "project:.github/skills"):
                client = "Copilot"
            elif scope == "project:skills":
                variants = [key for key in sources if key[1] == installed.name]
                client = variants[0][0] if len(variants) == 1 else None
                if len(variants) > 1:
                    reported.append({**detail, "status": "ambiguous_client_unchecked"})
                    continue
            else:
                client = "Codex"
            source = sources.get((client, installed.name))
            if source is None:
                reported.append({**detail, "status": "third_party_unchecked"})
                continue
            if scope == "project:skills" and installed in maintenance and is_link(installed):
                issues.append({"kind": "maintenance_source_unsafe", **detail})
                reported.append({**detail, "status": "maintenance_source_unsafe"})
                continue
            if is_link(installed):
                state = "linked" if installed.resolve() == source.resolve() else "link_target_differs"
                if state != "linked":
                    issues.append({"kind": "link_target_differs", **detail})
            else:
                state = "copy_matches_known_files"
                changed_files = []
                try:
                    if scope == "project:skills" and installed in maintenance:
                        for _ in source_copy_files(installed):
                            pass
                    for src in source_copy_files(source):
                        try:
                            if not compare_copy_file(src, installed, src.relative_to(source)):
                                if state != "copy_unreadable":
                                    state = "copy_differs"
                                changed_files.append(src.relative_to(source).as_posix())
                        except OSError:
                            state = "copy_unreadable"
                            changed_files.append(src.relative_to(source).as_posix())
                except OSError:
                    state = "copy_unreadable"
                    changed_files.append(".")
                if state == "copy_differs" and scope == "project:skills" and installed in maintenance:
                    state = "maintenance_source_differs"
                    warnings.append({"kind": state, **detail, "changed_files": sorted(changed_files)})
                elif state != "copy_matches_known_files":
                    issues.append({"kind": state, **detail, "changed_files": sorted(changed_files)})
            reported.append({**detail, "status": state})
    seen_maintenance = {Path(item["path"]) for item in reported if item["scope"] == "project:skills"}
    for path in sorted(maintenance - seen_maintenance):
        issues.append({"kind": "maintenance_source_unavailable", "path": str(path)})
    return {"schema_version": 1, "type": "skill_check", "projects": [str(p) for p in projects], "issues": issues, "warnings": warnings, "installed": reported}


def legacy_conflicts(home, name):
    codex = home / ".codex"
    legacy = codex / "skills"
    for path in (codex, legacy, legacy / name):
        try:
            mode = path.lstat().st_mode
        except FileNotFoundError:
            return False
        except OSError:
            return True
        if is_link(path) or not stat.S_ISDIR(mode):
            return True
    try:
        (legacy / name / "SKILL.md").lstat()
        return True
    except FileNotFoundError:
        return False
    except OSError:
        return True


def link(root, home, dest, names, apply):
    source_root = (root / "AI" / "Codex" / "skills").resolve()
    dest = dest.expanduser().resolve()
    plans = []
    if not source_root.is_relative_to(root.resolve()):
        return {"schema_version": 1, "type": "skill_link", "applied": False,
                "destination": str(dest), "skills": plans, "error": "Source skills root is outside the repository"}
    for name in sorted(set(names)):
        if not NAME.fullmatch(name):
            plans.append({"name": name, "status": "invalid_name"})
            continue
        src = source_root / name
        target = dest / name
        manifest = src / "SKILL.md"
        if (is_link(src) or not src.is_dir() or src.resolve().parent != source_root or not manifest.is_file()
                or not manifest.resolve().is_relative_to(src.resolve())):
            plans.append({"name": name, "status": "invalid_source"})
        elif not is_link(target) and target.exists():
            plans.append({"name": name, "status": "destination_conflict"})
        elif legacy_conflicts(home, name):
            plans.append({"name": name, "status": "legacy_exists"})
        elif is_link(target):
            plans.append({"name": name, "status": "already_linked" if target.resolve() == src else "destination_conflict"})
        else:
            plans.append({"name": name, "status": "would_link"})
    conflicts = {"invalid_name", "invalid_source", "destination_conflict", "legacy_exists"}
    if apply and not any(item["status"] in conflicts for item in plans):
        for item in plans:
            if item["status"] == "would_link" and legacy_conflicts(home, item["name"]):
                item["status"] = "legacy_exists"
    if apply and not any(item["status"] in conflicts for item in plans):
        try:
            dest.mkdir(parents=True, exist_ok=True)
        except OSError:
            return {"schema_version": 1, "type": "skill_link", "applied": True, "destination": str(dest),
                    "skills": plans, "error": "Destination could not be created"}
        for item in plans:
            if item["status"] != "would_link":
                continue
            src, target = source_root / item["name"], dest / item["name"]
            try:
                os.symlink(src, target, target_is_directory=True)
                item["status"] = "linked"
                item["link_type"] = "symlink"
            except FileExistsError:
                item["status"] = "destination_conflict"
            except OSError:
                if os.name != "nt" or target.exists() or is_link(target):
                    item["status"] = "link_failed"
                    continue
                try:
                    import _winapi
                    _winapi.CreateJunction(str(src), str(target))
                    item["status"] = "linked"
                    item["link_type"] = "junction"
                except (ImportError, AttributeError, OSError):
                    item["status"] = "link_failed"
    return {"schema_version": 1, "type": "skill_link", "applied": apply, "destination": str(dest), "skills": plans}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("inventory", "check"):
        command = commands.add_parser(name)
        command.add_argument("--home", type=Path, default=Path.home(), help="Home directory (default: current user)")
        command.add_argument("--project", action="append", type=Path, help="Explicit project directory; may be repeated")
        if name == "check":
            command.add_argument("--maintenance-source", action="append", type=Path, default=[], help="Explicit project skills maintenance source; may be repeated")
    deploy = commands.add_parser("link")
    deploy.add_argument("--home", type=Path, default=Path.home())
    deploy.add_argument("--name", action="append", required=True, help="Repository Codex skill name; repeatable")
    deploy.add_argument("--dest", type=Path, help="Destination directory (default: ~/.agents/skills)")
    deploy.add_argument("--apply", action="store_true", help="Create links after conflict checks")
    args = parser.parse_args(argv)
    root, home = root_dir(), args.home.expanduser().resolve()
    try:
        if args.command in ("inventory", "check"):
            projects = list(dict.fromkeys(path.expanduser().resolve(strict=True) for path in args.project or []))
            if any(not project.is_dir() for project in projects):
                raise ValueError("Project is not a directory")
            declared = maintenance_paths(root, projects, args.maintenance_source) if args.command == "check" else set()
            result = inventory(root, home, projects) if args.command == "inventory" else check(root, home, projects, declared)
            code = 1 if result.get("issues") else 0
        else:
            result = link(root, home, args.dest or home / ".agents" / "skills", args.name, args.apply)
            code = 1 if result.get("error") or any(item["status"] in ("invalid_name", "invalid_source", "destination_conflict", "legacy_exists", "link_failed") for item in result["skills"]) else 0
    except (OSError, ValueError):
        result = {"schema_version": 1, "type": "error", "error": "Skill operation could not be completed"}
        code = 1
    sys.stdout.buffer.write((json.dumps(result, ensure_ascii=False) + "\n").encode("utf-8"))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
