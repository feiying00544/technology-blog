---
name: scoped-commit
description: Review a proposed Git commit or execute a confirmed local commit. Review maintained tests with their feature, exclude disposable output and preserve staged changes.
---

# Scoped Commit

For a proposed scope or message, stop after presenting it. Stage or commit only when the user requests that action and confirms the exact scope. Follow project-specific Git role restrictions. A commit never implies push permission.

## Choose the message convention

- Read applicable AGENTS.md, CLAUDE.md and their applicable imports. Apply user filters strictly. Consult recent history for style only if HEAD exists. An initial commit has no previous revision.
- Prefer the repository's exact format. When none is defined, use Conventional Commits (`type(scope): description`). Infer scope from the changed modules. For repositories using `[Action][Module]Summary`, use Add for additions, Remove for deletions, Fix for corrections and Modify for other changes. Use Config or README for those scopes when appropriate. Combine only relevant modules in a single bracket pair.
- Follow local limits. In technology-blog keep the entire message within four lines, with no attribution trailers. Do not generalize this project's syntax to other repositories.
- Claude Code users can opt into the [message check](README.md). It checks some inline messages only. Never install a hook or change permissions as part of preparing a commit.

## Establish the scope

- Inspect the current branch, `git status --short --untracked-files=all`, staged diff, unstaged diff, and untracked files. Read all relevant hunks, including mixed-purpose files.
- Include maintained regression tests, fixtures, test policy, runners and necessary tools in scope review with their feature unless project rules or the user exclude them. Check package-local Go tests, generated entry points, policy fingerprints and referenced inputs. Identify missing or ignored dependencies that would break a clean checkout. A scope review does not authorize staging.
- Exclude one-off probes, temporary acceptance scripts, generated results, logs, caches and local-only files by default. List exclusions with reasons, including tracked and already staged items. If no candidates remain, report that and stop.
- Identify test code and fixtures (`tests/`, `__tests__/`, `test_*.py`, `*_test.go`, `*.test.*`, `*.spec.*`), acceptance scripts and checklists (`e2e/`, `acceptance/`, `验收/`), and verification outputs such as reports, logs, and screenshots (`resource/verify/`). Check file purpose and project conventions before excluding a path by name. Flag uncertain files separately and keep them out pending clarification.
- Preserve pre-existing staged changes. Never reset, unstage, discard, or overwrite them to make a commit fit the proposed scope.
- If a task-start workspace snapshot exists, locate the helper relative to this skill's physical location and use `workspace_inspector.py compare` with that baseline. Treat its classifications as metadata evidence, then inspect the actual Git diffs. Without a task-start snapshot, do not infer which existing changes belong to this task; ask the user to confirm the exact scope.
- For a partially staged file, compare the index and unstaged hunks separately. If only the existing staged version was confirmed, leave the working copy and index entry untouched. If whole-file staging would include unconfirmed edits, show the affected hunks with sensitive values redacted and resolve the scope before staging.
- Present exact paths to include, paths to exclude with reasons, a concise summary of each included change, any scope uncertainty, and the proposed commit message. Show the exact diff when file-level scope is mixed or ambiguous. An explicit confirmation already given in the current conversation for this same scope, content, and message remains valid; do not ask for it again if the staged and working-tree state is unchanged. A general request to commit is not confirmation of a specific diff.

## Closeout

Review in place without creating a temporary branch, worktree, build, copied checkout or persistent report. Reuse valid evidence when inputs, environment, version and coverage match. Mark missing required verification pending. Review the changed scope and dependencies when evidence drifts. Preserve unrelated work. Account for each owned item as reviewed for commit, committed, intentionally local, archived, pending archive, or blocked with an owner. Inspect known ignored outputs separately. An ignore rule alone does not make data disposable. Do not expand ignore rules to hide unknown files.

## After confirmation

- Before staging, check the entire index. If it contains excluded or unconfirmed paths or hunks, report them and stop without changing the index.
- Stage only individually confirmed whole files that need staging using `git --literal-pathspecs add -- <file> ...`. Do not stage directories or use `git add .` or `git add -A`. Review both endpoints of any rename.
- Re-read the staged names and diff immediately before committing. If paths or content changed since confirmation, stop, present the revised scope, and get confirmation for the change.
- If the final staged diff contains excluded or unconfirmed changes, stop without committing or altering the index.
- Follow the repository's commit-message convention. Do not add co-author trailers unless the user and project rules explicitly require them.
- Commit only the verified index with the exact confirmed message. Do not add new paths on the commit command line.
- Verify the new commit ID, paths, diff and remaining workspace state. If a hook fails, rewrites files or the result is interrupted, inspect HEAD and the index before retrying. Never bypass hooks or automatically amend a commit.
- Do not push, publish, deploy, or perform another external write unless the user separately requests and confirms that action.

## Workspace snapshot helper

When a starting snapshot is needed, resolve this `SKILL.md` to its physical file path, following links or junctions, then locate `../../tools/workspace_inspector.py` from the skill directory. Do not resolve tools from the current working directory or assume this repository is the installation location. Confirm the helper exists before use.

The helper accepts repository-relative `--path` selections or a UTF-8 JSON `--paths-file`. Prefer stdout. If a file baseline is essential, use an unoccupied approved project-local task path outside the selected inputs and retire it when its authorized use ends. Snapshot and comparison reports contain paths and status metadata, not file contents; handle paths as potentially sensitive. The snapshot is best-effort and non-atomic. A snapshot created after work began cannot establish task ownership.
