# Shared Agent Skills

本目录维护 Codex 与 Claude Code 共用的 Skills 和辅助工具。按当前任务选用对应技能；技能本身不扩大用户授权。新增技能和安装链接前先盘点已有来源与安装状态，不要覆盖或重复安装已有技能。

跨客户端的 Skills 与工具目录见 [AI Toolbox 离线页](index.html)；目录生成与元数据维护说明见 [AI Toolbox 使用指南](catalog/README.md)。

## Skills

| Skill | 适用场景 |
| --- | --- |
| [project-orchestrator](skills/project-orchestrator/SKILL.md) | 跨项目规划和规则核对。主代理可独立处理允许的工作，只有用户明确授权本轮委派时才协调子代理。 |
| [overnight-run](skills/overnight-run/SKILL.md) | 制订夜间方案或执行已授权任务。开跑前集中澄清，运行中隔离受阻步骤，完成其余工作和验证，不暂存、不提交、不推送。 |
| [scoped-commit](skills/scoped-commit/SKILL.md) | 统一拟稿与提交，兼容[可选 Claude Hook](skills/scoped-commit/README.md)。随功能审查长期测试、策略和必要夹具，默认排除临时测试和验收产物。确认具体范围后才提交。若排除项已暂存，保留原暂存并暂停提交。 |
| [task-handoff](skills/task-handoff/SKILL.md) | 暂停、转交或续做已有任务，先核对当前状态与证据。 |
| [delivery-verification](skills/delivery-verification/SKILL.md) | 按变更范围选择本地验证，并区分不同验收层级。 |
| [visual-design-review](skills/visual-design-review/SKILL.md) | 支持只读评审、实施前概念审批和实现复核。像素差异只作检查信号。 |
| [dev-runtime-manager](skills/dev-runtime-manager/SKILL.md) | 经授权启动或收尾本地开发进程，按记录核验归属。 |
| [ai-video-portrait-match](skills/ai-video-portrait-match/SKILL.md) | AI 视频 01 · 匹配人像肤发，交接选用版本。 |
| [ai-video-character-boards](skills/ai-video-character-boards/SKILL.md) | AI 视频 02 · 制作面部板和无头服装板，支持总览板与局部修订。 |
| [ai-video-storyboard](skills/ai-video-storyboard/SKILL.md) | AI 视频 03 · 编排连续镜头、制作遮脸首帧、校验分段和全片提示词。 |
| [asset-workflow](skills/asset-workflow/SKILL.md) | 跟踪素材来源、修订版本、显式引用、交付验收，并把候选交给单独的归档审查。 |
| [storage-audit-and-archive](skills/storage-audit-and-archive/SKILL.md) | 只读分类与恢复核对。已获准且独占、停用、可丢弃的新任务目录可用 [archive_task.py](tools/archive_task.py) 同卷改名，历史混合资料单独处理。 |
| [data-change-review](skills/data-change-review/SKILL.md) | 复核键控 CSV/JSON 差异；应用前重新绑定审批报告，不自动导入。 |
| [code-review](skills/code-review/SKILL.md) | 按指定范围评审 Git 或 Perforce 变更。 |
| [dev-language-polisher](skills/dev-language-polisher/USAGE.md) | 翻译和润色开发沟通文本。 |

## 跨项目使用

先确认目标项目根目录、当前改动和目标路径适用的规则。盘点时区分维护源、安装链接、独立实现和历史输出。读取其他项目的规则供比较时，不把它的分工或构建要求套到当前仓库。某个项目有强制角色或独立审批时，只暂停缺少条件的操作。

`project-orchestrator` 按宿主分别读取 [Codex 分工说明](skills/project-orchestrator/references/codex.md) 或 [Claude Code 分工说明](skills/project-orchestrator/references/claude-code.md)。主代理保留当前模型并负责方案与最终验收。配置文件中的默认模型、当前会话和可选子代理列表分别核对。获准委派时，先检查宿主允许的模型、推理强度和上下文模式。需要指定型号时核对完整标识，遵守项目限定的回退范围。没有强制指定时可沿用主代理设置。不要将一次盘点的型号清单或过期例外写成全局默认。

