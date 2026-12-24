# `academic-ppt-builder`（学术 PPT 生成与编辑 Skill）

## 好任务

科研汇报（组会、会议、答辩、评审）常需将论文、数据表或已有草稿重组或迁移至指定母版。通用 Agent 的四类高频失效：
1. **段落搬运与备注复读**：整段粘贴论文正文，演讲备注照抄页面要点。
2. **原生图表静默丢失或降级为截图**：在 `edit`/`adapt` 包含原生 OOXML 图表（`ppt/charts/chart*.xml` + 内嵌 `.xlsx`）的起点稿时丢失图表与数据源，或凭空猜测数值重绘。
3. **深浅背景失格与母版遮挡**：未识别暗色封面/内容页极性导致低对比度，或新增内容叠压母版装饰条与页脚。
4. **不可回退、难复核与导出塌版**：局部编辑顺手破坏未改页、无逐页 diff/回退快照，或未做渲染与几何体检。

## 好作品

面向 Harbor 沙箱（`64` 步 / `900s`），采用“**精简 `SKILL.md`（77 行）+ 确定性 OOXML 工具链 + 非阻塞建议式审计**”架构（13 个纯文本文件，总包约 193 KB，全部脚本含 `sys.dont_write_bytecode = True`）：

1. **`scripts/inspect_case.py`**：读取 `/input/case.json`、`task.md`、`material.json`、`slide-workorder.json`，判定 `generate`/`edit`/`adapt` 模式；解析目标模板布局深浅极性（`dark`/`light`）与母版装饰安全区（`safe_content_box_in`）；扫描 `starting-deck.pptx` 原生 OOXML 图表（`chart*.xml`、系列数、`bbox`、`.rels`、内嵌 `.xlsx` 与 style/color XML）并保存基线快照。
2. **`scripts/extract_assets.py`**：抽取正文、数据表、图片尺寸与原生图表清单，缺图/位图如实标注不编造。
3. **`scripts/build_or_edit_deck.py`**：
   - `generate`：继承真实母版，自适应深浅背景 WCAG 配色与安全区，锁定原纵横比插图并清理空占位符；
   - `edit`：保存快照支持 `--rollback`，`keep` 页 XML（含原生图表与 `.xlsx`）100% 原样保留，`edit` 页保护既有图表不覆盖；
   - `adapt`：无损 OOXML 图表迁移引擎（ZIP + `lxml` 后处理），无冲突复制图表 XML、`.rels`、内嵌 `.xlsx` 与样式/配色 XML，正确注册 `[Content_Types].xml` 并嵌入目标安全区；输出 `diff_log.json`。
4. **`scripts/render_and_audit.py`**：非阻塞（exit 0）体检 + 真实 PDF/PNG 导出（Harbor Linux 用 LibreOffice + `pdftoppm`/PyMuPDF），核验 ZIP/XML 完整性、母版继承、`keep` 页一致性、原生图表与 `.xlsx` 防丢失（`UNMIGRATED_NATIVE_CHART`）、WCAG 对比度、母版遮挡、备注复读及溢出/拉伸。
5. **`scripts/emit_result.py`**：校验磁盘真实产物，输出满足动态 `output_contract` 的 `/app/output/result.json`、`evidence_map.md`、`change_log.md`、`speaker_notes.md`。

## 好效果

在独立本地测试套件 `local_tests/run_e2e.py`（真实深浅模板 + 含原生柱状/折线图与内嵌 `.xlsx` 起点稿）上实测 5/5 全部通过：
- **`generate`（5 页）**：深色封面与浅色正文安全区自适应，PDF/PNG 渲染完成，全部几何/WCAG/装饰遮挡/备注复读告警为 `0`。
- **`edit`（4 页 + `--rollback`）**：`keep` 页原生图表与 XML 100% 原样保留，局部编辑准确生效，`--rollback` 完整恢复基线。
- **`adapt`（4 页跨模板迁移）**：2 个原生 OOXML 图表 + 内嵌 `.xlsx` + style/color XML 无损迁入新模板，经 `zipfile` 与 `python-pptx` 重开验真可读，`unmigrated_count = 0`。
- **10 类缺陷注入反测（exit 0）**：精准检出 `UNMIGRATED_NATIVE_CHART`、WCAG 低对比度、母版遮挡、备注复读、溢出/拉伸等全部缺陷。
- **目视核验说明**：本机 Windows 环境未安装 LibreOffice，本地测试采用已安装的 PowerPoint 16.0 COM + PyMuPDF 导出 PDF 并渲染逐页 PNG（Harbor Linux 默认 `soffice --headless`），已目检封面、编辑页及跨模板迁移原生图表页，确认对比度清晰、图表完整、无遮挡截断。

> 注：以上为本地合成夹具实测结果，不代表官方隐藏评测集得分。
