---
name: storage-audit-and-archive
description: Audit storage, trace keepers and recovery paths, and review an explicitly scoped archive or session replay. Use for storage and archive decisions, not routine file edits or asset-version tracking alone.
---

# Storage Audit and Archive

Help the user reach the stated storage or recovery goal. First establish whether they want an audit, capacity estimate, relocation, archive review, replay, or restore. Do not turn an investigation into cleanup, or treat an archive request as permission to delete.

## Establish scope and evidence

- Read the applicable project rules and select exact roots, volumes, and any requested history. If the request is ambiguous and different scopes could change the outcome, clarify before inspecting those scopes. Paths, names, timestamps, and sizes can reveal private information; report only what is needed.
- Default to read-only inspection. Do not open credentials, databases, personal records, browser profiles, or application state unless the request specifically requires it and the safe read path is clear.
- For each candidate, establish repository state, dependencies and callers, current runtime or application use, lost verification evidence, and the exact surviving keeper or authoritative input. A filename, date, ignore rule, duplicate group, or matching hash does not prove a file is disposable or identify the keeper.
- Keep unknown provenance, ownership, use, completeness, and recovery facts unknown. Distinguish logical bytes, allocated bytes, and free capacity. Never claim that an estimate or same-volume move releases payload space.
- Preserve source files and accepted evidence. No scan, estimate, review report, import, reconciliation, or dry-run authorizes a move. Never delete, overwrite, or use a copy-delete fallback.

## Choose the relevant workflow

- For a local directory inventory or manifest review, read [read-only storage review](references/storage-review.md). Its `storage_inspector.py` workflow never moves or deletes files.
- For a current-session archive review, selected-thread replay, or new session-linked archive, read [session-linked archive review](references/session-archive.md). A session locator is context, not a CLI argument or authorization.
- The Python inspector is a repository-local, read-only tool and does not require or invoke the Go package. For an explicitly selected legacy Go archive adapter on Windows, regardless of the project's language, read [Go tool compatibility](references/go-tool-compatibility.md) before resolving the same-named user installation or inspecting archive capabilities.
- For provenance, official versions, source references, or batch material approval, use `asset-workflow` when available. Archive classification still needs its own keeper, usage, and recovery evidence.

## Review before action

Prepare an exact, per-file proposal with source and destination mapping, measurement type, evidence, reason, keeper, recovery or regeneration procedure, and separate counts for payload versus control records. Keep retained, protected, historical replay, rebuildable output, acceptance evidence, and unknown items distinct.

Only use an existing archive tool after current capabilities confirm the selected operation and format. Before an archive-mode import, present and obtain approval for the exact candidate list, payload roots, control-state root, and planned control-record writes. After import, reconcile and inspect the normalized manifest, then dry-run. Review the resulting plan and obtain authorization for its exact valid digest before execute, resume, or restore; a candidate-list approval alone does not approve a plan. After interruption, reconcile the original batch and verify what moved; do not add newly found files to its manifest. A supplement needs its own reviewed batch. Restore requires its own supported plan and digest approval.

Keep an existing same-named runtime package intact; do not use an older package to overwrite the global entry.
