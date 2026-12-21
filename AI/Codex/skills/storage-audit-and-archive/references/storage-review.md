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
python -B AI\Codex\tools\storage_inspector.py --v2 scan `
  --root 'D:\work\project-a' `
  --root 'D:\work\project-b' `
  --report-root 'D:=D:\audit\run-001' `
  --max-entries 50000 `
  --max-seconds 120
```

`--max-entries` limits newly enumerated rows for the whole invocation. Optional `--max-seconds N` is a positive finite soft budget that starts before replaying prior coverage. Once its time is reached, the scan returns `partial` after at least one new row, unless traversal has already finished. It does not hard-interrupt a filesystem operation, prefix replay, final identity recheck, or report write, so elapsed time may exceed N. Either budget can leave unseen rows; `partial` does not mean the suffix is empty. Errors, skipped paths, identity changes and an exhausted but invalid scan also prevent `complete` status. Only accept `complete` as exhaustive under the recorded roots and policy, and retain its stated metadata-only and non-atomic limits. Verify each newly written report with `python -B AI\Codex\tools\storage_inspector.py --v2 verify --manifest 'D:\audit\run-002\manifest.json'`. `status: verified` means the report structure and internal digests validate; `inventory_status: complete` or `partial` separately reports scan coverage. Verification does not check whether the live filesystem stayed unchanged. The verify command can validate a structurally sound `partial` report; require `inventory_status: complete` for exhaustive coverage.

To resume, explicitly supply the complete original source-root set and policy again, and one `--resume` manifest per source volume. Prior coverage is replayed from the start and checked against the current enumeration; a changed prefix, root identity or policy fails closed. For multiple volumes, provide every volume's partial manifest in the same command so the complete source set is resumed together. Each invocation writes fresh reports to existing, empty report directories; do not point at a prior report directory. Replaying old prefixes and writing new complete reports costs additional enumeration and report storage, so include that capacity in the plan. If any old prefix changed, stop and make a new inventory; do not discard the discrepancy or splice reports.

```powershell
New-Item -ItemType Directory -Path 'D:\audit\run-002' -ErrorAction Stop | Out-Null
python -B AI\Codex\tools\storage_inspector.py --v2 scan `
  --root 'D:\work\project-a' `
  --root 'D:\work\project-b' `
  --report-root 'D:=D:\audit\run-002' `
  --resume 'D:\audit\run-001\manifest.json' `
  --max-entries 50000
```

When a scan has multiple source volumes, repeat `--report-root` once per volume and `--resume` once per volume. Keep the explicit root set, volume mapping and policy identical to the original run. `storage_inspector.py`, `storage_inventory_v2.py`, `v2_manifest.py`, and their adjacent shared helper `asset_inspector.py` must remain together in the tools directory. A report manifest is a checkpoint, not authorization or a complete inventory unless its verified status is `complete`.

For a compact comparison of two V2 reports, `workspace_inspector.py inventory-compare --baseline PATH --current PATH` verifies and compares the reports. It reports `incomplete` if either report or its coverage is incomplete; missing paths are not proof of archival or ownership. Stdout is capped at 8,192 bytes. Use a separate narrow Git `snapshot`/`compare` workflow for repository index and worktree state; inventory comparison does not attribute filesystem changes to a session or Git operation.

Use the scanner only on a trusted, stable local directory. It is not an atomic snapshot and cannot prevent a malicious process running as the same user from replacing intermediate directories concurrently. It detects several changes during inspection and turns observed skips or errors into blockers, but does not establish a race-free view.

The scanner accepts a local `ROOT`, an optional asset manifest using the same root-relative schema as `asset_inspector.py`, and an optional root-relative policy:

## Incremental review of two V2 inventories

Use `--v2 incremental` only after both input inventories pass V2 report verification. It compares validated inventory reports and checks the explicitly supplied current source roots. This is a bounded review operation; it does not update either inventory, identify a keeper, estimate reclaimable capacity, or authorize movement. The CLI accepts `--previous`, `--current`, one or more `--root` values, optional `--max-rows` (1–1,000,000; default 1,000,000), and optional `--output`. Root paths must exactly match the current report's source set. Output must be a new `.jsonl` file on the sole source physical volume, outside source roots and input report directories. The report is capped at 256 MiB; consume the complete JSONL stream and final footer before treating it as complete. A partial stream or exit code 2 is not exhaustive evidence.

```powershell
$tool = '<resolved-absolute-path-to-storage_inspector.py>'
python -B $tool --v2 incremental `
  --previous '<verified-previous-manifest.json>' `
  --current '<verified-current-manifest.json>' `
  --root '<current-source-root>' `
  --max-rows 100000 `
  --output '<new-review.jsonl>'
```

