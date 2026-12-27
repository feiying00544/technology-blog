---
name: overnight-run
description: Prepare an executable unattended project plan or carry out an explicitly requested overnight run (夜间方案、夜间执行、无人值守). Resolve questions before starting, respect project agent roles, and finish all unblocked work without mid-run confirmation. No commits or pushes.
---

# Overnight Run

Apply this workflow to the requested task only. Use the active host's `project-orchestrator` for project rules, role selection and acceptance where available. This skill grants no additional permissions and cannot keep a session alive or schedule a restart.

## Before starting

1. Distinguish **plan only** from **run**. A request for a proposal, review or feasibility assessment ends with the plan. Skill selection, time of day and silence never authorize execution. An explicit instruction to start now or proceed after planning is sufficient. If the user says the run has already started, go directly to the no-question rules and check current state there.
2. Check each actual root, nested rules, current changes and staged work. Identify outputs, protected paths, acceptance criteria, required roles, dependencies and any user deadline or budget. Verify commands from the project, tool access and likely interactive steps before putting them on the unattended path. Flag missing inputs, logins, manual reviews, collisions and external effects early.
3. Surface material decisions together as soon as known, **before** entry. Give a recommendation and state exactly what each missing answer would block. Ask only for unresolved choices that affect scope, authorization, safety or correctness. Reuse valid approvals. Make and record conservative, reversible choices for minor details. If instructed to proceed without answers, exclude dependent actions and keep the rest runnable.
4. Show a compact plan grounded in the current workspace. For each work item include the owner, prerequisites, actual paths or targets, action, check and success evidence, plus what can continue if it fails. Separate ready work from work needing a person. Identify the first executable action and how to recover partial work. Never invent a command, model or fallback. Say when no unattended work is feasible.

When execution is requested and ready, announce the scope and start in the same turn. Do not add a second approval round. Preserve any explicit requirement to wait for plan approval before starting.

## During the run

- **Do not ask questions or wait for user confirmation.** Updates report progress only. Record decisions needed later in the handoff. Avoid interactive commands or approval prompts where an authorized noninteractive path exists. Never bypass required checks or treat silence as consent. Respect a user stop or change of scope immediately.
- Enforce the target project's Agent assignments, model restrictions, quotas, review order and write boundaries. Delegate only with explicit authorization for this task. Verify assignments and pass these same constraints to workers. Workers return blockers to the lead and continue independent work. The lead handles permitted coordination and final review. If a required role cannot act, isolate that work. Never self-approve or silently substitute a role.
- Keep existing work and the staging area intact. No staging, commits or pushes, including by helpers or workers. Check indirect effects of scripts. Leave any action requiring fresh approval, credentials or human intervention pending. Keep destructive, external and production actions within exact existing authorization and mandatory safeguards.

## Work until nothing remains runnable

1. Start ready items in dependency order. Parallelize only when permitted and independent. Track each outcome and its evidence in the existing task record when authorized, otherwise in the conversation.
2. On failure, inspect the cause and actual partial effects. Try safe, materially different recovery within scope. Bound retries and waits by evidence of progress and applicable limits. Never blindly repeat a write, weaken a check or discard concurrent edits.
3. Block only the affected action and its true dependents. Split out useful independent work, including diagnostics, implementation, tests, review and documentation within scope. For example, if device login is unavailable, finish local checks and leave device acceptance unverified. A missing implementation role still allows any analysis reserved for the lead.
4. Recompute ready work after each result or handoff. Revisit blockers when prerequisites change. Collect outstanding worker results and check running processes before concluding. After interruption, reconcile current files, processes and receipts before resuming. A previous plan alone does not authorize a new run.
5. Unless stopped by the user, a binding limit or a mandatory global stop, finish only when every requested item has evidence of completion or a concrete blocker and no permitted recovery, independent check or follow-up remains. Do not end at a milestone, first failure or estimated bedtime. Do not idle until morning.

## Handoff

Summarize completed outputs by owner, actual checks and results, unverified layers, assumptions and remaining risks. For each blocked item give the cause, attempts, affected dependencies and smallest next action to resume. Include outstanding processes or partial writes, and verify repository and staging state where applicable. Distinguish this run's actions from concurrent changes. Keep sensitive details out of the report.
