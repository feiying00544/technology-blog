---
name: storage-audit-and-archive
description: Audit storage, trace keepers and recovery paths, and review an explicitly scoped archive or session replay. Use for storage and archive decisions, not routine file edits or asset-version tracking alone.
---

# Storage Audit and Archive

## Codex storage cleanup routing

### Workbench pages

1 范围与扫描 provides project and scan clues only. It grants no deletion authority.
2 审阅批次与终端 → 已签批次统一选择 handles exact approved manual lists and independently signed disposition groups. 历史归档待审 is read-only.
3 普通归档来源 → 普通归档批次 lists ordinary archive batches only after handoff completes. Filter by project and batch. Without handoff there is no cleanup entry. Never infer readiness from a scan or ordinary task alone.

Use the go-tool desktop workbench Codex 存储清理 → 2 审阅批次与终端. Ordinary new rebuildable tasks use shared Python cli.py capabilities and its separately authorized run/list/manual workflow. They do not automatically enter the unified queue. A single disposable directory can use archive_task.py only with separate authorization. Registered compatible batches and separately signed manual-disposition groups appear under 已签批次统一选择. Select only explicitly authorized ready items. The user opens the unified preview terminal and confirms once after its recheck. Single-category entries remain collapsed for compatibility. Historical review is read-only. Unapproved, blocked, retained or unknown items stay untouched. The summary counts selected batches, files and directories separately. Do not add historical snapshot totals to the new queue or assume ordinary tasks are selected automatically.

For a new exact ordinary file list, the existing manual-v1 register → independent binding review and seal → read-only preview route remains available with explicit authorization. Follow [session binding](references/manual-cleanup.md) for parameters and protections. Keep original approved lists and independent pins bound to their exact scope. Fixed disposition groups support one round only. Never append items or replay consumed approvals. A read-only audit creates no authorization. Cancel before confirmation; after interruption preserve receipts and controls and verify endpoints before further decisions.


The canonical source for this Skill is maintained in the technology-blog AI/skills tree; client discovery entries must reference that source rather than maintain separate copies. Keep project-specific runtime notes in the applicable project reference.

Help the user reach the stated storage or recovery goal. First establish whether they want an audit, capacity estimate, relocation, archive review, replay, or restore. Do not turn an investigation into cleanup, or treat an archive request as permission to delete.

## Establish scope and evidence

- Read the applicable project rules and select exact roots, volumes, and any requested history. If the request is ambiguous and different scopes could change the outcome, clarify before inspecting those scopes. Paths, names, timestamps, and sizes can reveal private information; report only what is needed.
- Default to read-only inspection. Do not open credentials, databases, personal records, browser profiles, or application state unless the request specifically requires it and the safe read path is clear.
- For each candidate, establish repository state, dependencies and callers, current runtime or application use, lost verification evidence, and the exact surviving keeper or authoritative input. A filename, date, ignore rule, duplicate group, or matching hash does not prove a file is disposable or identify the keeper.
- Keep unknown provenance, ownership, use, completeness, and recovery facts unknown. Distinguish logical bytes, allocated bytes, and free capacity. Never claim that an estimate or same-volume move releases payload space.
- Preserve source files and accepted evidence. No scan, estimate, review report, import, reconciliation, or dry-run authorizes a move. Never delete, overwrite, or use a copy-delete fallback.

## Closing a session

At closeout report the exact page and category, project and batch names, filter terms, relevant paths, counts, logical space and status for ready, retained, blocked and review-only items, and the user action required. State explicitly when nothing is registered, authorized or ready. Distinguish keeper retention from verified restoration and historical manifest relocation. Report logical bytes separately from measured volume free-space change. Do not register or execute merely to produce a report.


Reuse matching evidence and task selections. Keep diagnostics in memory. Do not start another build, checkout, registration or inventory to close a session. Preserve maintained tests, unique evidence, reusable tools, recovery records and unknowns. Busy resources block only their own operation.