The optional content check hashes only explicitly named files, with a total byte budget from 1 byte through 1 GiB. Supply at most 100 unique `--hash-file ROOT_ID=RELATIVE_PATH` values, using `root_id` values from the current manifest. Hash requests require both `--hash-max-bytes N` and a detailed `--output` report. The scanner verifies file identity before, during and after reading; changed, non-regular, hard-linked, unobserved or over-budget files receive an unknown hash result and keep the review partial. It does not recursively hash a directory or infer duplicate keepers.

An optional `--hash-cache PREVIOUS_REVIEW.jsonl` can reuse selected hashes only from a complete prior incremental report whose `current_manifest_sha256`, policy and source set exactly match the new run's previous inventory. The cache must be an ordinary stable file, at most 256 MiB, with valid JSONL rows and a final footer whose digest matches the complete preceding stream. Only a selected path with the same recorded current file identity is reused; changed identity is hashed again against the current total byte budget. An invalid cache is reported and yields unknown hashes rather than trusted reuse. Its SHA-256 footer is an integrity check, not a signature or proof of approval or provenance. Both historical and incremental outputs are review records only.

```powershell
python -B $tool --v2 incremental `
  --previous '<verified-previous-manifest.json>' `
  --current '<verified-current-manifest.json>' `
  --root '<current-source-root>' `
  --hash-file 'r000000=assets/selected-file.bin' `
  --hash-max-bytes 1048576 `
  --output '<new-hash-review.jsonl>'
```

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

After verifying a V2 inventory, `--v2 classify` produces a read-only review classification by profile and optional Git/protection context. The supported profiles are `go-tool`, `mini-game`, `codex`, `chatgpt`, and `generic`; unmapped sources default to `generic`. Use repeated `--profile ROOT_ID=PROFILE` to select a profile per source. Optionally bind a source to its exact Git worktree with `--repo ROOT_ID=ABSOLUTE_PATH` and protect known paths with repeated `--protect ROOT_ID=RELATIVE_PATH`.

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

Treat incomplete coverage as unresolved. Unknown or uncollected entries may block parent directories; `partial` does not mean the unseen suffix is empty. The report is for human review only and contains no executable cleanup plan. It authorizes no move, archive, overwrite, or deletion. Treat paths and metadata as sensitive.

### go-tool retained test storage and opt-in worktree reuse

From `F:\code\go-tool`, `python -B tests/run_storage_sources.py --details` requires a complete shared inventory, reconciles each boundary, and reports the top ten sources plus remainder; separately timed scans are non-atomic. `python -B tests/run_worktree_samples.py --samples 30 --interval-ms 1000` is a bounded read-only observation (2–30 samples; 0–1000 ms). Windows notifications can reuse a quiet snapshot only in that process; notification hits or failures cause a rescan, and a new process scans again. Neither tool proves concurrent atomicity. Production writers must rescan under the shared lock, which coordinates only integrated writers.

`python -B tests/run_retention_review.py --output "<absolute-unoccupied-report.jsonl>" --reuse-identical` requires a new, unoccupied absolute `.jsonl` target. Under the shared write guard it performs a complete valid review and reuses only identical generated report content; it does not overwrite the specified target.

`tests/run_cache_policy.py` supplies dynamic reservations. Cold, recovery, and unknown cases reserve 65,536 total files and 2,048 evidence files. Dynamic classification requires at least two distinct, comparable successful hot samples. Ordinary hot reserves at least 2,048 files; trusted pinned hot reserves at least 64; each reservation is the greater of its minimum and `(maximum observed + 1) * 2`. Package and receipt checks share a baseline and recheck nonnegative growth. `python -B tests/run_tests.py --cache-plan --module <registered-module> --package <registered-package>` previews the decision without Go execution or writes.