独立上下文的任务说明应包含分工、请求的模型和推理强度、适用规则及已完成的前置检查。子代理可继续派发的型号列表可能与上层不同。核对本次派发时，查看发起方的请求参数和宿主返回结果。若宿主明确拒绝或实际返回的分配不符，先解决差异再执行受限动作。

从用户级链接调用 Skill 时，先解析 `SKILL.md` 的物理位置来查找工具。下文使用仓库相对路径的命令从本仓库根目录运行，在其他项目中改用已解析的绝对路径。生成报告时优先遵守目标项目的证据目录和隐私要求。

## 夜间执行

Codex 用 `$overnight-run`，Claude Code 用 `/overnight-run`。可直接使用下面任一段，把任务范围换成当前目标。

- **只出方案**　`$overnight-run 为当前缺陷清单制订夜间方案，先不实施。列出每项的负责人、依赖、文件、验证命令、通过标准和受阻后的可做事项。有疑问现在集中提出。`
- **直接执行**　`$overnight-run 现在按已确认的缺陷清单执行。本轮允许按各项目规定委派 Agent。进入夜间模式后不再提问，完成全部可执行项及验证，汇总剩余阻塞和恢复步骤。不暂存、不提交、不 push。`

已明确要求执行且范围清楚时，给出简短方案后直接开始。遇到手机登录、人工复核或指定角色不可用时，保留受影响的步骤，继续其他独立任务。技能只约束当前任务的工作方式，不提供定时唤醒、后台保活或自动重启。中断后可结合 [task-handoff](skills/task-handoff/SKILL.md) 核对实际进度再续做。

## AI 视频制作

三步可以独立使用。已有定稿人像可直接做双板，已有双板可直接做分镜。`portrait-reference-match` 和 `character-reference-board` 分别更名为前两项。旧名称可在 Toolbox 搜索，调用时用新名称。

- `$ai-video-portrait-match` 按目标图保留脸型和构图，逐角度标注采用的修订版本。
- `$ai-video-character-boards` 按角色分开制作两张板。面部板管身份与发肤，无头服装板管衣着、鞋履和体型。
- `$ai-video-storyboard` 按场次和机位选择参考，区分静态起始图、动作对照、实际尾帧。分段稿为编辑来源，全片稿由[导出工具](skills/ai-video-storyboard/scripts/build_storyboard.py)生成。

按[分镜卡模板](skills/ai-video-storyboard/references/prompt-cards.md)准备文件。脚本只识别真实 `## 镜 ...` 章节中的 `text` 卡片。以下命令从仓库根目录运行；将文件名换成实际路径，且 `--output` 必须是分段稿同目录下未占用的独立 `.md` 文件。省略 `--output` 只校验分段稿，不写全片稿。首次导出后用 `--check` 复核；改动分段稿后用 `--update` 刷新同源导出稿，不要手工覆写生成文件。图片内容和平台试片单独验收。

```powershell
python -B AI/skills/ai-video-storyboard/scripts/build_storyboard.py "分段.md" --dialogue "剧本.md" --output "全片.md"
python -B AI/skills/ai-video-storyboard/scripts/build_storyboard.py "分段.md" --dialogue "剧本.md" --output "全片.md" --check
python -B AI/skills/ai-video-storyboard/scripts/build_storyboard.py "分段.md" --dialogue "剧本.md" --output "全片.md" --update
```

导出稿含 `storyboard-sha256` 内容摘要，用于识别同源文件和手工修改，并非安全签名。`--check` 也接受与当前结果完全一致的旧版无摘要稿；`--update` 只刷新摘要有效且来源匹配的稿件，内容完全一致的旧版无摘要稿会保持不变。已编辑稿、内容不同的旧版无摘要稿、其它文件、符号链接或硬链接输入目标会被拒绝。遇到拒绝时保留原稿，另选新文件名或先备份处理；手工调整写回分段稿后再生成。

## 素材版本与归档审查

