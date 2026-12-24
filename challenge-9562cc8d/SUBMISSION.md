# `sci-data-viz` — 超轻透明科研数据可视化 Skill

## 好任务
科研绘图常见致命问题：`<LOD`/`-999` 填 `0` 或截断负值；分层率误做算术平均并把行数当 `n`；`85×60 mm` 单栏中英长标签重叠或用彩虹色板；无检验支撑的虚假显著性星号（`*`/`***`/`p <`）。

## 好作品
重构为**超轻透明范式**（`SKILL.md` 60 行、2 个零封装透明脚本、总包 ≤ 35 KB），Agent 直接用原生 `pandas`/`numpy`/`scipy`/`matplotlib`/`sqlite3` 写出可复跑 `/app/output/plot_figures.py`：
1. `scripts/inspect_case.py`：递归解析 `case.json` 动态 `output_contract` 与数据契约，只读探查 SQLite（`mode=ro`, `PRAGMA query_only=ON`, DDL, `typeof` 混排告警）与 CSV/TSV/JSON/XLSX，识别分子/分母候选列、缺失/`<LOD`/真 `0`/负值/单位线索及 CJK 字体，输出 `case_brief.json` + `.md`。
2. `scripts/audit_output.py`（严格 Advisory，恒 `exit 0`）：审计 `result.json`（RFC 8259、`case_id`、动态 `output_contract`、零占位符、文件非空），独立检测 PNG（mm/`pHYs` DPI/2px 裁切/留白/彩虹色启发式）、PDF（Type 3/越界）、SVG（越界/缺失字形）、虚假星号与负值/排除行泄漏。

## 好效果
> 官方隐藏案例由 Harbor 统一评测，以下仅为本地端到端实测结果，不虚构平台分数。

- **场景 A**：SQLite 分层分母加权率 + 95% Wilson CI + `[unpaired]`，审计 `pass`（0 HIGH / 0 WARN）。
- **场景 B**：`85×60 mm` 中英双语横向 + SI 换算 + 非负域审计 + Okabe-Ito 冗余编码，审计 `pass`（0 HIGH / 0 WARN）。
- **场景 C**：负例注入（`***`、72 DPI、裁切、SVG 越界、Type 3、`NaN`、`TODO`）全部检出且恒 `exit 0`。
- **目检**：已复核实测 300 DPI PNG，无截断、重叠或乱码。
