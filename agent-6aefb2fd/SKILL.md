---
name: sci-multistep-data-analysis
description: >
  Ultralight multistep scientific data analysis for CSV/TSV/JSON/Excel and read-only SQLite DBs:
  schema/anomaly profiling, native pandas/scipy/statsmodels/matplotlib/sqlite3 reproducible script
  authoring, and non-blocking contract/backfill/PNG audit.
---

# Scientific Multistep Data Analysis (`sci-multistep-data-analysis`)

Zero private wrapper library: write concise, standalone Python with preinstalled `pandas`, `numpy`, `scipy`, `statsmodels`, `matplotlib`, and `sqlite3` (64 requests / 900s budget).

```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
[ -d "$SKILL_DIR/scripts" ] || SKILL_DIR="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" 2>/dev/null && pwd)"
mkdir -p /app/work /app/output/figures
```

## 3-Step Workflow

### 1. Profile Case, Data & SQLite (Read-Only)
```bash
python3 -B "$SKILL_DIR/scripts/inspect_case.py" --input-dir /input --out /app/work/case_brief.json
```
Read `/input/task.md` and `/app/work/case_brief.md` in full for `case_id`, dynamic `output_contract` fields/files, encodings, `<LOD>`/sentinels, mixed units, duplicates, IQR outliers, SQLite DDL / `typeof()`, and `has_cjk`.

### 2. Write & Run Standalone `/app/output/run_analysis.py`
Use native `pandas`/`numpy`/`scipy`/`statsmodels`/`matplotlib`/`sqlite3` (`sys.dont_write_bytecode = True`, fixed seed, zero `$SKILL_DIR` imports). Produce:
- `/app/work/facts.json` (all cited numbers, `allow_nan=False`),
- `/app/output/cleaned_data.csv` (with QC flags; never modify `/input/`),
- `/app/output/figures/*.png` (`dpi=300`),
- `/app/output/report.md` (every stat formatted straight from `facts.json` via f-strings),
- `/app/output/result.json` (strict RFC 8259 JSON: exact `case_id`, all top-level/nested `output_contract` fields, `status`, `sources`, `uncertainty`, `change_records`).
Save a complete honest first version **before step 40**, then refine.

### 3. Advisory Audit (`exit 0`) — Fix `HIGH` Only
```bash
python3 -B "$SKILL_DIR/scripts/audit_output.py" \
  --case /input/case.json --output-dir /app/output --facts /app/work/facts.json \
  --case-brief /app/work/case_brief.json --out /app/work/audit_report.json
```
Fix all `HIGH` items (`case_id`, missing/nested contract fields or files, `NaN`/`Infinity`, placeholders, 0-byte/corrupt PNG, changed source SHA-256). Review `MEDIUM` advisories (back-fill <80%, drift, DPI <300, 2px clipping).

## Expert Redlines

- **Read-Only & SQLite**: Never alter `/input/`. Open SQLite via `file:{quote(p.resolve().as_posix(), safe='/:')}?mode=ro` (`uri=True`) + `PRAGMA query_only=ON`; single `SELECT`/`WITH` only. Check `typeof(col)` mixed types before casting. Record exact SQL and source SHA-256.
- **Cleaning**: Use `keep_default_na=False, na_values=[""]` to protect literal `"None"`/`"NA"`/`"ND"` in ID/group columns. Separate true `0` vs missing/sentinels (`-999`, `NA`, blank) vs `<LOD`/`ND`/`BDL` vs non-numeric vs mixed units (`mg` vs `ug` — never blend blindly; keep `<col>__unit`). Handle Unicode minus & EU commas vs thousands. Separate exact duplicates from PK conflicts. Flag IQR/MAD outliers only and run sensitivity (with vs without outliers/dups) — never silently drop rows or mean-impute.
- **Statistics**: Check `n`, zero variance, Shapiro-Wilk (note `n>300` + skew/kurt), and Levene (`center="median"`) before routing parametric (Welch `t` / Welch ANOVA + Games-Howell) vs non-parametric (Mann-Whitney U / Kruskal-Wallis + Dunn) or paired / contingency (Fisher if expected `<5`). **No bare p-values**: pair effect size (Hedges' `g`, Cliff's `δ`, `ω²`, `ε²`, `r`/`ρ`, Cramér's `V`, OR) + 95% CI + physical units. Apply Holm or BH-FDR stating family `m`. OLS: coef, SE, 95% CI, `R²`, Adj `R²`, VIF, condition number, Cook's `D`, residual checks. Distinguish statistical vs practical significance; correlation ≠ causation.
- **Visuals**: No `jet`/`rainbow` or bare bar charts hiding distribution. Use `Okabe-Ito` + marker/linestyle redundancy, `dpi=300, bbox_inches="tight", pad_inches=0.12`, axis units, `n=`, error-bar label (`SD`/`SEM`/`95% CI`), raw points/box/violin overlay. Heatmaps: diverging cmap centered at `0`, `aspect="equal"`. Check `has_cjk`: if `NONE`, use English labels and explain to prevent tofu.
- **Back-Fill & Honesty**: Format `report.md` stats straight from `facts.json` (`allow_nan=False`). No `NaN`/`Infinity`, `TODO`/`TBD`, partial-escape flags, or fabricated values. Degrade honestly on empty tables, `n<3`, zero variance, missing cols, collinear OLS, or failed SQL and log limits in `result.json["uncertainty"]`.

## Scope & Hygiene
- Applicable: tabular (CSV/TSV/JSON/JSONL/Excel) & read-only SQLite scientific data analysis.
- Out of scope: fabricating raw data, prospective wet-lab designs, or unparameterized power calculations.
- Run Python with `python3 -B` and `sys.dont_write_bytecode = True`; keep stdout concise.
- Verify `/app/output/run_analysis.py` reruns standalone with fixed seed and deterministic sorting.
- Final check: `audit_output.py` exits `0` with `n_high == 0`, required files non-empty, PNGs visually clean.