`asset-workflow` 先核验来源、正式版本和清单中的显式引用；`asset_inspector.py` 会读取所选根目录中的受支持媒体来计算 SHA-256，再检查媒体元数据、清单路径与引用。如需 `--ffprobe`，只传入 ROOT 外可信绝对本机程序（Windows 下为直接运行的 `.exe` 或 `.com`）。之后可用 `storage-audit-and-archive` 和 `storage_inspector.py` 对同一素材子目录及清单做独立只读审查；后者默认只读元数据，只在显式 `--hash-scope` 时读对应内容。两个扫描都不授权导入、移动、覆盖或删除。

[素材清点指引](skills/asset-workflow/references/inventory.md)提供独立检查步骤。以下是跨项目合成清单。把 `ROOT` 设置为只包含这组已清点文件的素材子目录；`complete: true` 表示人工确认每个普通文件都列在清单中且已记录已知引用，并不代表工具能发现文件内部的隐式引用。正式版本与旧版共用 `asset_id`，且只有旧版明确 `status: "superseded"`、`original: false` 时才可能列为人工复核候选。样例中只有 `revisions/portrait-v1.png` 符合基础版本条件；实际运行还须检查完整报告里的引用、冲突、硬链接和全局阻断项。

```json
{
  "complete": true,
  "assets": [
    {"path": "references/source.png", "asset_id": "character-portrait", "version": "source", "status": "original", "original": true, "references": []},
    {"path": "revisions/portrait-v1.png", "asset_id": "character-portrait", "version": "v1", "status": "superseded", "original": false, "references": ["references/source.png"]},
    {"path": "approved/portrait-v2.png", "asset_id": "character-portrait", "version": "v2", "status": "official", "references": ["references/source.png"]},
    {"path": "production/scene.json", "asset_id": "scene-01", "version": "v1", "status": "official", "references": ["approved/portrait-v2.png"]}
  ]
}
```

先替换 `ROOT`、清单路径和报告目录。清单、policy、报告放在 `ROOT` 外；报告目录须预先存在、位于本机且输出文件名未占用。下列变量在同一个 PowerShell 会话中设置一次：

```powershell
$root = '<selected-asset-subdirectory>'
$manifest = '<existing-manifest-outside-root.json>'
$reports = '<existing-local-report-directory-outside-root>'
$tag = [guid]::NewGuid().ToString('N')
$assetReport = Join-Path $reports "asset-review-$tag.json"
$storageReport = Join-Path $reports "storage-review-$tag.json"
$verifiedReport = Join-Path $reports "storage-verified-$tag.json"
```

先清点素材；读取 JSON，确认状态、清单引用和正式版本问题后再继续：

```powershell
python -B AI\tools\asset_inspector.py $root --manifest $manifest --output $assetReport
```

再运行只读存储审查；候选列表只有在 status、`candidate_blockers`、清单和扫描覆盖均通过人工核对后才可参考：

```powershell
python -B AI\tools\storage_inspector.py $root --manifest $manifest --output $storageReport
```

在准备独立归档计划前，以相同 `ROOT`、清单、policy 和 hash 范围重新检查并输出新报告：

```powershell
python -B AI\tools\storage_inspector.py $root --manifest $manifest --verify $storageReport --output $verifiedReport
```

`asset_inspector.py` 退出码 `0/1/2` 分别表示扫描完成、发现清单问题、输入无效或扫描不完整。`storage_inspector.py` 退出码 `0/1/2/4` 分别表示扫描完成、发现清单或 policy 问题、输入无效或覆盖不完整、`--verify` 不匹配；即使为 `0` 也要检查 `candidate_blockers`，因为没有 manifest 时可完成元数据扫描但不会产生候选。

`storage_inspector.py` 是旧版资产清单审查入口，继续按其原契约使用。当前磁盘盘点和普通新任务流程由 `tools/storage/` 下共享 Python CLI 提供，不依赖 go-tool。运行入口前读取 `capabilities`，以返回值为准判断命令、限制和读写能力；`disk_cli.py` 为只读，`formal_cli.py` 目前仅提供只读观察，重要材料移动与正式恢复尚未迁移完成。

