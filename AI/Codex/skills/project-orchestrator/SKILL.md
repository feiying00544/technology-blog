---
name: project-orchestrator
description: Plan authorized software work across projects and coordinate agent responsibilities. Use when a request spans repositories or the user explicitly authorizes delegation.
---

# Project Orchestrator

Use this skill to coordinate a scoped task across one or more projects. Loading the skill does not authorize delegation, repository changes, commits, or external actions.

## Default ownership

- Follow the user's current explicit instructions and applicable project rules first. In applicable work, use these user-selected defaults when the models and agents are available:
  - The main agent owns analysis, product decisions, art direction, technical planning, the right-side in-app browser, and final acceptance.
  - Assign code, asset, optimization, and complex tool implementation to `gpt-6.1-terra` at `xhigh`. If unavailable, use `gpt-6.2-sol` at `xhigh`.
  - Assign documentation, Git actions explicitly confirmed by the user, and basic command work to `gpt-6-luna` at `high`. If Luna is unavailable, check the available model list and parameters before falling back to Terra at `xhigh`; if no allowed model is available, report the constraint.
- Delegate only when the user explicitly authorized delegation for the current task. Do not treat a prior unrelated authorization or this skill as permission.

## Coordination

- Read the applicable project rules and inspect the current workspace before assigning work. Give each agent a bounded task, relevant paths, constraints, and a clear report format.
- Keep planning and acceptance with the main agent. Do not delegate final product, design, or runtime acceptance decisions.
- For UI work, have an assigned agent produce an implementable concept first. The main agent must review and approve it before UI implementation begins.
- Preserve existing user changes and respect each project's own build, data, and release boundaries. A local check does not establish device, platform, or production acceptance.
- Do not generalize temporary, date-scoped exceptions into standing rules or save them in reusable project guidance.

## Handoff

Report task ownership, completed work, evidence, unresolved items, and the next concrete action. Keep claims tied to the current workspace state; do not infer that a change belongs to this task without an applicable starting snapshot or explicit user confirmation.
