> **Historical compatibility only.** The Go CLI contracts below apply only when a user explicitly selects an already verified compatible legacy CLI. Do not prepare or compile a dedicated runtime, auto-start Go as fallback, or treat the old F: destination as a current write target. Current ordinary tasks use the shared Python CLI.

# Go Tool Compatibility

> Historical reference. The go-tool `workspace-archive` and `disk-cleaner` modules have been retired. Commands below describe old records only. Do not build or launch a Go CLI as a fallback. Use the shared Python tools for current work and keep historical control records intact.

Use this reference for the Go CLI in the go-tool workspace. The target workspace can use any language. The general storage inspector operates independently.

## Resolve the workspace runtime

Resolve the physical Skill directory through the installed link first. The following example runs from the verified technology-blog root. Select a separate target workspace explicitly.

```powershell
$runtimeRoot = Join-Path (Resolve-Path '.').Path 'AI\.local\runtime\storage-audit-and-archive'
$goTool = Join-Path $runtimeRoot '1.5.0\go-tool.exe'
$targets = Join-Path (Resolve-Path '.').Path 'AI\skills\storage-audit-and-archive\assets\diskCleanerTargets.json'
```

The reviewed workspace runtime is the independent 1.5.0 executable at `1.5.0/go-tool.exe` (SHA-256 `11466868355aa16a412b9f0d6d4bfedbe19c7eba8b4993a9fc3ae43af1397ce6`). Treat the old `bin/go-tool.exe` path as a historical runtime location; it is not a fallback or substitute for 1.5.0. Verify the selected executable hash and query both capability families before use. The strategy asset remains `assets/diskCleanerTargets.json` (SHA-256 `951d181614b9789fbf748be0b6125183fed09f294e9085aa17286be52767f79a`).

Do not resolve the CLI from a client cache, Skill source directory, `PATH`, or a running service binary. If the runtime executable or strategy asset is absent, stop CLI work and continue only with supported read-only review. Do not copy or rebuild those assets during a review.

Before any Go CLI operation, query both command families through the same absolute executable and follow its current version, schema, format, and operation declarations:

```powershell
& $goTool disk-cleaner capabilities --json
& $goTool archive capabilities --json
```

The Go CLI and Python storage inspector are separate tools with separate capabilities. Never assume a command or option from another implementation or prior version.

## Direct ordinary archive

The `directOrdinaryArchive` contractRevision 1 is separate from the revision-2 `ordinaryArchive` contract. It uses Go `archive direct-ordinary` over stdin JSON/stdout JSONL, with Python bridge operations inspect, endpoints, prepare and execute. See the go-tool module documentation and direct archive plan for current operation boundaries. Do not infer this capability from revision 2; query the selected runtime.

## Independent-build ordinary archive

For default go-tool direct ordinary archive, see the preceding direct contract: it accepts a successful, idle source run before `finish`, uses the `directOrdinaryArchive` capability revision 1, and is entered from “独立构建归档”. Use the ordinary revision-2 route only for its existing finished payload contract; there the workbench selects a distinct active tool batch and finished source batch and validates both CLI capabilities, protected receipt, executable hash and lease through open_runtime. Revision 2 requires sourceExecutableGuard, selectedContentHash, unselectedMetadataOnly, directoryHandleGuard and singleOversizeEntry to be true. The historical 1.5.0 hash below does not identify or authorize the current 1.7 runtime; never hardcode a local pin. Runtime 1.5/1.6 has no ordinary archive support. Keep standard build capacity gates intact.
## Approved archive lifecycle

