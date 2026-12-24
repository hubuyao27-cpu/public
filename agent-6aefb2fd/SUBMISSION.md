# Submission — `sci-multistep-data-analysis` (`agent-6aefb2fd`)

## 好任务
科研数据分析需串通“契约核查→非破坏清洗→假设校验统计与敏感性分析→作图→数字回填与复核”。基础 Agent 常将 `-999`/`<LOD` 归零、误删 `"None"` 组、跳过假设检验与多重校正、手抄漂移或缺少可复跑脚本。

## 好作品（v4 超轻透明范式）
砍掉此前 233 KB / 133 KB 中造成 API 摩擦的 84 KB 封装库，重构为 **≤ 35 KB 超轻透明结构**：
1. **`SKILL.md`（57 行）**：3 步主干 + 只读 SQLite、清洗分流、假设路由与效应量、Okabe-Ito 300 DPI 作图、数字回填与诚实边界。
2. **`scripts/inspect_case.py`（11.4 KiB）**：只读探查 `case.json`（含嵌套契约）、`task.md`、多编码 CSV/TSV/JSON/Excel（缺失/`<LOD`/混排单位/重复/IQR 异常）及 SQLite（`mode=ro`、`query_only=ON`、DDL 与 `typeof()` 混排），输出 `case_brief.json`/`.md`（含 CJK 字体状态）。
3. **`scripts/audit_output.py`（12.0 KiB，Advisory 恒 `exit 0`）**：严格 RFC 8259 校验 `result.json`（`case_id`、嵌套契约、占位符、文件存在性），核对 `report.md` 与 `facts.json` 回填率/漂移，查 PNG 可读性/DPI/空白/2px 裁切及源 SHA-256。

分析出图直接用原生 `pandas`/`numpy`/`scipy`/`statsmodels`/`matplotlib`/`sqlite3`，产出独立 `/app/output/run_analysis.py`。

## 好效果（本地实测，非官方隐藏分）
`python -B local_tests/test_v4_ultralight_suite.py` 全通：
- **S1 脏 CSV 全链**：混合单位/`ND`/`<0.05`/`-999`/真 `0`/保护组 `"None"`/异常/重复/EU 小数/GB18030 TSV；独立原生脚本 `high=0`、回填 **41/41 (100%)**、双 300 DPI PNG 与 SHA-256 通过。
- **S2 异构 SQLite**：检出 `typeof()` 混排与空/坏/0 表库，原生只读拦截写操作完成 CTE 配对分析，`high=0`、回填 **100%**、SHA-256 未变。
- **S3 缺陷回归**：`NaN`、`case_id` 不符、缺嵌套字段、`TODO`、低 DPI/空白/裁切/坏 PNG、漂移、篡改 SHA-256 全检出，无误报，恒 `exit 0`。
- **S4 卫生 Preflight**：7 个白名单文本文件、双脚本 23,916 B（≤25,600 B）、总包 ≤35,840 B、`SKILL.md` 57 行、零 `__pycache__`/`.pyc`、Py3.10+ AST 与 `dont_write_bytecode` 全通；3 张 300 DPI PNG 目视无裁切重叠。官方 3 案例分由 Harbor 产出。