普通新任务 CLI 的 `run`、`list`、`manual` 状态绑定在 `<project>/.local/archive/ordinary-session-v1/`，每批仅保留最小独立身份签署。`run` 要求 `--owned-rebuildable`，只对本次新建任务启动 producer；`--wait-seconds` 默认 60 秒，可设 1–86400 秒，只等待本次启动的 producer。超时不杀进程、不续作；不得对已有会话启动 producer，也不得在收尾阶段重跑。`manual` 对选定批次只进行一次用户确认，不生成逐文件回执，也不执行 fsync。忽略规则本身不能作为可清理依据。既有 `archive_task.py` 仅处理明确获准、已知可再生且独占的一个目录，做同卷一次重命名，不登记、不预演、不授权删除，也不自动纳入普通清理。

`storage_inspector.py --v2 scan` 提供多根、分卷报告的可续扫元数据清单；使用前先读 [V2 storage review](skills/storage-audit-and-archive/references/storage-review.md)。V2 必须显式提供所有源根和每卷一个已存在空报告目录，报告目录与源分离并位于对应物理卷。partial checkpoint 续扫会重验已覆盖前缀，且要求重新提供完整源集与每卷旧报告；新输出报告仍完整重写，因此会增加枚举时间和报告空间。可用 `--max-entries` 或正有限数 `--max-seconds` 限制单次新增枚举行数或软预算；时间到达不会打断单次 I/O、前缀重验、末尾身份复验或报告写入。V2 verify 仅检查报告完整性与内部摘要。V2 inventory-compare 只比较完整报告中的文件路径、身份和逻辑大小；usage、保留要求与归属仍为 unknown，缺失不代表已归档。V2 incremental 通过 `--previous`、`--current` 和精确 `--root` 对比两份已验证清单；可选 `--hash-file ROOT_ID=RELATIVE_PATH` 只哈希显式文件，并受总字节预算限制，`--hash-cache` 仅在前一清单摘要、policy、source set、文件 identity 与完整回执均匹配时复用摘要。输出须完整消费并核对 footer；partial 不代表未显示项 unchanged。工具不移动或删除文件。V2 classify 可在清单验证后用可重复的 `--profile ROOT_ID=PROFILE` 绑定 profile；未指定的来源默认为 generic。可选绑定 `--repo` 与重复的 `--protect`；输出 A-E 人工审查分类。未提供仓库时 Git 状态为 unverified；源扫描不完整、未采集项或变更，以及显式仓库无法核实，均使结果为 partial 且退出码为 2。分类不产生执行授权。

增量复核优先复用范围、策略与身份匹配的有效证据，正式归档仍须重新核对端点和审批。按需查阅[增量复核](skills/storage-audit-and-archive/references/incremental-review.md)、[会话历史复核](skills/storage-audit-and-archive/references/codex-history-review.md)、[批次决策](skills/storage-audit-and-archive/references/batch-decisions.md)、[Windows 存储](skills/storage-audit-and-archive/references/windows-storage.md)和[盘点开销](skills/storage-audit-and-archive/references/inventory-overhead.md)。go-tool 历史记录见[专门参考](skills/storage-audit-and-archive/references/go-tool-test-storage.md)，人工清理的文件与目录计划、独立签署和只读验收见[人工清理](skills/storage-audit-and-archive/references/manual-cleanup.md)。

正式历史记录与普通任务分别处理。共享 Python `formal_cli.py` 用于历史控制只读检查，已部署的 `python-formal-v1` 工作台照片能力仅开放只读预览，产品写入未开放。新会话先核对部署能力及 history_loader、history_guard、history_admission 的独立 pin 和 ACL；活动域按本机实际状态判断，不恢复旧根或重签。旧 Go CLI 已退役，外部历史路径不作为当前写入指引。

## 数据变更审查

`data-change-review` 用于在获批应用更新前比较已有和传入的 UTF-8 CSV/JSON 数据。`data_diff.py` 是只读差异预览，不写数据库、不导入记录，也不把“仅原有”行当作删除建议。示例中的路径和键字段须替换为真实输入；输出路径必须尚不存在。

