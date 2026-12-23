---
name: dev-runtime-manager
description: Check a Windows TCP port or start, inspect and stop a local development server through its Windows broker record. Use for process management, not browser-only preview checks.
---

# Development Runtime Manager

The broker requires native Windows Python, Windows TCP owner inspection and DPAPI. Check the actual process platform, including remote terminals and WSL. On other platforms do not run the broker or reinterpret a Windows record. Use project-approved read-only diagnostics such as `ss -ltn` on Linux or `lsof -nP -iTCP -sTCP:LISTEN` on macOS when available. Report the limitation, the observed listener and the project's documented startup and shutdown commands. Never infer ownership from a port alone.

Use for a user-requested local development server or preview process. This skill does not authorize starting or stopping a process by itself. Read project startup instructions and preserve services that belong to the user or another task.

## Locate the manager and protect its record

Resolve this `SKILL.md` to its physical file path, following links or junctions, then locate `../../tools/runtime_manager.py` from the skill directory. Do not resolve it from the current working directory or assume the skill lives in this repository. Confirm the helper is available before use.

The runtime record is a sensitive control capability sealed with Windows DPAPI. Store the new record file in a user-private location outside every repository; do not commit, share, or overwrite it. DPAPI does not protect against malicious code running as the same user, and this tool is not a command sandbox. The Windows broker retains a native handle to one directly started process and does not save command arguments or process output. It does not manage a process tree.

## Inspect, start, check, and stop

- An inspection request ends with the findings. Before an authorized start, check `port --port PORT`. Only `available` allows a start attempt. `occupied_or_unavailable` can mean a failed bind without a known listener. A free port can be taken between checks. Never terminate a process by port or PID.
- Resolve the requested program and arguments from the user or the project's documented startup command. Use the actual working directory and a fresh private `--record` path. The broker launches a direct program without a shell. If the broker is unavailable, preserve existing services and use only a permitted project alternative.
- Check `status --record FILE` after `spawned`. Report process status and readiness separately. Use `--health-url` only for a side-effect-free GET to `http://127.0.0.1:PORT/path` on the recorded port without credentials, query or fragment. The broker requires the direct process to own the listener. A child-owned listener can prevent this check even if the service is running. Do not bypass ownership checks or follow redirects.
- Stop only a process tracked by the matching record, and only when the user requested the stop or authorized cleanup. If the project provides a safe graceful-shutdown flow, prefer it when available and within that authorization. `stop --record FILE` forcefully calls Windows `TerminateProcess` on the recorded direct process. It does not enumerate or stop the process tree; do not assume child processes exited or survived. After stopping, recheck the actual process status and port. If ownership is uncertain or there is no matching record, preserve the process and report the ambiguity.

## PowerShell example

Substitute the resolved helper path, project directory and authorized command. Check each result before the next command.

```powershell
$tool = '<resolved-absolute-path-to-runtime_manager.py>'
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
