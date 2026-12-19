# Read-Only Storage Review

Use this reference for an explicitly selected local directory. It covers evidence gathering and manifest consistency; it does not authorize or perform file movement.

## Resolve the inspector

Resolve this Skill to its physical path, following symlinks or junctions, then locate `../../tools/storage_inspector.py` from the Skill directory. The helper imports the adjacent `asset_inspector.py`; keep both tools together. Do not assume the Skill is installed in this repository or resolve the tool from the current working directory. If either helper is unavailable, stop and continue with bounded read-only inspection; do not substitute an unrelated binary.

Use the scanner only on a trusted, stable local directory. It is not an atomic snapshot and cannot prevent a malicious process running as the same user from replacing intermediate directories concurrently. It detects several changes during inspection and turns observed skips or errors into blockers, but does not establish a race-free view.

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

## go-tool

- Root: `F:\code\go-tool`; read `AGENTS.md`, `docs/CODING_STANDARDS.md`, and the relevant module documentation before classifying.
- Protect live MySQL data, application and backup databases, DPAPI/key files, active service state, local ledgers, and running worktrees. Do not print secrets from `config/gameConfig` or inspect personal/business records without a specific request.
- Build output, Go caches, browser caches, test output, evidence, and nested worktrees can coexist in `output/`; inspect exact contents and references instead of classifying the whole tree from its name.
- Historical test archive records are under `output/_local-test-archive-verification/archive-manifest.json`; reconcile the receipt and destination hashes rather than re-archiving. A missing source does not prove the destination is valid.
- NFSNL history references output under `output/_local-tests/modules/game-data-tool/`; inspect numbered `go-build*/bNNN` structure and follow each version's v1-v20 manifest/supersedes link and exact keeper evidence before identifying a copy. Preserve SQL data and active worktrees.
- The historical payload `F:\tmp\go-tool-archive-20261121` does not identify the state-root of older batches. The shared state-root is `output/workspace-archive`; the later batch is profile `go-tool`, batch `builds-1638-20261121`. Reconcile its manifests and receipts at that profile/batch path before relying on its current state. The profile/batch identities of earlier historical batches remain unknown. Do not infer or migrate them. Check current contents before starting a new shared batch.

## Windows system and application storage

- Resolve whether the user's goal concerns reclaimable capacity, safe relocation, application repair, or an audit only. Keep Windows-managed locations, installed applications, user profiles, package stores, databases, caches, and service data distinct.
- Disk-cleaner output is bounded by the selected targets and budgets. Identify omitted targets, access errors, reparse/hard-link behavior, and partial-limit states before comparing totals.
- Capture volume free space and allocation data at the same review point as the file inventory. Concurrent builds, downloads, updates, and application writes can make before/after directory-size differences misleading.
- Prefer the owning application's supported cache-clear, move, or repair operation when a path is application-managed. Do not move live files while their owner is running unless the owning tool and user's approved plan expressly support it.
