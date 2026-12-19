# CLI workflows

Run commands only after resolving the compatible `go-tool.exe` as described in [Go tool compatibility](go-tool-compatibility.md) and checking both families with capabilities. Use one absolute executable path throughout a workflow. Placeholder paths and IDs below must be replaced with paths and identifiers the user has selected or that actual capabilities/manifests report.

## Standalone read-only target scan

The go-tool workspace runtime keeps `diskCleanerTargets.json` under `output/skills/storage-audit-and-archive/assets/`. It is a portable strategy input with Windows environment-variable paths, not a machine-specific inventory and not permission to delete. The CLI does not load `gameConfig`.

```powershell
$repoRoot = (Resolve-Path '.').Path
$runtimeRoot = Join-Path $repoRoot 'output\skills\storage-audit-and-archive'
$toolPath = Join-Path $runtimeRoot 'bin\go-tool.exe'
$targetPath = Join-Path $runtimeRoot 'assets\diskCleanerTargets.json'
& $toolPath disk-cleaner capabilities --json
& $toolPath disk-cleaner scan --targets $targetPath --json
& $toolPath disk-cleaner volumes --json
& $toolPath disk-cleaner volume-analysis --volume C:\ --max-entries 100000 --timeout-seconds 30 --json
& $toolPath disk-cleaner estimate --source C:\ --destination F:\ --bytes '<allocated-bytes>' --record-bytes '<record-bytes>' --json
```

Use only the commands needed for the user's question. Replace both estimate placeholders with verified non-negative integer byte counts. The target scan is bounded by its target definitions and requested limits. Its allocation measure is the default data stream's `FILE_STANDARD_INFO.AllocationSize`; sparse or compressed files count as allocation errors rather than guessed physical sizes. Alternate streams, filesystem metadata, and reclaimable bytes are unknown. Hard links are deduplicated by volume/file identity; reparse skips make that target's `allocatedBytes` null. Volume capacities report Windows fixed-volume total/free values; if a fixed-volume root cannot be verified the command returns an error, and an identified volume with unreadable capacity keeps `status=error` and null bytes. Volume analysis reports bounded logical top-level totals only, not allocated or reclaimable bytes. The estimate consumes verified allocated bytes and record overhead; do not invent either input. Same-volume estimates need room only for record overhead and release no payload bytes; cross-volume estimates require payload plus overhead at the destination, while source release remains unknown until the move and verification are complete.

For full-tree metadata discovery, use only a `discover` command declared by current archive capabilities. It traverses the explicit root; `--max-depth` limits ranking depth only, never traversal. `--protect` and `--exclude` omit traversal into those subtrees, so their bytes remain unknown, not zero. `--hash-scope` must be a strict, selected child scope for a specific duplicate question; do not hash the full root or a protected/excluded/control boundary. Same-size groups and matching hashes do not establish a keeper.

## CSV import and archive lifecycle

For `workspace-archive-csv-v1`, use a UTF-8 CSV with required columns `source_relative_path`, `bytes`, `sha256`, and `reason`. `bytes` must be a non-negative integer and `sha256` exactly 64 hexadecimal characters. Optional `identical_retained_path` identifies a proposed keeper to recheck; optional `disposition` makes the entire imported manifest reconcile-only. `reason` is preserved in the original input record. Destination-relative paths follow the source-relative paths for this format. Keep historical formats for their original records and honor the actual capabilities format list.

The default import mode is `reconcile-only`. A read-only inventory or draft must not create or register a batch. Before any import, obtain approval for the exact reviewed rows, source/destination roots, path mapping, intended operation, control state-root, and profile/batch registration paths. For review and historical batches, keep `reconcile-only` explicit. Only an approved new archive batch with an exact disposition and approved roots may be imported as `archive` mode. Import the CSV as a new profile/batch selected for this exact scope:

```powershell
$repoRoot = (Resolve-Path '.').Path
$runtimeRoot = Join-Path $repoRoot 'output\skills\storage-audit-and-archive'
$toolPath = Join-Path $runtimeRoot 'bin\go-tool.exe'
$stateRoot = Join-Path $repoRoot 'output\workspace-archive'
& $toolPath archive capabilities --json
& $toolPath archive import --input '<reviewed.csv>' --format workspace-archive-csv-v1 --profile '<profile-id>' --batch '<batch-id>' --source-root '<source-root>' --destination-root '<destination-root>' --state-root $stateRoot --mode reconcile-only
```

Read the returned manifest's profile, batch and paths. Resolve the exact manifest under the actual shared state-root; do not construct or assume a historical state-root from a payload directory. Reconcile current source and destination before any plan:

```powershell
$manifest = Join-Path $stateRoot '<profile-id>\<batch-id>\manifest.json'
& $toolPath archive reconcile --manifest $manifest --state-root $stateRoot
```

If the user has separately approved an archive-mode batch, import it using `--mode archive`, inspect the normalized manifest and reconciliation result, and then generate a fresh dry-run. Save outputs only to new paths inside the same state-root:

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

After execute, resume, or restore, do not treat a zero exit code as completion. Compare each planned source and destination path and its expected size/hash, verify the final receipt and operation status, and reconcile completed versus remaining entries against interruption progress. Resolve discrepancies before reporting success.

When narrow archive-plan snapshots are needed, `--source-snapshot-scope` and `--destination-snapshot-scope` must be supplied together or both omitted. Each is a strict child directory and must cover all manifest entries plus retained/identical-retained paths on its side. These scopes affect snapshots only; they do not change the source/destination roots, manifest path mapping, or shared state-root. The saved receipt records the scopes, so preflight, execution/resume, and post-checks reuse them. Never pass scope flags to execute or resume.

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
