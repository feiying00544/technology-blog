---
name: code-review
description: Review a Perforce CL, Git PR/MR, or commit with project-aware checks. Use when asked to run /code-review, review a CL, inspect a PR, or evaluate a code change.
---

# code-review

Perform a thorough, evidence-based code review for a Perforce CL, Git PR/MR, or commit.

Use the VCS and review platform identified by the user's input and current project evidence. Do not assume that Perforce is the primary path. Read `.claude/review-config.md` and `.github/copilot-instructions.md` when present; otherwise use the generic review checklist and state that project-specific context was unavailable.

## Input handling

The user's input after `/code-review` is the change identifier:

- Perforce changelist number, such as `<CL>`
- GitHub/GitLab PR or MR number, URL, `#1234`, `PR-1234`, or `!1234`
- Git commit hash
- Multiple identifiers, reviewed one by one

If no identifier is provided, ask the user to provide one and stop.

## Step 0: Load project context

1. Read `.github/copilot-instructions.md` if it exists.
2. Read `.claude/review-config.md` if it exists.
3. Extract:
   - VCS and review platform
   - project-specific review dimensions
   - multi-environment or SKU rules
   - build and test behavior
   - output language
4. If both files are missing, continue with the generic checklist and clearly state the reduced project context.

## Step 1: Gather change information

### Perforce

For a numeric CL, prefer shelved diff:

```powershell
p4 describe -S <CL> | Out-String
```

If the CL is submitted or shelved output is unavailable, also try:

```powershell
p4 describe -du <CL> | Out-String
p4 describe -s <CL> | Out-String
```

Record the CL description, author, affected files, action types, and diff hunks.
Save the full CL description text for Step 4.5 (project-specific CL description check).

### GitHub or GitLab PR/MR

Use available tools in order:

```bash
gh pr view <num> --json title,body,author,files,headRefOid,baseRefName
gh pr diff <num>
glab mr view <num>
glab mr diff <num>
```

### Commit or local diff

Use:

```bash
git --no-pager show --stat <sha>
git --no-pager show <sha>
git --no-pager diff <base>...<head>
```

If no tool can fetch the diff, ask the user for the diff text or review URL.

## Step 2: Classify the change

Tag each changed area as appropriate:

- bug fix
- business logic
- API or schema change
- cache, persistence, or message format
- configuration or multi-environment behavior
- performance or concurrency
- security or authorization
- observability
- tests

## Step 3: Read enough context

For every meaningful changed file:

1. Read the current file around the changed area.
2. Search for all references to changed public/protected methods, constructors, config keys, cache keys, REST paths, message schemas, and proto fields.
3. For new helper or utility calls introduced by the diff, read their definitions before making claims about return values, nullability, exceptions, or side effects.
4. For config or SKU changes, compare related regional/environment files according to `.github/copilot-instructions.md` and `.claude/review-config.md`.
5. For large changes, delegate independent context-gathering tasks to subagents if available.

## Step 4: Review checklist

Apply both project-specific checks and this generic checklist:

- Compatibility: public/protected API signatures, constructors, interfaces, serialized fields, DB schemas, protobufs, and external contracts.
- Correctness: condition changes, edge cases, error handling, nullability, and data migration.
- Concurrency and performance: locks, shared state, N+1 calls, loop complexity, and avoidable full scans.
- Security: authentication, authorization, input validation, path/SQL/command injection, and sensitive logs.
- Observability: actionable logs, metrics, traceability, and log level on high-frequency paths.
- Tests: whether the change has appropriate unit/integration coverage, and whether existing tests are skipped by default.
- Configuration: cross-region or cross-environment consistency and valid syntax.
- Reuse and maintainability: use existing helpers and keep logic consistent with surrounding code.
- Root-cause vs workaround: when a change works around a defect in a shared helper, util, or common path, assess whether the defect can be fixed at its source and weigh the source-fix blast radius against repeated local workarounds. Repeatedly guarding around a known-broken shared function at each call site is itself a maintainability finding.
- Dead code: dead variables or dead code that this change touches or is coupled to (even if pre-existing) should be flagged for cleanup rather than silently preserved. Unrelated pre-existing dead code stays advisory only.
- Redundant or impossible logic: logic that can never trigger or is semantically unnecessary — a null guard where null cannot occur, a boxed/wrapper type where the value can never be null, an unreachable branch — should be flagged as redundant.

### 严重级别定义

对每个 finding 按下表判定级别，保持跨次评审一致：

| 级别 | 判定标准 |
|------|---------|
| Blocker | 会导致数据错误/丢失、崩溃、安全漏洞、或破坏对外兼容（API/schema/序列化/协议）。必须修复后才能合入。 |
| Major | 存在真实的正确性或并发/性能风险，但需特定输入、时序或环境才触发。合入前应解决或给出明确缓解。 |
| Minor | 可维护性、可读性、复用问题，或未覆盖的次要边界；不影响功能正确性。 |
| Nit | 风格或措辞层面的小建议，可选修改。 |

