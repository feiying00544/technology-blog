# Claude Code Delegation

Use the Agent tool only when delegation is explicitly authorized, the tool is available, and the project permits that role. Check applicable CLAUDE.md and AGENTS.md rules, available subagents and their tool permissions.

- Select an available agent by its role and tool scope. Prefer its configured model unless the user or project requires a specific choice. For a per-call model override use only an alias accepted by that host. Do not translate another provider's model ID into a guessed equivalent.
- Do not forward Codex-specific fork, slot or reasoning parameters. Give the worker a self-contained brief with scope, evidence and stop conditions. Never assume parent conversation context is shared.
- If mandatory model or role requirements cannot be satisfied, report that precise restriction. Do independent work only where permitted. Confirm the returned evidence and distinguish an unreported model from a verified one.

See [Claude Code subagents](https://code.claude.com/docs/en/sub-agents).
