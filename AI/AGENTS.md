# AI Directory Maintenance

- 修改 Skills、Tools 或目录源时，按需同步 `catalog/skills.json`、`catalog/tools.json` 与对应说明文档。
- 从仓库根目录运行 `python -B AI/tools/build_catalog.py` 更新 `AI/index.html`，再运行 `python -B AI/tools/build_catalog.py --check` 核对生成文件。
- `--check` 只检查源与生成页是否一致；它不验证浏览器呈现、交互、内容质量或产品验收。
- 更新目录源和说明后，检查生成差异、相对链接与输出状态；`--watch` 自动刷新文件后仍需重新加载页面查看。
- 修改或提交前核对本次文件范围与既有暂存状态；不要自动暂存或自动提交。
