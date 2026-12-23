# Developer Language Polisher

`dev-language-polisher` 是一个可迁移的 `SKILL.md` 能力，用于把中文或英文的开发沟通文本翻译并润色为自然、正式的美式英语，并修复原文中的语法和拼写错误。

默认先给忠实、自然的翻译，开发变更或任务描述可再补充按用途分类的表达。明确指定只要译文、标题或一行提交信息时，按指定格式输出。描述尚未解决的问题时保留当前进度，不提前写成已修复。

它会使用适合 IDE Chat 自动换行的 Markdown 分区输出：

**翻译（Translation）：**

> 忠实、自然且语法正确的美式英语翻译。

当原文是开发变更/任务描述时，补充：

**作为 Jira Task / Story Title（推荐）：**

> 适合作为 Jira task 或 story 标题的英文表达。

**作为 Git Commit Message：**

> 适合作为 Git commit message 的英文表达。

**作为 Release Note 或项目成果描述：**

> 适合作为 release note、项目成果描述或状态总结的英文表达。

**其中：**

- 用中文说明语法修复、错别字、词语选择和语气差异。
- 如果内容较长，会按语义拆成短段落或短列表。

该格式不会把最终结果放入代码块，避免 IDEA 或 VS Code 的 Chat 面板出现横向滚动条。

## 在 Codex 中使用

在新会话中键入 `$dev-language-polisher` 选择技能，然后输入原文。

```text
$dev-language-polisher 这个代码有个bug，我明天修一下可以吗
```

## 在 Claude Code 中使用

直接调用 skill：

```text
/dev-language-polisher I founded a bug in the deploy script, it can't works on windows.
```

处理中文输入：

```text
/dev-language-polisher 这个代码有个bug，我明天修一下可以吗
```

如果 Claude Code 启动时还不存在 `.claude\skills` 目录，需要重启 Claude Code 后再使用。若目录已存在，通常修改 `SKILL.md` 后会自动生效。

## 安装与维护

两个客户端引用同一份 [SKILL.md](SKILL.md)，不需要向每个项目复制文件。从仓库根目录运行以下命令预演。

```powershell
python -B AI/tools/skill_manager.py link --client codex --name dev-language-polisher
python -B AI/tools/skill_manager.py link --client claude --name dev-language-polisher
```

按[共享技能指南](../../README.md)检查安装结果。变更输出格式或示例时，同步核对本说明文档。
