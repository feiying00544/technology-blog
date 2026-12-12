---
name: scoped-commit
description: Review uncommitted changes and prepare a scoped Git commit while preserving existing staged work. Use when the user asks to commit changes.
---

# Scoped Commit

Prepare a commit that contains only the user-confirmed scope. Never commit an unconfirmed scope. A request to prepare a commit is not permission to push.

## Establish the scope

- Inspect the current branch, `git status --short`, staged diff, unstaged diff, and untracked files. Read all relevant hunks, including mixed-purpose files. Do not exclude tests by default.
- Preserve pre-existing staged changes. Never reset, unstage, discard, or overwrite them to make a commit fit the proposed scope.
- If a task-start workspace snapshot exists, locate the helper relative to this skill's physical location and use `workspace_inspector.py compare` with that baseline. Treat its classifications as metadata evidence, then inspect the actual Git diffs. Without a task-start snapshot, do not infer which existing changes belong to this task; ask the user to confirm the exact scope.
- If a selected file contains partially staged content or changes outside the requested scope, explain that whole-file staging would include them. Stop and ask the user to stage the intended hunks or confirm the full file content.
- Present exact paths to include, paths to exclude with reasons, a concise summary of each included change, any scope uncertainty, and the proposed commit message. Show the exact diff when file-level scope is mixed or ambiguous. An explicit confirmation already given in the current conversation for this same scope, content, and message remains valid; do not ask for it again if the staged and working-tree state is unchanged. A general request to commit is not confirmation of a specific diff.

## After confirmation

- Stage only the confirmed paths. Do not use `git add .` or `git add -A`.
- Re-read the staged names and diff immediately before committing. If paths or content changed since confirmation, stop, present the revised scope, and get confirmation for the change.
- If the staged index contains unconfirmed paths or hunks, stop without changing the index.
- Follow the repository's commit-message convention. Do not add co-author trailers unless the user and project rules explicitly require them.
- Do not push, publish, deploy, or perform another external write unless the user separately requests and confirms that action.

## Workspace snapshot helper

When a starting snapshot is needed, resolve this `SKILL.md` to its physical file path, following links or junctions, then locate `../../tools/workspace_inspector.py` from the skill directory. Do not resolve tools from the current working directory or assume this repository is the installation location. Confirm the helper exists before use.

The helper accepts repository-relative `--path` selections or a UTF-8 JSON `--paths-file`. Prefer a new `--output` metadata file outside the repository. Snapshot and comparison reports contain paths and status metadata, not file contents; handle paths as potentially sensitive. The snapshot is best-effort and non-atomic. A snapshot created after work began cannot establish task ownership.