```powershell
$tool = 'AI\tools\data_diff.py'
$existing = '<existing.csv-or.json>'
$incoming = '<incoming.csv-or.json>'
$report = Join-Path $env:TEMP ("data-diff-" + [guid]::NewGuid().ToString('N') + '.json')
python -B $tool $existing $incoming --key record_id --key item_id --output $report
python -B $tool $existing $incoming --key record_id --key item_id --verify $report
```

使用稳定且唯一的单列或复合键；空键、重复键及审批报告校验不符时停止。报告包含输入格式与 SHA-256、键名、类别统计、行号和变化字段名，不含输入路径或业务值；这些摘要信息仍按敏感信息处理，不把业务值复制到聊天。`--verify` 重算并严格比较报告版本、类型、状态、键字段顺序、输入格式与指纹、统计、行明细、冲突和只读动作字段；截断或更改核心报告（包括把 `0` 改成 `false`）会校验失败。它不是密码学签名，也不授权应用。差异审批确认精确来源、键字段和类别统计后，才可通过目标系统已有的写入流程应用；重新验证不替代应用授权，工具本身没有导入能力。完成后用目标系统的受支持读取流程核对记录数与受影响记录，并按原系统文档执行恢复。

CSV 字段为字符串，JSON 保留原类型。核对键的类型与前导零。`--verify` 输出 `verification: matched` 且 `status: changed` 时，退出码仍为 `1`。这表示报告匹配且存在差异。写入前还需检查实际目标是否已偏离导出时的基线。

## Windows 管理

从本仓库根目录运行 Python CLI：

```powershell
python -B AI\tools\skill_manager.py inventory
python -B AI\tools\skill_manager.py inventory --project "<project-root-one>" --project "<project-root-two>"
python -B AI\tools\skill_manager.py check --project "<project-root-one>" --project "<project-root-two>"
python -B AI\tools\skill_manager.py link --name scoped-commit
```

视觉比较工具使用 Pillow，接受方向校正后尺寸相同、每张不超过 10,000,000 像素的单帧图片。超大设定板可检查已有的原生图格，结论只覆盖实际比较区域。为输出指定未占用的新路径。

```powershell
$tool = 'AI\tools\visual_compare.py'
$before = 'C:\path\before.png' # Replace with existing image paths.
$after = 'C:\path\after.png'
$tag = [guid]::NewGuid().ToString('N')
$diff = Join-Path $env:TEMP "visual-diff-$tag.png"
$report = Join-Path $env:TEMP "visual-diff-$tag.json"
python -B $tool $before $after --threshold 12 --tile-size 64 --diff-output $diff --output $report
```

本地开发服务按记录启动和核验；记录放在用户私有目录，不放入仓库：

```powershell
$tool = 'AI\tools\runtime_manager.py'
$record = Join-Path $env:LOCALAPPDATA ("codex-runtime-" + [guid]::NewGuid().ToString('N') + '.json')
python -B $tool port --port 8765
python -B $tool start --cwd '<project-root>' --port 8765 --record $record -- python -B -m http.server 8765 --bind 127.0.0.1
python -B $tool status --record $record --health-url 'http://127.0.0.1:8765/'
```

`port` 与 `start --port` 是瞬时 TCP 端口检查：若监听表没有 PID，工具会分别对 IPv4/IPv6 短暂独占 bind 后立即 close，不会 listen、connect 或发送数据；若无法 bind，启动会拒绝，但检查之后端口仍可能被其他进程抢先绑定。`occupied_or_unavailable` 不证明存在已知监听进程。

健康检查只对已确认归属端口上、已知无副作用的 loopback GET 使用。只有用户授权停止这个记录所指向的进程时，才运行 `python -B $tool stop --record $record`；它通过 Windows `TerminateProcess` 强制结束直接进程，不主动遍历进程树。优先采用项目可用且安全的正常退出流程；停止后重新核对实际进程和端口，不能推断子进程已退出或仍存活。此工具不是命令沙箱；DPAPI 也不防护同一用户身份下的恶意程序。