`--reuse-for-worktree "<absolute-registered-requester>"` is explicit opt-in and must be invoked from the audited owner with `--resume-run "<owner-id>"`, an independently retained `--reuse-test-binary "<pin>"`, and exact reviewed scope. Both trees must be bidirectionally registered under the same validated host; policy, source/assets/metadata/selection fingerprints, owner receipts and private caches, toolchain and pinned-binary checks must pass. Execution and private caches stay in the owner. Read-only validation example: `python -B tests/run_tests.py --module workspace-archive --package . --resume-run <owner-id> --reuse-test-binary <pin> --reuse-for-worktree <absolute-registered-requester> --cache-plan`. Do not use `-I`, which removes the runner import path. At the K-stage review, three request trees lacked matching policy and the success path was only simulated; the L02 requester later had one real successful cross-worktree receipt. Runner Go processes use private `APPDATA` and `go/telemetry/mode=off`; writable `go.work.sum` is not shared across worktrees.

## go-tool

- Root: `F:\code\go-tool`; read `AGENTS.md`, `docs/CODING_STANDARDS.md`, and the relevant module documentation before classifying.
- Protect live MySQL data, application and backup databases, DPAPI/key files, active service state, local ledgers, and running worktrees. Do not print secrets from `config/gameConfig` or inspect personal/business records without a specific request.
- Build output, Go caches, browser caches, test output, evidence, and nested worktrees can coexist in `output/`; inspect exact contents and references instead of classifying the whole tree from its name.
- Historical test archive records are under `output/_local-test-archive-verification/archive-manifest.json`; reconcile the receipt and destination hashes rather than re-archiving. A missing source does not prove the destination is valid.
- NFSNL history references output under `output/_local-tests/modules/game-data-tool/`; inspect numbered `go-build*/bNNN` structure and follow each version's v1-v20 manifest/supersedes link and exact keeper evidence before identifying a copy. Preserve SQL data and active worktrees.
- `output/workspace-archive` is a legacy state-root for existing receipts only; do not create new batches or state there. The historical payload `F:\tmp\go-tool-archive-20261121` does not identify the state-root of older batches. The later historical batch is profile `go-tool`, batch `builds-1638-20261121`; reconcile its existing manifests and receipts there before relying on its current state. The profile/batch identities of earlier historical batches remain unknown. Do not infer or migrate them. New activity uses `verify/workspace-archive` as the state-root and must be reviewed at its current contents before use.
- For cumulative Go-test storage budgeting, use `tests/run_storage_budget.py` to inspect the paired `verify/test-runs/` and `output/test-runs/` trees, including legacy directories that `tests/run_storage_report.py` intentionally skips. `tests/run_tests.py --cache-plan` is the read-only preflight for cache selection, historical invocation-write estimates, unknown reservation, cumulative retained storage, the separate `go_build` budget, and volume free space; it does not start Go, create a run, or write files. Defaults warn at cumulative 4 GiB or 120,000 files and block at 8 GiB or 200,000 files; `go_build` separately warns at 1 GiB and blocks at 2 GiB. `--max-total-mib` and `--max-go-build-mib` only tighten their corresponding byte thresholds. Estimates are not hard write caps; unknown values must remain reserved/unknown, and insufficient free space blocks conservatively. The runner rechecks under its project lock and before each package. `tests/run_retention_review.py` is a read-only heuristic review: it cannot establish provenance, success, freshness, binding, reuse eligibility, or authority to move/archive/delete. Keep every run, cache, fixture, snapshot, receipt, work directory, and lock entry. Budget alerts and blocks do not authorize deletion, cleanup, archive, restore, or movement.

## go-tool J-stage registered-worktree budget

`tests/run_worktree_budget.py --new-worktree` is a read-only preview and never creates a worktree. It validates the host and bidirectional registered-worktree metadata, and accounts for nested repositories and non-Git retained `test-runs` roots. The `verify` inventory and additional `test-runs` are merged without double counting. Shared warning thresholds are 12 GiB or 150,000 files; blocking thresholds are 16 GiB or 200,000 files. Both `--reserve-bytes` and `--reserve-files` must be greater than zero. Actual creation must use `new_worktree_guard` held across the creation interval. On Windows, the named mutex covers the full scan-and-write interval for cooperating writers. The CLI reservation is an estimate, not a hard write cap; the lock coordinates only scripts integrated with this helper.

