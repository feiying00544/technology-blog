# Session-Linked Archive Review

Use this reference only when the user asks to archive or replay outputs tied to a conversation. Conversation selection does not expand file scope or grant permission to move files.

## Select and verify the history

- Default to the current conversation. For another session, require the exact user-selected thread ID or URL. Include child tasks only when their direct relationship is established; verify their outputs from the selected scope rather than relying on handoffs or old exclusion lists.
- A thread mentioned as background is not automatically in scope. Do not search all session logs. Read only the selected conversation, confirmed child tasks, and minimum artifact excerpts needed to establish ownership. Keep unavailable, ambiguous, or inaccessible facts unknown.
- Distinguish a read-only replay of existing records from a new archive. Do not backfill sidecars or alter receipts during replay.

## Prepare a recoverable candidate set

Record `sourceRoot`, `destinationRoot`, and `stateRoot` separately from verified records or the user's explicit scope. Never infer the control `stateRoot` from a payload directory. List exact source-relative and destination-relative paths, ownership evidence, bytes, justified hashes, decision and reason, keeper, and restore path. Count payload files separately from manifests, plans, receipts, sidecars, and other control records.

Do not make originals, cross-session files, runtime/application data, tests, or acceptance evidence automatic archive candidates. Include reproducible or non-regenerable evidence only when the user selected it and its ownership, paths, and recoverability are established. Do not require a duplicate keeper when the approved archive itself is intended to become the recoverable copy. Protect credentials, active data stores, and unknown-use files unless a specific safe and authorized recovery path exists.

For replay, compare the selected session's supported outputs and independent candidates with prior rejections, the approved list, formal manifest/receipt, and both live endpoints. Report missing expected entries and unexpected extras. A source item may be absent after a verified archive; absence alone or exit code zero is not a pass. An older batch without a session-link note may be associated only from direct evidence; do not write a note during replay.

## Approval and batch lifecycle

1. Draft the list from the selected conversation and directly confirmed outputs. Compare it with a bounded inventory and revisit prior exclusions; do not turn a discovery report into an executable manifest.
2. Present exact items, mappings, all three roots, evidence, unknowns, recoverability, and payload/control counts. Obtain approval for this exact list and archive operation before importing or registering an archive-mode batch.
3. Follow the selected CLI's current capabilities. For the legacy Go adapter, import only after approval of the exact candidates, payload roots, control-state root, and planned control-record writes; then reconcile, inspect the normalized manifest, and run a fresh dry-run. A dry-run before that approval is not a substitute for reviewing the proposed list.
4. Review the generated plan and obtain authorization for its exact valid digest before execute, resume, or restore. Approval of the candidate list does not approve a generated plan. If the plan is consumed, rejected, expired, or drifted, reconcile and prepare a fresh plan; an approval applies only to the exact plan digest it covers.
5. After execution, verify the receipt against the actual destination paths, sizes, and hashes. Source absence, a success code, or one matching hash does not prove completion.

Reuse an existing control record that links the selected session to its batch, manifest, plan, receipt, and supplements. If none exists, add a small human-readable session-link note beside control files only when persistent linkage is useful and within the approved scope; it is not a manifest or receipt field. Do not copy conversation transcripts or credentials into the note. Its absence does not block an otherwise approved batch.

For an interrupted batch, reconcile its original manifest and plan first. Do not append newly found files. A supplement has its own manifest, plan, and receipt, and needs authorization covering that exact supplement. Restore is a separate planned operation; preserve the original path and verify the restored content before replay. Never use this workflow to perform deletion or copy-delete.
