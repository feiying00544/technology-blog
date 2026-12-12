---
name: data-change-review
description: Review keyed changes between existing and incoming CSV or JSON data before an approved update; use for change evidence and application checks, not automatic imports.
---

# Data Change Review

Use this skill when a user needs to compare an existing dataset with an incoming dataset before deciding whether to apply changes. The review tool is read-only: it does not write to a database, import rows, or recommend deleting existing-only rows.

## Establish scope

- Confirm which file is the existing baseline, which is incoming, and which system or owner defines the authoritative source. Do not infer authority from filenames or modification times.
- Use only the explicitly selected UTF-8 CSV or JSON object-array inputs. Confirm their field names and choose one or more stable key fields; stop if the requested keys are missing, ambiguous, or not unique.
- Keep zero, empty text, `null`, and `false` distinct. Do not normalize them into one value or treat a missing field as an approval to clear it.
- Keep source files and reports local. The report contains input formats and SHA-256 fingerprints, selected key names, category counts, row numbers, and changed field names; it does not include input paths or business values. Treat fingerprints, field names, and output location as potentially sensitive.

## Produce and review a diff

Resolve `AI/Codex/tools/data_diff.py` from this repository, using the physical path of this Skill as the anchor rather than the current working directory. If the helper is missing or its interface differs from this guidance, stop and inspect its current help/source before proceeding.

From the repository root, replace the placeholders with the exact approved local input paths and choose a new report path:

```powershell
$tool = 'AI\Codex\tools\data_diff.py'
$existing = '<existing.csv-or.json>'
$incoming = '<incoming.csv-or.json>'
$report = Join-Path $env:TEMP ("data-diff-" + [guid]::NewGuid().ToString('N') + '.json')
python -B $tool $existing $incoming --key record_id --key item_id --output $report
```

Use the actual stable key fields instead of the example names. `--key` may be repeated for a composite key. The output path must be new; keep the report outside the repository when it may expose private paths or business context.

Review the tool's summary by category: added, updated, unchanged, and existing-only. Updated rows include changed field names; all categories use row numbers rather than record values. Treat empty or duplicate key conflicts as unresolved; do not omit conflicting rows to make a report pass. Existing-only rows remain in the baseline and are not deletion candidates. Check reported row and field references against the approved source records without copying business values into chat or logs.

Exit codes distinguish no change (`0`), detected changes (`1`), invalid input (`2`), empty or duplicate key conflicts (`3`), and a prior-report verification mismatch (`4`). Verification recomputes and strictly compares the report version, type, status, ordered keys, input formats and SHA-256 fingerprints, category counts, row details, conflicts, and preview-only action. It ignores only verification metadata. A truncated or altered core report fails verification, including changes such as `0` to `false`. This comparison is not a cryptographic signature or authorization to apply changes. Preserve the approved report and treat its metadata as sensitive. A nonzero code is evidence to interpret, not permission to continue; stop on invalid input, conflicts, or verification mismatch.

## Approval, application, and acceptance

- Before any write, present the exact existing and incoming sources, selected key fields, change-category counts, conflicts, and report summary. Obtain approval for this specific change set and the intended target.
- After approval and immediately before applying, rerun the same comparison with `--verify <prior-report.json>` and the same input paths and key fields. This confirms the report's core comparison result still matches the selected inputs and keys; it is not a cryptographic signature and does not authorize the application. If verification fails or either input changed, stop and prepare a new review for approval.
- This tool only previews differences. It must never be described or used as an import, database update, or authorization to write. Apply changes only through the target application's documented write path after explicit approval; if that path or rollback procedure is unknown, stop.
- After an approved application, verify the affected records and counts through the owning system's supported read path. Preserve the pre-change source/report and the system's recovery evidence. If results differ from the approved summary, stop further changes and follow the owner's documented restore procedure; do not invent a reverse update.
- Report the comparison result, application status, verification evidence, and any unknowns separately. A successful diff or local check does not prove database, service, or release acceptance.
