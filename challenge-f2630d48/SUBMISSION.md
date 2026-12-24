# SUBMISSION.md — 科研绘图｜G04｜文字修正与中英双语排版 (`sci-figure-text-bilingual` v3)

## 好任务

本 Skill 面向科研绘图中的**「文字修正与中英双语排版」（G04）**任务，解决科研插图在投稿、答辩或双语复用阶段的高频痛点：

* **适用对象与场景**：支持位图科研插图（PNG/JPG/TIFF 等，含透明通道 RGBA 与高 DPI 图稿）以及静态矢量 SVG（若案例提供），覆盖四类编辑任务：
  1. **定点错字与缩写修正**（如 `MAPs` → `MMPs` 等易拼错或易改大小写的缩写）；
  2. **按确认术语表进行中文转换或中英/英中双语排版**（严格依据 `terms.json`、`font_rules.json` 与 `capability_scope.json` 的目标语言与堆叠顺序 `zh-en` / `en-zh`）；
  3. **多处文字、科学符号、上下标与公式修正**（精确区分形似 Unicode 码位，如 `μ U+03BC`/`µ U+00B5`、`− U+2212`/`- U+002D`、`° U+00B0`/`º U+00BA`、`Δ U+0394`/`∆ U+2206`、`Ω U+03A9`/`Ω U+2126`、`Å U+00C5`/`Å U+212B`、`· U+00B7`/`⋅ U+22C5` 以及 NFC 与 NFD 组合重音）；
  4. **长标题无损重排与指定文本/阈值删除**（保留全部科学限定语，删除后修复局部背景并保护相邻箭头/边框）。
* **典型输入与期望产出**：
  * 输入：`/input/case.json`、`/input/task.md`、`/input/capability_scope.json`、`/input/font_rules.json`、`/input/original.png`（或 `.svg`）、可选 `/input/terms.json` 与 `environment/resources.yaml`。
  * 产出：`/app/output/figure.png`（若输入为 SVG 且契约要求则同时输出 `figure.svg`）、`/app/output/labels_check.json`（逐项核对目标标签、`preserve` 保留标签、Unicode 码位与防互换结果）及 `/app/output/result.json`（含 `case_id` 与满足 `output_contract` 全部必填字段的诚实记录）。
* **明确不处理的情况**：
  * 不自行意译或编造未在 `terms.json` / `task.md` 中确认的专业术语；
  * 不为缩短宽度而删减科学限定语、统计阈值或实验条件；
  * 不因 `task.md` 使用中文而擅自将要求保持英文的图稿改成中文，也不额外生成未请求的语言版本；
  * 不在输入缺失或生图接口不可用时编造假图或伪造验证通过结论。
* **为什么这个任务值得做**：单纯用自然语言驱动生图模型改字，容易出现中文笔画粘连、形似符号暗换（`μ`/`µ`、`−`/`-`、`Δ`/`∆`、`Ω`/`Ω`、`Å`/`Å`）、折行丢失符号、两框标签互换、DPI/透明通道丢失及非目标区域漂移。本 Skill 以**「确定性 SVG/纯色框排版快速通道 + 生图模型局部编辑与外部像素锁定 + Unicode/防互换双审计」**实现文字准确度与图形保真度的双重闭环。

## 好作品

本 Skill 为 **100% 原创自研**包，全部采用纯 UTF-8 文本文件（无二进制、无 `__pycache__`/`.pyc`、无软链接、无凭据泄露），精简适配 Harbor DeepSeek Harness 的 64 步 / 900 秒运行预算：

* **入口与规则配置**：
  * `SKILL.md`：精简为 **69 行**高信噪比指令，直击语言锁/双语顺序、Unicode 码位锁、`preserve` 与防互换、45 步前早期落盘与诚实 `uncertainty`，串联 Route A（静态 SVG）、Route B（纯色框 PNG）与 Route C（生图模型 + `lock-outside`/去字底图叠字）。
  * `resources/editing_rules.json`：v3 规则配置，沉淀四类场景 Prompt 策略、中英文宽度估算、科研表达不拆词规则与形似码位规范。
