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

## Choose the evidence needed

- For version tracking, record the actual files, sources, known references and acceptance status. A missing inventory tool does not block a manual version review.
- For media metadata, SHA-256, manifest issues or duplicate groups, read [asset inventory](references/inventory.md). The scanner reads recognized media contents. Use only the selected local tree. For metadata-only storage questions, use the storage review directly.
- Only for requested archive review, hand off the same bounded root and manifest to `storage-audit-and-archive`. Keep the manifest and reports outside that root. Declare `complete: true` only after accounting for every regular file and known reference. Preserve missing `original` as unknown. Confirm implicit consumers, the retained version and a recovery path before proposing movement.

## Coordinate related work

- For AI video materials, use the relevant `ai-video-*` skill to prepare or review a specific deliverable, then record the accepted versions and references here. Read its supporting references when that workflow calls for them.
- For interface screenshots or visual assets, use `visual-design-review` when visual approval or implementation comparison is part of the task.
- Use `data-change-review` for keyed CSV/JSON data comparison. Its report does not import or update records.
