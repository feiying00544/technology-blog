# Codex Delegation

Use these defaults only after the current task authorizes delegation. Check the active client's model list, available slots and supported effort values first. Project and user assignments take precedence.

- Apply the user's and project's assignments first. If overrides are permitted and no local assignment applies, prefer `gpt-6.1-terra` at `xhigh` for code, assets, optimization and complex tools, then `gpt-6.2-sol` at `xhigh`. For documentation, confirmed Git actions and basic commands, prefer `gpt-6-luna` at `high`, then Terra at `xhigh` after checking the model ID and effort. Report any fallback. Inherit settings for other unrestricted work.

For authorized delegation, default to `fork_turns="none"` for an independent context. Include the role, requested model and effort, goal, scope, constraints, relevant paths, and prerequisite evidence. A follow-up is suitable for the same role and task when context remains relevant. Start fresh for independent review, contaminated context, or a different task. Omit overrides for inherited full-history agents.

Filter tool results before returning them. Use roughly 2,000 tokens for ordinary output and 4,000 for complex output as soft references. Ordinary handoffs can aim for 500–800 Chinese characters or equivalent. Expand for exceptions or complete review evidence when needed.

At roughly 10 and 20 delegations under the same parent, review scope, duplication, and context pressure. These are checkpoints, not caps. Keep diagnostics in memory and reference existing results. Preserve required unique evidence at the approved project location. Avoid repeated output and unnecessary cache refreshes while preserving required validation, approvals, and independent review.

These preferences do not establish model availability. Use a fallback only when the applicable rules permit it. If a required model cannot be selected, isolate that work and continue authorized independent steps. Compare the dispatch receipt to the requested role, model and effort.