* **六个模块化脚本（兼容 Python 3.10+，顶部均设 `sys.dont_write_bytecode = True`）**：
  1. `scripts/unicode_typography.py`：扫描科学字符与形似 Unicode 码位冲突（扩展至 `Δ`/`∆`、`Ω`/`Ω`、`Å`/`Å`、`·`/`⋅`、`°`/`˚`、`‑`/`‒`、`″` 与非 NFC 组合重音检测）；通过 `fc-match` + `fontTools` 校验逐字符字形覆盖（并静默 `fontTools` 噪音日志）；优化 `_EXPRESSION_RE` 以锁定 `2.0 × 10⁻³ M`、`3 mL min⁻¹`、`(2.0 ± 0.1) ms`、`p < 0.05` 且不再误锁普通英文长词（如 `3 results`）；修复 `dp_wrap_text` 与 `layout_label_lines` 的行尾空格居中/右对齐偏移并保证相邻行至少 `2px` 垂直间隙。
  2. `scripts/inspect_case.py`：递归展开嵌套/JSON-Schema `output_contract`；对 `resources.yaml` 敏感键行执行 `<REDACTED>` 脱敏；语言锁优先读取 `capability_scope.json` 并免疫中文/英文否定语（避免「不要转中文」误判为 `zh`），同时识别 `zh-en` / `en-zh` 堆叠顺序；区分 `latin_font`（仅检非 CJK 字符）与 `cjk_font` 避免误报缺字；探测 `inkscape`、`rsvg-convert`、`resvg`、`cairosvg`。
  3. `scripts/build_prompt_plan.py`：修复原 CJK 折行正则静默丢弃 `Δφ=−15°` 等符号的缺陷，改为复用无损 `legal_break_points()` 并加非空字符等式校验；在 `prompt_draft.md` 中明确双语顺序、`preserve` 保留标签分离与 `U+XXXX` 防线；在 `labels_check_template.json` 中标记非 NFC 提示与准确的 `operation` / `language_expected`。
  4. `scripts/deterministic_edit.py`：`svg` 子命令扩展为 `inkscape` → `rsvg-convert` → `resvg` → `cairosvg` 四级渲染回退，支持整数浮点尺寸（如 `800.0px`）与原点 `(0,0)` 的等比缩放 `viewBox`，支持非 `xml:space="preserve"` 缩进 `<tspan>` 读取，并在无渲染器（`--allow-svg-only`）时如实标注「跳过光栅像素对比」；`png-boxes` 与 `lock-outside` 通过 `_save_png` 无损保留 `dpi` 与 `icc_profile`，RGBA 模式改用 `Image.alpha_composite` 防透明边缘异常，且 `lock-outside` 采用透明感知漂移计算并保留 `RGB`/`RGBA`/`L`/`LA` 通道。
  5. `scripts/visual_qc.py`：**非阻塞建议式（`exit 0`）**视觉自检——对透明图按白底合成后计算差异（避免透明区隐藏 RGB 噪音干扰），输出 `qc_compare.png`、`qc_crops.png` 与 3×3 漂移网格，新增通道/透明丢失与 DPI 下降告警，并修复逐框 OCR 防互换比对中的多行换行符（`\s+`）归一化。
  6. `scripts/audit_output.py`：**非阻塞建议式（默认 `exit 0`，仅 `--strict` 失败退出）**——支持递归校验嵌套对象与 JSON-Schema `output_contract`（含假值 `value: false`），校验 PNG/SVG/JSON 完整性、`terms.json` 覆盖度、扩展后的形似 Unicode/非 NFC 暗换、`operation: "preserve"` 误改拦截与跨 ID 标签互换检测。
* **复用方式**：面对新案例无需修改脚本，按 `SKILL.md` 顺序调用 `inspect_case.py` → `build_prompt_plan.py` → 选择 Route A/B/C → `visual_qc.py` → 写入 `labels_check.json`/`result.json` → `audit_output.py`。

## 好效果

我们在原原创自研线（v1 `#161659` 线上实测 `89.00` 分，v2 `#166853` 线上实测 `96.00` 分）基础上完成了 v3 问题排查、缺陷修复与本地全量回归测试（Windows Python 3.13.5 + Pillow 12.3.0 + NumPy 2.5.4 + fontTools + lxml）。**v3 尚未提交至线上 Harbor 评测，以下仅列出实际在本地运行并确认通过的验证结果**：