`inventory` 按物理目录列出仓库技能和各客户端的安装位置。第 2 版输出使用 `source_skills[].clients`、`scope` 和 `source_tools[].owner`，共享工具归属为 `shared`。`--project` 可重复，多个项目可一次盘点。`check` 检查 frontmatter、相对引用、Python 语法以及已安装副本或链接与来源是否一致；它只比较源码中已知的文件，不自动修复。其它来源的技能会作为 `third_party_unchecked` 盘点，不代表检查通过。默认 `check` 对 `copy_differs` 保持严格，退出码为 `1`。

若 `check` 报告 `copy_differs`，先用 `inventory` 定位仓库来源和项目副本，再用只读文件/目录比较（例如 `git diff --no-index -- <source> <copy>`）逐项看差异。只有在某个显式项目的 `skills/<name>` 是有意维护的来源副本、且名称唯一匹配本仓库的 Skill 时，才可重复提供 `--maintenance-source <path>`，把该目录内普通文件的 `copy_differs` 标记为 `warnings` 中的 `maintenance_source_differs`；`installed` 中保留相同状态和 `changed_files`。该例外只显示差异，不修改或覆盖任何文件，也不改变默认严格检查。

维护源路径必须精确位于显式 `--project` 下的普通 `skills/<name>` 目录；其父目录链、技能目录和 `SKILL.md` 都必须是普通文件系统对象，并且只能唯一匹配一个仓库维护源。若旧布局是 `project/skills/<name>`，将 `--project` 指向该 `project` 目录。不得用此选项豁免用户级安装、链接目标不符、不可读副本、链接或非普通路径等真实冲突；这些仍是阻断 `issues`。若不确定这是维护源，就不传此选项，保留默认严格结果；去掉选项即可恢复严格核验。即使 warnings 单独不会使退出码非零，仍须阅读 `warnings` 和 `changed_files`，逐项比较后决定是否保留或更新。

以下示例是隔离的项目维护源检查：它把用户级扫描根指定为空目录，因此不代表实际用户级安装状态，也不验证客户端是否发现该 Skill。把两个占位路径替换成实际存在的目录；`$project` 必须是包含 `skills` 子目录的项目根目录。需要检查真实用户级安装时，使用默认 home（省略 `--home`），并按任务范围检查用户目录：

```powershell
$tool = 'AI\tools\skill_manager.py'
$emptyHome = '<existing-empty-home-directory>'
$project = '<project-root-containing-skills>'
$maintenanceSource = Join-Path $project 'skills\storage-audit-and-archive'
python -B $tool check --home $emptyHome --project $project --maintenance-source $maintenanceSource
```

`link` 默认只预演。只有用户明确要求建立所选 Skill 的链接时，才加 `--apply`；可用 `--dest <directory>` 指定目标目录。执行前会对所选名称整批检查冲突；有冲突时整批不写入。应用时若中途遇到文件系统错误，先逐项检查输出状态，不要假定具有事务回滚。工具拒绝覆盖已有目标，并会报告 `.codex/skills` 中同名旧安装；若用户目录已有同名 Skill，应先使用现有安装，不要再建同名链接。`link` 默认使用 Codex，传入 `--client claude` 可选择 Claude Code。Windows 下工具可能在符号链接失败后尝试 junction；目标客户端能否发现 junction 尚需实测，不能据预演结果声称安装成功。

`workspace_inspector.py compare` 的退出码 `0` 表示比较完整，`3` 表示比较不完整，`1` 表示错误；仍须查看 JSON 的 `status` 和差异明细。即使 `status` 为 `complete`，若 `staging_review_required` 为真，也要人工审阅暂存路径与内容。该工具提供快照元数据，不判断哪些改动已获授权。

## 辅助工具

工具路径相对于本文件：

