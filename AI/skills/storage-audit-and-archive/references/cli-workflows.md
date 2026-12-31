> **Historical compatibility only.** Go CLI commands and runtime setup below describe retained legacy protocols only. Do not prepare a dedicated runtime or use old F: paths for current writes. Current tasks use shared Python CLI; `run` requires `--owned-rebuildable`, supports `--wait-seconds` 1–86400 (default 60), waits only for this invocation's producer, and never kills or resumes it after timeout.

# CLI workflows

> Current entry points are under `AI/tools/storage/`. Query `cli.py` and `disk_cli.py` capabilities before use. `formal_cli.py --help` describes read-only inspection. The deployed `python-formal-v1` workbench photo bridge supports read-only preview. `formal_service.py` remains gated and photo execution is disabled. The Go commands below document retired contracts only. Manual deletion remains the user's responsibility.

Run commands only after resolving the compatible `go-tool.exe` as described in [Go tool compatibility](go-tool-compatibility.md) and checking both families with capabilities. Use one absolute executable path throughout a workflow. Placeholder paths and IDs below must be replaced with paths and identifiers the user has selected or that actual capabilities/manifests report.

Both examples resolve tools from technology-blog. Supply the actual source, destination and state roots separately. Verify both pins in the compatibility reference and both capability families before operating.

## Standalone read-only target scan

From the verified technology-blog root, read the tracked `diskCleanerTargets.json` under `AI/skills/storage-audit-and-archive/assets/`. It is a portable strategy input with Windows environment-variable paths, not a machine-specific inventory and not permission to delete. The CLI does not load `gameConfig`.

```powershell
$repoRoot = (Resolve-Path '.').Path
$runtimeRoot = Join-Path $repoRoot 'AI\.local\runtime\storage-audit-and-archive'
$toolPath = Join-Path $runtimeRoot '1.5.0\go-tool.exe'
$targetPath = Join-Path $repoRoot 'AI\skills\storage-audit-and-archive\assets\diskCleanerTargets.json'
if ((Get-FileHash -Algorithm SHA256 -LiteralPath $toolPath).Hash.ToLowerInvariant() -ne '11466868355aa16a412b9f0d6d4bfedbe19c7eba8b4993a9fc3ae43af1397ce6') { throw 'Unexpected go-tool runtime' }
& $toolPath disk-cleaner capabilities --json
& $toolPath disk-cleaner scan --targets $targetPath --json
& $toolPath disk-cleaner volumes --json
& $toolPath disk-cleaner volume-analysis --volume C:\ --max-entries 100000 --timeout-seconds 30 --json
& $toolPath disk-cleaner estimate --source C:\ --destination F:\ --bytes '<allocated-bytes>' --record-bytes '<record-bytes>' --json
```

Use only the commands needed for the user's question. Replace both estimate placeholders with verified non-negative integer byte counts. The target scan is bounded by its target definitions and requested limits. Its allocation measure is the default data stream's `FILE_STANDARD_INFO.AllocationSize`; sparse or compressed files count as allocation errors rather than guessed physical sizes. Alternate streams, filesystem metadata, and reclaimable bytes are unknown. Hard links are deduplicated by volume/file identity; reparse skips make that target's `allocatedBytes` null. Volume capacities report Windows fixed-volume total/free values; if a fixed-volume root cannot be verified the command returns an error, and an identified volume with unreadable capacity keeps `status=error` and null bytes. Volume analysis reports bounded logical top-level totals only, not allocated or reclaimable bytes. The estimate consumes verified allocated bytes and record overhead; do not invent either input. Same-volume estimates need room only for record overhead and release no payload bytes; cross-volume estimates require payload plus overhead at the destination, while source release remains unknown until the move and verification are complete.

`volume-analysis` is a bounded, top-level volume screening view: its entry/time limits can leave parts of the volume unseen, so it is not a recursive inventory or an archive manifest. `archive discover` is a separate full-tree metadata traversal of one explicitly selected root; its `--max-depth` limits ranking depth only, never traversal. Treat partial, skipped, or unreadable results as incomplete. `--protect` and `--exclude` omit traversal into those subtrees, so their bytes remain unknown, not zero. `--hash-scope` must be a strict, selected child scope for a specific duplicate question; do not hash the full root or a protected/excluded/control boundary. Same-size groups and matching hashes do not establish a keeper.

