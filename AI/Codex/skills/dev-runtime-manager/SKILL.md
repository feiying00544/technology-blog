---
name: dev-runtime-manager
description: Inspect local port occupancy and manage a development process started through the Windows runtime broker. Use when a user requests a local preview or development server lifecycle action.
---

# Development Runtime Manager

Use for a user-requested local development server or preview process. This skill does not authorize starting or stopping a process by itself. Read project startup instructions and preserve services that belong to the user or another task.

## Locate the manager and protect its record

Resolve this `SKILL.md` to its physical file path, following links or junctions, then locate `../../tools/runtime_manager.py` from the skill directory. Do not resolve it from the current working directory or assume the skill lives in this repository. Confirm the helper is available before use.

The runtime record is a sensitive control capability sealed with Windows DPAPI. Store the new record file in a user-private location outside every repository; do not commit, share, or overwrite it. DPAPI does not protect against malicious code running as the same user, and this tool is not a command sandbox. The Windows broker retains a native handle to one directly started process and does not save command arguments or process output. It does not manage a process tree.

## Inspect, start, check, and stop

- Inspect the requested port with `port --port PORT` before starting. Occupancy only says that a listener exists; it does not establish that the listener belongs to this task. Never terminate a process by port or PID.
- Start only the explicit program and arguments the user requested, from the project's actual working directory, using a new private `--record` path. The program is launched directly, without an implicit shell.
- Treat a successful start as `spawned`, not proof that the service is ready. Use `status --record FILE` to check the recorded direct process. When useful, add `--health-url` only for a loopback URL on the port confirmed for that record, and only when its GET request is known to have no side effects. Report process status separately from the health result. Do not allow proxy settings to redirect the health request.
- Stop only a process tracked by the matching record, and only when the user requested the stop or authorized cleanup. If the project provides a safe graceful-shutdown flow, prefer it when available and within that authorization. `stop --record FILE` forcefully calls Windows `TerminateProcess` on the recorded direct process. It does not enumerate or stop the process tree; do not assume child processes exited or survived. After stopping, recheck the actual process status and port. If ownership is uncertain or there is no matching record, preserve the process and report the ambiguity.
- The `port` command is observational and does not grant permission to stop the listener. Preserve unrelated user services.

## PowerShell example

From the repository root, substitute the project path and the exact local command for the current project:

```powershell
$tool = 'AI\Codex\tools\runtime_manager.py'
$record = Join-Path $env:LOCALAPPDATA ("codex-runtime-" + [guid]::NewGuid().ToString('N') + '.json')
python -B $tool port --port 8765
python -B $tool start --cwd '<project-root>' --port 8765 --record $record -- python -B -m http.server 8765 --bind 127.0.0.1
python -B $tool status --record $record --health-url 'http://127.0.0.1:8765/'
```

Only when the user authorizes stopping this recorded process, run:

```powershell
python -B $tool stop --record $record
```

This is a forceful stop of the recorded direct process. Verify the process and port afterward; child-process state is not inferred.
