---
name: sci-data-viz
description: >-
  Ultra-light publication-grade scientific data visualization workflow using native pandas/numpy/scipy/matplotlib/sqlite3.
  Enforces denominator-weighted stratified rates (true n, Wilson CI), case-sensitive SI conversion & non-negative audit,
  bilingual horizontal single-column layout, Okabe-Ito redundant encoding, >=300 DPI PNG + TrueType PDF/SVG, zero fabricated
  significance, and non-blocking advisory audit.
---

# Scientific Data Visualization (`sci-data-viz`)

Write transparent, reproducible plotting code directly with native `pandas`/`numpy`/`scipy`/`matplotlib`/`sqlite3`—no private wrapper library. Scratch files go in `/app/work`; final deliverables go in `/app/output`.

## 3-Step Workflow
Set `SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"` (fallback to this `SKILL.md` dir), `mkdir -p /app/work /app/output`, and always run `python3 -B`.

1. **Inspect case, schema & fonts**
   `python3 -B "$SKILL_DIR/scripts/inspect_case.py" --input-dir /input --out /app/work/case_brief.json`
   Read `/input/task.md`, data dictionaries, and `/app/work/case_brief.md` (`case_id`, dynamic `output_contract`, units, `allow_negative`, SQLite `typeof` alerts, duplicates, `cjk_fonts_available`).
2. **Write & run native `/app/output/plot_figures.py`**
   Start with `sys.dont_write_bytecode = True`. Open SQLite read-only (`file:...?mode=ro`, `uri=True`, `PRAGMA query_only=ON`). Fix RNG seeds. Export:
   - `>=300 DPI PNG` + vector `PDF` & `SVG` (`pdf.fonttype=42`, `ps.fonttype=42`, `svg.fonttype="none"`)
   - `/app/output/<fig_id>_manifest.json` + standalone caption
   - `/app/output/result.json` (strict RFC 8259 JSON: exact `case_id`, all `output_contract` fields, `status`, `sources`, `change_records`, `uncertainty`, `figures`)
3. **Advisory audit & fix**
   `python3 -B "$SKILL_DIR/scripts/audit_output.py" --case /input/case.json --output-dir /app/output --out /app/work/audit_report.json`
   Fix every `HIGH` item and meaningful warning (mm/DPI, clipping, SVG bounds, Type 3 fonts, unbacked stars, leaked negatives, missing contract keys), then re-run plotting and audit.

## Expert Rules & Red Lines

### 1. Stratified Proportions / Rates (True `n`)
- With numerator/denominator count columns, compute each stratum as `rate_scale * SUM(num) / SUM(den)` + **95% Wilson CI** (`z=1.95996`).
- Pooled rate across strata MUST be `rate_scale * SUM(all num) / SUM(all den)` with **`true n = SUM(den)`**—**never** average stratum percentages or report row counts as `n`.
- Keep unpaired strata visible and tagged `[unpaired]`; report both all-strata and paired-only pooled rates (CMH test when paired 2x2 applies).

### 2. Explicit-Contract SI Unit Conversion & Non-Negative Audit
- Use exact **case-sensitive** dimensional conversion (`mg/L` = `μg/mL` = `ug/mL`, `g/L` = `1000 mg/L`, `mM` vs `M`, `MPa` vs `mPa`, `kPa` = `0.001 MPa`, `°C` vs `K`). Exclude incompatible/disallowed units explicitly—never guess.
- Exclude negatives **only** when `allow_negative=false`; **never clip negatives to `0`**.
- Distinguish **true `0`**, `<LOD`/`<LOQ`/`ND`/`BDL`/`BLQ`, sentinels (`-999`/`-9999`), nulls, `NaN`/`Inf`, and exact duplicates—**never zero-fill or mean-impute**. Reconcile `plotted + excluded == raw` with zero leakage.
- Unspecified source units: write `"unspecified in source"` in `uncertainty`—never fabricate.

### 3. Chart Selection & Anti-Patterns
- **Grouped distributions**: box/violin/point-interval + jittered raw points (no bare dynamite bars).
- **Correlation**: scatter + OLS/trend + 95% CI band (no unsorted line connections).
- **Categories**: ordered bar/dot plot, zero baseline for bars (no pie/donut).
- **Time series**: sorted chronological line + markers.
- **Dynamic range >100x (positive)**: log axis with explicit ticks/label. **>6 categories**: facets or top-k + `"Other"`.

### 4. Compact Bilingual Layout & Redundant Encoding
- Narrow single-column (e.g., `85×60 mm`) or long/bilingual labels: use **horizontal layout** (`barh`/horizontal point-interval) + <=2-line CJK/Latin wrap (CJK ~1.85x width). Set `figsize=(w_mm/25.4, h_mm/25.4)` with `constrained_layout=True` or `subplots_adjust`; avoid `bbox_inches="tight"` altering mm size.
- **Okabe-Ito** palette (`#0072B2`, `#D55E00`, `#009E73`, `#CC79A7`, `#E69F00`, `#56B4E9`, `#000000`); continuous `viridis`/`cividis`; diverging `RdBu_r`/`PuOr`. Forbid `jet`/`rainbow`/`hsv`.
- Always layer **filled/hollow markers** (`o`/`s`/`^`/`D`) + **distinct linestyles** (`-`,`--`,`-.`,`:`) for B&W/CVD safety.

### 5. Export, Fonts, Honesty & Manifest
- Set `pdf.fonttype=42`, `ps.fonttype=42`, `svg.fonttype="none"`, `dpi=300`+ (`pHYs` chunk). If `cjk_fonts_available` is empty, use crisp English/ASCII labels and log `cjk_font_fallback` in `uncertainty`—no `□□□` tofu.
- **Zero fabricated significance**: NEVER draw `*`/`**`/`***` or `p <` without a computed inferential p-value in `manifest.plotted_statistics` (`*<0.05`, `**<0.01`, `***<0.001`).
- **Standalone caption**: chart type, variables & units, `n`/`true n`, error-bar def (`SD`/`SEM`/`95% CI`/`95% Wilson CI`/`IQR`/`none`), exclusions, test.
- **Manifest keys**: `figure_id`, `script_path`, `source_files`, `sql_queries`, `chart_type`, `target_size_mm`, `palette`, `redundant_encoding`, `colormap`, `axes`, `error_bar_definition`, `sample_sizes`, `cleaning_rules` (`allow_negative,zero_filled,negative_clipped_to_zero,rows_valid_plottable,rows_excluded_total`), `plotted_statistics`, `caption`.
- **Hygiene**: strict JSON (no `NaN`/`Infinity`, no `TODO`/`TBD`), honest `status` (`ok`/`partial`), never mutate `/input`.
- **Reproducibility**: `plot_figures.py` must re-run standalone from `/input` cleanly.
