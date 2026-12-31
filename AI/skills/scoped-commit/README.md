# Scoped Commit and Optional Claude Hook

Codex 和 Claude Code 共用 [scoped-commit](SKILL.md)。旧版自定义 `/commit` 已并入此技能。Claude Code 使用 `/scoped-commit`，Codex 使用 `$scoped-commit`。

---

## 只读预览

输入“只拟定提交范围和消息，不暂存、不提交”。可指定只包含某个目录或某类文件。检查纳入与排除项、现有暂存、混合修改和消息格式。正式测试、运行器、测试策略和必要夹具随功能审查，排除一次性探针、临时验收材料与运行结果。按实际用途和项目规则逐项判断，明确列出排除后会失效的引用。任何有冲突的已暂存内容保持原状。提交必须单独确认具体范围、内容和消息。

## 可选的 Claude Code 检查

保留的 [validate-commit-msg.py](hooks/validate-commit-msg.py) 针对本仓库格式。技能没有预授权 Git 写入，也没有自动配置 Hook。已单独复制到项目的 Hook 可继续使用。直接引用旧技能目录的自定义命令需改为新路径。

仅在明确需要此格式、已获配置授权且目标项目的规则允许时使用以下示例。在目标仓库根目录操作，保留已有配置，不覆盖已有脚本。

Hook 会在它识别的 Bash `git commit` 命令格式下校验内联 message。它不读取 `-F` 文件、编辑器消息或复杂 shell 命令，不能全面拦截所有提交形式；也不检查提交范围、暂存内容或 push。将它视为格式提示，不是完整安全边界。

**第一步** 复制 hook 脚本到项目：

```bash
mkdir -p .claude/hooks
cp -n ~/.claude/skills/scoped-commit/hooks/validate-commit-msg.py .claude/hooks/validate-commit-msg.py
```

**第二步** 在项目的 `.claude/settings.local.json`（或 `.claude/settings.json`）中添加 hook 配置：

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

## 离线测试

在技术博客仓库根目录运行 `python -B -m unittest discover -s AI/tests -p test_commit_hook.py`。测试仅向 Hook 传入模拟事件，不执行 Git 提交。实际项目中的 Claude Code Hook 是否已启用需另行确认。
