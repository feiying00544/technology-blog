# Manual cleanup and session binding

Use this optional workflow after a storage audit produces an exact per-file manual cleanup list. Preserve the active project's rules and workspace boundaries. The go-tool helper is a local Windows workflow when its reviewed script and supported fixed NTFS volumes are available and the project permits its state writes. Other environments may remain read-only.

## Session handling

The go-tool desktop workbench's **Codex 存储清理** view lists registered batches through `build/manual_cleanup.py --list-batches-json`. The user selects the exact reviewed batch and launches the original terminal through `workbench/desktop/LaunchCleanup.ps1`. Only the user may give the interactive confirmation. Do not launch the terminal on the user's behalf.

The file helper restricts eligible roots and protects repository paths. A date-suffixed folder, an in-project `archived` task, a size estimate or a successful directory rename does not imply eligibility. Check the selected helper's current contract. Leave unsupported and mixed roots out of the manual queue. Do not rename a folder to evade an eligibility check, authorize a drive-wide temp root or re-register completed batches.

- Review each file's purpose, keeper, rebuild basis and recovery loss. Protect credentials, active data, receipts, evidence and unverified files.
- Select the exact list produced or explicitly selected in the current main session. Never choose a list by global recency. A sub-agent must receive the main session identity explicitly.
- When the user authorizes automatic association and the project permits it, the session runs register for that list and its independently retained digest. The supervisor independently reviews the binding, then the authorized session runs seal and the read-only preview. The user need not enter these commands. Registration and sealing do not authorize deletion.
- Never derive approval by reading a mutable binding alone.
- Return the single manual command to the user. Do not run the manual menu, execution branch or confirmation on the user's behalf. The user selects a batch, reviews the preview and confirms permanent deletion in their terminal. The helper then verifies the result. After verification, Y returns to the list and Enter exits.
- If there are no candidates, the task is read-only, the environment is unsupported, or registration would cross an unauthorized workspace boundary, report the findings without creating state. Preserve separate batches, receipts and recovery evidence.

The legacy file `--execute` entry requires a separately saved file pin, an externally reviewed binding digest and interactive terminal confirmation. Provide the single manual command to the user. Old records without a pin remain eligible for applicable read-only verification, which grants no execution permission.

## Retiring historical archive payloads

Classify an existing batch once, using the current inventory and its original control records. Keep this assessment in the conversation. A file manifest, reviewed binding and independent pin are operational controls for an authorized manual batch. They are retained until the associated verification and recovery obligations end. A standalone audit creates none of them.

1. Identify the exact archive root, batch and current endpoints. Reconcile original approvals, consumption records, both journals, results, later continuations, restore maps and previous cleanup receipts when present. Match records by scope and digest. A missing result cannot be inferred from current target contents. Keep incomplete or disputed transactions frozen. Never replay an old approval, manufacture a receipt or create a second active lock domain.
2. Exclude tracked or unique work, active writers, unreadable or linked entries, unknown items, controls, required evidence, credentials and files needed by other batches. Verify replacement copies and their references independently. Preserve the original control records even after retiring payloads. When retirement ends a supported recovery or comparison, record the specific authorization and loss in the existing batch description.
3. For approved disposable subsets, use only the helper's supported project and archive paths. A cache additionally needs a known producer, an inactive owner and a matching file layout. Exclude browser profile parents, storage databases and persistent caches. Do not use a date pattern or a project-wide exception. Split only at disjoint roots, within the manifest, binding and future receipt limits. Count each file identity once and report logical size and estimated allocation separately.
4. Bind only new eligible files. Reuse unchanged bindings and pins, leaving changed or interrupted selections out of the ready list. The user selects and confirms each batch. Reconcile the manual receipts before classifying payloads as retired. A later run must preserve verified outcomes and skip completed items.

## Local helper

Prefer the configured go-tool workspace. In the local sibling-worktree layout, resolve the canonical technology-blog SKILL.md source first. Use Git to establish the containing technology-blog worktree root, then examine its sibling go-tool worktree. Verify that Git reports the expected root, read its AGENTS.md and docs/guides/manual-storage-cleanup.md, and inspect build/manual_cleanup.py for the supported interface. A directory name alone does not establish identity.

For an authorized inventory session with reviewed candidates, the local commands have the following form. Substitute the verified helper path and values from the current session.

