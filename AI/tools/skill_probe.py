"""Probe local Codex and Claude skill lists for skill_manager doctor without submitting a prompt."""

from collections import Counter
from contextlib import contextmanager
import json
import os
from pathlib import Path
import queue
import shutil
import subprocess
import threading
import time


@contextmanager
def channel(command, cwd, env):
    """Keep only protocol messages in memory and always close our own process."""
    process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL, cwd=cwd, env=env,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    messages = queue.Queue()

    def read():
        try:
            for line in process.stdout:
                try:
                    message = json.loads(line)
                except (ValueError, UnicodeError):
                    continue
                if isinstance(message, dict):
                    messages.put(message)
        finally:
            messages.put(None)

    def send(message):
        process.stdin.write(json.dumps(message).encode("utf-8") + b"\n")
        process.stdin.flush()

    def receive(matches):
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            try:
                message = messages.get(timeout=max(0.01, deadline - time.monotonic()))
            except queue.Empty:
                break
            if message is None:
                raise EOFError
            if matches(message):
                return message
        raise TimeoutError

    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    try:
        yield send, receive
    finally:
        try:
            process.stdin.close()
        except BrokenPipeError:
            pass
        try:
            process.wait(timeout=4)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
        reader.join(timeout=1)
        if not reader.is_alive():
            process.stdout.close()


def codex_skills(exe, project):
    with channel([exe, "app-server", "--listen", "stdio://"], project, os.environ.copy()) as (send, receive):
        send({"id": 1, "method": "initialize", "params": {
            "clientInfo": {"name": "skill_manager_doctor", "version": "1.0.0"}}})
        if "result" not in receive(lambda msg: msg.get("id") == 1):
            raise ValueError
        send({"method": "initialized", "params": {}})
        send({"id": 2, "method": "skills/list", "params": {"cwds": [str(project)], "forceReload": True}})
        rows = receive(lambda msg: msg.get("id") == 2)["result"]["data"]
        row = next(row for row in rows if Path(row["cwd"]).resolve() == project)
        if row.get("errors"):
            raise ValueError
        return row["skills"]


def claude_skills(exe, project):
    env = dict(os.environ, CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1", DISABLE_AUTOUPDATER="1",
               DISABLE_TELEMETRY="1")
    args = [exe, "--print", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
            "--no-session-persistence", "--settings", '{"disableAllHooks":true}', "--strict-mcp-config",
            "--mcp-config", '{"mcpServers":{}}', "--permission-mode", "plan"]
    with channel(args, project, env) as (send, receive):
        send({"type": "control_request", "request_id": "skill-list",
              "request": {"subtype": "initialize", "hooks": {}}})
        result = receive(lambda msg: msg.get("type") == "control_response"
                         and msg.get("response", {}).get("request_id") == "skill-list")["response"]
        if result["subtype"] != "success":
            raise ValueError
        return result["response"]["commands"]


def summarize(root, expected, entries, client):
    selected = [x for x in entries if x["name"] in expected]
    counts = Counter(x["name"] for x in selected)
    invalid = set()
    for item in selected:
        name = item["name"]
        if client == "codex":
            source = root / "AI" / "skills" / name / "SKILL.md"
            if not item.get("enabled", True) or Path(item["path"]).resolve() != source:
                invalid.add(name)
    missing = sorted(expected - set(counts))
    duplicates = sorted(name for name, count in counts.items() if count > 1)
    return {"status": "failed" if invalid or missing or duplicates else "passed",
            "expected": len(expected), "found": len(counts), "missing": missing,
            "duplicates": duplicates, "disabled_or_wrong_source": sorted(invalid),
            "verification": "names_and_paths" if client == "codex" else "command_names"}


def discover(root, projects, metadata, probe, claude_bin=None):
    rows = []
    for client in ("codex", "claude") if probe == "all" else (probe,):
        exe = claude_bin if client == "claude" and claude_bin else shutil.which(client)
        expected = {name for name, item in metadata.items()
                    if item.get("scope") == "user" and client in item.get("clients", [])}
        for project in projects:
            row = {"project": str(project), "client": client}
            rows.append(row)
            if not exe or not Path(exe).is_absolute() or not Path(exe).is_file():
                row.update(status="unavailable")
                continue
            if os.name == "nt" and Path(exe).suffix.lower() != ".exe":
                row.update(status="native_executable_required")
                continue
            try:
                entries = codex_skills(exe, project) if client == "codex" else claude_skills(exe, project)
                row.update(summarize(root, expected, entries, client))
            except (OSError, EOFError, KeyError, ValueError, TypeError, AttributeError,
                    StopIteration, subprocess.SubprocessError) as exc:
                row.update(status="unverified", error=type(exc).__name__)
    return {"status": "passed" if rows and all(r["status"] == "passed" for r in rows) else "failed",
            "results": rows}
