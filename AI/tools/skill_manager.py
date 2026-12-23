#!/usr/bin/env python3
"""Discover, diagnose, and cautiously link repository-maintained agent skills."""

import argparse
import ast
import hashlib
import importlib.util
import platform
import shutil
import json
import os
from pathlib import Path
import re
import stat
import sys


CLIENTS = {"codex": "Codex", "claude": "ClaudeCode"}
USER_DIRS = {"codex": ".agents", "claude": ".claude"}
NAME = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


def root_dir():
    return Path(__file__).resolve().parents[2]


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
    folder = root / "AI" / "skills"
    if is_link(folder) or folder.resolve() != folder or not folder.is_dir():
        raise ValueError("Invalid skills root")
    return skill_dirs(folder)


def deployment(item):
    clients = item.get("clients")
    if (not isinstance(clients, list) or not clients or any(not isinstance(c, str) or c not in CLIENTS for c in clients)
            or len(set(clients)) != len(clients) or item.get("scope") not in ("user", "project")):
        raise ValueError("Invalid client or scope")
    return clients


def policies(root):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("Duplicate metadata key")
            result[key] = value
        return result

    path = root / "AI" / "catalog" / "skills.json"
    if path.resolve() != path:
        raise ValueError("Linked metadata")
    data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique)
    if not isinstance(data, dict) or not all(isinstance(item, dict) for item in data.values()):
        raise ValueError("Invalid metadata")
    return data


def tool_files(root):
    for path in sorted((root / "AI" / "tools").glob("*.py")):
        if path.is_file() and not is_link(path):
            yield "shared", path
    for skill in source_skills(root):
        if is_link(skill):
            continue
        for folder_name in ("scripts", "hooks", "bin"):
            folder = skill / folder_name
            if folder.is_dir() and not is_link(folder):
                for path in sorted(folder.rglob("*")):
                    if path.is_file() and not is_link(path):
                        yield skill.name, path


