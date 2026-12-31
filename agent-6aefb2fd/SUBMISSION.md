# Submission Overview — `sci-multistep-data-analysis` (`agent-6aefb2fd`)

## 好任务（Why This Task Matters）

科研数据分析是多步骤耦合链路：**契约核查 → 非破坏清洗与缺失/单位分流 → 假设校验统计与敏感性分析 → 出版级作图与视觉自检 → 报告回填与审计**。基础 Agent 在 Harbor `64 步 / 900 秒` 预算内常把 `NA`/`-999`/`<LOD` 归零、误删 `"None"`/`"NA"`/`"ND"` 组别、跳过正态/方差齐性与多重校正、手抄漂移或缺少可复跑脚本；而僵化 JSON DSL 则消耗步数并限制多表联查与派生特征。

## 好作品（Lean 3-Script Zero-DSL Architecture）

本版瘦身重构为 **3 个高内聚脚本（总包 ≤ 135 KB，`SKILL.md` ≤ 75 行）**，取消 JSON DSL，让 Agent 编写简洁可复跑的 `/app/output/run_analysis.py` 调用 `analysis_kit`：

1. **`scripts/inspect_case.py`**：解析 `/input/case.json`（支持 `list[str]`、JSON Schema、`required_fields`/`required_files` 等动态契约）、`task.md`、多编码表格与只读 SQLite（`mode=ro` + `PRAGMA query_only=ON`，输出 DDL、行数与 `typeof()` 异构告警），双输出 `/app/work/case_brief.json` 与精简 `/app/work/case_brief.md`。
2. **`scripts/analysis_kit.py`**：模块化分析库，覆盖只读加载与单语句 `SELECT`/`WITH` SQL（`load_table`/`query_sqlite_ro`）、非破坏清洗（`clean_table` 分流缺失/哨兵/`<LOD`/真 `0`、保护 `group_cols`/`id_cols`、拦截 `MIXED_UNITS_DETECTED`、输出主数据 + `no_outliers` 视图）、假设驱动统计与敏感性（`describe_vars`/`compare_groups`/`compare_paired`/`correlate_vars`/`fit_ols`/`contingency_test`/`one_sample_test`/`run_sensitivity`）、300 DPI Okabe-Ito 作图与视觉 QA（`plot_chart`/`check_figure_png`）及统一事实账本（`ProvenanceRecorder.save_facts`）。
3. **`scripts/audit_output.py`（Advisory exit 0）**：严格 RFC 8259 校验 `result.json`（`case_id`、动态 `output_contract`、零占位符与文件存在性），抽取 `report.md` 数值与 `analysis_facts.json` 对账回填率与漂移，并汇总 PNG 与混合单位告警。

**适用边界**：仅适用 CSV/TSV/Excel/JSON/JSONL/SQLite 科研表格分析；不适用于湿实验设计、先验样本量估算或编造领域参数。

## 好效果（Verified Local E2E Evidence）

- **架构瘦身**：较旧版 5 脚本多段 DSL（238.7 KB，`SKILL.md` 139 行）体积缩减超 43%，释放更多步数给核心统计与报告打磨。
- **本地 4 场景全链路实测（`local_tests/test_v3_lean_suite.py`，不冒充官方隐藏案例分）**：
  1. **脏 CSV 全流程**：含混合单位（`mg`/`ug`）、`ND`/`<0.05`、`-999`、真 `0`、保护组 `"None"`、异常值与精确重复；模拟生成 `/app/output/run_analysis.py` 跑通清洗/3 组检验/OLS/敏感性/双 300 DPI PNG/报告与 `result.json`，`audit_output.py` 实测 `backfill=22/22`、`n_high=0` 且检出 `MIXED_UNITS_DETECTED`，原文件 SHA-256 零改动。
  2. **异构 SQLite + 只读查询**：多表 SQLite 注入 `typeof()` 混排（`text` 混入 `real`），`inspect_case.py` 检出 `TYPEOF_MIXED`，`query_sqlite_ro()` 拦截 4 类写/多语句 SQL 并完成 CTE 联查（DB SHA-256 不变），跑通宽/长表 `compare_paired`（`n=19` 对一致）、`contingency_test`（Fisher 精确）、`correlate_vars` 与 `one_sample_test`。
  3. **极端边缘回归**：零方差组、`n=2` 小样本、精确共线 OLS、`NaN`/`Infinity` 防泄露及动态 `output_contract` 缺失字段/文件检出全通过，且 `audit_output.py` 始终返回 Advisory `exit 0`。
  4. **Preflight 与目视复核**：`submission/` 9 文件白名单、总包 ≤ 135 KB、`SKILL.md` ≤ 75 行、无 `__pycache__`/二进制/数据残留、Python 3.10+ AST 与 `sys.dont_write_bytecode = True` 全通过；实测 3 张 300 DPI PNG（分组对比图、散点 OLS 图、配对轨迹图）经自动 QA 与目视检查均无裁切或标签重叠。正式 3 案例分由 Harbor 平台统一产出。
