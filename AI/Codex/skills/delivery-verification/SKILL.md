---
name: delivery-verification
description: Verify a requested software change with checks suited to its scope and report evidence without overstating acceptance. Use when the user asks to verify implementation or prepare delivery evidence.
---

# Delivery Verification

Choose checks that establish the requested outcome. Do not expand a focused change into unrelated tests or external acceptance.

## Verify the changed scope

- Match the requested claim to the changed files, affected behavior and project-required checks. For documentation or instructions, check links, references, examples and generated outputs as applicable. For a bug, use a reproducible case and follow project regression-test requirements. Avoid unrelated suites.
- Reuse passing evidence when the relevant inputs, environment and target are unchanged. Check that a build or preview actually contains the change. After a failure, inspect the cause before retrying. Label a failure pre-existing only when a baseline or independent evidence supports that attribution.
- Distinguish source review, static checks, tests, build or compile, local preview, platform tooling, device testing, and production or release acceptance. Report each layer separately; evidence from one layer does not prove a later layer.
- Use the project's existing commands where possible. Report exact commands, exit status, material output, and any checks that were skipped, blocked, or unavailable. Do not describe skipped checks as passing.
- Do not run a publish, upload, deployment, destructive data operation, or other external write as a verification step without explicit authorization for that exact action.

## Optional local command recorder

When useful for a local check, resolve this `SKILL.md` to its physical file path, following links or junctions, then locate `../../tools/verification_runner.py` from the skill directory. Do not resolve tools from the current working directory or assume this repository is the installation location. Confirm the helper exists before use.

The runner accepts `--cwd DIR`, optional `--timeout SECONDS`, `--label NAME`, `--output FILE`, and `--skip`, followed by `-- PROGRAM ARG...`. Use `--output` for a new UTF-8 JSON metadata report outside the repository when a durable receipt is useful; it refuses to overwrite an existing file. Do not redirect output to JSON with PowerShell `>`.

Use the project command directly when diagnostics or structured output matter. The runner discards stdout and stderr, maps nonzero command exits to `failed` even for tools with meaningful difference codes, and distinguishes `skipped`, `not_executed` and `timeout`. Check the JSON status, child exit code and any `report_write_failed` flag separately. A failed receipt write can follow a completed command. Verify effects before retrying. The runner starts the program without a shell and timeouts cover only the direct process.
