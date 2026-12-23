# Codex Delegation

Use these defaults only after the current task authorizes delegation. Check the active client's model list, available slots and supported effort values first. Project and user assignments take precedence.

- Apply the user's and project's assignments first. If overrides are permitted and no local assignment applies, prefer `gpt-6.1-terra` at `xhigh` for code, assets, optimization and complex tools, then `gpt-6.2-sol` at `xhigh`. For documentation, confirmed Git actions and basic commands, prefer `gpt-6-luna` at `high`, then Terra at `xhigh` after checking the model ID and effort. Report any fallback. Inherit settings for other unrestricted work.
- When the host requires a fresh context for overrides, use `fork_turns="none"`. Include the assigned role, requested model and effort, relevant rules, paths and any prerequisite results in the brief. Omit overrides for inherited full-history agents.

These preferences do not establish model availability. Use a fallback only when the applicable rules permit it. If a required model cannot be selected, isolate that work and continue authorized independent steps. Compare the dispatch receipt to the requested role, model and effort.