For a new batch, follow [Archive roots](../SKILL.md#archive-roots) and prepare the exact reviewed CSV, mappings, and separate payload/control roots. Import only after approval of that exact batch. Confirm the format and every option in current capabilities before use.

```powershell
$sourceRoot = '<approved-source-root>'
$destinationRoot = '<approved-destination-root>'
$stateRoot = '<independently-verified-state-root>'
$profileId = '<profile-id>'
$batch = '<batch-id>'
$reviewedCsv = '<approved-manifest.csv>'
& $goTool archive import --input $reviewedCsv --format workspace-archive-csv-v1 --profile $profileId --batch $batch --source-root $sourceRoot --destination-root $destinationRoot --state-root $stateRoot --mode archive
if ($LASTEXITCODE -ne 0) { throw 'Inspect import state before continuing' }
```

Confirm the returned batch, roots and actual manifest path before reconciliation.

```powershell
$manifest = '<verified-imported-manifest-path>'
& $goTool archive reconcile --manifest $manifest --state-root $stateRoot
if ($LASTEXITCODE -ne 0) { throw 'Inspect reconciliation before continuing' }
```

Inspect the actual imported manifest and reconciliation result before planning. Stop on drift, conflicts, missing records or incomplete coverage. Use a fresh plan path under the verified state root.

```powershell
$plan = Join-Path $stateRoot "$profileId\$batch\archive-plan-$([guid]::NewGuid().ToString('N')).json"
& $goTool archive dry-run --manifest $manifest --operation archive --approval-ttl 15m --state-root $stateRoot --out $plan
```

Review the normalized manifest, dry-run plan, receipt/state, candidate mappings, keepers, conflicts, snapshots, approval digest, and expected path changes. The earlier approval of candidates and roots does not authorize this generated plan. Execute only after explicit approval for this exact valid digest:

```powershell
& $goTool archive execute --manifest $manifest --plan $plan --approval-digest '<approved-plan-digest>' --state-root $stateRoot
```

For `workspace-archive-csv-v1`, current documented fields are `source_relative_path`, `bytes`, `sha256`, and `reason`; `bytes` is non-negative and SHA-256 is 64 hexadecimal characters. Optional `identical_retained_path` identifies a proposed keeper for recheck. An input containing `disposition` is reconcile-only, not an archive candidate list. If current capabilities still declare `go-tool-legacy-json-v1`, treat that historical JSON-array format as reconcile-only; its legacy fields do not supply byte counts. Historical formats must never be re-imported as new movement candidates. Treat capabilities and the current normalized manifest as authoritative.

For the go-tool project, keep historical control records separate from new operations. Before activating `.local/archive/state`, reconcile old registrations, consumed plans, unfinished actions, and other writers. Never initialize a missing lock as a shortcut, activate two roots, reissue an old approval at a new path, or select an archived copy as a live root. A matching executable hash or capabilities response alone does not establish a valid active state.

The `stateRoot` contains control records and must remain distinct from the payload source/destination. Resolve it from the user's exact selection or verified manifests/receipts; never infer it from an archive payload path. Save plans and receipts only at new locations under the selected state root. Use only snapshot scopes declared by the current binary: directory scopes must cover each entry and keeper, while `manifest-files` (when declared, supported by toolVersion 1.4.0+) derives snapshots from that manifest's entries, keepers, and necessary parent directories. It is per manifest, mutually exclusive with directory scopes, and not a multi-batch transaction. Its receipt can include `snapshotMode`, `sourceSnapshot`, and `destinationSnapshot`; verify the declared roots, file records, hashes/identities, and digests against the normalized manifest and keeper paths. Execute/resume/restore consumes the saved plan's scope and snapshots; do not repeat scope flags.

After interruption, reconcile the original batch and verify completed and remaining entries. Do not append new files. A consumed or rejected plan needs a fresh dry-run and plan, with approval for that plan's exact valid digest before resume. A supplement is a separate batch. Restore is separately planned and its exact digest approved before execution. For archive, verify each source is absent and each destination has the expected size and hash. For restore, verify the reverse mapping and absence at the archive endpoint. Count both-present, both-missing, conflicting, unreadable, and protected items separately. Recheck keepers, receipts, and recovery records before reporting closure.

## Interpret measurements conservatively

The checked source identifies archive toolVersion 1.5.0, while manifest schema remains 1. Receipt reads accept schema 1 or 2, but executable approval validation is schema 2 only. These source facts do not prove that the resolved runtime binary is 1.5.0; live capabilities remain authoritative.

Plans bind `issuerStateDigest` to the state-root path. Execution requires the same state root and matching local issued/consumed records; the sidecar `consumption-<approval-digest>.json` binds approval, manifest, operation and receipt digests. A different root may inspect historical sidecar evidence only when its manifest, original source manifest, restore map, journal mirrors, approval and consumption proof all validate. This is an integrity proof, not a forgery-resistant signature, and does not transfer approval or auto-restore files. Reconcile the historical evidence, retain the repository's single active state root, then create and independently approve a new restore plan under that root. Never establish a second active control root.

Windows move safety requires matching source/destination directory DACLs and rechecks identities and DACLs around the move. Missing or unreadable DACLs, reparse points, hard-linked/non-regular files, cross-volume paths, or changed destination parents fail closed. A full `restore-map.json` is the expected mapping; each approval has a compact `restore-success-<approval-digest>.jsonl` index of verified successes. They serve different purposes. A new approval gets a new index; unresolved journal intent or incomplete verification blocks closure. Historical receipt review is available through canonical `AI/tools/storage_receipt_review.py`, but it does not rescan endpoints or authorize action. Its sequence format is narrowly for historical interrupted-run compatibility: it binds the original interrupted log, designated repair, and resumed log through the same manifest sequence/hash chain, counting a repaired/completed sequence once and rejecting duplicates or missing links. This is not a new Go restore workflow.

- Bounded scans are not complete workspace inventories. Keep omitted targets, limits, errors, reparse skips, nullable allocation totals, and partial status visible. Unknown or null allocation is not zero.
- Distinguish logical file bytes, Windows allocated bytes, and volume free space. Sparse/compressed allocation, alternate streams, filesystem metadata, and actual freed bytes may remain unknown.
- A same-volume move changes paths but releases no payload bytes; account for record overhead separately. Cross-volume capacity estimates do not authorize a move. The archive workflow requires a verified same-volume destination and fails closed across volumes. A separately authorized backup does not release source capacity.
- When the declared estimate contract reports `payloadReleaseBytes` and `projectedFreeChangeBytes`, same-volume movement has zero payload release and a negative record-overhead delta; cross-volume payload/free-change values may be unknown. Keep capacity sufficiency and assumptions separate from measured free-space change.
- Do not infer current roots, old state roots, keeper identity, remaining work, or closed status from payload names, a missing source, one receipt, or a preselected scan. Reconcile actual manifests, plans, receipts, and the source and destination before relying on historical records.

## Package maintenance

Do not alter Go project receipts, manifests, state roots, service binaries, or runtime files while performing a read-only review. Runtime asset changes follow the user's separate project instructions and are outside this Skill workflow.
