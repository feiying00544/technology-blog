# AI Toolbox Catalog

本目录维护离线 AI Toolbox 的结构化元数据与页面模板；生成页面只汇总仓库内 Skills 和工具，不扫描用户目录。

---

## 打开与刷新

生成后的静态页面位于 `AI/index.html`。可在文件管理器中双击该文件，用浏览器打开当前生成版本。双击 HTML 只会打开文件，不会先更新目录。

在仓库根目录运行生成器可先更新页面，再交给系统默认浏览器打开：

```powershell
python -B AI\tools\build_catalog.py --open
```

也可双击 [`AI/open-toolbox.cmd`](../open-toolbox.cmd)；该启动器先运行生成器，再请求默认浏览器打开页面。直接双击 `AI/index.html` 只打开当前文件，不会先更新目录。生成器使用 Python 标准库，不需要全局安装依赖；当前 Windows 环境实测 Python 3.14.7，本说明不据此推断最低支持版本。`--open` 只是请求默认浏览器打开本地文件，不代表已检查浏览器中的布局、链接或交互。

## 筛选资源

左栏分类、平台和顶部资源类型的计数会按其余筛选条件计算，并忽略本组当前选项；搜索词和“仅收藏”仍参与计数。多平台资源在结果中只显示一项。未选且计数为 0 的选项会禁用；已选项即使计数变为 0，仍可取消。

搜索框下方会列出当前的分类、平台、资源类型、“仅收藏”和搜索词条件。点击单个标签只移除该条件；“清除全部”会清除这些筛选与搜索词，但保留收藏标记、排序、视图和主题。

例如“工具管理 + Skills”组合中，Claude Code 可能为 0。先取消“工具管理”条件，再选择 Claude Code；目录内容变化时计数也会变化。

## 检查与监听

```powershell
python -B AI\tools\build_catalog.py --check
python -B AI\tools\build_catalog.py --watch
```

`--check` 只读比较当前生成页与源内容；页面缺失或过期时返回非零，不写入文件。`--watch` 每秒检查源内容并在变化时重建 `AI/index.html`；浏览器不会自动重载，需手动刷新页面。`--check` 与 `--watch` 互斥，`--open` 不能与 `--check` 同用。

## 数据来源与合并

生成器只从仓库内以下位置读取内容，并拒绝越出仓库的源路径：

- `AI/catalog/skills.json`、`tools.json`、`template.html`、`style.css`、`app.js`。
- `AI/Codex/skills`、`AI/ClaudeCode/skills`、`AI/Copilot/skills` 中含 `SKILL.md` 的 Skill 目录及其 `scripts`、`hooks`、`bin` 文件。
- 三个客户端各自 `tools` 目录的顶层 Python 文件，以及通用 `AI/tools` 目录的顶层 Python 文件。

同类、同文件名且内容完全相同的客户端资源合并为一项，并列出所有来源；内容不同的同名资源保留为不同变体。目录条目内使用仓库相对来源链接，不写本机绝对路径。

Skill 的来源说明读取 `SKILL.md` frontmatter 中的 `description`；Python 工具的来源说明读取模块 docstring，参数标记从可识别的 `argparse.add_argument("--...")` 调用提取。`description` 用于触发说明，不等于完整操作指南。标题、分类、摘要、关键词、步骤、示例、限制、参数说明和关联资源由相应 JSON 元数据提供。

## 维护流程

### 新增资源

1. 将 Skill 放入受支持客户端对应的 `AI/<Client>/skills/<name>/SKILL.md`；将客户端专用工具放入 `AI/<Client>/tools/`，通用 Python 工具放入 `AI/tools/`。
2. Skill 附属脚本放入 `scripts`、`hooks` 或 `bin` 子目录；当前目录扫描支持 Python、Shell、PowerShell、CMD、BAT、JavaScript、MJS、CJS 和 TypeScript 文件。
3. 在 `skills.json` 或 `tools.json` 中按资源文件名添加中文说明；至少填写 `title`、`category` 和 `summary`，分类须属于受支持的五类。按实际需要补充 `keywords`、`usage`、`examples`、`notes`、`params` 与 `related`。
4. 从仓库根目录运行 `python -B AI\tools\build_catalog.py`，再运行 `python -B AI\tools\build_catalog.py --check`。

### 修改或移除资源

修改来源内容时，同步校对对应元数据和 Skill/工具说明；移除来源时，同时移除不再适用的 JSON 元数据条目。生成器不会把孤立元数据条目显示为资源，也不会自动替用户删除源文件。完成后重新生成并检查页面差异。

生成失败时先看终端中的错误类别，再核对 UTF-8、JSON 语法、重复键、必需字段、合法分类、模板占位标记和来源是否仍在仓库范围内。`--watch` 运行中遇到源错误会报告后继续轮询；修复源后检查是否成功重建。

## CI 与验收边界

仓库已提供 [AI Toolbox workflow](../../.github/workflows/ai-toolbox.yml)。先在本地生成并检查 `AI/index.html`，再将页面和对应目录源提交、推送到 GitHub；当提交路径命中 workflow 的过滤规则时，push 或 PR 事件会触发检查。

Workflow 运行 `python3 -B AI/tools/build_catalog.py --check` 和 `python3 -B -m unittest discover -s AI/tests -p 'test_build_catalog.py' -v`。`--check` 只读，不生成或回写页面；单元测试使用临时目录，不改写仓库源文件。CI 不会自动生成、提交或推送 `AI/index.html`，也不打开浏览器。上述检查只验证目录源可构建、已提交页面保持最新，以及生成器单元测试；不验证浏览器中的视觉呈现、交互行为、内容质量或业务验收。此处仅说明 workflow 配置，不表示它已在云端运行。
