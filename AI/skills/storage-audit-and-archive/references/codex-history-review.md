# Codex History Review

Review session artifacts and history growth as separate questions. This reference does not authorize transcript access, cleanup, archival, or deletion.

---

## Choose the scope

- Session-artifact review asks which outputs belong to a selected conversation and its confirmed child tasks. Follow [session-linked archive review](session-archive.md). A session locator establishes context only and is not a tool argument.
- History-growth review asks about storage occupied or changed by Codex history. Start with the requested user, local time window, and storage scope. Separate session files, archived sessions, database files, and caches. Do not interpret a file count as a session count or treat growth as a list of disposable files.
- Default to file-system attributes only, such as type, logical size, timestamps, and safe link status within explicitly selected roots. Do not read transcript bodies, prompts, instructions, tool output, databases, or application state. Skip links, placeholders, inaccessible items, and out-of-scope paths, and record the resulting coverage gaps.
- If a specific classification cannot be established from attributes, first check whether the user explicitly authorized the exact metadata fields and scope. Only then may a bounded first-line read extract the authorized metadata fields from an ordinary session file. Treat all other fields as untrusted and discard them. Do not read subsequent lines or use first-line access to retrieve message content or instructions. If the safe field extraction is unavailable or the first line exceeds the bound, keep the classification unknown.
- Never include transcript text, instructions, database contents, raw session identifiers, or identifying paths in reports or shared records. Use aggregate counts and non-identifying labels. Keep any necessary local linkage private and within the approved scope. Do not upload local history or monitor state.

## Reuse the local monitor when authorized

Read the installed `%USERPROFILE%\.codex\tools\history-budget\README.md` for the current contract. When the user has already authorized the local history-budget pilot review, prefer the read-only `pilot-status` result. It reads existing pilot state without a new file scan. Use `--details` only when the authorized question needs the bounded recent sample and event groups. The command is for reference here and is not an instruction to start, sample, or restart the pilot.

```powershell
python -I -B "$env:USERPROFILE\.codex\tools\history-budget\monitor.py" pilot-status
python -I -B "$env:USERPROFILE\.codex\tools\history-budget\monitor.py" pilot-status --details
```

Do not run `pilot-start`, `start`, or `end` as a substitute for a read-only review. If the pilot is unavailable, expired, incomplete, or outside the authorized scope, report that limitation. Do not create or repair monitor state. Follow any separately applicable project sampling rules only under their own authorization.

## Interpret the evidence

- The pilot is a bounded local sample, not a complete audit. The initial complete enumeration establishes a file baseline and does not guarantee metadata classification. Later samples can miss changes due to time limits, entry caps, errors, links, placeholders, or missing prefixes.
- Project and child-task groups depend on recognized metadata. Keep unidentified project, source, format, or fork status unknown. File totals and the count of files at or above 10 MiB are proxies, not deduplicated session counts. Do not infer that a large file belongs to a particular task.
- Logical size differs from allocated size and reclaimable space. Compressed file bytes cannot be compared directly with uncompressed bytes. A possible JSONL/ZST match is a clue, not proof of compression. Missing from an incomplete sample is not proof of deletion.
- Event totals can count the same change more than once. Concurrent activity contributes to global net growth, and the invoking project does not establish ownership. Compare only compatible coverage and time windows. Cache subset comparisons require matching coverage fingerprints and no timeout or uncertain errors. Partial cache or database results must not be presented as complete growth.
- Keep UTC sample times separate from local-day aggregates. State the sample count, window, scope, known gaps, and whether each figure is a file proxy or a deduplicated session measure. If the denominator or attribution is unknown, report it as unknown. Do not infer a percentage from incomplete evidence.

For a session-to-archive link, use confirmed selected-session outputs and the separate approval workflow. Skip any attempted join when identifiers are missing, ambiguous, outside scope, or would disclose protected metadata. Report the skipped linkage as unknown without exposing the identifiers. Monitor evidence never proves an artifact is safe to move or delete.