```powershell
python -B tests/run_worktree_budget.py --new-worktree "<absolute-unoccupied-worktree-path>" --reserve-bytes <planned-bytes> --reserve-files <planned-files>
python -B tests/run_tests.py --cache-plan --module <registered-module> --package <registered-package>
```

A validated matching cache in another registered worktree with the same fingerprint prevents duplicate creation; at J stage, caches were not reused across roots and explicit `--resume-run` behavior was unchanged. L later added owner-side execution for an explicitly validated requester without moving the owner cache. Three measured J rounds showed the two empty directories seen in each I round were zero in J on the trusted hot-reuse path only; no cold-branch result is promised. Strict graph validation still runs before and after execution; only the selected `-json` fields were narrowed. Duplicate report content yields a bounded notice. The Python fixture-owner unittest holds its lock through case cleanup. The four build entry points `build/verify_workspace.py`, `build/package_windows.py`, `build/package_blog_windows.py`, and `build/expense_tracker_local.py` acquire `build/storage_preflight.py`’s `build_write_guard` during writable build phases, reserving 1 GiB and 2,048 files before their existing local preflight. `expense_tracker_local.py init/start` lock bootstrap and binary-build phases separately; `status/stop` keep their existing local preflight path. Non-Git standalone distributions retain their local preflight; repositories without the trusted helper are refused. Lock coordination does not cover older scripts or manual commands that have not integrated the helper. These protections are not integrated into business audits or privileged archive flows. No budget or cache result authorizes cleanup, movement, archive, restore, or deletion.

## Windows system and application storage

- Resolve whether the user's goal concerns reclaimable capacity, safe relocation, application repair, or an audit only. Keep Windows-managed locations, installed applications, user profiles, package stores, databases, caches, and service data distinct.
- Disk-cleaner output is bounded by the selected targets and budgets. Identify omitted targets, access errors, reparse/hard-link behavior, and partial-limit states before comparing totals.
- Capture volume free space and allocation data at the same review point as the file inventory. Concurrent builds, downloads, updates, and application writes can make before/after directory-size differences misleading.
- Prefer the owning application's supported cache-clear, move, or repair operation when a path is application-managed. Do not move live files while their owner is running unless the owning tool and user's approved plan expressly support it.


## go-tool build and test storage boundaries

For go-tool, `build/storage_preflight.py` accepts one or more exact output paths and is called by `verify_workspace.py`, `package_windows.py`, `package_blog_windows.py`, and `expense_tracker_local.py`. It warns at 4 GiB, blocks at 8 GiB, and reserves at least 1 GiB. The `output` inventory excludes `output/test-runs`; it does not include `verify` or external Go caches such as `GOMODCACHE`, including those on the same volume. This build-output estimate is distinct from the paired test-run storage budget.

`tests/run_storage_trends.py --history` reports test-run and other output/verify components plus optional local history-budget status. `--mini-verify` and `--baseline` are both optional; if supplied, `--mini-verify` must identify the `resource/verify` directory. Omit `--baseline` for the first report. Exit 0 means complete; exit 2 means partial collection/comparison or a runtime/argument failure. Treat partial as incomplete, not as a zero or complete trend. An invalid or unavailable baseline produces an unavailable delta and partial result.

`tests/run_retention_review.py` is a read-only heuristic. Retain executable files; review intermediate files for reproducibility and evidence before considering their disposition. A historical CSV or matching digest is inventory evidence only and grants no execution or reuse permission, nor authority to move, archive, or delete.


For the reviewed go-tool `workspace-archive` `.` `fast` L0 scope (16 items), test-binary reuse requires explicit `--resume-run` and `--reuse-test-binary <trusted-summary-receipt-sha256>`. The pin is the SHA-256 of the successful summary receipt file bytes emitted by the runner on stderr after the official Go test succeeds; it is not the executable SHA-256 or a digest of test-program stderr. Save the pin independently in a trusted control record; do not calculate it from a mutable disk receipt. Reuse is limited to 24 hours, Windows, Go 1.27.5, amd64, and trusted read-only GOROOT. Policy and approval checks remain required and tests still run. Invalid reuse is refused; omitting `--reuse-test-binary` explicitly uses ordinary test execution.

