---
name: sci-data-viz
description: >
  Publication-grade scientific data visualization and provenance toolkit for CSV/TSV/JSON/SQLite
  datasets. Delivers >=300 DPI PNG + vector PDF/SVG figures with denominator-weighted stratified
  rates (true n & Wilson CI), explicit-contract SI unit conversion & non-negative domain audit,
  compact bilingual auto-horizontal layout with B&W redundant encoding, and independent readback QA.
---

# Scientific Data Visualization (`sci-data-viz`)

Turn tabular or SQLite scientific data into **reproducible, journal-ready figures** within the `64`-request / `900s` budget.

## Core Principles
1. **Contract & Data First**: Read `/input/case.json`, `/input/task.md`, dictionaries, and actual tables/SQLite DBs before plotting. Distinguish true `0`, `<LOD`/`ND`/`BDL`/`BLQ`, native nulls, `NaN`/`Inf`, sentinels (`-999`), and exact duplicates—never zero-fill missing/`<LOD` values.
2. **True `n` & Denominator-Weighted Rates**: For stratified proportions/rates, compute `rate_scale * SUM(numerator) / SUM(denominator)` with 95% Wilson CI and `true n = SUM(denominator)`. Never average stratum percentages unweighted or report row counts as `n`; flag unpaired strata.
3. **Explicit SI Units & Domain Rules**: Normalize units via exact case-sensitive SI conversion (`mg/L`, `ug/mL`, `g/L`, `mM`, `MPa`, `°C`/`K`, etc.). Exclude incompatible/disallowed units without guessing; exclude negatives only when `allow_negative=False` is declared (never clip to `0`).
4. **Accessible Layout & Independent Readback**: Auto-switch long/bilingual single-column labels (`85×60 mm`) to horizontal layout with 2-line wrap and Okabe-Ito + filled/hollow markers + distinct linestyles. Export `>=300 DPI` PNG + TrueType PDF/SVG (`pdf.fonttype=42`, `svg.fonttype='none'`) and audit via `inspect_figure.py`.

## Paths & Execution
```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
[ -d "$SKILL_DIR/scripts" ] || SKILL_DIR="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" 2>/dev/null && pwd)"
mkdir -p /app/work /app/output
```
Keep scratch files in `/app/work`; save final `.png`/`.pdf`/`.svg`, standalone plotting `.py`, `*_manifest.json`, and `/app/output/result.json` in `/app/output`. Run Python with `python3 -B`.

## 5-Step Workflow

### 1. Inspect Case, Tables & Fonts (`inspect_case.py`)
```bash
python3 -B "$SKILL_DIR/scripts/inspect_case.py" --case /input/case.json --task /input/task.md --input-dir /input --out /app/work/case_profile.json
```
Check `case_id`, `output_contract_keys`, `data_contract`, SQLite/tabular schemas, dirty columns, `cjk_required`, and `cjk_fonts_available`.

### 2. Plan Chart, Statistics & Journal Geometry (`plan_viz.py`)
```bash
python3 -B "$SKILL_DIR/scripts/plan_viz.py" --profile /app/work/case_profile.json --goal auto --journal nature_double --out /app/work/viz_plan.json
```
Pass `--table`, `--x`, `--y`, `--group`, `--strata`, `--numerator`, `--denominator`, `--rate-scale 100`, `--pooled-mode auto|on|off`, or `--journal` (`nature_single`, `nature_1_5`, `nature_double`, `acs_single`, `acs_double`, `ieee_single`, `report_wide`).

