# Incremental Storage Review

Reuse verified evidence for unchanged items before scheduling new reads. This workflow uses the existing V2 inspector and does not create a new archive plan, authorization, or deletion list.

---

## Establish comparable inputs

1. Resolve the canonical inspector as described in [read-only storage review](storage-review.md#resolve-the-inspector). Select the exact current source roots and the two V2 inventory manifests. Verify each with `--v2 verify --manifest <path>` and inspect both the verification result and `inventory_status`. A verified partial report remains partial.
2. Compare the requested scope, policy, source paths and physical root identities. Complete reports with the same policy and matching strong source identities support comparison; missing or changed roots and unverifiable identities do not. The supplied repeated `--root` values must exactly match the current manifest's source set. Never silently omit a root or merge unrelated reports.
3. Reuse an existing complete review only for the question and evidence it actually covers. Check its bound manifest digest, policy, roots, file identities and coverage against the current request. If nothing relevant changed, cite the existing result rather than repeating broad scans or hashes. A metadata match does not prove identical content, ownership, keeper status, or permission.

## Compare validated inventories

Use the existing `--v2 incremental` interface. Repeat `--root` for every current source root. `--max-rows` accepts 1 through 1,000,000 and defaults to 1,000,000. Omit `--output` for the bounded summary, or use a new `.jsonl` file when detailed evidence is required. The output must be outside all source roots and input report directories, on the single verified source volume. Do not overwrite or write into a source. Multi-volume inputs cannot produce a detailed output under this contract.

```powershell
$tool = '<resolved-absolute-path-to-storage_inspector.py>'
python -B $tool --v2 verify --manifest '<previous-manifest.json>'
python -B $tool --v2 verify --manifest '<current-manifest.json>'
python -B $tool --v2 incremental `
  --previous '<verified-previous-manifest.json>' `
  --current '<verified-current-manifest.json>' `
  --root '<current-source-root>' `
  --max-rows 100000 `
  --output '<new-review.jsonl>'
```

Read the entire report and final footer before using its result. The output is capped at 256 MiB. An interrupted stream, missing footer, validation failure or exit code 2 is incomplete. The comparison is not an atomic snapshot. It probes current metadata and rechecks trusted roots and current rows; detected drift or inaccessible data prevents a complete claim. Report `added`, `changed`, `missing`, `unchanged`, and `unknown` separately. A missing path is not proof of deletion or movement. Known logical-byte changes are not allocated or reclaimable space. A complete result also requires no unknown hashes or unexplained totals.

## Check only selected content

For a specific unresolved content question, use up to 100 unique `--hash-file ROOT_ID=RELATIVE_PATH` values from the current manifest, a total `--hash-max-bytes` budget from 1 through 1,073,741,824, and a detailed `--output`. Do not hash whole trees. A previous review may be supplied with `--hash-cache` only together with explicit hash files and their byte budget.

```powershell
python -B $tool --v2 incremental `
  --previous '<verified-previous-manifest.json>' `
  --current '<verified-current-manifest.json>' `
  --root '<current-source-root>' `
  --hash-file 'r000000=assets/selected-file.bin' `
  --hash-max-bytes 1048576 `
  --hash-cache '<complete-prior-review.jsonl>' `
  --output '<new-hash-review.jsonl>'
```

The cache must be a stable ordinary file within the 256 MiB limit. Its complete stream and footer digest must validate, and its current manifest digest, policy and source set must match the new previous inventory. Reuse a selected hash only for an unchanged row with the same recorded current identity. Changed identities require a new bounded read; unsafe, unobserved, hard-linked or over-budget files remain unknown. An invalid cache is reported and must not be treated as trusted evidence. A footer digest checks integrity and does not authenticate approval or provenance.

## Revalidate before action

Record the input digests, coverage, limitations, selected paths, hash budget, reused versus computed results and unknowns. Recheck current evidence when identity, content, scope, policy, roots, protection or keeper changes. Review any partial result and do not treat unobserved paths as absent. Before a formal archive or restore, perform all required current manifest, endpoint, keeper, plan, digest and approval checks in the [CLI lifecycle](cli-workflows.md#csv-import-and-archive-lifecycle). Incremental evidence never bypasses those checks or authorizes movement or deletion.