- [`tools/skill_manager.py`](tools/skill_manager.py)：盘点、差异检查、依赖诊断及安装链接预演与创建。
- [`tools/skill_probe.py`](tools/skill_probe.py) 由 `doctor --probe` 调用，核对本机客户端列出的共享技能。
- [`tools/workspace_inspector.py`](tools/workspace_inspector.py)：只读记录/比较 Git 工作区快照，不输出文件内容。技能应从自身 `SKILL.md` 的物理路径解析工具位置；不要依赖当前工作目录或符号链接的词法路径。
- [`tools/verification_runner.py`](tools/verification_runner.py)：运行用户指定的本地命令并记录状态元数据。它丢弃子命令 stdout/stderr；超时只约束直接进程，不能保证子进程已退出。它不是命令沙箱或产品验收证明。
- [`tools/visual_compare.py`](tools/visual_compare.py)：用 Pillow 比较静态图片，报告差异指标并可输出差异图；不作审美判断。
- [`tools/runtime_manager.py`](tools/runtime_manager.py)：Windows 本地 broker；保管 DPAPI 保护的进程控制记录，只持有并停止直接进程。
- [`tools/data_diff.py`](tools/data_diff.py)：只读比较键控 CSV/JSON 行，输出差异类别及行/列摘要，并可用先前报告复核输入未变。
- [`tools/asset_inspector.py`](tools/asset_inspector.py)：清点显式素材根目录中的受支持媒体，核对 manifest 路径、引用和正式版本；不决定质量、版权或审批。
- [`tools/storage/`](tools/storage/)：共享 Python 磁盘盘点与普通新任务 CLI。先查询各入口的 `capabilities`；`disk_cli.py` 只读，`formal_cli.py` 当前只读。不得把历史 Go-backed 路径当作自动 fallback。
- [`tools/archive_task.py`](tools/archive_task.py)：对已明确授权的单个独占可再生任务目录做一次同卷 rename；不登记、不删除，不从 ignore 状态推断候选。
- [`tools/storage_inspector.py`](tools/storage_inspector.py)：旧版素材资产 manifest 审查工具，与 `asset_inspector.py` 共用清单解析模块，继续用于既有资产清单契约。
- [`tools/storage_receipt_review.py`](tools/storage_receipt_review.py)：按显式输入核对历史归档 receipt 与 manifest-members 映射；不访问记录端点、不证明当前状态、不授权操作。输入含敏感路径元数据，必须按边界与上限处理。

视觉比较的 JSON 报告和 PNG 差异图分别新建；若第二个输出失败，第一个已写出的文件不会保证撤回。重复运行请指定新的输出路径。

默认在内存中查看结果。确需文件时，在项目允许且不与检查对象重叠的位置使用 `--output`，不覆盖已有文件。报告只含元数据，但可能包含仓库路径和文件名；按敏感信息处理。不要用 PowerShell `>` 导出 JSON。Runner 返回非零退出码时，先看 JSON 的 `status`：可能是 `skipped`、`timeout`、`failed` 或未执行错误；runner 不保留原始日志，不能只凭退出码断定原因。

## 本地检查

在仓库根目录检查离线页、技能来源和客户端入口。以下命令不建立链接，也不启动客户端。

```powershell
python -B AI/tools/build_catalog.py --check
python -B AI/tools/skill_manager.py check
python -B AI/tools/skill_manager.py doctor
```

如需运行单元测试，先核对测试依赖的技能、脚本及目录版本与本机源码一致。已归档技能的专用测试应在包含原脚本的归档目录内单独运行。客户端发现与真实项目验收另行进行。

## 安装与验收

只维护 `AI/skills/<name>/`，包括 `SKILL.md` 和其依赖。源码使用普通目录。安装入口可以是指向单项技能目录的符号链接或 Windows Junction。不要用整个目录覆盖现有安装。

| 客户端 | 用户级入口 | 项目专属入口 | 手动检查 |
| --- | --- | --- | --- |
| Codex | `~/.agents/skills/<name>` | `.agents/skills/<name>` | `/skills` 或 `$project-orchestrator` |
| Claude Code | `~/.claude/skills/<name>` | `.claude/skills/<name>` | 在输入框键入 `/project-orchestrator` 查看补全 |

