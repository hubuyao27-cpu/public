# `academic-ppt-builder` — 学术 PPT 生成与编辑 Skill (`ppt-6ad93034`)

面向 Bohrium Agentic Science Playground 赛题 **`ppt-6ad93034`（学术 PPT 生成与编辑）** 的可复用 Harbor Agent Skill。

## 核心能力
- **真实母版继承生成（`generate`）**：直接基于 `target-template.pptx` 的母版、配色、字体与占位符生成原生可编辑 `presentation.pptx`，自动识别深浅布局极性与母版装饰安全区，内置 CJK/英文感知字号自适应、锁定原纵横比插图、原生表格、高对比度提示条与演讲备注。
- **非破坏性局部编辑与回退（`edit`）**：编辑前自动保存快照（支持 `--rollback` 一键回退），`keep` 页面 100% 保持原 XML（含原生图表、内嵌 `.xlsx` 与母版样式）零改动；`edit` 页面精准更新文字/备注/资产而不覆盖原生图表，输出逐页 `diff_log.json`。
- **跨模板无损迁移（`adapt` + `native_chart`）**：通过 ZIP/OOXML 后处理将源 `.pptx` 中的原生图表 XML（`ppt/charts/chart*.xml`）、`.rels`、内嵌 `.xlsx` 工作簿及样式/配色 XML 以无冲突编号完整迁移到目标模板安全区并保持纵横比，绝不降级为截图或静默丢弃。
- **非阻塞 OOXML 体检与真渲染预览（exit 0）**：独立核验 ZIP/XML 完整性、母版继承链、`UNMIGRATED_NATIVE_CHART` 原生图表防丢失守卫、内嵌 `.xlsx` 可读性、深浅背景 WCAG 2.1 对比度、母版装饰区遮挡、演讲备注复读检测及几何/溢出/纵横比体检，并导出真实 PDF 与逐页 PNG 预览。
- **页级证据映射与契约输出**：输出包含全部 7 项必填根字段的 `/app/output/result.json` 与 `evidence_map.md`、`change_log.md`、`speaker_notes.md`。

## 目录结构
- [SKILL.md](./SKILL.md) — 精简 Agent 调用入口与 5 步执行流
- [SUBMISSION.md](./SUBMISSION.md) — 作品说明（好任务 / 好作品 / 好效果）
- [GITHUB_URL.txt](./GITHUB_URL.txt) — 公开仓库链接声明
- `resources/` — [deck_spec_schema.json](./resources/deck_spec_schema.json)、[output_contract.json](./resources/output_contract.json)
- `examples/` — [minimal_example.md](./examples/minimal_example.md)（合成示例）
- `scripts/` — `common.py`、`inspect_case.py`、`extract_assets.py`、`build_or_edit_deck.py`、`render_and_audit.py`、`emit_result.py`

## 运行依赖
`python3`（`python-pptx`、`lxml`、`Pillow`、`PyMuPDF`）与系统工具 `soffice`（LibreOffice）、`pdftoppm`、`pdftotext`、`fc-list`（均已预装于官方 Harbor 镜像 `weekly-skills-dsh-science-20261031-r2`）。