For **one new disposable task directory** on Windows, use [archive_task.py](../../tools/archive_task.py) only when the exact move is authorized, the sole owner has finished writing and established that the entire directory is disposable, and project rules support the route. Exclude historical or mixed folders, links, retained tests, build batches, worktrees and control records. The tool does not infer ownership or inspect nested contents. Preserve the source if anything is uncertain.

| Project | Area | Source → destination under area |
| --- | --- | --- |
| go-tool, education_project | `verify` or `output` | `active/session-<id>` → `archived/session-<id>` |
| mini-game | `resource/verify` | `session-<id>` → `archived-session-<id>` |

From the actual project root, set `$archiveTask` to the resolved absolute script path relative to the physical Skill directory. Select the exact task. The suffix after `session-` starts with a lowercase ASCII letter or digit and contains up to 96 lowercase ASCII letters, digits, underscores or hyphens. This command performs the rename. Do not add a formal dry-run, permission audit, approval round or receipt for this already authorized operation.

```powershell
python -I -B $archiveTask --area verify --task $exactTask --archive-owned-disposable
```

Exit 0 verifies this rename. Exit 1 reports only source absence with destination present. Exit 2 needs endpoint inspection. Never blindly retry. This same-volume move neither deletes files nor frees payload space. Use the user-operated cleanup feature separately.

## Choose the relevant workflow

- For a local directory inventory or manifest review, read [read-only storage review](references/storage-review.md). Use `storage_inspector.py --v2` for bounded, resumable metadata inventories across explicitly selected roots; use its V1 interface for the existing asset-manifest review contract. Both workflows are read-only and never move or delete files. After verifying a V2 inventory, `--v2 classify` accepts repeated profile mappings by `root_id` (unmapped sources default to `generic`); optional `--repo` binds an exact Git worktree and repeated `--protect` marks protected paths. `--v2 incremental` compares two validated inventory reports against the exact current roots for a bounded metadata review. Classification and incremental review do not authorize operations.
- For Codex history growth or session-file metadata review, read [Codex history review](references/codex-history-review.md). Keep it separate from session artifact ownership and archive authorization.
- For decisions spanning review sessions, read [batch decisions](references/batch-decisions.md). Preserve evidence and separate review status from authorization.
- For incremental V2 evidence reuse and selected hashes, read [incremental review](references/incremental-review.md). Formal action still requires current validation and approval.
- For Windows or application storage, read [Windows storage](references/windows-storage.md). Preserve active data and use the owning application's supported procedures.
- For inventory cost and coverage limits, read [inventory overhead](references/inventory-overhead.md). Reuse valid evidence and report review costs separately.
- For go-tool test storage or historical stage evidence, read [go-tool storage history](references/go-tool-test-storage.md). Revalidate current scope and capabilities before use.
- For a current-session archive review, selected-thread replay, or new session-linked archive, read [session-linked archive review](references/session-archive.md). A session locator is context, not a CLI argument or authorization.
- Identify the loaded Skill through its canonical source reference. Current disk inspection and ordinary session workflows use the shared Python tools under `AI/tools/storage/`; inspect `capabilities` before relying on command availability or limits. `formal_cli.py` is currently read-only. Go-backed formal archive paths are historical compatibility only and must not start automatically. For legacy Go CLI operations, read [Go tool compatibility](references/go-tool-compatibility.md) and [CLI workflows](references/cli-workflows.md); for client discovery and canonical-source maintenance, read [deployment and discovery](references/deployment.md).
- For provenance, official versions, source references, or batch material approval, use `asset-workflow` when available. Archive classification still needs its own keeper, usage, and recovery evidence.

## Archive roots

## Shared Python storage tools

