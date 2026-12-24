# 提交说明 — 论文转学术 PPT (`paper-to-academic-ppt`)

## 好任务
科研论文是面向读者的连续论证，而学术汇报 PPT 是受限于固定时长、页数与机构模板的页级离散表达。现有通用 Agent 在“论文转学术 PPT”任务中常见四大失分痛点：
1. **主线丢失与段落搬运**：把摘要和各节正文机械切块粘贴进文本框，缺少“问题 → 方法 → 核心证据 → 边界局限”的汇报叙事；
2. **证据错位与归属混淆**：引用论文中不存在的图号/表号，把原理示意图表述为实测实验数据，或将他人基线（Baselines / Prior Work）指标张冠李戴为本文方法结果；
3. **模板破坏与版面崩坏**：未解析真实 `.pptx`/`.potx` 母版与版式的深浅背景（导致深色封面/过渡页印出深灰字），新建文本框或图表遮挡母版页眉/页脚/Logo，或图片强制拉伸变形、字号缩成不可读小字；
4. **备注复读与无法复核**：演讲备注缺失或照抄页面要点（复读机），且缺少渲染预览、字体替换和合规自检记录。

本题聚焦“叙事结构重写 + 页级证据与归属追溯 + 模板原生继承与 WCAG 对比度适配 + 导出渲染闭环核验”，对应真实学术组会、会议报告与答辩刚需。

## 好作品
本作品为面向 Harbor 官方 DeepSeek Harness（64 次请求 / 900 秒预算）定向优化的轻量纯文本 Skill（`SKILL.md` + 5 个 CLI 脚本 + 1 个共享主题/布局工具模块 + 2 份声明式 JSON 规则 + 1 份合成最小示例，全包体积严格控制在 175 KB 以内，全部 `.py` 禁用字节码缓存）：

1. **契约、模板极性与母版安全区侦察 (`scripts/inspect_case.py` + `scripts/_pptx_utils.py`)**：
   - 自动解析 `/input/case.json`（含动态 `output_contract`）、`task.md`、`workorder`、`.pptx`/`.potx` 模板与宿主机可用字体；
   - 解析真实 `slideMaster`/`slideLayout` 的 `<p:bg>`、`clrMap`/`clrMapOvr` 与全画布背景形，逐版式判定 `dark` / `light` 极性；
   - 自动识别母版页眉条、页脚条、角落 Logo 与侧边栏装饰区，计算每版式 `safe_title_box` 与 `safe_content_box`。
2. **论文结构化抽取与归属防错 (`scripts/extract_paper.py`)**：
   - 支持 PDF（双栏阅读顺序重排与页眉页脚去噪）、Markdown（含管道表格与公式）及结构化 JSON，输出带 `[pXX_bYYY]` 证据锚点的紧凑 `paper_digest.md`；
   - 自动提取并裁剪真实论文原图，显式标注 `[Schematic]` vs `[Experimental Data]`；
   - 识别论文提出方法候选名，将定量陈述与表格行显式区分为 **Proposed Method（本文方法）** vs **Baselines / Prior Work（对比基线）**；对低文本密度/扫描/乱码页输出明确 `ocr_recommended_pages` 提示，严禁猜测模糊数字。
3. **模板原生建稿与编辑 (`scripts/build_deck.py`)**：
   - 继承真实模板母版/版式/页脚（支持 `create` 与 `edit`/`adapt` 模式），按每页真实背景自动应用 WCAG ≥ 4.5:1 深浅配色方案（含深色封面页高对比浅色标题/正文与深浅自适应原生可编辑表格，表格字号 ≥ 10pt、正文 ≥ 12pt）；
   - 自动裁剪避让母版页眉/页脚/Logo 装饰区，清理未使用的空占位符，并以严格等比 `contain`（0% 拉伸，失真度 ≤ 1.5%）插入真实论文插图；
   - 在 PowerPoint Speaker Notes 中写入与页面正文分离的过渡语、口头强调、实验条件/限制与 Q&A 备用证据。
