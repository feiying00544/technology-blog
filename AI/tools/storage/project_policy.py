"""Exact ordinary-session endpoints for the three configured project roots.

These lexical checks do not prove ownership, authorization, or filesystem safety.
Callers must validate live identities and the producer handoff separately.
"""
from dataclasses import dataclass
import json
import ntpath
from pathlib import Path
import re
import stat


POLICY_VERSION = 1
_SESSION = re.compile(r"session-[a-z0-9][a-z0-9_-]{0,95}\Z")
_ALLOWED = {
    r"f:\code\mini-game": ("mini-game", ("resource/verify",)),
    r"f:\code\go-tool": ("go-tool", ("verify", "output")),
    r"h:\code\education_project": ("education_project", ("verify", "output")),
}
_POLICY_FILES = ("mini-game.json", "go-tool.json", "education_project.json")


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate policy field")
        result[key] = value
    return result


def _parse_policy(raw):
    if not isinstance(raw, bytes) or len(raw) > 4096:
        raise ValueError("invalid policy size")
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_object)
    except (UnicodeError, json.JSONDecodeError) as error:
        raise ValueError("invalid policy JSON") from error
    if not isinstance(data, dict) or set(data) != {"schema", "policy_version", "project", "root", "areas"}:
        raise ValueError("invalid policy fields")
    if (type(data["schema"]) is not int or data["schema"] != 1 or
            type(data["policy_version"]) is not int or data["policy_version"] != POLICY_VERSION or
            not isinstance(data["root"], str) or ntpath.normpath(data["root"]) != data["root"]):
        raise ValueError("invalid policy version or root")
    root = ntpath.normcase(data["root"])
    allowed = _ALLOWED.get(root)
    areas = data["areas"]
    if (allowed is None or data["project"] != allowed[0] or not isinstance(areas, list) or not areas or
            any(not isinstance(area, str) or area not in allowed[1] for area in areas) or
            len(set(areas)) != len(areas)):
        raise ValueError("policy exceeds approved scope")
    return root, (allowed[0], tuple(areas))


def _load_policies():
    root = Path(__file__).parent / "policies"
    result = {}
    for name in _POLICY_FILES:
        path = root / name
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400 or info.st_size > 4096:
            raise ValueError("unsupported policy file")
        with path.open("rb") as stream:
            raw = stream.read(4097)
        project_root, policy = _parse_policy(raw)
        if project_root in result:
            raise ValueError("duplicate policy root")
        result[project_root] = policy
    if set(result) != set(_ALLOWED):
        raise ValueError("incomplete policies")
    return result


_PROJECTS = _load_policies()
_BATCH_AREAS = {
    "verify": "verify",
    "output": "output",
    "resource-verify": "resource/verify",
}


@dataclass(frozen=True)
class SessionScope:
    project: str
    root: str
    area: str
    task: str
    source: str
    archived: str
    policy_version: int = POLICY_VERSION


def project_for_root(root):
    if not isinstance(root, str) or not ntpath.isabs(root) or ntpath.normpath(root) != root or root.startswith("\\\\"):
        raise ValueError("root must be an exact configured absolute path")
    project = _PROJECTS.get(ntpath.normcase(root))
    if project is None:
        raise ValueError("unsupported project root")
    return project[0]


def session_scope(root, area, task):
    """Return lexical endpoints for one configured project and session."""
    if not isinstance(root, str) or not isinstance(area, str) or not isinstance(task, str):
        raise ValueError("root, area and task must be strings")
    # Reject aliases and normalization rather than silently changing the scope.
    project_for_root(root)
    project = _PROJECTS[ntpath.normcase(root)]
    if area not in project[1] or not _SESSION.fullmatch(task):
        raise ValueError("unsupported project, area or session")
    base = ntpath.join(root, *area.split("/"))
    if project[0] == "mini-game":
        source = ntpath.join(base, task)
        archived = ntpath.join(base, "archived-" + task)
    else:
        source = ntpath.join(base, "active", task)
        archived = ntpath.join(base, "archived", task)
    return SessionScope(project[0], root, area, task, source, archived)


def batch_id(scope):
    """Identify one scope without accepting a path as a batch selector."""
    expected = session_scope(scope.root, scope.area, scope.task)
    if scope != expected:
        raise ValueError("inconsistent session scope")
    return scope.area.replace("/", "-") + "--" + scope.task


def scope_from_batch(root, batch):
    if not isinstance(batch, str) or "--session-" not in batch:
        raise ValueError("invalid batch selector")
    prefix, suffix = batch.split("--session-", 1)
    area = _BATCH_AREAS.get(prefix)
    if area is None:
        raise ValueError("invalid batch selector")
    return session_scope(root, area, "session-" + suffix)