```powershell
python -B tests/run_tests.py --module workspace-archive --package . --suite fast --resume-run <run-id> --reuse-test-binary <trusted-summary-receipt-sha256>
```


For top-level ordinary acceptance work, preflight planned new reports, temporary scripts, or separate worktrees before writing: `python -B tests/run_verify_budget.py "<absolute-unoccupied-output-path>" --reserve-bytes <planned-bytes> --reserve-files <planned-files>`. The target must be a top-level, unoccupied absolute path. The guard uses logical `verify/` bytes/files, 12/16 GiB and 150,000/200,000 warning/block levels, and the historical link accounting convention. `tests/run_retention_review.py --output "<absolute-unoccupied-report-path.jsonl>"` calls it automatically; its report target must be a top-level, unoccupied absolute `.jsonl` path; other writers must explicitly integrate it. Avoid exploratory nested runs in verify worktrees because they may leave caches. Evidence warnings are 256 MiB or 30,000 files; blocks are 512 MiB or 60,000 files, with 16 MiB/2,048 files reserved. Only the shared Python `retained_fixture` applies first admission per valid root within a process; the runner rechecks every invocation, and directory count has no hard cap.

The read-only `tests/run_tests.py --binary-status` requires an explicit matching `--resume-run` and independently trusted `--reuse-test-binary` pin no older than 24 hours. Passing it does not replace runtime graph execution. The reviewed workspace-archive fast L0 selection has 16 top-level cases and 39 subcases; the 655 selected cases are the measured size of this policy allowlist, not a fixed cache-entry count. Only a hot invocation with an explicit pin and all reviewed module directories and metadata present may omit one missing-entry `go list` probe; otherwise the original probe remains. Strict graph validation still runs before and after execution. Receipts include `evidence_details` and `directories`; review thresholds and reservations with their process-local first-admission semantics.

`tests/run_storage_trends.py` accepts up to five `--baseline` reports in chronological order and optional `--gocache`, `--gomodcache`, and `--gotmpdir` paths. CLI baseline comparisons require identical scope, including optional external cache paths; differing scope is not an increment. Adjacent reports alert at 1 GiB or 10,000 files of growth. Only the separate `run_storage_trends.directory_delta()` helper compares common complete same-kind children in partial inventories under the same root, excluding skipped links. incomplete collection or comparison exits 2.


#### L-stage owner cache and gomodcache duplicate review

For `F:\code\go-tool`, the runner chooses only the latest valid successful matching run for automatic reuse. At 20 invocations it blocks and asks for explicit review/resume; it does not fall back to an older successful run. Explicit reuse has a separate 10,000 invocation ceiling and still validates owner binding, source/policy/selection fingerprints, required private caches, capacity, policy and toolchain.

Cross-worktree reuse is owner-only. The owner performs checks and execution, and its private cache stays in the owner; a requester missing required workspace files, policy, registration or matching source/metadata must be refused. One L02 requester, `verify/l02-requester-20261221`, was created from a 70-file, 787,253-byte reviewed set and passed one real owner-side cross-worktree run: 16 selected cases passed and postcheck passed at invocation 21. Three older requester trees still lack matching policy. This evidence does not generalize to other trees. The owner must contain all reviewed dependency-module source and metadata; missing owner dependencies are refused. The requester need not contain a module cache.

`tests/worktree_interpreter_init.py` initializes the host-only scanner interpreter without bytecode writes. On Windows it uses Python 3.14+ with -B and imports only from the trusted host-root path; other runtimes fall back to threaded scanning. Interpreter startup failure may fall back, while scan-stage errors still block a complete result. No seconds or throughput gain is promised. tests/run_gomodcache_duplicates.py is read-only and hashes every regular file in the eleven selected gomodcache sources. Its logical duplicate groups are review candidates, not deletion instructions. A matching hash or logical-size reconciliation alone cannot establish that an individual cache copy is unused, independently owned, unlinked, or safe to remove. Preserve the full source set pending separate authorization and review. Full-scan optimization has no promised performance figure; incomplete or changed inputs cannot yield a complete result, and a fallback must complete its scan or report incomplete/error.

L07 MiniBattle checks cover AST and output-path safety preflight for three historical scripts; they do not establish package behavior or actual image, audio, video, or other media playback acceptance. Report runtime media evidence separately with its actual Creator, WeChat tool, or device environment.
