---
name: delivery-verification
description: Verify a requested software change with checks suited to its scope and report evidence without overstating acceptance. Use when the user asks to verify implementation or prepare delivery evidence.
---

# Delivery Verification

Choose checks that establish the requested outcome. Do not expand a focused change into unrelated tests or external acceptance.

## Verify the changed scope

- Read the project rules and identify the changed files, relevant commands, and affected behavior. When the user asks for verification, run the project's relevant default checks unless rules, availability, or risk prevent it; do not add new tests by default or run unrelated suites.
- Distinguish source review, static checks, tests, build or compile, local preview, platform tooling, device testing, and production or release acceptance. Report each layer separately; evidence from one layer does not prove a later layer.
- Use the project's existing commands where possible. Report exact commands, exit status, material output, and any checks that were skipped, blocked, or unavailable. Do not describe skipped checks as passing.
- Do not run a publish, upload, deployment, destructive data operation, or other external write as a verification step without explicit authorization for that exact action.

## Optional local command recorder

When useful for a local check, resolve this `SKILL.md` to its physical file path, following links or junctions, then locate `../../tools/verification_runner.py` from the skill directory. Do not resolve tools from the current working directory or assume this repository is the installation location. Confirm the helper exists before use.

The runner accepts `--cwd DIR`, optional `--timeout SECONDS`, `--label NAME`, `--output FILE`, and `--skip`, followed by `-- PROGRAM ARG...`. Use `--output` for a new UTF-8 JSON metadata report outside the repository when a durable receipt is useful; it refuses to overwrite an existing file. Do not redirect output to JSON with PowerShell `>`.

The runner discards the command's stdout and stderr and records status metadata only; it does not retain raw logs or prove product acceptance. It starts the supplied program without a shell, but the command itself may have side effects. A timeout applies only to the direct process and does not guarantee that child processes have stopped. Never use the runner to bypass authorization or project-specific safeguards.