The current shared tools are maintained in the canonical technology-blog `AI/tools/storage/` source and run directly with Python. Query `capabilities` for `cli.py` and `disk_cli.py`, then honor their reported commands, limits and read/write flags. `disk_cli.py` is read-only. Consult `formal_cli.py --help` for read-only historical-control inspection. `formal_service.py` implements the gated `python-formal-v1` protocol. The deployed workbench photo bridge offers read-only preview; photo execution remains disabled. Keep formal history separate from ordinary tasks. The user performs any authorized manual deletion. The Go CLI modules are retired and must not be started as a fallback. Only the user may confirm an authorized execution.

For ordinary new tasks, `cli.py` supports `run`, `list`, and `manual` workflows backed by `.local/archive/ordinary-session-v1`. Persist only the minimum independently signed identity for each batch. `run` requires `--owned-rebuildable` and only starts a producer for a freshly created task; `--wait-seconds` defaults to 60 and accepts 1–86400 seconds. It waits only for that producer. Timeout does not kill the process or automatically resume it; never launch a producer against an existing session or use run as a closeout retry. A busy producer blocks handoff. Manual cleanup takes one user confirmation for the selected batch, produces no per-file receipts, and does not fsync. An ignore rule alone never proves that a file is disposable.

Use `verify` or `output` for go-tool and education_project tasks. MiniBattle tasks use `resource/verify` only.

Example shape for a user-selected development task only (replace absolute placeholders and choose the producer explicitly; never run it merely to close a session):

```powershell
python -I -B AI/tools/storage/cli.py run --project-root '<absolute-project-root>' --area output --task 'session-example-001' --owned-rebuildable --wait-seconds 60 -- '<absolute-producer-executable>' '<arg>'
```

`archive_task.py` remains a separate, already authorized operation for one known, regenerable, exclusively owned directory: one same-volume rename, with no registration or preview. It does not infer disposability and does not grant deletion authority. Do not automatically add these renamed directories to ordinary session cleanup.

The historical seven-file cleanup implementation is retained in the canonical storage tool tree behind its thin legacy host entry points. Existing signed records and their original paths remain immutable; never downgrade, migrate, or reinterpret them as ordinary-session-v1 records.

For go-tool private rebuildable caches and compiler output, the historical Go-backed direct ordinary route is compatibility-only. The shared Python route is the current ordinary entry point. Existing revision 2 and formal recovery records remain governed by their original contracts and cannot be downgraded or translated implicitly. Keep sensitive, shared, unknown, unique offline and unproved items retained.

