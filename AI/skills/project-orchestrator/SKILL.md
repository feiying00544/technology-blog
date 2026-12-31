---
name: project-orchestrator
description: Plan work across repositories, resolve project-specific rules and coordinate explicitly authorized agents. Also works with a single agent.
---

# Project Orchestrator

Start with the requested outcome. Invoking this skill grants no permission to delegate, edit, commit, publish or use external services.

## Scope and ownership

- For each target, identify its actual root, applicable global and nested instructions, local changes, required roles, verification and side effects. Follow host restrictions and current user directions. Apply each project's exceptions only to its own scope. Distinguish a rule being audited from a rule governing the target.
- The current main agent owns analysis, product and technical decisions, art direction, in-app browser control and final acceptance. Keep the active main model. A configured default or a list of worker models cannot establish the identity or permissions of a running agent.
- Without explicit delegation authorization for this task, handle permitted work directly. If a project reserves an action for a separate role, isolate that action, explain the conflict and request the missing decision once. Continue independent work. Never infer delegation from skill selection, a past task or available slots.

## Authorized delegation

1. Check available slots, model IDs and supported efforts in the session issuing the assignment. Honor project-specific roles, quota checks and no-substitution rules. Never treat unknown usage as zero or query on behalf of a restricted role.
2. Read only the reference for the active host: [Codex](references/codex.md) or [Claude Code](references/claude-code.md). If the host is unknown, use its documented capabilities and avoid assuming that another host's parameters work.
3. Pass only the relevant context, permissions, project rules, write boundaries, dependencies and evidence requirements. Retain the active main agent. Never silently replace a mandatory role or model.
4. Check the dispatch request and result together. A worker's list of models it could delegate to can differ from the parent's list. A missing option there alone does not invalidate an accepted assignment. If the host rejects the request or reports a different assignment, resolve the mismatch before restricted work. If no permitted route exists, leave that action pending. Do not claim independent runtime verification from a successful dispatch alone.

## Coordination

- Assign disjoint write scopes and sequence dependent steps. Include the goal, allowed paths and actions, protected changes, checks and expected evidence. Review actual changes and results before accepting a handoff.
- For UI implementation, review an implementable concept first. Respect any required concept image, independent designer or user approval. A review-only task does not start implementation.
- Preserve existing user changes and respect each project's own build, data, and release boundaries. A local check does not establish device, platform, or production acceptance.
- For authorized Codex delegation, prefer a concise independent context. Reuse a follow-up for the same role and task when appropriate. Start a fresh context for independent review, contamination, or a different task. Follow the host reference for output guidance and checkpoints.
- Do not generalize temporary, date-scoped exceptions into standing rules or save them in reusable project guidance.

## Closeout

Before writing, assign the owner and disposition of each output. Keep controllable scratch under the project's approved task path with process-local temp settings. Separate maintained tests, runtime tools, unique evidence and recovery state from disposable outputs. Do not store project artifacts in host temp or visualization folders.

Close out in the current checkout. Reuse matching verification and existing selections. Do not create branches, worktrees, isolated builds, persistent logs or summary files to close a session. If a required check is missing, mark that layer pending and handle authorized verification separately. A busy resource blocks only its dependent operation. Do not poll indefinitely or remove a lock. Account for ignored artifacts as well as Git changes. An unchanged repeat creates no new batch or output.

## Handoff

Report task ownership, completed work, evidence, unresolved items, and the next concrete action. Keep claims tied to the current workspace state; do not infer that a change belongs to this task without an applicable starting snapshot or explicit user confirmation.
