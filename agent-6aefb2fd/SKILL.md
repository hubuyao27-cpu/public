---
name: sci-multistep-data-analysis
description: >
  End-to-end multistep scientific data analysis for CSV/TSV/Excel/JSON tables and read-only SQLite
  DBs: automated case/schema profiling, zero-DSL Python analysis library (auditable cleaning,
  assumption-checked stats, sensitivity checks, 300-DPI Okabe-Ito charts with visual QA, unified
  facts ledger), and non-blocking report/contract reconciliation.
---

# Multistep Scientific Data Analysis (`sci-multistep-data-analysis`)

Deliver auditable, reproducible analysis (cleaned tables, stats, figures, `report.md`, `result.json`, `/app/output/run_analysis.py`) within Harbor's `64`-request / `900s` budget.

## Core Rules
1. **Read Real Inputs First**: Inspect `/input/case.json`, `/input/task.md`, data dictionaries, and raw files/DBs before assuming column names, units, or semantics.
2. **Never Distort Raw Data**: Never edit `/input/`. Separate missing/sentinels (`-999`, `NA`), `<LOD` (`<0.05`, `ND`), and true `0`. Pass `group_cols`/`id_cols` to preserve literal `"None"`/`"NA"`/`"ND"`; never mix `MIXED_UNITS_DETECTED` columns or drop valid replicates (`dedup_keep="flag_only"` default).
3. **Assumptions + Effect Sizes**: Check normality (Shapiro-Wilk / D'Agostino-Pearson) and variance homogeneity (Brown-Forsythe Levene); pair every p-value with effect sizes, 95% CIs, Holm/BH-FDR multiplicity adjustment, and physical units (see `resources/statistical_routing_matrix.json`).
4. **Honest Early Delivery**: Save early deliverables before step 45. Never fabricate numbers or leave `TODO`/`TBD`/placeholders; report zero-variance, `n < 3`, missing columns, or schema gaps in `result.json["uncertainty"]`.

## 3-Step Workflow

```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
[ -d "$SKILL_DIR/scripts" ] || SKILL_DIR="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" 2>/dev/null && pwd)"
mkdir -p /app/work /app/output/figures
```

### Step 1: Inspect Case Contract, Files & SQLite Schemas
```bash
python3 -B "$SKILL_DIR/scripts/inspect_case.py" \
  --case /input/case.json --task /input/task.md --input-dir /input --out /app/work/case_brief.json
```
Read `/app/work/case_brief.md` and `/input/task.md` for exact `case_id`, dynamic `output_contract` fields/files, encodings, mixed units, duplicates, and SQLite DDL / `typeof()` alerts.

### Step 2: Run Reproducible `/app/output/run_analysis.py` via `analysis_kit`
Write ONE task-tailored script `/app/output/run_analysis.py` importing `analysis_kit` (add custom SQL joins, derived features, cohort splits, or custom Matplotlib plots freely):
```python
import sys
sys.dont_write_bytecode = True
sys.path.insert(0, "/skills/weekly-skill/scripts")  # or f"{SKILL_DIR}/scripts"
import analysis_kit as ak

rec = ak.ProvenanceRecorder(seed=42)
df = ak.load_table("/input/raw.csv", rec=rec)  # or ak.query_sqlite_ro(db, "SELECT ...", rec=rec)
cleaned, no_out, ca = ak.clean_table(
    df, group_cols=["group"], id_cols=["id"], dedup_keep="flag_only",
    out_csv="/app/output/cleaned_data.csv", rec=rec,
)
desc = ak.describe_vars(cleaned, ["y"], group="group", units={"y": "MPa"}, rec=rec)
grp = ak.compare_groups(cleaned, target="y", group="group", units={"y": "MPa"}, rec=rec)
sens = ak.run_sensitivity(ak.compare_groups, {"no_outliers": no_out}, primary_result=grp, target="y", group="group", rec=rec)
ols = ak.fit_ols(cleaned, target="y", features=["x1", "x2"], rec=rec)
ak.plot_chart(cleaned, "group", "/app/output/figures/fig1_group.png", x="group", y="y", ylabel="y (MPa)", rec=rec)
rec.save_facts("/app/work/analysis_facts.json")
```
Also available: `compare_paired` (wide `col_a, col_b` or long `target, group, id_col, level_a, level_b`), `correlate_vars`, `contingency_test`, `one_sample_test`, `plot_chart` (`group`, `box`, `scatter`, `corr`, `hist`, `paired`), `check_figure_png(png_path, fig=fig, rec=rec)`. Run with `python3 -B /app/output/run_analysis.py`.

### Step 3: Write `report.md` & `result.json`, Then Run Advisory Audit
1. Write `/app/output/report.md` citing exact numbers from `/app/work/analysis_facts.json` (provenance/SHA-256/SQL/versions/seed, cleaning table, p-values + effect sizes + 95% CIs + units, assumptions/sensitivity, limitations).
2. Write `/app/output/result.json` (strict RFC 8259 JSON—no `NaN`/`Infinity`) with exact `case_id`, **100% of `output_contract` fields/files**, plus `status`, `sources`, `uncertainty`, and `change_records`.
3. Run the non-blocking advisory auditor (always exits `0`):
```bash
python3 -B "$SKILL_DIR/scripts/audit_output.py" \
  --case-brief /app/work/case_brief.json --output-dir /app/output --work-dir /app/work --out /app/work/output_audit.json
```
Fix all `HIGH` advisories (missing contract fields/files, `case_id` mismatch, invalid JSON, placeholders, zero-byte files) and review `MEDIUM` advisories (numeric back-fill/drift, visual clipping/overlaps, `MIXED_UNITS_DETECTED`).

## Edge-Case & Scope Guardrails
- **Degenerate inputs (`n < 3`, zero variance, empty tables, missing cols)**: `analysis_kit` returns structured `status` + `limitations` instead of crashing; disclose in `uncertainty`.
- **SQLite read-only enforcement**: `query_sqlite_ro` enforces `?mode=ro` + `PRAGMA query_only=ON` and single `SELECT`/`WITH` statements only; verify schema from `case_brief.md`.
- **Scope**: Tabular/SQLite scientific analysis only; never fabricate domain metadata, prospective wet-lab designs, or a priori sample sizes.
