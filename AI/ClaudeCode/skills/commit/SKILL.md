---
name: commit
allowed-tools: Bash(git add:*), Bash(git status:*), Bash(git commit:*), Bash(git diff:*), Bash(git log:*), Read
description: Prepare a scoped Git commit using the project's CLAUDE.md conventions. Stage and commit only after confirmation.
---

## Context

- Inspect `git status --short --branch --untracked-files=all`, `git diff` and `git diff --cached` separately. Read relevant untracked files safely. Avoid exposing private content in the proposal.
- Use `git log --oneline -5` for style only when history exists. An initial commit has no HEAD to diff against.
- A message or proposal request ends before staging. Only execute a requested commit after confirmation.

## Your Task

1. Check the project's CLAUDE.md and its applicable imports, including any shared AGENTS.md, for commit conventions.
2. If no convention is defined, use Conventional Commits (`type(scope): description`).

### Determine Action/Type

Analyze the diff to infer the appropriate action:

| Condition | Action |
|-----------|--------|
| All changed files are newly created | Add / feat |
| All changed files are deleted | Remove |
| Diff fixes broken logic, incorrect conditions, typo corrections, error handling gaps | Fix |
| All other modifications (refactors, updates, enhancements) | Modify / refactor |

### Determine Module/Scope

- Derive from the directories or functional domains of changed files
- Use directory names as module names (e.g., `AI/` → AI, `Git/` → Git)
- For config/dotfiles changes: use `Config`
- For README-only changes: use `README`
- Multiple modules: comma-separated in one bracket pair, limit to 3-4 max

### Confirm Before Committing

Before staging and committing, present the user with:

1. **Files to stage** — list each file path you plan to `git add`
2. **Files excluded** — list modified/untracked files you will NOT include (and why)
3. **Change summary** — summarize each included change; show the exact diff when file-level scope is mixed or ambiguous
4. **Proposed commit message** — the full message you will use

If the user provided a filter (e.g., "only md files", "only AI/ directory"), apply it strictly and show what was filtered out.

Before presenting the plan, inspect `git status --short` and the staged diff. Treat pre-existing staged changes as user-owned: include their exact paths and content only when they are in scope. If staged content falls outside the confirmed scope, or a selected file has partial staging that the user did not authorize replacing, stop and ask how to proceed. Do not unstage, reset, or discard existing staged changes. Explain that `git add <file>` stages the whole current file, including its staged and unstaged edits.

Wait for explicit user confirmation before proceeding unless the user already confirmed this same file/content scope and commit message in the current conversation. Do not ask again when the confirmation still matches the unchanged staged and working-tree state. If the user asks for an adjustment, revise and re-present; if the scope or content changes after confirmation, get confirmation for the change.

### Execute (after confirmation)

1. Recheck the whole index and confirmed content. Stop on drift. Stage only confirmed whole files with a quoted literal pathspec for each file, e.g. `git add -- ':(literal)docs/guide.md'`. Leave any confirmed index-only version untouched. Never stage directories or use `git add .` or `git add -A`.
2. Re-read `git diff --cached --name-status` and `git diff --cached`; stop if paths or content exceed the confirmed scope. Do not change the index to force a match.
3. Create the commit with the confirmed message
4. NEVER include `Co-Authored-By` or any co-author attribution trailer
5. Maximum 4 lines for the entire commit message (subject + optional body)
6. Verify the resulting commit and remaining status. On interruption or hook failure, inspect the index and history before retrying.

Do not push, publish, deploy, or perform another external write as part of this skill. Those actions require a separate user request and confirmation.
