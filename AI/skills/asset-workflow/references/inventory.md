# Asset inventory

Resolve `../../tools/asset_inspector.py` from the physical Skill directory containing `SKILL.md`, following links and junctions. Inspect current help if the interface differs. Use a fresh report path outside the selected root.

The scanner skips links and junctions and hashes recognized media. Manifest checks cover explicitly declared paths and references only. This example uses a fully inventoried tree.

```json
{"complete":true,"assets":[{"path":"references/source.png","asset_id":"character-portrait","version":"source","status":"original","original":true,"references":[]},{"path":"revisions/portrait-v1.png","asset_id":"character-portrait","version":"v1","status":"superseded","original":false,"references":["references/source.png"]},{"path":"approved/portrait-v2.png","asset_id":"character-portrait","version":"v2","status":"official","references":["references/source.png"]},{"path":"production/scene.json","asset_id":"scene-01","version":"v1","status":"official","references":["approved/portrait-v2.png"]}]}
```

An `official` entry requires a nonempty `asset_id` and `version`. Use it only after approval. The asset parser defaults an omitted `original` flag to false for compatibility, but the storage review requires an explicit `original: false` for any superseded candidate.

```powershell
$tool = '<resolved-absolute-path-to-asset_inspector.py>'
$root = '<selected-asset-directory>'
$manifest = '<existing-manifest-outside-root.json>'
$report = '<unused-local-report-path-outside-root.json>'
python -B $tool $root --manifest $manifest --output $report
```

Omit `--manifest` for media inventory alone. Reports include filenames and are also printed to stdout. Keep them private. Exit code `0` allows informational duplicate groups, `1` reports manifest findings, and `2` indicates invalid input or incomplete coverage.

- Review dimensions and measured alpha extrema separately. Transparency may be `not_measured` for animated or oversized images or when Pillow is missing.
- WAV duration is measured directly. Other formats need a trusted absolute local `--ffprobe` program outside the scanned root (on Windows, a direct `.exe` or `.com`). Treat missing measurements as unknown.
- A successful inventory cannot establish rights, visual quality, approval, import success or the absence of embedded references. For storage review, use the separate storage inspector's coverage and candidate checks.
