# Go Tool Compatibility

Read this reference only when the user explicitly selects a Go project whose legacy `storage-audit-and-archive` package is available. This adapter is project-specific; the general storage inspector remains read-only and does not require the Go package.

## Resolve the same-named installation

On Windows, resolve the existing user package independently of the current directory:

```powershell
$userSkill = Join-Path ([Environment]::GetFolderPath('UserProfile')) '.codex\skills\storage-audit-and-archive'
$goTool = Join-Path $userSkill 'bin\go-tool.exe'
```

Use the executable inside that package, not `PATH`, a repository-relative filename, or a running service executable. If the user package or executable is missing, or the host is not Windows, do not use the Go archive CLI; continue only with supported read-only review. Never install, copy, replace, relaunch, or upgrade this package or executable as part of a review.

Before any Go CLI operation, query both command families using the one resolved executable and follow its current version, schema, format, and operation declarations:

```powershell
& $goTool disk-cleaner capabilities --json
& $goTool archive capabilities --json
```

The old package may expose read-only `disk-cleaner` analysis and `archive` reconciliation plus reversible movement. These are separate capabilities. Do not assume a command or option from a prior version; stop if a required operation is not declared.

## Approved archive lifecycle

For a new batch, prepare and show the exact reviewed CSV, mappings, and separate payload/control roots first. Only after approval covering that exact batch may it be imported as an archive operation. Confirm the format and every option in current capabilities before use:

```powershell
$sourceRoot = '<approved-source-root>'
$destinationRoot = '<approved-destination-root>'
$stateRoot = '<selected-shared-state-root>'
$profile = '<profile-id>'
$batch = '<batch-id>'
$reviewedCsv = '<approved-manifest.csv>'
$plan = Join-Path $stateRoot "$profile\$batch\archive-plan.json"
& $goTool archive import --input $reviewedCsv --format workspace-archive-csv-v1 --profile $profile --batch $batch --source-root $sourceRoot --destination-root $destinationRoot --state-root $stateRoot --mode archive
$manifest = Join-Path $stateRoot "$profile\$batch\manifest.json"
& $goTool archive reconcile --manifest $manifest --state-root $stateRoot
& $goTool archive dry-run --manifest $manifest --operation archive --approval-ttl 15m --state-root $stateRoot --out $plan
```

Review the normalized manifest, dry-run plan, receipt/state, candidate mappings, keepers, conflicts, snapshots, approval digest, and expected path changes. The earlier approval of candidates and roots does not authorize this generated plan. Execute only after explicit approval for this exact valid digest:

```powershell
& $goTool archive execute --manifest $manifest --plan $plan --approval-digest '<approved-plan-digest>' --state-root $stateRoot
```

For `workspace-archive-csv-v1`, current documented fields are `source_relative_path`, `bytes`, `sha256`, and `reason`; `bytes` is non-negative and SHA-256 is 64 hexadecimal characters. Optional `identical_retained_path` identifies a proposed keeper for recheck. An input containing `disposition` is reconcile-only, not an archive candidate list. If current capabilities still declare `go-tool-legacy-json-v1`, treat that historical JSON-array format as reconcile-only; its legacy fields do not supply byte counts. Historical formats must never be re-imported as new movement candidates. Treat capabilities and the current normalized manifest as authoritative.

The `stateRoot` contains control records and must remain distinct from the payload source/destination. Resolve it from the user's exact selection or verified manifests/receipts; never infer it from an archive payload path. Save plans and receipts only at new locations under the selected state root. Use only snapshot scopes declared by the current binary: directory scopes must cover each entry and keeper, while `manifest-files` (when declared, supported by toolVersion 1.4.0+) derives snapshots from that manifest's entries, keepers, and necessary parent directories. It is per manifest, mutually exclusive with directory scopes, and not a multi-batch transaction. Its receipt can include `snapshotMode`, `sourceSnapshot`, and `destinationSnapshot`; verify the declared roots, file records, hashes/identities, and digests against the normalized manifest and keeper paths. Execute/resume/restore consumes the saved plan's scope and snapshots; do not repeat scope flags.

After interruption, reconcile the original batch and verify completed and remaining entries. Do not append new files. A consumed or rejected plan needs a fresh dry-run and plan, with approval for that plan's exact valid digest before resume. A supplement is a separate batch. Restore is separately planned and its exact digest approved before execution. Verify the final receipt against actual destination paths, sizes, and hashes; a source file being absent is not proof of success.

## Interpret measurements conservatively

- Bounded scans are not complete workspace inventories. Keep omitted targets, limits, errors, reparse skips, nullable allocation totals, and partial status visible. Unknown or null allocation is not zero.
- Distinguish logical file bytes, Windows allocated bytes, and volume free space. Sparse/compressed allocation, alternate streams, filesystem metadata, and actual freed bytes may remain unknown.
- A same-volume move changes paths but releases no payload bytes; account for record overhead separately. A cross-volume move needs destination capacity while the source still exists. Do not claim source space is freed until transfer and destination verification succeed and the approved source action completes.
- When the declared estimate contract reports `payloadReleaseBytes` and `projectedFreeChangeBytes`, same-volume movement has zero payload release and a negative record-overhead delta; cross-volume payload/free-change values may be unknown. Keep capacity sufficiency and assumptions separate from measured free-space change.
- Do not infer current roots, old state roots, keeper identity, remaining work, or closed status from payload names, a missing source, one receipt, or a preselected scan. Reconcile actual manifests, plans, receipts, and the source and destination before relying on historical records.

## Plans, snapshots, and recovery

Use only snapshot modes and operations declared by current `archive capabilities`. Directory scopes must cover every manifest item and keeper; exact `manifest-files` mode, when available, is per manifest and not a multi-batch transaction. Execution, resume, and restore reuse the saved plan's scope and snapshots; do not add scope flags while consuming a plan.

Import a new archive-mode manifest only after the user approves the exact candidate list, mapping, source/destination/state roots, and intended operation. Reconcile, inspect the normalized manifest, and dry-run after that approval. Execution requires explicit approval of the unchanged plan and digest. After interruption, reconcile the original scope; do not append candidates. A supplement is a separate batch. Restore requires its own supported plan and approval. Verify final receipts against actual destination content and preserve the original recovery procedure.

Never alter Go project receipts, manifests, state roots, service binaries, or installed files during a documentation review. If a future, separately approved package deployment is requested, compare source and destination first, preserve the installed package and binary separately, update only the approved file set, then verify hashes and capability output. Do not copy a generic Skill over the same-named package or restore an old `SKILL.md` as a shortcut.
