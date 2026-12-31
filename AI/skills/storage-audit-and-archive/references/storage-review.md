# Read-Only Storage Review

Use this reference for an explicitly selected local directory. It covers evidence gathering and manifest consistency; it does not authorize or perform file movement.

For historical archive receipts, use the separate `storage_receipt_review.py` contract in the parent Skill. Do not use its consistency result as a current filesystem inventory: it reads supplied records only and never opens the recorded endpoints.

## Resolve the inspector

Resolve this Skill to its physical path, following symlinks or junctions, then locate `../../tools/storage_inspector.py` from the Skill directory. The helper imports the adjacent `asset_inspector.py`; keep both tools together. Do not assume the Skill is installed in this repository or resolve the tool from the current working directory. If either helper is unavailable, stop and continue with bounded read-only inspection; do not substitute an unrelated binary.

## V2 resumable inventory

Use V2 for a read-only metadata inventory of explicitly selected local roots when a scan may need checkpoints. It does not replace the V1 asset-manifest review below. V1 keeps its existing positional-root, manifest, policy, hash-scope, output, and verification behavior. V2 reports metadata and logical sizes only; it does not hash file content, infer ownership or purpose, establish keepers, estimate reclaimable capacity, or authorize archive actions. `purpose`, `retention`, and `review` remain `unknown` until an owner assesses them.

Every source root must be an ordinary existing directory. Specify each with a repeated `--root`; roots may not overlap or alias. Specify exactly one report root for each source volume using `--report-root VOLUME=PATH`. Each report root must also be an ordinary existing empty directory, separate from every source and other report root, on the same physical volume as its source roots. Create these directories deliberately before scanning; the command does not create them. Keep report files outside scanned source roots. The report is not an atomic filesystem snapshot.

Example for one volume with two selected roots. Replace the sample paths with confirmed local paths and create the empty report directory first. The command creates new report files in it; it does not clean or replace existing files.

```powershell
New-Item -ItemType Directory -Path 'D:\audit\run-001' -ErrorAction Stop | Out-Null
python -B AI\tools\storage_inspector.py --v2 scan `
  --root 'D:\work\project-a' `
  --root 'D:\work\project-b' `
  --report-root 'D:=D:\audit\run-001' `
  --max-entries 50000 `
  --max-seconds 120
```

`--max-entries` limits newly enumerated rows for the whole invocation. Optional `--max-seconds N` is a positive finite soft budget that starts before replaying prior coverage. Once its time is reached, the scan returns `partial` after at least one new row, unless traversal has already finished. It does not hard-interrupt a filesystem operation, prefix replay, final identity recheck, or report write, so elapsed time may exceed N. Either budget can leave unseen rows; `partial` does not mean the suffix is empty. Errors, skipped paths, identity changes and an exhausted but invalid scan also prevent `complete` status. Only accept `complete` as exhaustive under the recorded roots and policy, and retain its stated metadata-only and non-atomic limits. Verify each newly written report with `python -B AI\tools\storage_inspector.py --v2 verify --manifest 'D:\audit\run-002\manifest.json'`. `status: verified` means the report structure and internal digests validate; `inventory_status: complete` or `partial` separately reports scan coverage. Verification does not check whether the live filesystem stayed unchanged. The verify command can validate a structurally sound `partial` report; require `inventory_status: complete` for exhaustive coverage.

To resume, explicitly supply the complete original source-root set and policy again, and one `--resume` manifest per source volume. Prior coverage is replayed from the start and checked against the current enumeration; a changed prefix, root identity or policy fails closed. For multiple volumes, provide every volume's partial manifest in the same command so the complete source set is resumed together. Each invocation writes fresh reports to existing, empty report directories; do not point at a prior report directory. Replaying old prefixes and writing new complete reports costs additional enumeration and report storage, so include that capacity in the plan. If any old prefix changed, stop and make a new inventory; do not discard the discrepancy or splice reports.

```powershell
New-Item -ItemType Directory -Path 'D:\audit\run-002' -ErrorAction Stop | Out-Null
python -B AI\tools\storage_inspector.py --v2 scan `
  --root 'D:\work\project-a' `
  --root 'D:\work\project-b' `
  --report-root 'D:=D:\audit\run-002' `
  --resume 'D:\audit\run-001\manifest.json' `
  --max-entries 50000
```

When a scan has multiple source volumes, repeat `--report-root` once per volume and `--resume` once per volume. Keep the explicit root set, volume mapping and policy identical to the original run. `storage_inspector.py`, `storage_inventory_v2.py`, `v2_manifest.py`, and their adjacent shared helper `asset_inspector.py` must remain together in the tools directory. A report manifest is a checkpoint, not authorization or a complete inventory unless its verified status is `complete`.

For a compact comparison of two V2 reports, `workspace_inspector.py inventory-compare --baseline PATH --current PATH` verifies and compares the reports. It reports `incomplete` if either report or its coverage is incomplete; missing paths are not proof of archival or ownership. Stdout is capped at 8,192 bytes. Use a separate narrow Git `snapshot`/`compare` workflow for repository index and worktree state; inventory comparison does not attribute filesystem changes to a session or Git operation.