### 3. Generate Figures & Manifests (`viz_kit.py`)
Write and run `/app/output/plot_figures.py` using `viz_kit`:
```python
import sys; sys.dont_write_bytecode = True
sys.path.insert(0, "/skills/weekly-skill/scripts")
import matplotlib.pyplot as plt, viz_kit

style = viz_kit.configure_publication_style(preset="nature_single", cjk=False, width_mm=85, height_mm=60)
df_raw, src = viz_kit.load_dataset("/input/data.sqlite", sqlite_table="measurements")
df_clean, audit = viz_kit.audit_and_normalize_dataframe(
    df_raw, value_col="conc", unit_col="unit", canonical_unit="mg/L",
    allowed_units=["mg/L", "ug/mL", "μg/mL", "g/L"], allow_negative=False, duplicate_policy="drop_exact",
)
fig, ax = plt.subplots(figsize=style["figsize"], constrained_layout=True)
# Choose matching helper: plot_stratified_rates(...) / plot_point_interval_comparison(...) / plot_grouped_distribution(...) / plot_scatter_regression(...)
stats = viz_kit.plot_grouped_distribution(ax, df_clean, group_col="group", value_col="conc", ylabel="Concentration (mg/L)", orientation="auto")
manifest = {
    "figure_id": "fig1", "title": "Concentration across groups", "script_path": "/app/output/plot_figures.py",
    "source_files": [src["source_path"]], "sql_queries": [src["sql_query"]] if "sql_query" in src else [],
    "chart_type": "box_plus_strip", "journal_preset": "nature_single", "target_size_mm": {"width_mm": 85.0, "height_mm": 60.0},
    "palette": viz_kit.get_palette("okabe_ito", 3), "redundant_encoding": "filled_hollow_markers + linestyles",
    "axes": [{"panel": "a", "x_label": "Group", "x_unit": "categorical", "x_scale": "linear", "y_label": "Concentration", "y_unit": "mg/L", "y_scale": "linear"}],
    "error_bar_definition": "Mean ± 95% CI (box = median/IQR)",
    "sample_sizes": {"total_raw": audit["rows_raw"], "total_plotted": stats["total_plotted"], "excluded": audit["rows_excluded_total"], "by_group": {k: v["n"] for k, v in stats["by_group"].items()}},
    "plotted_statistics": {"grouped": stats}, "cleaning_rules": [audit],
}
manifest["caption"] = viz_kit.generate_caption_draft(manifest)
viz_kit.save_publication_figure(fig, "/app/output/fig1", manifest=manifest, dpi=300, formats=("png", "pdf", "svg"), exact_canvas=True)
```

### 4. Independent Readback & Honesty Audit (`inspect_figure.py`)
```bash
python3 -B "$SKILL_DIR/scripts/inspect_figure.py" --image /app/output/fig1.png --vector /app/output/fig1.pdf --vector /app/output/fig1.svg --manifest /app/output/fig1_manifest.json --preset nature_single --out /app/work/fig1_inspection.json
```
Verifies PNG `width_mm×height_mm` & `pHYs` DPI, edge clipping, whitespace, grayscale/CVD separation, PDF Type 3 & SVG/PDF text bounds, excluded-row zero-leakage, and blocks unbacked `*`/`**`/`***`/`p <` claims. Apply one targeted fix if any error/warning appears.

### 5. Write `/app/output/result.json` & Audit (`audit_output.py`)
Populate exact `case_id`, all `output_contract` fields, `status`, `sources`, `change_records`, `uncertainty`, and `figures` (paths + standalone captions), then run:
```bash
python3 -B "$SKILL_DIR/scripts/audit_output.py" --result /app/output/result.json --case /input/case.json --output-dir /app/output --out /app/work/audit_report.json
```

## Guardrails & Edge Cases
- **Never fabricate significance**: Only draw `*`/`**`/`***` or `p < ...` when backed by a computed inferential p-value in `manifest.plotted_statistics`.
- **Preserve true zero & legal negatives**: Keep numeric `0` explicitly (`true_zero_count`); retain negative values unless `allow_negative=False` is declared.
- **Unpaired strata**: Keep unpaired strata visible and tagged `[unpaired]`; report both all-strata and paired-strata-only pooled summaries.
- **Unspecified units or missing CJK fonts**: Never invent units (label `"unspecified in source"` in `uncertainty`). If `cjk_fonts_available` is empty, use clean ASCII/English axis labels and record `cjk_font_fallback` so figures never render `□□□`.
