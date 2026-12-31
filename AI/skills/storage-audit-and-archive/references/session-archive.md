# Session-Linked Archive Review

Review the current or a precisely selected session, prepare a recoverable archive set, or replay a completed batch. Session selection is conversation context; it is not a `go-tool` CLI option.

---

## Scope and evidence

Use this recovery workflow for valuable material and historical selections. For an approved, disposable new task directory use [Closing a session](../SKILL.md#closing-a-session) instead. Do not register the same output in both routes. Separate a project's historical state from a new active control root. A relocated receipt keeps its old bindings and cannot initialize a fresh lock domain.

- Default to the current conversation. For another one, require the user's exact thread ID or URL. Include child tasks only when the selected conversation establishes their direct parent/task relationship; verify their actual outputs from scoped commands and files, not just a handoff or an old exclusion list.
- A different session mentioned as provenance or in a handoff is not automatically in scope. Ask the user to select it before collecting its outputs. Topic similarity, date proximity, shared repository, or agent name is insufficient.
- Read only the selected conversation, confirmed child tasks, and minimum artifact excerpts needed. Do not search all session logs or copy transcript content into manifests, receipts, or project docs. Keep unavailable and ambiguous facts `unknown`.
- Distinguish a read-only **replay** (existing manifest/receipt) from a **new archive** (no formal batch yet). New archives may be planned from the selected conversation, confirmed child-task outputs, and a bounded independent inventory. Recheck previously rejected/excluded entries and actual generated outputs; either list may be incomplete.

## Roots and candidate record

Record `sourceRoot`, `destinationRoot`, and `stateRoot` separately for each volume group. Follow [Archive roots](../SKILL.md#archive-roots) for volume verification, destination selection, and the independently established active control root. Do not move control records with the payload.

For each proposed file, retain exact source-relative and destination-relative paths, bytes, SHA-256 when justified, session/task ownership evidence, the decision and reason, and the exact restoration path/procedure. Record candidates, rejected items, protected items, and unknowns separately. Count payload entries separately from manifests, plans, receipts, sidecars, and other control material.

Originals, cross-session files, live runtime/application data, and formal tests are not automatic archive candidates. Reproducible tests and nonregenerable acceptance evidence may be included when the user explicitly selects them, ownership and scope are established, and bytes can be preserved and restored to their original paths. Do not require a duplicate keeper when the approved archive itself is intended to become the recoverable copy. Protect credentials, active data stores, and unknown-use files unless a specific safe, authorized procedure covers them.

## New archive: review, approve, then use the existing CLI

1. In chat, prepare an unregistered draft from the selected session and directly confirmed task outputs. Compare it with a bounded independent inventory and revisit every prior rejection. Verify exact files, roots, volume identities, and the independently established control root for each group. Do not turn a draft or discovery report into a CLI manifest.
2. Present exact paths, target mappings, measured metadata, ownership evidence, exclusions/unknowns, recoverability, and payload/control counts. The user must approve this exact candidate list, roots, and archive operation before importing or registering it.
3. Only after that approval, use the existing workflow: check capabilities, `archive import --mode archive`, `archive reconcile`, inspect the normalized manifest, then `archive dry-run`. Do not require a CLI dry-run before import; that would register an unapproved draft and create a circular gate.
4. Review the plan, receipt/state, conflicts, keeper/path behavior, and source/destination snapshots. Before execute, ensure the user's explicit authorization covers this exact unchanged plan and digest; do not ask again only to restate authorization that already applies. If authorization is absent/expired or the plan/scope drifted, stop for fresh approval. Then use supported `archive execute` and verify each source is absent and each destination has the expected length and hash. Count both-present, both-missing, conflicting, unreadable, and protected items separately. Recheck keepers, receipts, and recovery records before closing the batch. Source absence alone, a successful exit code, or a single matching hash does not prove completion.

Reuse an existing searchable control record that links the selected session to its batch, supplement, manifest, and receipt. If none exists and a persistent link is useful and within the user's approved scope, the default is a small `<stateRoot>/<profile>/<batch>/session-link.md` beside the control files, separate from payload under `destinationRoot`; record the session locator, confirmed child task IDs, status, approved scope, manifest/plan/receipt paths, and supplement links. It is a human-readable sidecar, not a CLI manifest/receipt field. If adding it is not needed or authorized, report the linkage in the review instead; its absence does not block an otherwise approved batch. Do not copy transcripts or credentials. Optional in-progress notes may remain in chat; never backfill records during a read-only replay.

For go-tool finished independent-build output, first split ordinary private rebuildable entries from important recoverable and retained entries using workbench metadata-only inspect/bridge selection; unselected protected content is not opened by that inspection. Follow the ordinary workflow for the first group. Use the full formal lifecycle below only for separately approved important items.

After the exact list and roots are approved, use the existing [CSV import and archive lifecycle](cli-workflows.md#csv-import-and-archive-lifecycle) for `import → reconcile → dry-run → execute` and final receipt/source/destination verification. Do not pass a session ID/URL to the CLI. For toolVersion 1.4.0+, use [exact manifest-file snapshots](cli-workflows.md#exact-manifest-file-snapshots-toolversion-140) only when capabilities declares support; execution reuses the saved plan and must not repeat `--snapshot-mode`. Follow the same lifecycle reference for approval, interruption, resume, and restore.

## Replay and interrupted work

For a zero-side-effect replay, inspect only existing records and selected endpoints using read-only file/metadata commands; do not import, create plans, execute, resume, restore, or write sidecars. Compare session-supported outputs and independent candidates against prior rejections, the approved list, formal manifest/receipt, and both live endpoints. Report both missing expected entries and unexpected extras; show payload and control counts separately. An archived item may correctly be absent from `sourceRoot` when its destination and receipt match. If an older batch has no session-link note, report the association as reconstructed from direct evidence; do not backfill its formal records during replay. A missing source alone or exit 0 alone is never a pass.

For an interrupted batch, reconcile its original manifest and supported plan first. Resume or restore only the original approved scope using operations declared by current CLI capabilities. Do not append newly found files to the interrupted manifest. A supplement gets its own batch, manifest and receipt. Link it to the original batch in an existing control record or in the review; use an existing authorization only when it explicitly covers that exact supplement, otherwise obtain approval. Preserve the unresolved original state if support or scope is unclear. See [CLI workflows](cli-workflows.md) for supported plan, resume, and restore commands.

## Natural request examples

> 归档本次会话产出的参考素材和验收文件，先列清单、复查旧排除项并保留未知项，暂不开始移动。

> Review only thread `<exact thread ID or URL>` and its directly confirmed child tasks. Prepare the archive list and path mapping for my review; do not include another referenced thread unless I select it too.