def inventory(root, home, projects):
    metadata = policies(root)
    source = [{"clients": metadata.get(path.name, {}).get("clients", []), "name": path.name,
               "scope": metadata.get(path.name, {}).get("scope"), "path": str(path), "linked": is_link(path)}
              for path in source_skills(root)]
    installed = []
    for scope, folder, project in locations(home, projects):
        for path in installed_dirs(folder):
            installed.append({"scope": scope, "project": str(project) if project else None, "name": path.name,
                              "path": str(path), "linked": is_link(path)})
    tools = [{"owner": owner, "path": str(path)} for owner, path in tool_files(root)]
    return {"schema_version": 2, "type": "skill_inventory", "projects": [str(p) for p in projects], "source_skills": source,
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
        if sum(folder.name == path.name for folder in sources) != 1:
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
    metadata = policies(root)
    folders = source_skills(root)
    expected = set()
    for missing in sorted(set(metadata) - {p.name for p in folders}):
        issues.append({"kind": "missing_source", "name": missing})
    for folder in folders:
        try:
            clients = deployment(metadata.get(folder.name, {}))
            if metadata[folder.name]["scope"] == "user":
                expected.update((client, folder.name) for client in clients)
        except ValueError:
            issues.append({"kind": "invalid_deployment", "name": folder.name})
        if is_link(folder) or is_link(folder / "SKILL.md"):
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
                if name in registry:
                    issues.append({"kind": "duplicate_name", "name": name})
                registry[name] = folder
                if name != folder.name:
                    issues.append({"kind": "name_mismatch", "path": str(folder)})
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
    sources = {folder.name: folder for folder in folders if not is_link(folder)}
    for scope, parent, project in locations(home, projects):
        for installed in installed_dirs(parent):
            detail = {"scope": scope, "project": str(project) if project else None, "path": str(installed), "name": installed.name}
            source = sources.get(installed.name)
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
    user_scopes = {"user_agents": "codex", "user_claude": "claude"}
    other_scopes = {"user_codex_legacy": "codex", "project:.agents/skills": "codex",
                    "project:.codex/skills": "codex", "project:.claude/skills": "claude"}
    present = {(user_scopes[item["scope"]], item["name"]) for item in reported if item["scope"] in user_scopes}
    missing = [{"client": client, "name": name} for client, name in sorted(expected - present)]
    for item in reported:
        client = other_scopes.get(item["scope"])
        if item["name"] in sources and (client, item["name"]) in present:
            warnings.append({"kind": "overlapping_install", "client": client, **item})
    return {"schema_version": 1, "type": "skill_check", "projects": [str(p) for p in projects],
            "issues": issues, "warnings": warnings, "installed": reported, "missing_user_entries": missing}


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


def link(root, home, dest, names, apply, client="codex"):
    source_root = root / "AI" / "skills"
    dest = dest.expanduser().absolute()
    plans = []
    if source_root.resolve() != source_root or is_link(source_root):
        return {"schema_version": 1, "type": "skill_link", "applied": False,
                "destination": str(dest), "skills": plans, "error": "Source skills root is outside the repository"}
    if dest.resolve() != dest or (dest.exists() and not dest.is_dir()):
        return {"schema_version": 1, "type": "skill_link", "applied": False, "destination": str(dest),
                "skills": plans, "error": "Unsafe destination"}
    metadata = policies(root)
    for name in sorted(set(names)):
        if not NAME.fullmatch(name):
            plans.append({"name": name, "status": "invalid_name"})
            continue
        src = source_root / name
        target = dest / name
        manifest = src / "SKILL.md"
        if (is_link(src) or not src.is_dir() or src.resolve().parent != source_root or not manifest.is_file()
                or is_link(manifest) or not manifest.resolve().is_relative_to(src.resolve())
                or client not in deployment(metadata.get(name, {})) or frontmatter(manifest)[0].get("name") != name):
            plans.append({"name": name, "status": "invalid_source"})
        elif not is_link(target) and target.exists():
            plans.append({"name": name, "status": "destination_conflict"})
        elif client == "codex" and legacy_conflicts(home, name):
            plans.append({"name": name, "status": "legacy_exists"})
        elif is_link(target):
            plans.append({"name": name, "status": "already_linked" if target.resolve() == src else "destination_conflict"})
        else:
            plans.append({"name": name, "status": "would_link"})
    conflicts = {"invalid_name", "invalid_source", "destination_conflict", "legacy_exists"}
    if apply and not any(item["status"] in conflicts for item in plans):
        for item in plans:
            if client == "codex" and item["status"] == "would_link" and legacy_conflicts(home, item["name"]):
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
    return {"schema_version": 1, "type": "skill_link", "destination": str(dest), "skills": plans,
            "applied": apply and all(item["status"] in ("linked", "already_linked") for item in plans)}


def link_failed(result):
    return bool(result.get("error")) or any(item["status"] not in ("already_linked", "linked", "would_link")
                                             for item in result["skills"])


def sync(root, home, client, apply):
    metadata = policies(root)
    available = source_skills(root)
    if not available or {p.name for p in available} != set(metadata):
        raise ValueError("Sources and deployment metadata differ")
    targets = {}
    for key in CLIENTS if client == "all" else [client]:
        names = [name for name, item in metadata.items() if key in deployment(item) and item["scope"] == "user"]
        if names:
            targets[key] = (home / USER_DIRS[key] / "skills", names)
    plans = {key: link(root, home, dest, names, False, key) for key, (dest, names) in targets.items()}
    if apply and not any(map(link_failed, plans.values())):
        for key, (dest, names) in targets.items():
            plans[key] = link(root, home, dest, names, True, key)
            if link_failed(plans[key]):
                break
    return {"schema_version": 1, "type": "skill_sync", "clients": plans}


CREDENTIAL_GUIDANCE = re.compile(
    r"(?:key|密钥).{0,24}(?:发给|粘贴到聊天)|(?:paste|send) (?:your )?api key (?:in|to) chat"
    r"|(?:^|\s)--(?:secret-key|api-key)(?:=|[ \t]+)[^\s`]+", re.IGNORECASE | re.MULTILINE)


def check_guidance(folder, issues):
    """Inspect markdown examples without emitting their text or following links."""
    try:
        for path in source_copy_files(folder):
            if path.suffix.lower() != ".md":
                continue
            if CREDENTIAL_GUIDANCE.search(path.read_text(encoding="utf-8")):
                issues.append({"kind": "unsafe_credential_guidance", "name": folder.name,
                               "file": path.relative_to(folder).as_posix()})
    except (OSError, UnicodeError):
        issues.append({"kind": "unreadable_skill_files", "name": folder.name})


def doctor(root, home, projects, probe=None, claude_bin=None):
    """Check local prerequisites without running skill code or installing anything."""
    checked = check(root, home, projects)
    issues, warnings = checked["issues"], checked["warnings"]
    metadata = policies(root)
    details, descriptions = [], {}
    for missing in checked["missing_user_entries"]:
        issues.append({"kind": "missing_user_entry", **missing})
    for installed in checked["installed"]:
        if installed["scope"] not in ("user_agents", "user_claude", "user_codex_legacy"):
            continue
        name = installed["name"]
        if installed["status"] == "copy_matches_known_files":
            warnings.append({"kind": "independent_copy", "name": name})
        if name == "commit" and "scoped-commit" in metadata:
            warnings.append({"kind": "possible_commit_overlap", "name": name})
    for folder in source_skills(root):
        name = folder.name
        item = metadata.get(name, {})
        manifest = folder / "SKILL.md"
        if is_link(folder) or is_link(manifest):
            continue
        try:
            clients = deployment(item)
            fields, body = frontmatter(manifest)
            text = manifest.read_text(encoding="utf-8")
        except (ValueError, OSError):
            continue  # Already reported by check().
        requirements = item.get("requires", {})
        platforms = item.get("platforms", [])
        invocation = item.get("invocation", "auto")
        keys = {"commands", "packages", "optional_commands", "optional_packages", "capabilities", "files"}
        if (not isinstance(requirements, dict) or set(requirements) - keys
                or invocation not in ("auto", "explicit")
                or not isinstance(platforms, list) or any(x not in ("windows", "linux", "darwin") for x in platforms)
                or any(not isinstance(values, list) or any(not isinstance(x, str) or not x for x in values)
                       for values in requirements.values())):
            issues.append({"kind": "invalid_requirements", "name": name})
            continue
        detail = {"name": name, "clients": clients, "invocation": invocation,
                  "capabilities_to_verify": requirements.get("capabilities", [])}
        details.append(detail)
        if platforms and platform.system().lower() not in platforms:
            warnings.append({"kind": "unsupported_platform", "name": name, "platforms": platforms})
        for key, values in requirements.items():
            if key == "capabilities":
                continue
            for value in values:
                if key == "files":
                    path = folder / value
                    if not path.resolve().is_relative_to(root / "AI") or not path.is_file() or is_link(path):
                        issues.append({"kind": "invalid_required_file", "name": name, "file": value})
                    continue
                if not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_-]*", value):
                    issues.append({"kind": "invalid_dependency", "name": name})
                    continue
                found = (shutil.which(value) if key.endswith("commands") else importlib.util.find_spec(value))
                if not found:
                    bucket = warnings if key.startswith("optional_") else issues
                    bucket.append({"kind": "missing_" + key, "name": name, "dependency": value})
        description = " ".join(fields.get("description", "").casefold().split())
        if description and description in descriptions:
            warnings.append({"kind": "same_description", "name": name, "other": descriptions[description]})
        descriptions[description] = name
        header = text.split("\n---", 1)[0]
        if invocation == "explicit":
            if "claude" in clients and not re.search(r"(?m)^disable-model-invocation:\s*true\s*$", header):
                issues.append({"kind": "implicit_claude", "name": name})
            if "codex" in clients:
                config = folder / "agents/openai.yaml"
                if (config.resolve() != config or not config.is_file()
                        or not re.search(r"(?m)^policy:[ \t]*\n(?:[ \t]+.*\n)*?[ \t]+allow_implicit_invocation:[ \t]*false[ \t]*$",
                                         config.read_text(encoding="utf-8"))):
                    issues.append({"kind": "implicit_codex", "name": name})
        if re.search(r"(?mi)^allowed-tools:.*(?:Bash\s*\(\s*(?:git\s+(?:add|commit)|\*)|Bash\s*$)", header):
            warnings.append({"kind": "preapproved_shell_write", "name": name})
        if len(clients) > 1 and re.search(r"fork_turns\s*=|\bgpt-\d|--dangerously-skip-permissions", body):
            warnings.append({"kind": "host_specific_directive", "name": name})
        check_guidance(folder, issues)
    discovery = {"status": "not_requested"}
    if probe:
        if home != Path.home().resolve():
            raise ValueError("Live discovery requires the current user")
        if any(issue["kind"] in ("invalid_deployment", "missing_source", "linked_source") for issue in issues):
            discovery = {"status": "invalid_source", "results": []}
        else:
            from skill_probe import discover
            discovery = discover(root, projects or [root], metadata, probe, claude_bin)
            if discovery["status"] != "passed":
                issues.append({"kind": "discovery_failed"})
    return {"schema_version": 1, "type": "skill_doctor", "skills": details,
            "issues": issues, "warnings": warnings, "discovery": discovery}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("inventory", "check", "doctor"):
        command = commands.add_parser(name)
        command.add_argument("--home", type=Path, default=Path.home(), help="Home directory (default: current user)")
        command.add_argument("--project", action="append", type=Path, help="Explicit project directory; may be repeated")
        if name == "doctor":
            command.add_argument("--probe", choices=["all", *CLIENTS], help="Opt in to local client initialization")
            command.add_argument("--claude-bin", type=Path, help="Absolute path to a trusted Claude executable")
        if name == "check":
            command.add_argument("--maintenance-source", action="append", type=Path, default=[], help="Explicit project skills maintenance source; may be repeated")
    deploy = commands.add_parser("link")
    deploy.add_argument("--home", type=Path, default=Path.home())
    deploy.add_argument("--client", choices=CLIENTS, default="codex")
    deploy.add_argument("--name", action="append", required=True, help="Repository skill name; repeatable")
    deploy.add_argument("--dest", type=Path, help="Destination directory (default: selected client user directory)")
    deploy.add_argument("--apply", action="store_true", help="Create links after conflict checks")
    synchronize = commands.add_parser("sync", help="Preview missing user links for configured clients")
    synchronize.add_argument("--home", type=Path, default=Path.home())
    synchronize.add_argument("--client", choices=["all", *CLIENTS], default="all")
    synchronize.add_argument("--scope", choices=["user"], default="user")
    synchronize.add_argument("--apply", action="store_true", help="Create missing links after preflight")
    args = parser.parse_args(argv)
    root, home = root_dir(), args.home.expanduser().resolve()
    try:
        if args.command in ("inventory", "check", "doctor"):
            projects = list(dict.fromkeys(path.expanduser().resolve(strict=True) for path in args.project or []))
            if any(not project.is_dir() for project in projects):
                raise ValueError("Project is not a directory")
            declared = maintenance_paths(root, projects, args.maintenance_source) if args.command == "check" else set()
            if args.command == "doctor":
                if args.probe and home != Path.home().resolve():
                    parser.error("--probe cannot inspect a different --home")
                if args.claude_bin and (args.probe not in ("claude", "all") or not args.claude_bin.is_absolute()):
                    parser.error("--claude-bin needs an absolute path and --probe claude or all")
                result = doctor(root, home, projects, args.probe, args.claude_bin)
            else:
                result = inventory(root, home, projects) if args.command == "inventory" else check(root, home, projects, declared)
            code = 1 if result.get("issues") else 0
        elif args.command == "sync":
            result = sync(root, home, args.client, args.apply)
            code = int(any(map(link_failed, result["clients"].values())))
        else:
            dest = args.dest or home / USER_DIRS[args.client] / "skills"
            result = link(root, home, dest, args.name, args.apply, args.client)
            code = int(link_failed(result))
    except (OSError, ValueError):
        result = {"schema_version": 1, "type": "error", "error": "Skill operation could not be completed"}
        code = 1
    sys.stdout.buffer.write((json.dumps(result, ensure_ascii=False) + "\n").encode("utf-8"))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
