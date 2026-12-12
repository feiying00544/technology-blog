---
name: asset-workflow
description: Plan and verify reference assets, revisions, approved imports, and archival handoffs. Use for asset sets that need provenance, version, or explicit-reference tracking; use data-change-review for keyed CSV or JSON updates.
---

# Asset Workflow

Use this skill to keep source material, reviewed drafts, approved versions, and delivered assets traceable. It guides the workflow; it does not authorize generation, import, overwrite, publication, or deletion.

## Track and approve assets

- Confirm the requested output, asset root, intended uses, authoritative references, and who can approve a sample or batch. Do not infer approval from a filename, folder, prior output, or a successful scan.
- Preserve original files. Make revisions as new versions and keep a clear link to their source. Mark a version `official` only after the responsible user or reviewer confirms it; record alternatives and pending decisions without replacing the approved version.
- Before batch generation, conversion, or import, show a representative sample and the exact proposed scope. Proceed with the batch only after approval covers the materials, transformations, destination, and intended use.
- Record explicit references from each asset to source materials using paths relative to the selected asset root. Check that references resolve and that any production use points to the intended approved version.
- Keep an import or delivery record with the source and version, approved destination, operation performed, result, and acceptance evidence. Verify the result through the destination's supported read path; a local file check does not prove external acceptance.
- Archiving preserves material for retrieval; it is not deletion. Confirm archive contents and retrieval evidence. Delete originals or archived copies only when separately requested and authorized.

## Optional asset inventory

When a deterministic file inventory will help, resolve this Skill to its physical path (following symlinks or junctions), then locate `../../tools/asset_inspector.py` relative to its directory. Do not assume the skill is installed in this repository or resolve the tool from the current working directory. If the tool is unavailable or its interface differs, inspect its current source/help before using it.

The scanner only inspects the explicitly selected local root and optional manifest. It processes recognized media files, skips links/junctions and ignores unsupported file extensions. It reads each recognized media file to calculate SHA-256; select only the local root the user wants inspected and keep reports private. Reference checks cover only entries and references written in the manifest; they do not discover references embedded in other files. A manifest uses root-relative paths:

```json
{"complete":true,"assets":[{"path":"references/source.png","asset_id":"character-portrait","version":"source","status":"original","original":true,"references":[]},{"path":"revisions/portrait-v1.png","asset_id":"character-portrait","version":"v1","status":"superseded","original":false,"references":["references/source.png"]},{"path":"approved/portrait-v2.png","asset_id":"character-portrait","version":"v2","status":"official","references":["references/source.png"]},{"path":"production/scene.json","asset_id":"scene-01","version":"v1","status":"official","references":["approved/portrait-v2.png"]}]}
```

`original` is an optional boolean and defaults to `false` for older manifests; `storage_inspector.py` treats a missing value as unknown and will not nominate that row as a candidate. Other fields besides `path` are optional except that `status: "official"` requires both a non-empty `asset_id` and `version`. Use that status only for a confirmed version. For storage review, add top-level `complete: true` only after confirming the manifest lists every regular file under the selected root and every known reference; this declaration does not discover references embedded in files. A `status: "superseded"` row also needs a non-empty `asset_id`, `version`, and explicit `original: false` before it can be considered. The scanner reports relative paths, file type, byte size, SHA-256, supported image dimensions and alpha-channel presence, WAV duration, duplicate-content groups, missing references, and conflicting official entries. For single-frame images below its pixel limit, it measures alpha extrema and labels the pixels opaque, partially transparent, or fully transparent; animated or larger images and images scanned without Pillow have transparency marked `not_measured`. Non-WAV duration is `not_measured` unless an explicit trusted absolute `ffprobe` executable is provided; the tool passes media through `pipe:0`, restricts ffprobe to the `pipe` protocol, and applies a timeout.

From the repository root, replace the placeholders with the selected root and a new report path:

```powershell
$tool = 'AI\Codex\tools\asset_inspector.py'
$root = '<asset-root>'
$manifest = '<manifest-file>'
$report = Join-Path $env:TEMP ("asset-inventory-" + [guid]::NewGuid().ToString('N') + '.json')
python -B $tool $root --manifest $manifest --output $report
```

Omit `--manifest` when no manifest is being checked. Only pass `--ffprobe` with an explicitly trusted absolute local executable outside the inspected `ROOT` (on Windows, a directly executable `.exe` or `.com`). The `--output` destination must be new; the tool also prints JSON to stdout. Reports may expose local filenames, so keep them private and outside the repository when appropriate.