The newer Go source may add summary-only discovery output, but the installed go-tool runtime remains authoritative. Before using `--summary-only`, inspect live `archive capabilities --json` and require both `discovery.summaryOnlyRequiresOut` and `discovery.coverageSummary` to be present and supported. When supported, pair `--summary-only` with `--out <new-report-path>`; without those capability fields, do not pass the new flag. Do not infer installed support from source code or a different checkout.

## CSV import and archive lifecycle

For `workspace-archive-csv-v1`, use a UTF-8 CSV with required columns `source_relative_path`, `bytes`, `sha256`, and `reason`. `bytes` must be a non-negative integer and `sha256` exactly 64 hexadecimal characters. Optional `identical_retained_path` identifies a proposed keeper to recheck; optional `disposition` makes the entire imported manifest reconcile-only. `reason` is preserved in the original input record. Destination-relative paths follow the source-relative paths for this format. Keep historical formats for their original records and honor the actual capabilities format list.

Follow [Archive roots](../SKILL.md#archive-roots) for per-volume batches and control-root selection. Resolve the compatible executable and check both capability families before import. Reuse a current verified result when already available.

The default import mode is `reconcile-only`. A read-only inventory or draft must not create or register a batch. Before any import, obtain approval for the exact reviewed rows, source/destination roots, path mapping, intended operation, control state-root, and profile/batch registration paths. For review and historical batches, keep `reconcile-only` explicit. Only an approved new archive batch with an exact disposition and approved roots may be imported as `archive` mode, and it must be imported once. Import the CSV as a new profile/batch selected for this exact scope:

```powershell
$repoRoot = (Resolve-Path '.').Path
$runtimeRoot = Join-Path $repoRoot 'AI\.local\runtime\storage-audit-and-archive'
$toolPath = Join-Path $runtimeRoot '1.5.0\go-tool.exe'
$stateRoot = '<independently-verified-state-root>'
& $toolPath disk-cleaner capabilities --json
& $toolPath archive capabilities --json
& $toolPath archive import --input '<approved.csv>' --format workspace-archive-csv-v1 --profile '<profile-id>' --batch '<batch-id>' --source-root '<source-root>' --destination-root '<destination-root>' --state-root $stateRoot --mode archive
```

Read the returned manifest's profile, batch and paths. Resolve the exact manifest under the verified state root. Do not infer a historical state root from a payload directory or migrate its control records with the payload. Reconcile current source and destination before any plan:

```powershell
$manifest = Join-Path $stateRoot '<profile-id>\<batch-id>\manifest.json'
& $toolPath archive reconcile --manifest $manifest --state-root $stateRoot
```

After importing the approved archive-mode batch, inspect the normalized manifest and reconciliation result, and then generate a fresh dry-run. Save outputs only to new paths inside the same state-root:

```powershell
& $toolPath archive dry-run --manifest $manifest --operation archive --approval-ttl 15m --state-root $stateRoot --out (Join-Path $stateRoot '<profile-id>\<batch-id>\archive-plan.json')
```

Review the plan, source/destination snapshots, receipt, approval digest, conflicts, keepers, and expected path changes. Present an exact plan summary covering the operation, items and path mapping, source and destination roots, control state-root, plan path, and digest. Execution requires explicit user authorization of that summary while it remains valid; import, reconcile, dry-run, a prior different summary, or exit code 0 is not authorization:

```powershell
& $toolPath archive execute --manifest $manifest --plan (Join-Path $stateRoot '<profile-id>\<batch-id>\archive-plan.json') --approval-digest '<approved-digest>' --state-root $stateRoot
```

After interruption, reconcile the same batch first. Review the original authorization summary, source/destination mapping, completed entries, remaining entries, and drift. Never reuse a consumed, expired, or rejected plan/digest. Create a fresh dry-run and digest for continuation. Present its exact operation, items/path mapping, roots, control state-root, plan path, and digest; obtain explicit approval before resume. A prior approval applies only if it explicitly covers this exact still-valid summary. Unchanged roots or item scope alone do not carry approval to a new summary. Do not run resume before approval:

```powershell
& $toolPath archive dry-run --manifest $manifest --operation archive --approval-ttl 15m --state-root $stateRoot --out (Join-Path $stateRoot '<profile-id>\<batch-id>\archive-resume-plan-2.json')
```

After approval of the exact summary above, resume with that saved plan and digest:

```powershell
& $toolPath archive resume --manifest $manifest --plan (Join-Path $stateRoot '<profile-id>\<batch-id>\archive-resume-plan-2.json') --approval-digest '<new-plan-digest>' --state-root $stateRoot
```

Restore is a separate operation. First create a new restore plan and review its exact operation, items/path mapping, source and destination roots, control state-root, plan path, and digest:

```powershell
& $toolPath archive restore --manifest $manifest --approval-ttl 15m --state-root $stateRoot --out (Join-Path $stateRoot '<profile-id>\<batch-id>\restore-plan.json')
```

Present that exact summary and obtain explicit approval while it remains valid before executing. Do not pass snapshot-scope flags while executing a saved plan:

```powershell
& $toolPath archive restore --manifest $manifest --plan (Join-Path $stateRoot '<profile-id>\<batch-id>\restore-plan.json') --approval-digest '<approved-restore-digest>' --state-root $stateRoot
```

After execute, resume, or restore, do not treat a zero exit code as completion. Compare each planned source and destination path and its expected size/hash. For archive, verify source absence and destination content for each arrival. For restore, verify the reverse mapping and absence at the archive endpoint. Count both-present, both-missing, conflicting, unreadable, and protected items separately. Recheck keepers, final receipts, recovery records, and operation status against interruption progress. Resolve discrepancies before reporting success.

When narrow archive-plan snapshots are needed, `--source-snapshot-scope` and `--destination-snapshot-scope` must be supplied together or both omitted. Each is a strict child directory and must cover all manifest entries plus retained/identical-retained paths on its side. These scopes affect snapshots only; they do not change the source/destination roots, manifest path mapping, or shared state-root. The saved receipt records the scopes, so preflight, execution/resume, and post-checks reuse them. Never pass scope flags to execute or resume.

## Independent build candidate review

For a successful, idle independent run before `finish`, use the direct ordinary route described immediately below the build candidate review; the finish/review and CSV flow here is for legacy revision 2 and formal recovery.

The CLI contract is `python -I -B build/independent_build.py build [--session SESSION]`; run operations are `inspect --run-dir PATH`, `finish --run-dir PATH`, and `review --run-dir PATH`. Each successful operation writes one UTF-8 JSON line to stdout. The common fields are `schema: 1`, `operation`, `state`, `run_dir`, `session`, and `run_id`. Build and active inspect also report `exe_sha256`. Finish and review of a finished run report `inventory_path`, `csv_path`, `csv_sha256`, `candidate_count`, and `candidate_bytes`. `review --session SESSION` reports `schema`, `operation`, `session`, and `batches`; each batch reports `run_dir`, `run_id`, `state` (`active`, `finished`, `error`, `archived_default`, `partial`, `conflict`, or `changed`), and validation results. For an unfinished run with the canonical direct destination, review is read-only and returns only the direct state without entries; a noncanonical historical target must be explicitly selected in the workbench for review. An error batch includes an `error` value. An empty session returns an empty batch list. Failed commands exit nonzero and print one JSON error line on stderr without stdout output. Select the current batch explicitly and use its CSV only after `review --run-dir PATH` confirms `state: finished`.

The following layout applies to new runs with the project-local implementation. Historical F:\tmp runs require explicit selection using their original identity. Do not copy proofs or redirect a bound plan. Check the selected runtime supports the project-local layout before any operation. The regular Skill 1.5.0 binary cannot execute Direct.

1. Each explicit run lives at `<go-tool>\output\independent\go-tool-session-build-<session>\wb-<32-hex-random>`. The local module download proxy at `F:\code\go\pkg\mod\cache\download` is read-only; Go caches and temporary compiler output are private to that run. The offline toolchain is fixed at `C:\Program Files\Go` and must match the `go` version in the repository's `go.work`. The current write estimate is 3 GiB. C: and the target volume must each stay above `max(10 GiB, 2 × estimated write)`; warnings apply below 30 GiB on C: and 20 GiB on F:.
2. Use only the run explicitly selected in the workbench. Previously created active runs can be selected and inspected before finishing. Legacy temporary experiment directories and standalone executables are not trusted runs. After the application and its service stop, finish that run only when entering the revision-2 or formal-recovery flow; those flows then read-only review its state, inventory path, CSV path, and candidate count. Direct ordinary archive can select a successful idle run before finish. Current-user DPAPI binding does not defend against malicious processes running as the same user. The run summary and CSV are evidence for review, not an approval or proof that every listed file is disposable. A session review containing any `error` batch is incomplete, even if the command exits successfully.
3. Set `sourceRoot` to the exact selected `wb-<32-hex-random>` directory. Keep candidate paths relative to this directory. The generated CSV contains inventoried ordinary files, including the executable, private caches, and logs. It is not a pre-approved shortlist. Inspect the finished run and confirm each candidate's current size, SHA-256, regeneration path, and lack of active use. Protect shared cache/proxy inputs, control records, and retained recovery evidence. Private per-run caches can be considered individually when their regeneration and restore costs are understood. Exclude active, protected, unknown, and unreviewed files. Do not promote the whole run automatically.
4. If every generated CSV row is approved, use `archive-candidates.csv` directly. If some rows are excluded, prepare a reviewed subset that preserves the approved rows and records exclusions separately. Do not hand-recreate the entire CSV. Preserve UTF-8 and the exact `source_relative_path,bytes,sha256,reason` columns. Verify `bytes` as a non-negative integer and `sha256` as 64 hexadecimal characters. The destination must be a verified path on F: for the F: source. Establish `stateRoot` independently and preserve the single active control-root rules.
5. Follow [session-linked archive review](session-archive.md) to present the exact proposed rows, roots, path mapping, reason, exclusions, recoverability, and payload/control counts. Do not import or register anything before the user approves that exact list and archive operation. After approval, follow [CSV import and archive lifecycle](#csv-import-and-archive-lifecycle), check the selected executable's live capabilities, and import once in `archive` mode. Reconcile, inspect the normalized manifest and keepers, then dry-run and obtain authorization for the exact valid plan digest before execution. Do not create a preliminary `reconcile-only` batch when the exact approved archive batch can be imported directly. Recheck both endpoints after the archive operation. Preserve build output until receipt and endpoint checks are reviewed. The per-batch lock coordinates cooperating processes only; independently verify active use before archive.

Never choose a global newest run or infer a batch from timestamps. The run selection, CSV, reconciliation, and dry-run do not authorize movement. Do not automatically import, move, resume, restore, or delete files.

## Historical Go ordinary independent-build archive (Windows 1.7.0, revision 2; compatibility only)

This section is retained for existing revision 2 records and an explicitly selected, already verified compatible legacy CLI. Do not prepare a runtime or treat the historical payload paths as current write targets. It does not represent acceptance of replacement important-item movement or formal recovery.

First use a separately selected active runtime batch and a different finished source batch in the workbench. The caller validates protected receipt, EXE SHA-256, lease and required capabilities from both CLIs. Never use a bare executable or global latest. The selected runtime must report ordinaryArchive schemaVersion 1, contractRevision 2, sourceExecutableGuard=true, selectedContentHash=true, unselectedMetadataOnly=true, directoryHandleGuard=true, and singleOversizeEntry=true. Runtime 1.5/1.6 is not eligible. Standard build capacity blocks remain in force.

Historical direct ordinary archive was a separate contract revision 1 route

The following are child CLI argument shapes used by independent_archive_bridge.py after runtime.open_runtime validates the explicitly selected active tool batch and lease. Do not invoke these child commands directly outside the workbench bridge. Review input and output are absolute paths; output is a new direct child of the existing state root:

```powershell
& $toolPath archive capabilities --json
& $toolPath archive ordinary-review --input '<review-input.json>' --state-root $stateRoot --out (Join-Path $stateRoot '<new-review.json>')
& $toolPath archive ordinary-execute --review (Join-Path $stateRoot '<new-review.json>') --approval-digest '<approved-digest>' --state-root $stateRoot --progress
& $toolPath archive ordinary-status --review (Join-Path $stateRoot '<new-review.json>') --state-root $stateRoot
```

The bridge selection record schema 1 returns selection_path, selection_sha256, selection_digest, approval_digest, entry_count and total_bytes. Save selection path, selection SHA-256 and approval digest. Reopen by explicitly selecting that file, entering its pin and digest, then reading selection and status; do not choose latest. Ordinary status schema 1 returns state, moved_count, total_count, pending_count, conflict_count, failure_index and exit_code. After non-completed execution, call status and report only counts verified by status. If partial with endpoint_unconfirmed, moved_count is only the count independently verified at endpoints, not total actual moves. The WPF page is 独立构建归档.

The schema-v1 input carries sourceKind independent-build, exact source and existing same-volume destination roots, one unoccupied destinationSubdir, rebuildEvidence with kind independent-build-finished, proof digest and nonempty description, plus exact entries (sourceRelativePath, destinationRelativePath, bytes, sha256, category). Categories gocache, gomodcache, and tmp require their matching path prefixes; executable is restricted to out/go-tool.exe.

Ordinary handling is for private, stopped, verified rebuildable entries. Sensitive entries stay retained; unselected files get metadata-only checks. The batch executable needs explicit rebuildability attestation. Chunks normally target 128 entries or 64 MiB; a single larger file may occupy its own chunk. Registration is checked while locked, with no duration guarantee. The workbench confirms the precise ordinary summary once. Conflicts stop processing. No overwrite, ACL change, or automatic recovery. For any non-completed result, call ordinary-status and report status-verified counts. Revision-2 mixed batches finish and reconcile ordinary work first; important items then require a separately reviewed list and formal plan. Direct mode routes important mixed contents before movement, because moving first can make the source fail the legacy `finish` workflow. Existing registration conflicts apply only to exact registered mappings and retained paths, not unrelated files elsewhere in the same build root; existing formal archives and in-progress entries cannot downgrade. A control_unproven preflight refusal can leave the selection CSV and empty target directory; it does not register or move files.

The 1.7.0/rev2 CLI evidence includes isolated synthetic roots only; the real F: control root has not passed formal validation. Do not claim real-root acceptance without current evidence. Performance samples and limitations are recorded once in go-tool's workspace-archive module documentation. Runtime 1.5/1.6 lock overlap applies only while both hold the shared archive lock, not across the full ordinary operation.
## Exact manifest-file snapshots (toolVersion 1.4.0+)

Use this only when `archive capabilities --json` declares snapshot mode `manifest-files`. It is for an already reviewed manifest whose exact files and keepers should be snapshotted without recursively scanning unrelated directory contents. It is mutually exclusive with both directory snapshot-scope flags.

```powershell
& $toolPath archive dry-run --manifest $manifest --operation archive --approval-ttl 15m --state-root $stateRoot --snapshot-mode manifest-files --out (Join-Path $stateRoot '<profile-id>\<batch-id>\archive-plan.json')
```

Restore plan creation can select the same mode; execution with `--plan` reuses the saved mode and must not pass the flag:

```powershell
& $toolPath archive restore --manifest $manifest --approval-ttl 15m --state-root $stateRoot --snapshot-mode manifest-files --out (Join-Path $stateRoot '<profile-id>\<batch-id>\restore-plan.json')
```

The receipt adds optional `snapshotMode: "manifest-files"`. The existing `sourceSnapshot` and `destinationSnapshot` each contain `root`, `files`, `digest`, `deniedCount`, and `reparseCount`; `root` identifies `canonicalPath`, `volumeId`, and `fileId`. The file inventory derives from manifest entries, keeper paths, and necessary parent directories; each record has `path`, `kind`, and `bytes`, with content hash/identity for regular files and missing paths represented by `kind: "missing"`. For independent verification compare `snapshotMode`, `manifestDigest`, `approvalDigest`, `canExecute`, `conflictCount`, both snapshot roots/digests, and each entry/keeper path, kind, size, and hash to the normalized manifest. The manifest digest and approval digest bind the mode and inventory. Directory-valued keepers, source/destination/keeper hard links, unknown file coverage, and mixing with directory scopes are rejected. Check the final receipt and capability schema from the selected executable; do not infer omitted files as zero or assume another mode.

The mode scopes one manifest. A and B manifests need separate dry-runs, plans, and receipts; this is not a multi-manifest transaction. Execute/resume/restore execution consumes the saved plan without `--snapshot-mode`. Dry-run, reconcile, and verification do not move files or authorize movement.

Check capabilities before using any example: operation names, formats, move guarantees, flags, and receipt behavior can change. Stop on drift, overlap, conflicts, incomplete evidence, access errors, unknowns, or an unavailable required capability. Never delete, overwrite, or use copy-delete fallback.

## Windows move safety and receipt closure (toolVersion 1.5.0 source)

The source version is 1.5.0; this does not establish that a deployed runtime has been updated. Query capabilities from the exact executable. Manifest schema remains 1. Receipt loading accepts schema 1 and 2 for reading, while executable plan validation requires schema 2. Treat older receipts as historical read evidence only unless the current executable explicitly accepts them for the requested operation.

An executable plan carries `issuerStateDigest`, derived from the normalized state-root path. Execution must use the same state root and find matching issued and consumed plan records there. The sidecar also records `consumption-<approval-digest>.json`, tying the approval, manifest, operation and receipt digest together. If reviewing history from another state root, require the complete validated sidecar evidence (manifest, original manifest, restore map, journal mirrors, approval and consumption proof) before treating it as historical evidence. This proof is an integrity binding, not a forgery-resistant signature. It does not transfer approval or trigger recovery: establish the one active state root, reconcile evidence, create a new independent restore plan there, and obtain approval for its exact digest before any restore. Never maintain a second active control-state root.

On Windows, when the destination does not yet exist, preflight compares the source file's direct parent DACL with the nearest existing destination directory DACL. Execution rechecks the actual destination parent and bound ancestors before rename. If a mismatch is already known, stop before registration. Do not change permissions to bypass the check. Executable move preflight binds file, source-parent and destination identities and security evidence. Source and destination directory DACLs must match exactly; unavailable, unreadable or unrepresentable DACL evidence fails closed. Immediately before rename, identities and DACLs are rechecked. Only regular, single-link files on the same volume are eligible; reparse points, hard links, cross-volume moves, changed parents or destination conflicts block execution. Created destination directories are checked against replacement by reparse points. This is a narrow move guarantee and does not make scans atomic or prevent hostile same-user concurrency.

Execution journals an intent before each move and then records the observed result. An unresolved intent or final verification conflict means the operation is not closed. Reconcile and inspect the plan, journal and endpoints before any continuation; create and approve a fresh plan for a new approval. The full `restore-map.json` is the expected restore mapping. Compact `restore-success-<approval-digest>.jsonl` files are per-approval indexes of verified successes, not replacements for the map. A new approval writes a separate index. Do not claim completion from an expected map or a success index alone.

For historical evidence, use canonical `AI/tools/storage_receipt_review.py` only with explicitly supplied ordinary local files and independently supplied original manifest digest. Its sequence compatibility check binds the initial interrupted log, designated sequence repair, and resumed log to one manifest sequence/hash chain, counting a completed or repaired sequence once across the chain and blocking duplicates or missing links. This checks old evidence; it is not a new Go restore operation. The tool validates internal receipt consistency without opening endpoints and always returns `authorization: none`. Its `consistent` result is not current endpoint verification or movement approval. Unclosed intents, incomplete results, or mismatches block completion.
