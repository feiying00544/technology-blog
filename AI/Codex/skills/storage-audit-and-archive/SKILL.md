---
name: storage-audit-and-archive
description: Audit storage, trace keepers and recovery paths, and review an explicitly scoped archive or session replay. Use for storage and archive decisions, not routine file edits or asset-version tracking alone.
---

# Storage Audit and Archive

The canonical source for this Skill is maintained in the technology-blog AI/Codex/skills tree; client discovery entries must reference that source rather than maintain separate copies. Keep project-specific runtime notes in the applicable project reference.

Help the user reach the stated storage or recovery goal. First establish whether they want an audit, capacity estimate, relocation, archive review, replay, or restore. Do not turn an investigation into cleanup, or treat an archive request as permission to delete.

## Establish scope and evidence

- Read the applicable project rules and select exact roots, volumes, and any requested history. If the request is ambiguous and different scopes could change the outcome, clarify before inspecting those scopes. Paths, names, timestamps, and sizes can reveal private information; report only what is needed.
- Default to read-only inspection. Do not open credentials, databases, personal records, browser profiles, or application state unless the request specifically requires it and the safe read path is clear.
- For each candidate, establish repository state, dependencies and callers, current runtime or application use, lost verification evidence, and the exact surviving keeper or authoritative input. A filename, date, ignore rule, duplicate group, or matching hash does not prove a file is disposable or identify the keeper.
- Keep unknown provenance, ownership, use, completeness, and recovery facts unknown. Distinguish logical bytes, allocated bytes, and free capacity. Never claim that an estimate or same-volume move releases payload space.
- Preserve source files and accepted evidence. No scan, estimate, review report, import, reconciliation, or dry-run authorizes a move. Never delete, overwrite, or use a copy-delete fallback.

## Choose the relevant workflow

- For a local directory inventory or manifest review, read [read-only storage review](references/storage-review.md). It uses the [storage inspector](../../tools/storage_inspector.py) and adjacent `asset_inspector.py`; this Python workflow never moves or deletes files.
- For a current-session archive review, selected-thread replay, or new session-linked archive, read [session-linked archive review](references/session-archive.md). A session locator is context, not a CLI argument or authorization.
- Identify the loaded Skill through its canonical source reference. The Python inspector and Go CLI are separate tools with separate contracts. For Go CLI operations, read [Go tool compatibility](references/go-tool-compatibility.md) and [CLI workflows](references/cli-workflows.md); for client discovery and canonical-source maintenance, read [deployment and discovery](references/deployment.md).
- For provenance, official versions, source references, or batch material approval, use `asset-workflow` when available. Archive classification still needs its own keeper, usage, and recovery evidence.

## Review before action

Prepare an exact, per-file proposal with source and destination mapping, measurement type, evidence, reason, keeper, recovery or regeneration procedure, and separate counts for payload versus control records. Keep retained, protected, historical replay, rebuildable output, acceptance evidence, and unknown items distinct.

For an audit or replay, finish with the findings. For movement, verify that current capabilities support the operation and format. Before archive-mode import obtain approval covering the exact list, mappings, payload roots, control-state root and control-record writes. Reconcile and inspect the normalized manifest, then dry-run. Require approval for the exact valid plan digest before execution, resume or restore. A new digest needs new approval. Keep supplements in separate batches.

## Check completion

Reconcile the original manifest, receipt and both endpoints, including after a zero exit. Count verified arrivals, remaining sources, copies present at both ends, missing items, mismatches and unreadable items separately. Check path, size and hash before declaring an arrival. Report partial or conflicting results explicitly. After interruption preserve the original records, diagnose any incomplete progress and recheck the plan before retrying. Never add new files to a partially completed batch.

Keep client discovery as a reference to the canonical Skill source; do not maintain a second Skill body in a client cache.


For the go-tool workspace deployment, resolve the CLI and strategy asset through `output/skills/storage-audit-and-archive/` as described in the Go tool references. This location is specific to that workspace deployment, not a universal installation path.