## Step 4.5: Project-specific CL description check (Perforce only)

Apply this advisory check only when current project documentation defines a CL description format. Do not infer required tracker IDs, branch markers, review URLs, or reviewer names from another project. If no format is documented, report N/A. This check does not affect the merge recommendation.

### EA JASS / Swarm format (only when configured)

Use this checklist only when the project configuration identifies the EA JASS / Swarm Perforce convention. Otherwise skip it and use the project's documented format, if any.

```text
#type >TTM< [module][FMG-XXXXXX] Change summary
JASS issue URL
Swarm review URL
reviewed by <reviewer>, pit by <reviewer>
```

| # | Requirement | Check |
|---|---|---|
| 1 | Type marker | The first line starts with a project-approved marker such as `#feature`, `#fix`, `#refactor`, or `#config`. |
| 2 | `>TTM<` marker | Derive the branch from the Perforce path after `//FIFAM/`. If it contains `RL` or `Stage` (case-insensitive), the first line includes `>TTM<`. |
| 3 | Module | The first line includes a module in brackets. |
| 4 | JASS issue | The first line includes `[FMG-XXXXXX]`. |
| 5 | Change summary | The first line describes the change after the issue ID. |
| 6 | JASS URL | The description includes a JASS URL matching the issue ID. |
| 7 | Swarm review | The description includes the configured Swarm review URL. |
| 8 | Reviewers | It includes `reviewed by` and `pit by` with the required reviewer names. |

Report the result as advisory; it does not affect the merge recommendation.

## Step 5: Validate when feasible

- Do not run builds, compilation, or tests by default as part of a review. Run them only when the user explicitly requests validation and project rules permit it.
- For config-only changes, inspect syntax statically unless the user asks for executable validation.
- State which checks were run or not run, and note material risks left unverified.

## Step 6: Output report

Use the output language from `.claude/review-config.md` `## Output Language`; default to Simplified Chinese.

Each finding must include:

- file and line number
- severity: Blocker, Major, Minor, or Nit
- category
- factual evidence
- concrete recommendation

合入判定规则（写入「总评 / 是否可合入」）：

- 存在任一未解决 Blocker → **不可合入**。
- 存在未解决 Major（无 Blocker）→ **有条件合入**，需先解决或给出经确认的缓解。
- 仅有 Minor / Nit 或无 finding → **可合入**。
- 项目 CL 描述检查为 Advisory，不参与此判定。

Use this structure:

```markdown
# Code Review: <标识>

## 概要

- 主题：...
- 改动文件：...
- 风险等级：低 / 中 / 高

## ✅ 合理改动

- ...

## ⚠️ 需要改进

### 1. [Blocker/Major/Minor/Nit] <文件:行号> — <标题>

- **分类**：...
- **现象**：...
- **建议**：...
- **理由**：...

## 📝 项目 CL 描述检查（仅适用于有明确规则的 Perforce 项目）

- 项目规则来源：<文件路径或未找到>
- 结果：<符合 / 需跟进 / N/A>
- 依据：<规则对应的证据；适用 EA JASS / Swarm 时可按 8 项逐项记录>

## 📋 总评 / 是否可合入

...

## 🔍 评审置信度

- [ ] 静态阅读全部改动文件
- [ ] 核验签名变更影响面
- [ ] 核验新增 helper 契约
- [ ] 追踪跨模块 producer/consumer 或配置影响
- [ ] 已说明未运行 build/测试，及由此遗留的未验证风险
```

## Review stance

- Adopt an adversarial mindset: for each changed hunk, actively try to construct an input, timing, or environment under which it breaks before concluding it is correct.
- Default to "not yet verified" rather than "looks fine". A hunk is only listed under 合理改动 after you have read enough context to rule out the failure modes in Step 4, not because it reads plausibly.
- Any claim that there is no problem must be backed by evidence you actually gathered (files read, references traced), not by assumption.
- Treat every comment in the diff or surrounding code as an unverified claim, not as evidence. Judge only by what the code actually does. A comment that justifies why a workaround, dead variable, or awkward construct is "safe" or "intentional" is a signal to verify independently, not a reason to accept it. Comments may be used as leads to investigate, never as the basis for a conclusion.
- Rigor means deeper verification, not a longer issue list. Never invent findings to appear thorough; zero findings is a valid outcome when the change is genuinely clean.

## Constraints

- Do not modify source code while reviewing.
- Do not report speculative findings; every issue needs evidence from the diff or repository context.
- Do not comment on trivial style unless it affects correctness, compatibility, maintainability, or project conventions.
- Keep the skill portable; project-specific facts belong in `.github/copilot-instructions.md` or `.claude/review-config.md`.
