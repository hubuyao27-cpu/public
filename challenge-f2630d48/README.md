# G04｜科研绘图：文字修正与中英双语排版 Skill (`sci-figure-text-bilingual` v3)

面向 Agentic Science Playground 题目 `challenge-f2630d48`（科研绘图｜G04｜文字修正与中英双语排版）的可复用原创 Harbor Skill，采用**「确定性 SVG/纯色框排版快速通道 + 生图模型局部编辑与外部像素锁定 + Unicode/防互换双审计」**混合架构。

## 目录结构

- [`SKILL.md`](./SKILL.md)：Skill 主入口（合法 YAML frontmatter + 面向 DeepSeek Harness 的精简 5 步混合工作流）
- [`SUBMISSION.md`](./SUBMISSION.md)：官方评审说明（含「好任务」「好作品」「好效果」三节）
- [`GITHUB_URL.txt`](./GITHUB_URL.txt)：GitHub 公开作品直达链接
- [`resources/editing_rules.json`](./resources/editing_rules.json)：四类 G04 场景策略、Unicode 防误改规范与混合排版策略
- [`scripts/unicode_typography.py`](./scripts/unicode_typography.py)：形似字（含 `μ`/`µ`、`−`/`-`、`°`/`º`、`Δ`/`∆`、`Ω`/`Ω`、`Å`/`Å`、`·`/`⋅` 与 NFD 组合重音）扫描、`fc-match` + `fontTools` 缺字核验、科研表达保护（含 `2.0 × 10⁻³ M`、`3 mL min⁻¹`）与去尾空格偏差的 DP 换行引擎
- [`scripts/inspect_case.py`](./scripts/inspect_case.py)：解析 `/input/` 全量契约（含嵌套 `output_contract`）、否定语免疫的语言锁/双语顺序提示、区分拉丁/CJK 的字体预检、`resvg`/`cairosvg` 探测与安全脱敏 `resources.yaml` 扫描
- [`scripts/build_prompt_plan.py`](./scripts/build_prompt_plan.py)：复用无损 `legal_break_points()` 生成含完整词表、防拆词换行建议、双语顺序与 `U+XXXX` 防线的 `prompt_draft.md` 及 `labels_check_template.json`
- [`scripts/deterministic_edit.py`](./scripts/deterministic_edit.py)：确定性引擎（`svg` 含 `inkscape`/`rsvg-convert`/`resvg`/`cairosvg` 回退与等比 `viewBox` 支持、`png-boxes` 保留 DPI/ICC/Alpha 精确叠字、`lock-outside` 外部像素锁定、`probe-boxes` 文本框坐标与颜色探测）
- [`scripts/visual_qc.py`](./scripts/visual_qc.py)：非阻塞视觉自检（Alpha 合成差异热力图 `qc_compare.png`、DPI/透明通道保真告警、高倍局部图 `qc_crops.png`、3×3 漂移网格与逐框防互换/越界/对比度检查）
- [`scripts/audit_output.py`](./scripts/audit_output.py)：非阻塞递归 `output_contract`、词表覆盖度、Unicode 码位一致性、`preserve` 标签零篡改与防互换审计（默认 `exit 0`，`--strict` 供本地测试）

## 快速调用示例（Harbor 容器内）

```bash
SKILL_DIR=/skills/weekly-skill
mkdir -p /app/work/qc /app/output

python3 "$SKILL_DIR/scripts/inspect_case.py" --case /input/case.json --task /input/task.md --input-dir /input --out /app/work/case_brief.json
python3 "$SKILL_DIR/scripts/build_prompt_plan.py" --brief /app/work/case_brief.json --rules "$SKILL_DIR/resources/editing_rules.json" --out-prompt /app/work/prompt_draft.md --out-labels-tpl /app/work/labels_check_template.json
# Route A (SVG): deterministic_edit.py svg --case /input/case.json --plan /app/work/plan.json --out-dir /app/work/det_svg
# Route B (PNG): deterministic_edit.py probe-boxes --image /input/original.png --out /app/work/probed_boxes.json
#                deterministic_edit.py png-boxes --plan /app/work/plan.json --out-dir /app/work/det_png
# Route C (模型): 调用 resources.yaml 生图模型生成 /app/work/round1_figure.png，可选 lock-outside / --blank-image 叠字
python3 "$SKILL_DIR/scripts/visual_qc.py" --original /input/original.png --candidate /app/work/round1_figure.png --out-dir /app/work/qc --mode auto
python3 "$SKILL_DIR/scripts/audit_output.py" --result /app/output/result.json --case /input/case.json --out /app/work/audit_report.json
```