* **已实际验证的测试套件**：
  1. **`local_tests/run_local_tests.py`（端到端基础回归，全部通过）**：
     * `SIM_G04_R01`（定点修正 `MAPs` → `MMPs`）：变化面积 `0.12%`，`qc_status: "pass"`，`audit_passed: true`；
     * `SIM_G04_R02`（4 项 `terms.json` 转中文）：变化面积 `2.44%`，`qc_status: "pass"`，`audit_passed: true`；
     * `SIM_G04_R04`（双行长标题 + 删除 `Threshold > 0.85`）：变化面积 `1.62%`，`qc_status: "pass"`，`audit_passed: true`；
     * 3 项负向边界用例（缺失原图退化、未修改图片告警、缺失契约 `--strict` 拦截）全部通过。
  2. **`local_tests/test_v2_adversarial.py`（v2 红蓝对抗回归，7/7 通过）**：Unicode 形似字与 `fontTools` 缺字防线、`probe-boxes` + `png-boxes` 端到端双语排版（框外变化 `0` 像素）、渐变底图 `--blank-image` + `--lock-outside` 错位拒止与修复、两框互换与 `μ`/`µ` 审计、静态 SVG 安全校验与坐标防互换、`png-boxes` 负向边界、Harbor Preflight 与全脚本 `--help`。
  3. **`local_tests/test_v3_regressions.py`（v3 定向缺陷回归，7/7 通过）**：
     * `test_01`：验证纯中文含符号文本 `相位差Δφ=−15°与参考通道延迟测量比较` 折行零字符丢失；`2.0 × 10⁻³ M`、`3 mL min⁻¹`、`(2.0 ± 0.1) ms`、`p < 0.05`、`10 μm`、`Δφ = −15°` 不被拆断；`Stage 3 results` 不再误锁普通英文长词；右对齐无行尾空格偏移且相邻行间隙 `>= 2px`；
     * `test_02`：验证 `Δ`/`∆`、`Ω`/`Ω`、`Å`/`Å`、`·`/`⋅` 与非 NFC（含 NFD `e\u0301` 与单字等价符号 `Ω`/`Å`）检测，及 `audit_output --strict` 拦截 `Δ`/`∆`、`Ω`/`Ω`、`Å`/`Å`、`Bézier`/`Be\u0301zier`、`CO₂`/`CO2`；
     * `test_03`：验证「请不要转中文，保持英文」锁定为 `en`、`en-zh`/`zh-en` 顺序识别、`latin_font: Arial` 仅检非 CJK 零误报、以及 `resources.yaml` 内敏感键值 `<REDACTED>` 脱敏；
     * `test_04`：验证 300-DPI RGBA PNG 经 `png-boxes` 与 `lock-outside` 后保持 `RGBA` 模式、透明外边距及 `300 DPI` 元数据，透明区隐藏 RGB 噪音不触发误漂移，`--feather -1` 被拒，`visual_qc.py` 正确告警透明丢失与 DPI 骤降（300→72），且多行 OCR（`\n`）防互换生效；
     * `test_05`：验证 `width="800.0px" height="400.0px" viewBox="0 0 400 200"` 缩进 `<tspan>` SVG 按 `en-zh` 顺序准确缩放至用户坐标空间且 xml-only 核查说明如实标注跳过光栅对比；`cairosvg` 回退接口经 mock 单元测试验证按目标像素尺寸调用 `svg2png`；
     * `test_06`：验证递归嵌套与 JSON-Schema `output_contract`（含假值 `value: false`）检查、`operation: "preserve"` 篡改拦截，以及默认 Advisory `exit 0` / `--strict` `exit 1`；
     * `test_07`：验证 `SKILL.md` 行数在 `60–85` 行区间、全部 `.py` 通过 Python 3.10 AST 解析且 f-string 表达式无反斜杠、均含 `sys.dont_write_bytecode = True`、`submission/` 符合白名单且无 `__pycache__`/`.pyc`/软链接/凭据/第三方残留。
* **人工目视检查**：已通过高清图像读取检查本轮生成的双语成品 PNG（含透明外边距与 300-DPI RGBA 样例）、`qc_compare.png` 与 `qc_crops.png`，确认文字清晰、中英排版对齐、无截断重叠、无乱码、非目标像素零漂移。
* **尚未验证与已知限制**：
  * 本地 Windows 环境未安装 `Inkscape`、`rsvg-convert`、`resvg`、`cairosvg`、`fc-match` 与 `RapidOCR`，因此 SVG 真实光栅化与真实 OCR 引擎尚未在本地实跑（SVG 仅通过 `--allow-svg-only` 验证 XML 与排版，`cairosvg` 路径与多行 OCR 防互换通过 mock 单元测试验证逻辑）；上述真实渲染/OCR 工具链将在官方 Linux Harbor 容器中按可用性启用；
  * 当输入为复杂纹理底图且需生图模型大面积重绘（伴随全局几何偏移）时，仍受底层 `environment/resources.yaml` 生图模型文字渲染能力限制。