`catalog/skills.json` 的 `clients` 可包含 `codex`、`claude` 或两者。`scope` 为 `user` 时参与用户级同步，`project` 仅按需用 `link --client ... --dest ...` 安装。项目专属技能留在所属项目。避免同时在用户级和项目级链接同名技能。保留 `~/.codex` 内的配置、规则、系统技能和独立安装。

从仓库根目录预演。`check` 校验已发现的安装和来源。`missing_user_entries` 列出尚未发现的用户级入口，`overlapping_install` 提示同一客户端存在用户级与项目级或旧版同名安装。这两项本身不会改变退出码。`sync` 会预检是否能安全补齐链接。

```powershell
python -B AI/tools/skill_manager.py inventory
python -B AI/tools/skill_manager.py check
python -B AI/tools/skill_manager.py sync --client all --scope user
```

`would_link` 表示缺少链接，`already_linked` 表示已指向正确目录。确认预演范围并获授权后运行以下命令，再检查所有预期项均为 `already_linked`。

```powershell
python -B AI/tools/skill_manager.py sync --client all --scope user --apply
python -B AI/tools/skill_manager.py check
python -B AI/tools/skill_manager.py sync
```

`sync` 对所选客户端一起预检，只补缺失链接。目标冲突时整批不写入，应用中途出现系统错误可能已创建部分链接。它不会替换旧路径、删除副本或清理第三方技能。迁移旧链接时先核对物理目标、备份源码和旧目标清单，再逐项切换。回退时先恢复原源码，仅还原清单中本次改动的入口。

## 诊断与客户端验收

从仓库根目录运行以下命令。`doctor` 默认不启动客户端，复用 `check` 并将缺少已声明的用户级入口列为问题。它核对本机依赖、平台、显式调用配置、相同描述与部分权限提示，并扫描技能目录的 Markdown 文件，提示可能引导泄露凭证的示例。规则基于文本匹配，需核对报出的原文件。`issues` 非空时退出码为 `1`。`warnings` 提示可选依赖、独立副本等情况，需结合使用场景判断。`capabilities_to_verify` 是待验证的宿主能力，不代表已有权限或服务可用。第三方技能不在本仓库的兼容性保证范围内。

```powershell
python -B AI/tools/skill_manager.py doctor --project .
```

需要验证实际发现结果时，先确认工作目录、PATH 中的客户端及其配置可信。`--probe` 可选 `codex`、`claude` 或 `all`，只允许当前用户。Windows 需使用原生可执行文件。默认使用 PATH，也可用 `--claude-bin` 指定已核对的扩展内置程序绝对路径。以下第二条命令中的路径需换为实际值。多根工作区逐个传 `--project`，省略时仅检查本仓库。

```powershell
python -B AI/tools/skill_manager.py doctor --probe all --project .
python -B AI/tools/skill_manager.py doctor --probe all --project . --project "<other-project-root>" --claude-bin "<absolute-path-to-claude.exe>"
```

工具只查询初始化信息，不提交任务提示词。客户端启动仍可能读取配置、写缓存或访问其服务。Codex 按 `skills/list` 核对名称、启用状态和解析后的物理路径。Claude Code 按初始化响应核对命令名，另用 `check` 核对磁盘来源。客户端不可用、返回格式变化、同名重复或缺失时检查 `discovery.results`，不能据此直接判定技能失效。命令发现不包含编辑器补全、自动触发或真实提交的验证。

旧自定义 `/commit` 已并入 `/scoped-commit`，Codex 使用 `$scoped-commit`。旧 Toolbox 收藏与详情链接会跳到新条目。先用“只列拟提交范围和消息，不暂存、不提交”检查只读预览。

VS Code 多根工作区中，以每个仓库分别新建本地会话。确认使用对应的扩展或 CLI，核对技能来源和重名项。用 `dev-language-polisher` 润色一句测试文本，再用 `project-orchestrator` 仅分析当前仓库，不写文件、不委派。选中不同工作区根目录时，应能找到相同的用户级技能，各项目原有技能仍按项目发现。另查 [Codex 技能说明](https://learn.chatgpt.com/docs/build-skills) 和 [Claude Code 技能说明](https://code.claude.com/docs/en/skills)。
