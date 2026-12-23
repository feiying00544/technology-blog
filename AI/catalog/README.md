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

例如，选择 Skills 后，“通用”计数为 0。切换到工具，即可筛选通用脚本。

## 检查与监听

```powershell
python -B AI\tools\build_catalog.py --check
python -B AI\tools\build_catalog.py --watch
```

`--check` 只读比较当前生成页与源内容；页面缺失或过期时返回非零，不写入文件。`--watch` 每秒检查源内容并在变化时重建 `AI/index.html`；浏览器不会自动重载，需手动刷新页面。`--check` 与 `--watch` 互斥，`--open` 不能与 `--check` 同用。

## 数据来源与合并

生成器只从仓库内以下位置读取内容，并拒绝越出仓库的源路径：

- `AI/catalog/skills.json`、`tools.json`、`template.html`、`style.css`、`app.js`。
- `AI/skills/<name>/SKILL.md` 和同一目录下的 `scripts`、`hooks`、`bin` 及参考资料。
- `AI/tools/` 的顶层 Python 工具。

每个 Skill 只保存一份源码。第 2 版页面数据用 `sources[].clients` 保存适用平台。Skill 附带的脚本继承其平台，同一源码只显示一个链接。通用工具单独列为“通用”。同名工具内容不同时保留不同变体。目录条目只使用仓库相对链接。

Skill 的来源说明读取 `SKILL.md` frontmatter 中的 `description`；Python 工具的来源说明读取模块 docstring，参数标记从可识别的 `argparse.add_argument("--...")` 调用提取。`description` 用于触发说明，不等于完整操作指南。标题、分类、摘要、关键词、步骤、示例、限制、参数说明和关联资源由相应 JSON 元数据提供。

## 维护流程

### 新增资源

1. 在 `AI/skills/<name>/SKILL.md` 维护技能，在 `skills.json` 登记同名条目。`clients` 必须为非空且不重复的数组，可选 `codex`、`claude`。`scope` 为 `user` 或 `project`。支持两个客户端的用户级条目示例为 `"clients": ["codex", "claude"], "scope": "user"`。安装预演和验收见 [共享技能指南](../README.md)。
2. Skill 附属脚本放入 `scripts`、`hooks` 或 `bin` 子目录；当前目录扫描支持 Python、Shell、PowerShell、CMD、BAT、JavaScript、MJS、CJS 和 TypeScript 文件。
3. 在 `skills.json` 或 `tools.json` 中按资源文件名添加中文说明；至少填写 `title`、`category` 和 `summary`，分类须属于受支持的五类。按实际需要补充 `keywords`、`usage`、`examples`、`notes`、`params` 与 `related`。
4. 从仓库根目录运行 `python -B AI\tools\build_catalog.py`，再运行 `python -B AI\tools\build_catalog.py --check`。

### 适配与诊断字段

- `skills.json` 中的 `invocation` 默认为 `auto`。设为 `explicit` 时，`doctor` 检查适用客户端的 `disable-model-invocation: true` 或 `agents/openai.yaml` 中 `policy.allow_implicit_invocation: false`。`platforms` 可列出 `windows`、`linux`、`darwin`，省略表示未限定。
- `requires` 各项均为字符串数组。`commands`、`packages` 分别用可执行文件名、Python 顶层导入名。仅部分场景使用的依赖放在 `optional_commands`、`optional_packages`。`files` 从技能物理目录定位，限于 `AI` 内。`capabilities` 记录仍需在目标宿主人工核验的能力。
- `tools.json` 中技能附属脚本默认继承所属技能的客户端，也可用 `clients` 限定为子集。例如消息检查 Hook 只供 Claude Code 使用。旧自定义 `commit` 的收藏和详情链接由 `app.js` 转向 `scoped-commit`。
- 用 `python -B AI/tools/skill_manager.py doctor` 检查本机部署与适配声明。实际客户端检查见[诊断与客户端验收](../README.md#诊断与客户端验收)。

### 修改或移除资源

修改来源内容时，同步校对对应元数据和 Skill/工具说明；移除来源时，同时移除不再适用的 JSON 元数据条目。生成器不会把孤立元数据条目显示为资源，也不会自动替用户删除源文件。完成后重新生成并检查页面差异。

生成失败时先看终端中的错误类别，再核对 UTF-8、JSON 语法、重复键、必需字段、合法分类、模板占位标记和来源是否仍在仓库范围内。`--watch` 运行中遇到源错误会报告后继续轮询；修复源后检查是否成功重建。

## CI 与验收边界

[AI Toolbox 工作流](../../.github/workflows/ai-toolbox.yml) 配置了 GitHub Actions 的 `push` 和 `pull_request` 事件及路径过滤条件。本地 `git commit` 不会触发该工作流。远端是否执行取决于仓库设置、事件和变更路径，检查项目以对应版本的工作流文件为准。

在本地运行 `python -B AI/tools/build_catalog.py --check` 可核对来源与生成页是否一致。该命令不回写页面。运行目录相关测试前，先确认测试所用的目录布局和依赖与当前版本一致。归档技能后，还应核对目录条目、来源链接和筛选结果。浏览器呈现和客户端发现需单独验收。