4. **渲染导出与精简 `flagged_slides` 自检 (`scripts/render_and_inspect.py`)**：
   - 在含 LibreOffice 的 Harbor Linux 容器中自动 headless 导出真实 PDF 与逐页 PNG 并核查 PDF 字体替换；若宿主机无 LibreOffice，诚实标记 `pdf_exported: false` 并使用本地 Pillow 几何渲染器（还原真实背景色、母版装饰区、表格与插图）输出布局预览图；
   - 自动检测空占位符、未清理占位词（`Click to add`/`TODO`/`TBD`/`[placeholder]`）、文字估计溢出、越界、元素重叠、母版装饰区遮挡、图片拉伸（>1.5%）、WCAG 低对比度（<4.5:1）与演讲备注复读机，仅输出简洁 `flagged_slides` 列表以便 Agent 定向修页。
5. **非阻塞建议式合规审计 (`scripts/audit_output.py`)**：
   - 严格非阻塞（恒定 `exit 0`，无 `--allow-partial` 或占位符兜底），校验动态 `output_contract` 字段、页数约束、图/表号真实性、`[Schematic]` 与实验数据表述边界、基线指标误归属风险、未清理占位词与演讲备注复读率（Jaccard 与正文覆盖率双指标）。

## 好效果
正式 3 个隐藏案例的平台对照分（加载本 Skill vs. 基础 Agent）由 Harbor 官方评测环境统一产出，本提交不虚构任何平台分数。

在本地端到端黑盒回归测试套件（`local_tests/run_v2_tests.py`，位于提交包外；环境为 Windows Python 3.13 + `python-pptx` + `pymupdf` + `Pillow` + `matplotlib`，本机未安装 LibreOffice，预览图由本地 Pillow 几何渲染器如实生成并在 `uncertainty` 中明示 `pdf_exported: false`）中，全部 8 项端到端与对抗负例回归均一次通过：
- **真实 16:9 模板与深浅背景适配**：构造含深海军蓝封面版式（`#14253D`）、浅色正文母版（`#F8FAFC`）及母版页眉条/右上角 Logo/底部页脚条的 `.pptx` 模板，端到端跑通 `inspect_case -> extract_paper -> build_deck -> render_and_inspect -> audit_output`：封面页自动判定 `dark` 并切换高对比浅色字、正文页判定 `light`、标题占位符自动避让右上角 Logo、两幅论文实提图（`Fig. 1 [Schematic]`、`Fig. 2 [Experimental Data]`）插入失真度均为 `0.0%`、原生数据表格字号 `11.5pt`，清洁 6 页演示稿 `flagged_slides = []`、`audit_errors = 0`；
- **抽取器与归属保护**：准确识别论文提出方法 `AeroMem-X`，分离出本文指标与先验基线指标并标记 Table 1 `[PROPOSED]`/`[BASELINE]` 行，正确检出第 3 页低文本密度扫描附录（`ocr_recommended_pages: [3]`），并同步验证 Markdown 管道表格与公式抽取；
- **对抗负例与非阻塞回归**：人为注入深色页低对比度灰字、复读机演讲备注、`TODO` 占位词、母版 Logo 遮挡、拉伸图片、不存在 `Fig. 99` 引用及基线指标错归属本文方法后，`render_and_inspect.py` 与 `audit_output.py` 精准捕获全部缺陷标签且保持非阻塞 `exit 0`；
- **人工目视检查与包合规**：已通过 `read_file` 逐张目视核验导出的深色封面页、图文混排页、原生数据表格页与总览拼图 PNG，确认对比度清晰、无文字截断、无元素重叠、图片不变形、母版 Logo 零遮挡；`submission/` 全为纯 UTF-8 白名单文本文件，零 `__pycache__` 残留。
