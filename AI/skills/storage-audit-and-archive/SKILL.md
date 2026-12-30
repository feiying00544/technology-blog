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

For ordinary independent-build candidates, use the go-tool dual-mode route below; do not require a formal manifest, dry-run, receipt, or recovery record for proven private rebuildable items. Keep sensitive, shared, unknown, unique offline, and unproved items retained. For important non-rebuildable or interrupted material, group candidates by verified source volume and use the complete recoverable lifecycle: each group gets its own batch, manifest, dry-run, approval digest, receipt, and recovery record.

On Windows, a suggested destination is `<source-volume-root>\tmp\<project>-archive\<batch>\`, such as `C:\tmp\mini-game-archive\<batch>\`. A source on F: needs its own verified F: destination. Drive letters are examples and do not prove volume identity. Verify the actual volume and ordinary, non-reparse ancestors at both endpoints. On other systems, verify that both endpoints share the same mount. Do not infer payload roots from repository paths, prior payload locations, or existing ZIP files.

If the proposed destination is on another volume, propose a compliant destination on the source volume. Stop if none is available. Do not substitute ZIP, copy-delete, ACL changes, or weaker checks. A ZIP can be a separately authorized backup and does not constitute a formal archive or release source capacity.

## Review before action

Route proven private rebuildable output from a finished independent-build batch to the ordinary workflow below, which reviews selected content and checks unselected entries by metadata only. The independent workbench must not hash or open unselected protected content as a prerequisite. Keep sensitive, shared, unknown, incomplete, and unique offline items retained. For formal recoverable work, prepare an exact per-file proposal with mapping, evidence, keeper and recovery path, and separate payload/control counts.

For an audit or replay, finish with the findings. For movement, verify that current capabilities support the operation and format. Before archive-mode import obtain approval covering the exact list, mappings, payload roots, control-state root and control-record writes. Reconcile and inspect the normalized manifest, then dry-run. Require approval for the exact valid plan digest before execution, resume or restore. A new digest needs new approval. Keep supplements in separate batches.

## Independent go-tool build output

The independent build is an optional workbench mode whose runs have private caches and output under an explicitly selected batch. The workbench starts the selected run executable, which may access shared application data. Inspect the selected run in metadata-only mode and use the bridge selection flow to classify ordinary, recoverable, or retained entries. Ordinary candidates use the revision-2 workflow below; only separately approved important items use the formal CSV workflow. Do not run the full legacy CSV review against unselected protected content. Finish an active batch only after the user ends its use; do not select a global newest run.

## Ordinary mode for finished independent builds

Windows go-tool 1.7.0 implements ordinary archive contract revision 2. For each operation, the workbench validates the selected runtime batch executable SHA-256 and capabilities; the local pin is selected at run time and is not embedded in this Skill. Use only a selected runtime whose live archive capabilities report ordinaryArchive schema 1 / contractRevision 2 and sourceExecutableGuard, selectedContentHash, unselectedMetadataOnly, directoryHandleGuard, and singleOversizeEntry all true. Versions 1.5/1.6 do not support ordinary archive, and the standard build capacity gate must not be bypassed by substituting a release runtime.

In the workbench, explicitly select a separate active tool batch and finished source batch. Validate the tool batch protected receipt, executable SHA-256, batch lease and required capabilities from both CLIs; the tool and source batch must differ. Never select a bare executable or global latest. The workbench validates the DPAPI-bound finished record and lease; the Go CLI does not claim same-user malicious-forgery protection.

The source batch may contain only proven private rebuildable entries for ordinary handling. Sensitive paths remain retained; unselected entries receive metadata-only checks. The executable requires the explicit rebuildability attestation. A single file above the usual 64 MiB chunk target may occupy its own chunk. Chunks normally target 128 entries or 64 MiB, while registration is checked under lock; no lock-duration guarantee is made. Mixed batches must complete and reconcile ordinary entries first; only after that may important non-rebuildable items enter the separately confirmed recoverable lifecycle with their own list and plan.

Use ordinary-review, ordinary-execute, and ordinary-status only after capability checks. Review uses exact mappings. The workbench seals the selection and asks once for the precise ordinary approval digest. Execution uses short lock-held chunks normally targeting 128 entries or 64 MiB; a larger single file may occupy its own chunk. Registration is rechecked while locked, with no lock-duration guarantee. Conflicts stop processing; no overwrite, ACL change, or auto-restore. After any non-completed result, call ordinary-status and report its verified counts. A partial result with endpoint_unconfirmed means the moved count reflects only independently verified endpoints, not total actual moves; preserve and inspect state before another action. Save selection path, selection SHA-256 and approval digest; reopen only through the workbench explicit selection and pin fields.

The current documented test evidence is limited to isolated synthetic roots; it does not establish acceptance on a real control root. Apply the selected runtime capability checks, project rules, authorization, and current preflight results to any proposed operation; do not report a real-root pass without evidence.
## Check completion

For ordinary work, always call ordinary-status after execution, especially for partial or failed outcomes; report only status-verified moved, pending and conflict counts. Reopen only by selecting the saved selection path and entering its independently retained SHA-256 and ordinary approval digest. Ordinary mode has no automatic recovery. For formal recoverable work, reconcile the manifest, receipt and endpoints. For archive, verify source absence and destination path, size and hash; for restore, verify reverse mapping. Count remaining sources, both-present, both-missing, mismatched and unreadable items separately. Recheck keepers, protected items and recovery records before declaring completion. Report partial or conflicting results explicitly. After interruption preserve the original records, diagnose any incomplete progress and recheck the plan before retrying. Never add new files to a partially completed batch.

Keep client discovery as a reference to the canonical Skill source; do not maintain a second Skill body in a client cache.


For manual cleanup after an audit, follow [session binding](references/manual-cleanup.md) when the local helper and applicable project rules permit it. The session registers and previews the exact reviewed list and saves a pin only after independent review and authorization. Return the single manual command to the user. Never run the interactive menu or confirm deletion for the user. For directory cleanup, follow the separate preview and independently reviewed seal workflow in the same reference. Preserve roots and non-candidates.

## Historical receipt review

Use the canonical `AI/tools/storage_receipt_review.py` only to check explicitly supplied historical evidence. It reads the listed manifest-members CSV, receipt JSONL files, and (for sequence format) verification index; it does not open recorded endpoints, rescan files, authorize movement, or establish current state. Supply the independently recorded SHA-256 of the original members file, including the compressed bytes when the input is `.gz`. Inputs must be ordinary local files with no symlink/junction ancestors, a single hard link, and at most 512 MiB each; expanded gzip is also capped at 512 MiB. The tool prints a compact JSON result and returns nonzero with a blocked result for invalid, inconsistent, unavailable, or oversized evidence.

For `--format sequence`, pass the members, original manifest SHA-256, and either exactly one receipt or exactly three receipts (initial interrupted log, designated repair log, resumed log), plus `--verification`; an optional `--verification-sha256` independently anchors the verification index. For `--format chunk`, pass exactly one receipt and a lexical absolute `--source-root`; the root is not opened. An optional `--receipt-sha256` independently anchors that receipt. Do not mix format-specific flags. `authorization` is always `none`; `consistent` means only that supplied historical records agree under the implemented contract.

The sequence format checks manifest and receipt identities, intent/result ordering, completed totals, and one specific interrupted-repair chain: the initial interrupted log, the repair chain for its pending sequence, and the resumed log are bound to the same manifest sequence and hash evidence. Completed and repaired sequence numbers count once across those records; duplicates, missing links, or an unclosed intent block the check. This is historical compatibility logic, not a new Go restore operation. The chunk format checks the complete mapping and verified result chunks. Both report historical evidence only; neither rechecks endpoints. A successful check does not prove current file presence, ACL state, provenance, approval, or recoverability. Keep the full `restore-map.json` as the expected mapping and distinguish it from compact `restore-success-<approval-digest>.jsonl` indexes, which record verified successes for one approval. Do not treat expected mappings or an index alone as completed restoration. A new approval creates its own success index; preserve prior indexes and receipts. Any unclosed intent, incomplete mapping, mismatch, or inconsistent evidence blocks a completion claim and requires reconciliation before further action.
