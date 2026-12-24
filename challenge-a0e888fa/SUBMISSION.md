# `challenge-a0e888fa` 提交说明：科研数据清洗与处理（v4）

## 好任务
科研汇总表与实验表清洗常见四大高危陷阱：UTF-16 LE/BE（含/无 BOM）、GB18030、CP1252 混杂及解码后残留 NUL/`U+FFFD`/控制符/乱码；字面 `0`/`0.00`、`unit_column`、领域词（`Na`/`None`）与 `<LOD`/`ND`/`-999`/Excel 错误码混同或盲换未知单位；去重依赖行序或丢失冲突主键；`mean ± SD` 与区间温标仿射换算误给误差项加偏移量。本任务要求零统计插补、只读快照、精确 `Decimal` 计算及 100% 表-报告一致。

## 好作品
v4 精简为 **3 个 Python 3.10+ 确定性脚本**（支持 DSL 与 `import clean_engine` 混合扩展，适配 64 步 / 900 秒沙箱）：
* [inspect_inputs.py](./scripts/inspect_inputs.py)：`/input/` 只读 SHA-256 快照、UTF-16（含/无 BOM）/UTF-8-BOM/GB18030/CP1252 解码与解码后健康审计、平铺/嵌套 `output_contract` 解析、Excel 多表与 `Na`/`None`/`-999` 预警，输出 `case_brief.md` 与 `case_profile.json`。
* [clean_engine.py](./scripts/clean_engine.py)：CLI + 库。拦截统计插补与零值哨兵；保留 `0`/`0.00`、自动保护 `unit_column`/主键并支持 `exclude_columns`；语义分类 `<LOD`/`>ULOQ`/`ND`/`-999`/Excel 错误；未知单位原样留痕；`Decimal` 精确换算标量/删失/`mean ± SD`（误差项仅乘比例）/区间及大小写量纲（`MPa`/`mPa`、`mM`/`mm`、`mg/L ↔ μg/mL`）并同步 `unit_column`；顺序无关稳定去重并记录 `duplicate_conflicts`。
* [verify_and_emit.py](./scripts/verify_and_emit.py)（严格 Advisory，恒 `exit 0`）：UTF-8 `csv.reader` 逐行直读最终 CSV 独立复算指标与 SHA-256，产出 `data_quality_report.md`、`reproducibility_log.md`、`audit_report.json`、`contract_audit.json` 与自动映射 `output_contract` 的 `result.json`（支持 `--tag`/`--extra-tag` 与 `--cleaned-csv`）。
* 规范与示例：[SKILL.md](./SKILL.md)、[cleaning_rules_schema.json](./resources/cleaning_rules_schema.json)、[minimal_example.md](./examples/minimal_example.md)。
* **边界**：CSV/TSV/JSON 仅需 Python 3.10+ 标准库；`.xlsx`/`.xlsm` 需 `openpyxl`（不支持 `.xls`）；摩尔质量跨量纲换算需显式 `factor`；不做统计建模或缺失值插补。

## 好效果
提交包外实跑 `python -B local_tests/test_v4_targeted_suite.py`，**6/6 组实测全过**：
1. UTF-16 LE/BE（含/无 BOM）+ 注入控制符/NUL/`U+FFFD`/非法代理对/mojibake 与 UTF-8 误判防护；
2. `0`/`0.00` 保留、`unit_column`/`Na`/`None` 保护、`<LOD`/`ND`/`-999`/`#DIV/0!` 分类、未知单位不盲换全链路留痕及禁止插补拦截；
3. 5 次随机打乱输入行序验证去重行集、胜出记录、`sort_output` CSV SHA-256 与 `duplicate_conflicts` 100% 一致；
4. `Decimal` 校验 `25.0 ± 1.5 °C → K/°F`（含反向无漂移）、`20–30 °C → K/°F`、`mg/L ↔ μg/mL`、`MPa` vs `mPa`、`mM` vs `mm`；
5. 多表 `--tag`/`--extra-tag`、`import clean_engine` + `--cleaned-csv`、嵌套 `output_contract`、表-报告 100% 一致及缺文件/坏 JSON 恒 `exit 0`；
6. Preflight：白名单、总包 ≤ 115 KB、`SKILL.md` 52–60 行、Python 3.10 AST 全过、`dont_write_bytecode`、零 `__pycache__`、零旧脚本残留及 `minimal_example.md` 原文实跑全过。
