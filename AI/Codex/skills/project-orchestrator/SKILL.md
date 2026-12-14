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
2. Apply the user's and project's assignments first. If overrides are permitted and no local assignment applies, prefer `gpt-6.1-terra` at `xhigh` for code, assets, optimization and complex tools, then `gpt-6.2-sol` at `xhigh`. For documentation, confirmed Git actions and basic commands, prefer `gpt-6-luna` at `high`, then Terra at `xhigh` after checking the model ID and effort. Report any fallback. Inherit settings for other unrestricted work.
3. When the host requires a fresh context for overrides, use `fork_turns="none"`. Include the assigned role, requested model and effort, relevant rules, paths and any prerequisite results in the brief. Omit overrides for inherited full-history agents.
4. Check the dispatch request and result together. A worker's list of models it could delegate to can differ from the parent's list. A missing option there alone does not invalidate an accepted assignment. If the host rejects the request or reports a different assignment, resolve the mismatch before restricted work. If no permitted route exists, leave that action pending. Do not claim independent runtime verification from a successful dispatch alone.

## Coordination

- Assign disjoint write scopes and sequence dependent steps. Include the goal, allowed paths and actions, protected changes, checks and expected evidence. Review actual changes and results before accepting a handoff.
- For UI implementation, review an implementable concept first. Respect any required concept image, independent designer or user approval. A review-only task does not start implementation.
- Preserve existing user changes and respect each project's own build, data, and release boundaries. A local check does not establish device, platform, or production acceptance.
- Do not generalize temporary, date-scoped exceptions into standing rules or save them in reusable project guidance.

## Handoff

Report task ownership, completed work, evidence, unresolved items, and the next concrete action. Keep claims tied to the current workspace state; do not infer that a change belongs to this task without an applicable starting snapshot or explicit user confirmation.