Use the scanner only on a trusted, stable local directory. It is not an atomic snapshot and cannot prevent a malicious process running as the same user from replacing intermediate directories concurrently. It detects several changes during inspection and turns observed skips or errors into blockers, but does not establish a race-free view.

## Incremental review of two V2 inventories

See [incremental storage review](incremental-review.md) for the complete command, evidence reuse and validation contract.

## V1 asset manifest and policy

The scanner accepts a local `ROOT`, an optional asset manifest using the same root-relative schema as `asset_inspector.py`, and an optional root-relative policy:

```json
{"protect":["private-area"],"exclude":["generated/cache"]}
```

Protect/exclude paths are explicit traversal boundaries. The tool skips their contents and reports them; skipped paths make candidate review incomplete. Every ordinary file in the scanned tree must be listed in the manifest, except a manifest or policy input under `ROOT` is marked as a control file; unlisted files block all candidates. The top-level manifest must declare `"complete": true`; this is the manifest author's completeness assertion, not a scan of implicit references. A manifest uses `assets` entries with `path`, optional `asset_id`, `version`, `status`, `references`, and boolean `original`; official and superseded entries require a non-empty asset ID and version. To be considered as a review candidate, a superseded row must explicitly set `"original": false`. Missing `original` is unknown and blocks that row from candidacy. Recognized statuses are `official`, `superseded`, `original`, `draft`, `pending`, `rejected`, and `archived`; an unknown status blocks its row. Policy paths must be observed in the skipped tree, or `policy_issues` records them as unobserved and blocks candidates.

```json
{"complete":true,"assets":[{"path":"references/source.png","status":"original","original":true},{"path":"assets/character-v2.png","asset_id":"character-face","version":"v2","status":"official","original":false,"references":["references/source.png"]},{"path":"assets/character-v1.png","asset_id":"character-face","version":"v1","status":"superseded","original":false,"references":[]}]}
```

## Run and interpret

Use exact, user-selected paths and a new report path outside `ROOT`. Replace the placeholders. Omit `--policy` when no boundaries were requested. The illustrative policy above describes skipped paths, which would block candidates.

```powershell
$tool = '<resolved-absolute-path-to-storage_inspector.py>'
$root = '<selected-local-root>'
$manifest = '<manifest.json>'
$policy = '<review-policy.json>'
$report = Join-Path $env:TEMP ("storage-review-" + [guid]::NewGuid().ToString('N') + '.json')
python -B $tool $root --manifest $manifest --policy $policy --output $report
```

For a focused content comparison, add one or more `--hash-scope <strict-root-relative-child>` options only for the exact selected question. The tool hashes files only inside those scopes. A hash scope must be an existing strict child, cannot include a link, and cannot overlap protected or excluded paths. Do not hash an entire root by default. `--verify <prior-report.json>` reruns the review and compares report metadata and supplied inputs; only files within explicit hash scopes have content digests. For unhashed files it compares identity and metadata, not content, so do not claim their bytes are unchanged. Verification is not an atomic snapshot, a cryptographic signature, authorization, or proof that the earlier report was approved. Both the verification report and `--output` must be outside `ROOT`; output must be a new file. A manifest or policy placed inside `ROOT` is reported as a control file and need not be listed as an asset. JSON is also printed to stdout.

The report includes `status`, `root` and identity, hashes of supplied inputs, policy, whether the manifest declared completeness, hash scopes, file metadata, skipped paths, errors, manifest and policy issues, candidate blockers, review candidates, same-size groups, same-content groups, and explicit `authority`/`measurement` labels. Rows include `review_blockers`; supplied control files inside the root are identified there. It reports logical bytes, not reclaimable space. Same-size groups do not establish duplicates; same-content groups exist only for hashed files and do not establish a keeper.

Interpret the exit code and blockers together:

- `0`: scan completed without manifest issues. A completed scan may still have blockers such as a missing manifest; inspect `candidate_blockers` before reading `review_candidates`.
- `1`: manifest, relationship, or policy findings require resolution.
- `2`: invalid input or incomplete coverage, including skipped links/special files, protected/excluded content, scan errors, unlisted files, or a manifest without `complete: true`.
- `4`: prior-report verification mismatch.

Any global blocker suppresses `review_candidates`. A row may be listed as a review candidate only when the manifest declares itself complete, the tree has complete coverage, all files are listed and relationships are consistent, and the row is explicitly `superseded` with `original: false`, has one different official version, is not linked from another manifest entry, and is not a hard link. This is a prompt for human review, never a deletion or movement decision. Check every item's dependencies, current use, authoritative keeper, rights, acceptance role, and recovery path independently.

## V2 classification review

