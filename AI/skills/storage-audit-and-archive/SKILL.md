---
name: storage-audit-and-archive
description: Audit storage, trace keepers and recovery paths, and review an explicitly scoped archive or session replay. Use for storage and archive decisions, not routine file edits or asset-version tracking alone.
---

# Storage Audit and Archive

The canonical source for this Skill is maintained in the technology-blog AI/skills tree; client discovery entries must reference that source rather than maintain separate copies. Keep project-specific runtime notes in the applicable project reference.

Help the user reach the stated storage or recovery goal. First establish whether they want an audit, capacity estimate, relocation, archive review, replay, or restore. Do not turn an investigation into cleanup, or treat an archive request as permission to delete.

## Establish scope and evidence

- Read the applicable project rules and select exact roots, volumes, and any requested history. If the request is ambiguous and different scopes could change the outcome, clarify before inspecting those scopes. Paths, names, timestamps, and sizes can reveal private information; report only what is needed.
- Default to read-only inspection. Do not open credentials, databases, personal records, browser profiles, or application state unless the request specifically requires it and the safe read path is clear.
- For each candidate, establish repository state, dependencies and callers, current runtime or application use, lost verification evidence, and the exact surviving keeper or authoritative input. A filename, date, ignore rule, duplicate group, or matching hash does not prove a file is disposable or identify the keeper.
- Keep unknown provenance, ownership, use, completeness, and recovery facts unknown. Distinguish logical bytes, allocated bytes, and free capacity. Never claim that an estimate or same-volume move releases payload space.
- Preserve source files and accepted evidence. No scan, estimate, review report, import, reconciliation, or dry-run authorizes a move. Never delete, overwrite, or use a copy-delete fallback.

## Choose the relevant workflow

- For a local directory inventory or manifest review, read [read-only storage review](references/storage-review.md). Use `storage_inspector.py --v2` for bounded, resumable metadata inventories across explicitly selected roots; use its V1 interface for the existing asset-manifest review contract. Both workflows are read-only and never move or delete files. After verifying a V2 inventory, `--v2 classify` accepts repeated profile mappings by `root_id` (unmapped sources default to `generic`); optional `--repo` binds an exact Git worktree and repeated `--protect` marks protected paths. `--v2 incremental` compares two validated inventory reports against the exact current roots for a bounded metadata review. Classification and incremental review do not authorize operations.
- For Codex history growth or session-file metadata review, read [Codex history review](references/codex-history-review.md). Keep it separate from session artifact ownership and archive authorization.
- For decisions spanning review sessions, read [batch decisions](references/batch-decisions.md). Preserve evidence and separate review status from authorization.
- For incremental V2 evidence reuse and selected hashes, read [incremental review](references/incremental-review.md). Formal action still requires current validation and approval.
- For Windows or application storage, read [Windows storage](references/windows-storage.md). Preserve active data and use the owning application's supported procedures.
- For inventory cost and coverage limits, read [inventory overhead](references/inventory-overhead.md). Reuse valid evidence and report review costs separately.
- For go-tool test storage or historical stage evidence, read [go-tool storage history](references/go-tool-test-storage.md). Revalidate current scope and capabilities before use.
- For a current-session archive review, selected-thread replay, or new session-linked archive, read [session-linked archive review](references/session-archive.md). A session locator is context, not a CLI argument or authorization.
- Identify the loaded Skill through its canonical source reference. The Python inspector and Go CLI are separate tools with separate contracts. For Go CLI operations, read [Go tool compatibility](references/go-tool-compatibility.md) and [CLI workflows](references/cli-workflows.md); for client discovery and canonical-source maintenance, read [deployment and discovery](references/deployment.md).
- For provenance, official versions, source references, or batch material approval, use `asset-workflow` when available. Archive classification still needs its own keeper, usage, and recovery evidence.

## Archive roots

Group candidates by verified source volume. Give each group its own batch, manifest, dry-run, approval digest, receipt, and recovery record. Establish `sourceRoot` and `destinationRoot` for each group. Establish `stateRoot` independently from the user's scope or verified formal records. Reuse the single valid active control root when applicable. It may reside on a different volume if explicitly authorized. Do not infer it from a payload directory or move its records with the payload.

