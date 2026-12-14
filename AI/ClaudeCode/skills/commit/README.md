# Claude Code Commit Skill

自动读取项目 CLAUDE.md 中的 commit 规范，推断 Action/Module，确认后执行提交。

---

## 功能

- 读取 CLAUDE.md 及其显式导入的项目规则，无规范时使用 Conventional Commits
- 只请求拟稿时不暂存。分开检查已暂存、未暂存和未跟踪文件，首次提交也可使用。提交后核对实际提交和剩余改动。
- 从 diff 推断 Action（Add/Modify/Remove/Fix）和 Module（从变更路径提取）
- 提交前展示拟 stage 文件列表、排除项和 commit message，等待用户确认；发现范围外的预先暂存内容时停止并保留原索引
- 支持过滤条件（如 `/commit only md files`）
- 禁止 Co-Authored-By trailer

## 安装

### 1. 复制 Skill

将 `SKILL.md` 复制到全局或项目级 skill 目录：

```bash
# global (all projects)
mkdir -p ~/.claude/skills/commit
cp SKILL.md ~/.claude/skills/commit/SKILL.md

# project-level (single project)
mkdir -p .claude/skills/commit
cp SKILL.md .claude/skills/commit/SKILL.md
```

### 2. 配置 PreToolUse Hook（可选，推荐）

Hook 会在它识别的 Bash `git commit` 命令格式下校验内联 message。它不读取 `-F` 文件、编辑器消息或复杂 shell 命令，不能全面拦截所有提交形式；也不检查提交范围、暂存内容或 push。将它视为格式提示，不是完整安全边界。

**2a.** 复制 hook 脚本到项目：

```bash
mkdir -p .claude/hooks
cp hooks/validate-commit-msg.py .claude/hooks/validate-commit-msg.py
```

**2b.** 在项目的 `.claude/settings.local.json`（或 `.claude/settings.json`）中添加 hook 配置：

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Bash",
        "hooks": [
          {
            "type": "command",
            "command": "python .claude/hooks/validate-commit-msg.py"
          }
        ]
      }
    ]
  }
}
```

> **注意：** hook 脚本中的格式正则 `^\[(Fix|Modify|Add|Remove)\]\[[A-Za-z,]+\].+` 是针对 `[Action][Module]Summary` 规范的。如果你的项目使用其他 commit 规范（如 Conventional Commits），需修改 `validate-commit-msg.py` 中的 `pattern` 变量。

### 3. 前置依赖

- Python 3（用于 hook 脚本的 JSON 解析）
- 项目有自定义提交规范时，在 CLAUDE.md 或其导入的规则中说明。

## 使用

```
/commit                          # 检查全部变更，列明范围并等用户确认后提交
/commit only md files            # 只提交 .md 文件
/commit only AI/ directory       # 只提交 AI/ 目录下的变更
```

Skill 会展示拟提交文件、排除项和 message；当前会话已明确确认且暂存状态未变时不重复询问。范围或内容变化后需重新确认。它不会自动 push；预先暂存的范围外内容会保留，需先由用户澄清提交范围。

## 文件说明

```
commit/
├── SKILL.md                        # Skill 定义文件（复制到 ~/.claude/skills/commit/）
├── hooks/
│   └── validate-commit-msg.py      # PreToolUse hook 脚本（复制到项目 .claude/hooks/）
└── README.md                       # 本文件
```
