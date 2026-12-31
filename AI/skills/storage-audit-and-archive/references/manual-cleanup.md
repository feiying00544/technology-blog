# Manual cleanup and session binding

Use this optional workflow after a storage audit produces an exact per-file manual cleanup list. Preserve the active project's rules and workspace boundaries. The go-tool helper is a local Windows workflow when its reviewed script and supported fixed NTFS volumes are available and the project permits its state writes. Other environments may remain read-only.

## Workbench pages

1 范围与扫描 provides clues only.
2 审阅批次与终端 → 已签批次统一选择 handles exact approved manual lists and independently signed disposition groups. 历史归档待审 is read-only.
3 普通归档来源 → 普通归档批次 lists ordinary archive batches only after completed handoff. Filter by project and batch. Without handoff there is no cleanup entry.

At closeout give the exact page, category, project, batch name and filter terms, relevant paths, counts, logical space and status, and the user action. State when there is no registration, authorization or ready item. Never register or execute merely to produce this report.

## Current workbench route

Open Codex 存储清理 → 2 审阅批次与终端 → 已签批次统一选择 and refresh both lists. Ordinary new tasks use the shared Python CLI under their own authorization. Select registered compatible batches or independently signed manual-disposition groups only when explicitly authorized. The unified preview terminal rechecks scope and protection before one user confirmation. Single-category entries are collapsed compatibility views. 历史归档待审 is read-only. Unknown, blocked, unsigned and retained items stay untouched. Selected batch, file and directory counts are separate; disposition groups contain files only. Do not sum the historical snapshot and the new queue. Cancellation is available before confirmation. After interruption preserve controls and receipts and review endpoints before any further action.

For a new exact ordinary file list requiring manual-v1, establish each file's keeper, rebuild basis and loss, and independently retain the manifest SHA-256. With explicit authorization for registration, use the verified go-tool build/manual_cleanup.py register --manifest <absolute-manifest> --sha256 <independent-digest> --batch <batch-id> --session <main-session>. Independently review the resulting binding before seal --session <main-session> --batch <batch-id> --binding-sha256 <reviewed-binding-digest>. Then use read-only preview and unified selection. Registration and sealing do not authorize deletion. Never append to a signed or consumed list or infer approval from a mutable binding.

The unified terminal shows periodic waiting notices during interactive preflight and separate totals and stage progress for registered batches and historical disposition. Notices stop at the confirmation prompt. Best-effort heartbeats may resume during confirmed processing and verification in an interactive terminal. After interruption preserve receipts and verify actual endpoints before any further action.

## Session handling

The go-tool workbench lists registered compatible batches and independently signed disposition groups. Only the user confirms in the unified terminal. Do not launch it on the user's behalf. Never select a list by global recency or derive approval from a mutable binding.

Review purpose, keepers, rebuild evidence and recovery loss for each file. Preserve credentials, active data, controls and unknown items. Bind only the exact current session list when independently authorized. Registration and sealing do not authorize deletion. If unsupported or read-only, report findings without creating state.

## Retiring historical archive payloads

Classify an existing batch once, using the current inventory and its original control records. Keep this assessment in the conversation. A file manifest, reviewed binding and independent pin are operational controls for an authorized manual batch. They are retained until the associated verification and recovery obligations end. A standalone audit creates none of them.

1. Identify the exact archive root, batch and current endpoints. Reconcile original approvals, consumption records, both journals, results, later continuations, restore maps and previous cleanup receipts when present. Match records by scope and digest. A missing result cannot be inferred from current target contents. Keep incomplete or disputed transactions frozen. Never replay an old approval, manufacture a receipt or create a second active lock domain.
2. Exclude tracked or unique work, active writers, unreadable or linked entries, unknown items, controls, required evidence, credentials and files needed by other batches. Verify replacement copies and their references independently. Preserve the original control records even after retiring payloads. When retirement ends a supported recovery or comparison, record the specific authorization and loss in the existing batch description.
3. For approved disposable subsets, use only the helper's supported project and archive paths. A cache additionally needs a known producer, an inactive owner and a matching file layout. Exclude browser profile parents, storage databases and persistent caches. Do not use a date pattern or a project-wide exception. Split only at disjoint roots, within the manifest, binding and future receipt limits. Count each file identity once and report logical size and estimated allocation separately.
4. Bind only new eligible files. Reuse unchanged bindings and pins, leaving changed or interrupted selections out of the ready list. The user selects and confirms each batch. Reconcile the manual receipts before classifying payloads as retired. A later run must preserve verified outcomes and skip completed items.

