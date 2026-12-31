# `sci-data-viz` — 科研数据可视化 Skill（`challenge-9562cc8d`）

## 好任务

科研数据可视化是一条从原始数据表/SQLite 数据库到可投稿图件的严谨证据链：

- **高频痛点**：忽略数据字典、单位与 SQLite 表结构；将 `<LOD`/`ND`/`-999` 静默填 `0` 或把非法负值强截为 `0`；对分层比例/率误做各层百分比算术平均、把查询行数当样本量 `n`；在紧凑期刊单栏中硬塞中英长标签导致严重重叠，或使用彩虹色板且缺少形状/线型冗余编码；未核验坐标轴、物理尺寸或夹带未经检验的虚假显著性星号（`*`/`***`）。
- **核心价值**：在 Harbor 64 步 / 900 秒预算下，将“数据与契约探查 → 选型规划 → 发表级出图 → 独立回读质检 → 溯源清单交付”固化为轻量、确定性、非阻塞工具链，支持一键复跑与逐项审计。

## 好作品

`sci-data-viz` 由 **5 个职责正交的轻量脚本** + **2 份结构化规则/契约资源** 组成（`SKILL.md` 88 行，总包约 163 KB），全程非阻塞 Advisory、兼容 CSV/TSV/JSON/Excel 及只读 SQLite：

1. `scripts/inspect_case.py`：解析 `/input/case.json`（含动态 `output_contract`）、`task.md`、数据字典、表格与只读 SQLite 表，探测缺失/哨兵/`<LOD`、重复行、单位线索及系统可用 CJK 字体。
2. `scripts/plan_viz.py`：输出图表选型蓝图、拒绝反模式、分层分母加权路由提示、误差线与期刊栏宽建议。
3. `scripts/viz_kit.py`：可复用发表级 Matplotlib 工具库，支持：
   - **分层分母加权汇总（`compute_stratified_rates` / `plot_stratified_rates`）**：按层计算 `rate_scale * SUM(numerator) / SUM(denominator)` 及 95% Wilson CI、跨层分母加权 pooled 真值、真实 `n = SUM(denominator)` 与未配对分层标记；
   - **显式契约 SI 单位换算与非负域审计（`audit_and_normalize_dataframe`）**：按契约执行大小写敏感量纲换算，排除不兼容单位与非法负值（绝不截断为 `0`），严格区分真 `0`/`<LOD`/`-999`/`Inf`/重复；
   - **紧凑单栏双语自动横向布局与冗余编码**：针对如 `85×60 mm` 单栏长标签自动切换横向布局与 CJK/Latin 2 行折行，叠加 Okabe-Ito 配色 + 形状/空实心 + 实/虚/点划线冗余编码；
   - 原子化导出 `≥300 DPI PNG` + TrueType `PDF`/`SVG` + `*_manifest.json` 与独立图注。
4. `scripts/inspect_figure.py`：独立回读验证导出图件的物理毫米尺寸、`pHYs` DPI、外框裁切、留白、灰度/色盲区分度、PDF Type 3 / SVG 越界，以及**虚假显著性星号防线**和排除行泄漏检测。
5. `scripts/audit_output.py`：非阻塞审计 `result.json`（`case_id`、动态 `output_contract`、溯源信封与交付物路径存在性）。

## 好效果

> 注：官方隐藏案例评测由 Harbor 平台统一执行，本节仅报告本地端到端实测结果，不虚构任何平台分数。

本地运行 `python -B local_tests/run_v2_tests.py` 全部 **5/5 场景通过**：
1. **Test A（SQLite 分层事件/分母加权率）**：精确算得分母加权 pooled 率 `34.0625%`（区分于错误的未加权算术平均 `51.5%`）、真实 `n=600`，准确标记单臂未配对分层 `Center D (Single-Arm)`；`inspect_figure.py` 返回 `pass`（`0` error / `0` warning）。
2. **Test B（显式 SI 单位换算 + 非负域 + `<LOD` 审计）**：准确换算 `mg/L`/`μg/mL`，保留 1 条真 `0`，清晰分流排除 10 条异常/不兼容单位/非法负值/重复行，`inspect_figure.py` 返回 `pass`（`0` error / `0` warning）。
3. **Test C（`85×60 mm` 紧凑单栏中英双语长标签）**：自动切换横向布局与双语 2 行折行，导出 `1003×708 px`（`84.92×59.94 mm @ 300 DPI`）PNG + PDF + SVG，`inspect_figure.py` 零发现项。
4. **Test D（虚假显著性星号与排除行泄漏反测）**：精准捕获全部 4 类缺陷（`fabricated_or_unbacked_significance`、`excluded_rows_leaked_into_plot`、`excluded_rows_unaccounted`、`negative_value_leaked_despite_nonnegative_contract`）。
5. **Test E（Preflight 与目视核验）**：12 个纯文本白名单文件、总包 `≤ 165 KB`、零 `__pycache__`；3 张实测 300 DPI PNG 均已通过图像目视复核，确认无文字截断、无重叠、无中文/下标方框乱码。