For historical operations with an explicitly selected external destination, an example is `<source-volume-root>\tmp\<project>-archive\<batch>\`, such as `C:\tmp\mini-game-archive\<batch>\`. A source on F: needs its own verified F: destination. For new work prefer the project's dedicated archive location outside the selected task and control roots. Never assume a drive-level temp folder is durable. Drive letters are examples and do not prove volume identity. Verify the actual volume and ordinary, non-reparse ancestors at both endpoints. On other systems, verify that both endpoints share the same mount. Do not infer payload roots from repository paths, prior payload locations, or existing ZIP files.

If the proposed destination is on another volume, propose a compliant destination on the source volume. Stop if none is available. Do not substitute ZIP, copy-delete, ACL changes, or weaker checks. A ZIP can be a separately authorized backup and does not constitute a formal archive or release source capacity.

## Review before action

Route successful, idle independent runs with proven private rebuildable caches and compiler output to direct ordinary mode before requiring `finish`. Use revision 2 only when its existing finished-source contract is specifically selected. The direct route reads the existing `build.dpapi` inventory as a read-only baseline and uses exact in-memory selection; the executable can remain, while `gomodcache`, sensitive, shared, unique offline, unknown and unproved items remain retained by default. The WPF asks and routes important mixed contents before any direct move. The independent workbench must not hash or open unselected protected content as a prerequisite. For formal recoverable work, prepare an exact per-file proposal with mapping, evidence, keeper and recovery path, and separate payload/control counts.

For an audit or replay, finish with the findings. The following plan and recovery requirements apply to the formal recoverable workflow only. Verify that current capabilities support the operation and format. Before archive-mode import obtain approval covering the exact list, mappings, payload roots, control-state root and control-record writes. Reconcile and inspect the normalized manifest, then dry-run. Require approval for the exact valid plan digest before execution, resume or restore. A new digest needs new approval. Keep supplements in separate batches.

## Independent go-tool build output

New independent build roots are under `<go-tool>/output/independent/`. Keep legacy explicit batches and their signed bindings at recorded paths; never relocate an old proof to claim it is a new runtime. The independent build remains an optional workbench mode. The Go-backed “独立构建归档” procedures described here are historical compatibility only; do not start them or prepare a dedicated runtime. Current ordinary task storage uses the shared Python CLI. Revision 2 records can be inspected only through an explicitly selected, already verified compatible legacy path.

## Historical Go direct ordinary contract (compatibility only)

The details below document the retained Go-backed contract and its historical signed state. They are not the current shared Python workflow, do not justify preparing a dedicated runtime, and must not be started automatically. Keep original bindings and signed paths unchanged. The current Python direct path refuses if the original coordination root is absent.

Historical direct ordinary contract revision 1 once coexisted with revision 2. It used a separate Go CLI and Python bridge; the dedicated runtime preparation path is retired. Keep old signed state and paths unchanged. The following retained details describe old policy only; old protocols require an already verified compatible CLI or separately authorized ordinary build, and this is not replacement acceptance for important-item movement or recovery.

Historical revision 1 used exact in-memory selection and one confirmation, defaulted eligible private `gocache` and `tmp` for movement, retained `gomodcache`, and mapped payloads under the same-volume go-tool archive root. Its states included `ready`, `changed`, `conflict`, `partial`, and `archived_default`. It had no persisted selection, log, receipt, progress, digest or action state, and no automatic recovery. This contract has no real F: acceptance claim; these details do not authorize current operations.

## Historical Go ordinary mode for finished independent builds (revision 2)

This section records the retained revision 2 contract. It applies only to an explicitly selected, already verified compatible legacy CLI and original signed records; it is not a current setup recipe or replacement acceptance for important-item movement and recovery.

Windows go-tool 1.7.0 implements ordinary archive contract revision 2. For each operation, the workbench validates the selected runtime batch executable SHA-256 and capabilities; the local pin is selected at run time and is not embedded in this Skill. Use only a selected runtime whose live archive capabilities report ordinaryArchive schema 1 / contractRevision 2 and sourceExecutableGuard, selectedContentHash, unselectedMetadataOnly, directoryHandleGuard, and singleOversizeEntry all true. Versions 1.5/1.6 do not support ordinary archive, and the standard build capacity gate must not be bypassed by substituting a release runtime.

In the workbench, explicitly select a separate active tool batch and finished source batch. Validate the tool batch protected receipt, executable SHA-256, batch lease and required capabilities from both CLIs; the tool and source batch must differ. Never select a bare executable or global latest. The workbench validates the DPAPI-bound finished record and lease; the Go CLI does not claim same-user malicious-forgery protection.

The source batch may contain only proven private rebuildable entries for ordinary handling. Sensitive paths remain retained; unselected entries receive metadata-only checks. The executable requires the explicit rebuildability attestation. A single file above the usual 64 MiB chunk target may occupy its own chunk. Chunks normally target 128 entries or 64 MiB, while registration is checked under lock; no lock-duration guarantee is made. Mixed batches must complete and reconcile ordinary entries first; only after that may important non-rebuildable items enter the separately confirmed recoverable lifecycle with their own list and plan.

Use ordinary-review, ordinary-execute, and ordinary-status only after capability checks. Review uses exact mappings. The workbench seals the selection and asks once for the precise ordinary approval digest. Execution uses short lock-held chunks normally targeting 128 entries or 64 MiB; a larger single file may occupy its own chunk. Registration is rechecked while locked, with no lock-duration guarantee. Conflicts stop processing; no overwrite, ACL change, or auto-restore. After any non-completed result, call ordinary-status and report its verified counts. A partial result with endpoint_unconfirmed means the moved count reflects only independently verified endpoints, not total actual moves; preserve and inspect state before another action. Save selection path, selection SHA-256 and approval digest; reopen only through the workbench explicit selection and pin fields.

The current documented test evidence is limited to isolated synthetic roots; it does not establish acceptance on a real control root. Apply the selected runtime capability checks, project rules, authorization, and current preflight results to any proposed operation; do not report a real-root pass without evidence.
## Check completion

For revision 2 only, call ordinary-status after execution, especially for partial or failed outcomes; report only status-verified moved, pending and conflict counts. Reopen only by selecting the saved selection path and entering its independently retained SHA-256 and ordinary approval digest. For Direct revision 1, inspect the selected endpoints without creating a revision 2 record. Neither route has automatic recovery. For formal recoverable work, reconcile the manifest, receipt and endpoints. For archive, verify source absence and destination path, size and hash; for restore, verify reverse mapping. Count remaining sources, both-present, both-missing, mismatched and unreadable items separately. Recheck keepers, protected items and recovery records before declaring completion. Report partial or conflicting results explicitly. After interruption preserve the original records, diagnose any incomplete progress and recheck the plan before retrying. Never add new files to a partially completed batch.

Keep client discovery as a reference to the canonical Skill source; do not maintain a second Skill body in a client cache.


For manual cleanup after an audit, follow [session binding](references/manual-cleanup.md). Register and seal only the exact authorized scope after independent review. Direct the user to the unified workbench selection and preview terminal. Never launch the terminal or confirm deletion for the user. Directory cleanup requires its own reviewed and signed plan. Preserve roots and non-candidates.

## Historical receipt review

Use the canonical `AI/tools/storage_receipt_review.py` only to check explicitly supplied historical evidence. It reads the listed manifest-members CSV, receipt JSONL files, and (for sequence format) verification index; it does not open recorded endpoints, rescan files, authorize movement, or establish current state. Supply the independently recorded SHA-256 of the original members file, including the compressed bytes when the input is `.gz`. Inputs must be ordinary local files with no symlink/junction ancestors, a single hard link, and at most 512 MiB each; expanded gzip is also capped at 512 MiB. The tool prints a compact JSON result and returns nonzero with a blocked result for invalid, inconsistent, unavailable, or oversized evidence.

For `--format sequence`, pass the members, original manifest SHA-256, and either exactly one receipt or exactly three receipts (initial interrupted log, designated repair log, resumed log), plus `--verification`; an optional `--verification-sha256` independently anchors the verification index. For `--format chunk`, pass exactly one receipt and a lexical absolute `--source-root`; the root is not opened. An optional `--receipt-sha256` independently anchors that receipt. Do not mix format-specific flags. `authorization` is always `none`; `consistent` means only that supplied historical records agree under the implemented contract.

The sequence format checks manifest and receipt identities, intent/result ordering, completed totals, and one specific interrupted-repair chain: the initial interrupted log, the repair chain for its pending sequence, and the resumed log are bound to the same manifest sequence and hash evidence. Completed and repaired sequence numbers count once across those records; duplicates, missing links, or an unclosed intent block the check. This is historical compatibility logic, not a new Go restore operation. The chunk format checks the complete mapping and verified result chunks. Both report historical evidence only; neither rechecks endpoints. A successful check does not prove current file presence, ACL state, provenance, approval, or recoverability. Keep the full `restore-map.json` as the expected mapping and distinguish it from compact `restore-success-<approval-digest>.jsonl` indexes, which record verified successes for one approval. Do not treat expected mappings or an index alone as completed restoration. A new approval creates its own success index; preserve prior indexes and receipts. Any unclosed intent, incomplete mapping, mismatch, or inconsistent evidence blocks a completion claim and requires reconciliation before further action.
