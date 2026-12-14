---
name: data-change-review
description: Compare existing and incoming UTF-8 CSV or JSON records by stable keys, review conflicts and verify an approved diff before application. The comparison is read-only.
---

# Data Change Review

Use this skill when a user needs to compare an existing dataset with an incoming dataset before deciding whether to apply changes. The review tool is read-only: it does not write to a database, import rows, or recommend deleting existing-only rows.

## Establish scope

- Confirm which file is the existing baseline, which is incoming, and which system or owner defines the authoritative source. Do not infer authority from filenames or modification times.
- Use only the explicitly selected UTF-8 CSV or JSON object-array inputs. Confirm their field names and choose one or more stable key fields; stop if the requested keys are missing, ambiguous, or not unique.
- Keep zero, empty text, `null`, and `false` distinct. Do not normalize them into one value or treat a missing field as an approval to clear it.
- CSV fields are strings. JSON values retain their types. Check key types on both sides before interpreting unexpected additions or existing-only rows, especially numeric IDs and leading zeros.
- Keep source files and reports local. The report contains input formats and SHA-256 fingerprints, selected key names, category counts, row numbers, and changed field names; it does not include input paths or business values. Treat fingerprints, field names, and output location as potentially sensitive.

## Produce and review a diff

Resolve `../../tools/data_diff.py` from the physical directory containing this Skill after following links. Inspect its help if the interface differs. If missing, identify the missing comparison or verification evidence.

Replace the placeholders with the resolved helper and selected local input paths. Choose a new report path.

```powershell
$tool = '<resolved-absolute-path-to-data_diff.py>'
$existing = '<existing.csv-or.json>'
$incoming = '<incoming.csv-or.json>'
$report = Join-Path $env:TEMP ("data-diff-" + [guid]::NewGuid().ToString('N') + '.json')
python -B $tool $existing $incoming --key record_id --key item_id --output $report
```

Use the actual stable key fields instead of the example names. `--key` may be repeated for a composite key. The output path must be new; keep the report outside the repository when it may expose private paths or business context.

Review the tool's summary by category: added, updated, unchanged, and existing-only. Updated rows include changed field names; all categories use row numbers rather than record values. Treat empty or duplicate key conflicts as unresolved; do not omit conflicting rows to make a report pass. Existing-only rows remain in the baseline and are not deletion candidates. Check reported row and field references against the approved source records without copying business values into chat or logs.

Read stdout JSON alongside the exit code. `0` means unchanged and `1` means changed. Stop writes on invalid input (`2`), key conflicts (`3`) or a stale report (`4`). A comparison-only request ends with the findings.

## Approval, application, and acceptance

- Before any write, present the exact existing and incoming sources, selected key fields, change-category counts, conflicts, and report summary. Obtain approval for this specific change set and the intended target.
- After approval, immediately before applying, rerun the same inputs and ordered keys with `--verify <prior-report.json>` in place of `--output`. Require `verification: matched` and a conflict-free result. A matched changed report still exits `1`. Verification compares input fingerprints, keys and typed core report fields. It cannot detect a live target changing since export. Recheck the target baseline through its supported read path. If either input or the target drifted, stop and renew the review and approval.
- This tool only previews differences. It must never be described or used as an import, database update, or authorization to write. Apply changes only through the target application's documented write path after explicit approval; if that path or rollback procedure is unknown, stop.
- After an approved application, verify the affected records and counts through the owning system's supported read path. Preserve the pre-change source/report and the system's recovery evidence. If results differ from the approved summary, stop further changes and follow the owner's documented restore procedure; do not invent a reverse update.
- Report the comparison result, application status, verification evidence, and any unknowns separately. A successful diff or local check does not prove database, service, or release acceptance.