Interpret exit codes with the JSON result: `0` means the scan completed without manifest issues (duplicate content may be informational), `1` reports manifest issues such as missing references or conflicting official entries, and `2` means invalid input or an incomplete scan. A successful scan establishes file-level evidence only; it does not decide asset quality, rights, approval, correct use, import success, or acceptance.

## Hand off an archive review

After the asset manifest is internally consistent, use `storage_inspector.py` to review the same explicit root and manifest. Resolve it beside `asset_inspector.py` under `AI/Codex/tools`, relative to this Skill's physical path. Keep the manifest, policy, and reports outside the selected root: the storage review compares every regular file under that root with the manifest, and its report must also be outside the root. Select a controlled asset tree, not a whole workspace. Every regular file in the tree must be listed in the manifest; unlisted files, skipped paths, scan errors, or manifest conflicts block all review candidates.

The manifest can be shared by both tools. Set top-level `complete: true` only after you confirm every regular file under the chosen root is listed and all known references are recorded; it does not discover implicit references. `status: "superseded"` records an older version for review, while `original: true` protects an original source. A candidate is only a human-review lead when it is explicitly superseded, has an asset ID and version, explicitly declares `original: false`, has exactly one different official version for that ID, has no incoming manifest references, and is not a hard link. Older manifests can omit `original`, but storage review treats that as unknown and will not nominate that row. Any incomplete coverage or manifest issue suppresses the entire candidate list. Unknown status or version is never a candidate.

Run both tools with the same selected root and manifest. `storage_inspector.py` imports the shared manifest parser from `asset_inspector.py`; keep both source files together in `AI/Codex/tools` and resolve them relative to this Skill's physical path. Replace all placeholders with exact paths. The report directory must already exist, be local, and be outside the selected root; use new report names for every run.

```powershell
$root = '<selected-asset-subdirectory>'
$manifest = '<existing-manifest-outside-root.json>'
$reports = '<existing-local-report-directory-outside-root>'
$tag = [guid]::NewGuid().ToString('N')
$assetReport = Join-Path $reports "asset-review-$tag.json"
$storageReport = Join-Path $reports "storage-review-$tag.json"
$verifiedReport = Join-Path $reports "storage-verified-$tag.json"
python -B AI\Codex\tools\asset_inspector.py $root --manifest $manifest --output $assetReport
python -B AI\Codex\tools\storage_inspector.py $root --manifest $manifest --output $storageReport
python -B AI\Codex\tools\storage_inspector.py $root --manifest $manifest --verify $storageReport --output $verifiedReport
```

Review each JSON result, not only the exit code. `storage_inspector.py` can complete a metadata-only scan without a manifest, but it will return no candidates. Missing `complete: true`, unlisted files, skipped paths, scan errors, or manifest conflicts block all candidates. `protect` and `exclude` policy paths are skipped and also block the whole candidate list; a policy path that cannot be observed is a policy conflict. Use `--hash-scope REL` only for a concrete, approved child path that needs content hashing. Repeat identical `--policy` and `--hash-scope` options on the `--verify` command.

The storage report is read-only evidence, not an archive manifest or action plan. Its `--verify` mode repeats the scan and compares the report's complete core result and metadata with the current root, manifest, policy, and hash scopes. Without `--hash-scope`, it verifies file identities, sizes, and modification times, not file contents; these checks do not guarantee protection against malicious concurrent replacement by the same user. If the report differs, stop and review the changed scope; verification is not a signature or movement authorization. After reviewing each candidate against actual references, the retained official version, and a recovery path, use `storage-audit-and-archive` to prepare a separate exact archive plan. Obtain separate approval for that plan before any movement. Archiving preserves retrieval; it does not authorize deleting originals or archived copies.

## Coordinate related work

- For AI video materials, use the relevant `ai-video-*` skill to prepare or review a specific deliverable, then record the accepted versions and references here. Read its supporting references when that workflow calls for them.
- For interface screenshots or visual assets, use `visual-design-review` when visual approval or implementation comparison is part of the task.
- Use `storage-audit-and-archive` for a separate storage and archive review after asset versions and references are checked; its candidates are advisory and do not authorize movement or deletion.
- Use `data-change-review` for keyed CSV/JSON data comparison. Its report does not import or update records.