~~~text
python -I -B <verified-helper> register --session <main-session> --manifest <absolute-manifest> --sha256 <independent-digest> --batch <batch-id>
python -I -B <verified-helper> seal --session <main-session> --batch <batch-id> --binding-sha256 <independently-approved-binding-digest>
python -I -B <verified-helper> --session <main-session> --batch <batch-id>
~~~

The user runs build/manual_cleanup.cmd from the verified go-tool workspace, or python -I -B build/manual_cleanup.py --manual. The noninteractive --list-batches mode lists bindings without deletion. Missing seals allow preview only. Existing receipts permit verification only. For another project, use the helper only when its instructions and the user's scope explicitly permit the integration and control records. Do not copy the script or state into another project.

## Directory cleanup

The optional directory workflow predicts only empty subdirectories made eligible by the selected files. A completed historical file batch can be reviewed for directory-only cleanup after its file receipt verifies. Roots, keepers, controls, other batches and non-candidate contents remain protected. An empty result creates no plan or pin.

For an explicitly authorized session and batch, the session maintainer runs `directory-preview` with `--session` and `--batch`. Review the exact plan, recovery map and digest independently. Only then may the authorized session run `directory-seal` with the same scope and `--plan-sha256` set to that reviewed digest. Never seal the latest plan automatically. Preview and sealing do not authorize deletion.

Return only the single manual command from the verified go-tool workspace to the user. The user selects the batch and mode and confirms in an interactive terminal. Future mode can combine files and signed empty subdirectories. Completed mode removes no files. Directory receipts record ordered intent, success and completion; reconcile them with the file receipt and exact directory difference. Preserve interrupted or conflicting records and do not resume automatically. Legacy file receipts retain their existing verification rules.

Recovery metadata includes directory times, attributes, owner, group and DACL. It excludes SACL and cannot guarantee original identity or exact time restoration. Use only trusted local fixed NTFS archives with writers stopped. Directory checks require readable owner, group and DACL, and reject protected DACLs and explicit ACEs. Access time is recorded, while expected child removal can change write time. The cooperative mutex cannot prevent unrelated processes from changing the tree.

## Read-only verification

After the user reports a manual action, verify only the explicitly selected session and batch when the project permits this read. Resolve the helper from the verified go-tool workspace and inspect its supported interface. The `--verify` branch reads the binding, manifest and receipts and checks live files and directory identities. It uses the helper's coordination mutex without creating a lock file. It does not run the manual menu or authorize deletion.

```text
python -I -B <verified-helper> --verify --session <main-session> --batch <batch-id>
```

- Check the independently reviewed manifest and binding pins against the selected scope and the separately stored confirmation pin. Do not derive approval from a mutable binding. The `--verify` branch does not itself establish the independent pin or prove the user's authorization.
- For legacy records, validate the original manifest, directory evidence and legacy script gate. When both local and legacy receipts are expected, check that both exist and are byte-identical. An original legacy receipt without a binding digest is accepted only under the helper's specific legacy association rules. Missing, divergent or unclosed receipts leave completion unverified.
- Reconcile each ordered intent and success against the exact file, size and hash, the final count and the actual missing candidates. Recheck retained files and their hashes, directory identities, and candidate-root membership. Report remaining, changed, unreadable and unknown entries separately. A success event or exit code alone does not establish completion. The helper prints at most 20 remaining paths, so use the bounded summary and authorized per-item evidence when the list is longer.
- A file manifest does not authorize removal of directories, empty folders or other unlisted objects. Preserve them. Compare entries across batches using verified path and file identity, including keeper/candidate intersections, before counting results. Do not double-count repeated items or infer independent storage from equal content.
- Report logical bytes of verified files separately from observed net free-space change. Allocation, hard links, concurrent activity and filesystem overhead can affect the latter. Do not claim reclaimed capacity without a measured, attributable result.
- Re-review only entries affected by a material evidence or scope change. Preserve prior decisions and receipts. A retained or protected item stays so until its applicable decision is explicitly withdrawn or superseded; a new review does not make it a candidate.

Never run `--manual`, `--execute`, the interactive menu or its confirmation on the user's behalf. Do not register or seal during a read-only verification. If verification is blocked or its evidence is incomplete, report the unresolved items without changing records.

## Current formal boundary

The deployed Python 3.14.7 `python-formal-v1` workbench capability provides a read-only photo preview. Photo execution is disabled. The Go storage modules are retired and must not be started as fallback. Preserve old independently signed records and original control paths. The active historical domain does not authorize a cleanup. Only the user may confirm an authorized execution. Review exact scope and capability independently before any action. No real cleanup was performed.