## Compatibility and directory review

Verify the project root and its AGENTS.md and manual-storage-cleanup.md before using any helper. The unified selection is the recommended user entry. Single-category menus remain collapsed for compatibility. Do not replay old execution commands. Directory plans require independent review and signing of exact scopes. Preserve roots, keepers, controls and non-candidates. Future plans can include signed empty directories; completed file batches only allow separately signed residual directory work. Never automatically resume an interrupted batch.

Recovery metadata includes directory times, attributes, owner, group and DACL. It excludes SACL and cannot guarantee original identity or exact time restoration. Use only trusted local fixed NTFS archives with writers stopped. Directory checks require readable owner, group and DACL, and reject protected DACLs and explicit ACEs. Access time is recorded, while expected child removal can change write time. The cooperative mutex cannot prevent unrelated processes from changing the tree.

## Read-only verification

After the user reports a manual action, verify only the explicitly selected session and batch when the project permits this read. Resolve the helper from the verified go-tool workspace and inspect its supported interface. The `--verify` branch reads the binding, manifest and receipts and checks live files and directory identities. It uses the helper's coordination mutex without creating a lock file. It does not run the manual menu or authorize deletion.

```text
python -I -B <verified-helper> --verify --session <main-session> --batch <batch-id>
```

- Check the independently reviewed manifest and binding pins against the selected scope and the separately stored confirmation pin. Do not derive approval from a mutable binding. The `--verify` branch does not itself establish the independent pin or prove the user's authorization.
- For legacy records, validate the original manifest, directory evidence and legacy script gate. When both local and legacy receipts are expected, check that both exist and are byte-identical. An original legacy receipt without a binding digest is accepted only under the helper's specific legacy association rules. Missing, divergent or unclosed receipts leave completion unverified.
- Reconcile each ordered intent and success against the exact file, size and hash, the final count and the actual missing candidates. Recheck retained files and their hashes, directory identities, and candidate-root membership. Report remaining, changed, unreadable and unknown entries separately. A success event or exit code alone does not establish completion. The helper prints at most 20 remaining paths, so use the bounded summary and authorized per-item evidence when the list is longer.
- A file manifest does not authorize removal of directories, empty folders or other unlisted objects. Preserve them. Compare entries across batches using verified path and file identity, including keeper/candidate intersections, before counting results. Do not double-count repeated items or infer independent storage from equal content.
- Report logical bytes of verified files separately from observed net free-space change. Allocation, hard links, concurrent activity and filesystem overhead can affect the latter. Do not claim reclaimed capacity without a measured, attributable result.
- Re-review only entries affected by a material evidence or scope change. Preserve prior decisions and receipts. A retained or protected item stays so until its applicable decision is explicitly withdrawn or superseded; a new review does not make it a candidate.

Never run `--manual`, `--execute`, the interactive menu or its confirmation on the user's behalf. Do not register or seal during a read-only verification. If verification is blocked or its evidence is incomplete, report the unresolved items without changing records.

## Current formal boundary

The deployed Python 3.14.7 `python-formal-v1` workbench capability provides a read-only photo preview. Photo execution is disabled. The Go storage modules are retired and must not be started as fallback. Preserve old independently signed records and original control paths. The active historical domain does not authorize a cleanup. Only the user may confirm an authorized execution. Review exact scope and capability independently before any action. No real cleanup was performed.

Reviewed source paths require explicit root .gitattributes rules. The original 42 comprised 41 LF files and one CRLF file (go-tool tests/run_worktree_budget.py). Independently compare git cat-file --filters HEAD:<path> with raw working-tree bytes, and inspect check-attr and ls-files --eol. New reviewed sources require explicit rules and independent review. history_exit_review.py provides read-only groundwork only and cannot authorize execution.

Historical recovery obligations require an independent decision for each file. In page 2, 已签批次统一选择, filter by batch name and use the unified preview and user confirmation. These groups contain files only. Exit loses restoration of historical versions to their original paths. Old receipts remain unchanged. Verify disposition separately afterward. No dedicated CLI command is recommended until independently approved.

For the signed historical retirement group, filter 已签批次统一选择 by historical-retirement-25. User confirmation is required. After any deletion, run only the available read-only verification. Signing alone does not mean deletion occurred.

In the unified selection, the main list contains only actionable batches. Completed, blocked and pending verification each have a separate expandable section with counts and reasons. Completed means a complete ordered receipt, without a live endpoint check. Filtered selection selects actionable items only. An empty list does not authorize deletion of all archived material.