On Windows, a suggested destination is `<source-volume-root>\tmp\<project>-archive\<batch>\`, such as `C:\tmp\mini-game-archive\<batch>\`. A source on F: needs its own verified F: destination. Drive letters are examples and do not prove volume identity. Verify the actual volume and ordinary, non-reparse ancestors at both endpoints. On other systems, verify that both endpoints share the same mount. Do not infer payload roots from repository paths, prior payload locations, or existing ZIP files.

If the proposed destination is on another volume, propose a compliant destination on the source volume. Stop if none is available. Do not substitute ZIP, copy-delete, ACL changes, or weaker checks. A ZIP can be a separately authorized backup and does not constitute a formal archive or release source capacity.

## Review before action

Prepare an exact, per-file proposal with source and destination mapping, measurement type, evidence, reason, keeper, recovery or regeneration procedure, and separate counts for payload versus control records. Keep retained, protected, historical replay, rebuildable output, acceptance evidence, and unknown items distinct.

For an audit or replay, finish with the findings. For movement, verify that current capabilities support the operation and format. Before archive-mode import obtain approval covering the exact list, mappings, payload roots, control-state root and control-record writes. Reconcile and inspect the normalized manifest, then dry-run. Require approval for the exact valid plan digest before execution, resume or restore. A new digest needs new approval. Keep supplements in separate batches.

## Independent go-tool build output

The independent build is an optional workbench mode whose runs have private caches and output under an explicitly selected batch. The workbench starts the selected run's executable directly, and its use may access shared application data. For each selected batch, run `review --run-dir PATH` and use its CSV only when the result reports `state: finished`. On `error`, stop and investigate without attempting `finish`. An `active` batch may still be in use. Run `finish` only after the user explicitly ends use of that batch, then review it again. A temporary stop or end of session does not grant that authorization. Follow the [independent build candidate workflow](references/cli-workflows.md#independent-build-candidate-review), then the existing archive approval lifecycle. No run selection, CSV, review, or dry-run authorizes movement. Never select a global newest run or automatically import, move, resume, restore, or delete files.

## Check completion

For each batch, reconcile the original manifest, receipt and both endpoints, including after a zero exit. For archive, verify each source is absent and each destination has the expected path, size and hash. For restore, verify the reverse mapping and absence at the archive endpoint. Count remaining sources, both-present, both-missing, mismatched and unreadable items separately. Recheck keepers, protected items and recovery records before declaring completion. Report partial or conflicting results explicitly. After interruption preserve the original records, diagnose any incomplete progress and recheck the plan before retrying. Never add new files to a partially completed batch.

Keep client discovery as a reference to the canonical Skill source; do not maintain a second Skill body in a client cache.


For manual cleanup after an audit, follow [session binding](references/manual-cleanup.md) when the local helper and applicable project rules permit it. The session registers and previews the exact reviewed list and saves a pin only after independent review and authorization. Return the single manual command to the user. Never run the interactive menu or confirm deletion for the user. For directory cleanup, follow the separate preview and independently reviewed seal workflow in the same reference. Preserve roots and non-candidates.

## Historical receipt review

Use the canonical `AI/tools/storage_receipt_review.py` only to check explicitly supplied historical evidence. It reads the listed manifest-members CSV, receipt JSONL files, and (for sequence format) verification index; it does not open recorded endpoints, rescan files, authorize movement, or establish current state. Supply the independently recorded SHA-256 of the original members file, including the compressed bytes when the input is `.gz`. Inputs must be ordinary local files with no symlink/junction ancestors, a single hard link, and at most 512 MiB each; expanded gzip is also capped at 512 MiB. The tool prints a compact JSON result and returns nonzero with a blocked result for invalid, inconsistent, unavailable, or oversized evidence.

For `--format sequence`, pass the members, original manifest SHA-256, and either exactly one receipt or exactly three receipts (initial interrupted log, designated repair log, resumed log), plus `--verification`; an optional `--verification-sha256` independently anchors the verification index. For `--format chunk`, pass exactly one receipt and a lexical absolute `--source-root`; the root is not opened. An optional `--receipt-sha256` independently anchors that receipt. Do not mix format-specific flags. `authorization` is always `none`; `consistent` means only that supplied historical records agree under the implemented contract.

The sequence format checks manifest and receipt identities, intent/result ordering, completed totals, and one specific interrupted-repair chain: the initial interrupted log, the repair chain for its pending sequence, and the resumed log are bound to the same manifest sequence and hash evidence. Completed and repaired sequence numbers count once across those records; duplicates, missing links, or an unclosed intent block the check. This is historical compatibility logic, not a new Go restore operation. The chunk format checks the complete mapping and verified result chunks. Both report historical evidence only; neither rechecks endpoints. A successful check does not prove current file presence, ACL state, provenance, approval, or recoverability. Keep the full `restore-map.json` as the expected mapping and distinguish it from compact `restore-success-<approval-digest>.jsonl` indexes, which record verified successes for one approval. Do not treat expected mappings or an index alone as completed restoration. A new approval creates its own success index; preserve prior indexes and receipts. Any unclosed intent, incomplete mapping, mismatch, or inconsistent evidence blocks a completion claim and requires reconciliation before further action.