After verifying a V2 inventory, `--v2 classify` produces a read-only review classification by profile and optional Git/protection context. The supported profiles are `education_project`, `go-tool`, `mini-game`, `codex`, `chatgpt`, and `generic`; unmapped sources default to `generic`. Use repeated `--profile ROOT_ID=PROFILE` to select a profile per source. Optionally bind a source to its exact Git worktree with `--repo ROOT_ID=ABSOLUTE_PATH` and protect known paths with repeated `--protect ROOT_ID=RELATIVE_PATH`.

The A-E tiers are local review categories, not historical archive batch letters. A means likely regenerable, subject to verification; B means conditional and requires checking dependencies or use; C means evidence or records whose retention needs review; D means protected; E means unknown or blocked. These tiers do not create an approval or authorize any operation. For session-related paths known to the reviewer but not recognized by the profile rules, pass an explicit `--protect` mapping. With no `--repo`, Git state is `unverified`. Git `ignored` status does not establish ownership, session attribution, or permission. An incomplete inventory, uncollected items, recorded changes, or an explicitly requested repository that cannot be verified makes the classification `partial` and exits with code `2`.

Example: replace IDs with `root_id` values from the manifest and use the verified repository root. Omit `--output` to print the summary only. If supplied, `--output` must be an absolute, unused `.jsonl.gz` path outside the report tree and source trees. Its physical volume must match the inventory's recorded source physical volume. The output is created exclusively; an existing path, including one from a repeated run, is refused.

```powershell
$tool = '<resolved-absolute-path-to-storage_inspector.py>'
$manifest = '<verified-v2-manifest.json>'
python -B $tool --v2 classify --manifest $manifest `
  --profile 'root-1=go-tool' `
  --repo 'root-1=<absolute-go-tool-worktree>' `
  --protect 'root-1=data/calendar' `
  --output '<new-report-on-the-same-physical-volume.jsonl.gz>'
```

The gzip JSONL output starts with one `summary` record, followed by `entry` records. Each entry includes the profile-derived `base_tier`, the Git/protection `guard_tier`, and the combined `tier`. Directory entries include per-tier `subtree` file and logical-byte counts plus directory coverage summaries. These are nested summaries; do not add counts or bytes across parent and child directory rows. Bytes are logical sizes, not reclaimable capacity.

For the three project profiles, keep manual cleanup bindings, pins, receipts, archive sidecars and protected session state out of ordinary task output. The archived_task_cache rule recognizes only selected Go and browser cache shapes under an archived task. It grants no action and requires the [historical payload review](manual-cleanup.md#retiring-historical-archive-payloads). An active task, a mixed parent directory and the project itself cannot be selected using this rule.

For go-tool classifications, each entry also exposes archive_suggestion, suggestion_reason, required_evidence, and executable. archive_suggestion has exactly three values: ordinary_candidate, recoverable_review, or retain. It is advisory: ordinary_candidate means a possible private rebuildable candidate that still needs route-appropriate proof (successful and idle for direct ordinary, or finished proof for revision 2), lease, ownership, sensitivity and path checks; recoverable_review points to possible important history or acceptance evidence that needs its formal archive/recovery review; retain means unresolved, protected, or otherwise not proposed. executable is always false. The summary execution_candidates=0 is an explicit no-execution boundary; no classification suggestion authorizes movement, archive execution, or deletion.

Treat incomplete coverage as unresolved. Unknown or uncollected entries may block parent directories; `partial` does not mean the unseen suffix is empty. The report is for human review only and contains no executable cleanup plan. It authorizes no move, archive, overwrite, or deletion. Treat paths and metadata as sensitive.

### go-tool retained test storage and opt-in worktree reuse

See [the preserved go-tool notes](go-tool-test-storage.md#go-tool-retained-test-storage-and-opt-in-worktree-reuse).

## go-tool

See [the preserved go-tool notes](go-tool-test-storage.md#go-tool).

## go-tool J-stage registered-worktree budget

See [the preserved go-tool notes](go-tool-test-storage.md#go-tool-j-stage-registered-worktree-budget).

## Windows system and application storage

See [Windows storage](windows-storage.md#windows-system-and-application-storage).

## go-tool build and test storage boundaries

See [the preserved go-tool notes](go-tool-test-storage.md#go-tool-build-and-test-storage-boundaries).

#### L-stage owner cache and gomodcache duplicate review

See [the preserved go-tool notes](go-tool-test-storage.md#l-stage-owner-cache-and-gomodcache-duplicate-review).

#### M-stage go-tool shared storage review

See [the preserved go-tool notes](go-tool-test-storage.md#m-stage-go-tool-shared-storage-review).

#### N-stage cache-exit preview and test preflight

See [the preserved go-tool notes](go-tool-test-storage.md#n-stage-cache-exit-preview-and-test-preflight).

#### O-stage V1 ownership and archive capability handoff

See [the preserved go-tool notes](go-tool-test-storage.md#o-stage-v1-ownership-and-archive-capability-handoff).

#### O-stage runtime verification and dry-run result

See [the preserved go-tool notes](go-tool-test-storage.md#o-stage-runtime-verification-and-dry-run-result).

