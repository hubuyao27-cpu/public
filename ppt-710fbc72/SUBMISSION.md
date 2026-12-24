# 学术 PPT 模板与格式适配（`ppt-710fbc72`，v4 Lean）

## 好任务
将论文或 4:3 旧稿迁入 16:9 学术模板常出现三类痛点：（1）破坏目标 `slideMaster`/`slideLayout`/主题与 Logo、残留 `<p14:sectionLst>` 断链或深浅背景文字对比度不足；（2）跨比例迁移拉伸图片，或将原生可编辑图表降级为位图甚至漏迁；（3）重门禁耗尽 Harbor 64 步 / 900s 预算，或伪造 PDF/PNG 与漏填 `output_contract`。

## 好作品
面向 Harbor DeepSeek Harness（64 步 / 900s）采用 **3 脚本精简架构**（9 个白名单纯文本文件、`SKILL.md` 59 行、Python 3.10+ 兼容且全启用 `sys.dont_write_bytecode = True`），并保留 `python-pptx` Hybrid Escape Hatch 便于复杂版面局部精修。

| 步骤 | 脚本 | 核心能力 |
|---|---|---|
| 1. 勘察 | `scripts/inspect_all.py` | 解析 `case.json`/`task.md`/`slide-workorder.json`/`fc-list`；分析目标 `.pptx`/`.potx` 逐版式 `<p:bg>`+`clrMap`/`clrMapOvr` 暗亮极性、母版装饰区与 `safe_content_box`；抽取起点稿文本/备注/表格/图片/组合框及原生图表（`extracted_charts.json`）；提取论文 `[pXX_bYYY]` 块与 `[Schematic]`/`[Experimental Data]` 题注。 |
| 2. 适配 | `scripts/adapt_deck.py` | 原生继承目标 `.pptx`/`.potx` 母版与主题，清样例页及悬空 `<p14:sectionLst>`；强制逐版式 WCAG ≥ 4.5:1 对比度；避让母版页眉/Logo/页脚；4:3 ↔ 16:9 无拉伸适配（0% 失真）；生成内容加权原生表（≥ 10pt）；重建可编辑 OOXML 图表 + 内嵌 `.xlsx`；写入分离式备注（支持 `preserve_notes_verbatim`）。 |
| 3. 审计 | `scripts/verify_and_emit.py` | **严格 Advisory（恒 `exit 0`）**：有 `soffice` 时导出 PDF/PNG（缺失时诚实降级）；核查 ZIP/XML/图表 `.xlsx`、母版继承、WCAG 对比度（兼容 `srgbClr`/`schemeClr`）、装饰遮挡、越界/重叠、拉伸图（>1.5%）、`UNMIGRATED_NATIVE_CHART`、占位词泄漏与备注复读；自动映射动态 `output_contract`，输出 `result.json`、`evidence_map.md` 与 `change_log.md`。 |

## 好效果（本地合成验证实测）
> 正式评分由 Bohrium Harbor 官方隐藏测试集产生；以下为 `local_tests/test_v4_lean_suite.py` 合成验证实测。

- **4:3 → 16:9 与原生图表保真**：目标 16:9 模板含深色封面（`#0F172A`）、浅色正文（母版页眉条、双 Logo、页脚条及样例页 `<p14:sectionLst>`）；4:3 起点稿含 2 个带 `.xlsx` 的原生柱状图/折线图、原生表与 35.4% 拉伸图。实测 `master_preserved=true`、图片失真 `0.0%`、`flagged_slides=[]`、7 项动态 `output_contract` 键 100% 满足；`python-pptx` 与 `zipfile`+`openpyxl` 双重重开确认 2 个重建原生图表及内嵌 `.xlsx` 的 categories/series 数值完全一致。
- **对抗负例回归**：注入低对比度、母版遮挡、`TODO`/`Click to add`、拉伸图、漏迁原生图表（`UNMIGRATED_NATIVE_CHART`）与备注复读，另测 `schemeClr` 与损坏 `.pptx`——`verify_and_emit.py` 7 类缺陷全检出且恒 `exit 0`。
- **Preflight 门禁**：`submission/` 共 9 文件、零 `__pycache__`/`.pyc`/旧脚本残留、总包 ≤ 125 KB、`SKILL.md` 59 行、全 `.py` 过 Python 3.10 AST 校验。

### 诚实边界
本机 Windows 无 `soffice` 与 PowerPoint COM，`verify_and_emit.py` 默认诚实返回 `status="partial"`、`pdf_path=null` 并记录 `uncertainty`。本地目检的 4 页高清图（`local_tests/previews_v4/slide_01..04.png`）由 `--fallback-preview` 的 Pillow+Matplotlib 渲染器生成，已确认深浅对比清晰、图表图例完整、母版 Logo 零遮挡、无截断重叠；真实 Linux LibreOffice PDF/PNG 渲染与字体替换将在 Harbor 容器实测启用。
