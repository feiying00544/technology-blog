# AI Directory Maintenance

- Skill 源码统一放在 `skills/<name>/`，在 `catalog/skills.json` 声明 `clients` 和 `scope`。共享工具放在 `tools/`，测试放在 `tests/`。使用 `skill_manager.py sync` 预演，不向各客户端复制源码。

- 修改 Skills、Tools 或目录源时，按需同步 `catalog/skills.json`、`catalog/tools.json` 与对应说明文档。
- 从仓库根目录运行 `python -B AI/tools/build_catalog.py` 更新 `AI/index.html`，再运行 `python -B AI/tools/build_catalog.py --check` 核对生成文件。
- `--check` 只检查源与生成页是否一致；它不验证浏览器呈现、交互、内容质量或产品验收。
- 更新目录源和说明后，检查生成差异、相对链接与输出状态；`--watch` 自动刷新文件后仍需重新加载页面查看。
- 修改技能的客户端、依赖或调用方式时，更新诊断字段并运行 `python -B AI/tools/skill_manager.py doctor`。只有显式指定 `--probe` 才启动受信任的本地客户端检查发现结果，不将客户端探测放入 CI。
- 修改或提交前核对本次文件范围与既有暂存状态；不要自动暂存或自动提交。
