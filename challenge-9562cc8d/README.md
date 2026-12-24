# `sci-data-viz` — Publication-Grade Scientific Data Visualization Skill (v2)

A lightweight, deterministic, 5-script skill for turning tabular (`CSV`, `TSV`, `JSON`, `Excel`, `Parquet`) and `SQLite` scientific datasets into verifiable, journal-ready figures (`PNG >= 300 DPI` + vector `PDF`/`SVG`), standalone figure captions, data-to-visual manifests, and reproducible plotting scripts.

## Repository Layout

| Path | Role |
| :--- | :--- |
| `SKILL.md` | Concise agent execution contract and 5-step workflow |
| `SUBMISSION.md` | Challenge summary (好任务 / 好作品 / 好效果) |
| `GITHUB_URL.txt` | Public GitHub repository link |
| `resources/viz_rules.json` | Chart selection matrix (incl. `stratified_rate`), anti-patterns, journal presets, Okabe-Ito palettes, CJK font fallback list |
| `resources/output_contract.json` | Reference envelope schema for `result.json` and `*_manifest.json` |
| `examples/minimal_example.md` | Self-contained minimal walkthrough with embedded sample data and clearly marked illustrative output |
| `scripts/inspect_case.py` | Step 1: Profiles `case.json` (incl. `data_contract`), `task.md`, CSV/TSV/JSON/SQLite tables, sentinels, duplicates, units, and installed fonts |
| `scripts/plan_viz.py` | Step 2: Routes chart selection (incl. `--numerator`/`--denominator`/`--strata`/`--rate-scale`/`--pooled-mode`), orientation advice, anti-patterns, and journal export geometry |
| `scripts/viz_kit.py` | Step 3: Reusable Matplotlib library — denominator-weighted stratified rates (`compute_stratified_rates` / `plot_stratified_rates`), explicit-contract case-sensitive SI unit conversion & non-negative audit (`audit_and_normalize_dataframe`), compact bilingual auto-horizontal layout (`plot_point_interval_comparison` + `wrap_bilingual_label`), B&W redundant encoding, and atomic PNG+PDF+SVG+manifest export |
| `scripts/inspect_figure.py` | Step 4: Non-blocking readback auditor — PNG physical `width_mm×height_mm` & raw `pHYs` DPI chunk, edge clipping, whitespace, grayscale/CVD separation, PDF Type 3 & SVG/PDF text bounds, element provenance, spurious `*`/`p <` significance defense, and excluded-row zero-leakage verification |
| `scripts/audit_output.py` | Step 5: Non-blocking deliverable & `output_contract` completeness checker |

## Core v2 Capabilities

1. **Stratified Proportions / Rates (`true n` & Denominator-Weighted Pooling)**:
   - Computes per-stratum `rate_scale * SUM(numerator) / SUM(denominator)` with 95% Wilson CI, denominator-weighted pooled rates (never unweighted average of stratum percentages), `true n = SUM(denominator)` (never row count), automatic unpaired-stratum flagging, and paired-strata Cochran-Mantel-Haenszel testing.
2. **Explicit-Contract Case-Sensitive SI Unit Conversion & Non-Negative Domain Audit**:
   - Supports `unit_col`, `canonical_unit`, `allowed_units`, `allow_negative`, and `duplicate_policy` from `/input/case.json` or explicit parameters.
   - Strict case-sensitive SI table (`mg/L`, `ug/mL`/`μg/mL`, `g/L`, `mM`/`uM`/`nM`/`M`, `MPa`/`kPa`/`Pa`, `ms`/`s`/`min`/`h`, `°C`/`K`, etc.); incompatible/disallowed units are explicitly excluded without guessing; negatives are excluded only when `allow_negative=False` (never clipped to `0`); true `0` is strictly distinguished from `<LOD`/`ND`/`BDL`/`BLQ`, native null, `NaN`/`Inf`, sentinels, and duplicates (`zero_filled=False, imputed=False`).
3. **Compact Single-Column Bilingual Auto-Horizontal Layout & B&W Redundant Encoding**:
   - Automatic horizontal layout (`orientation="auto"`) for compact canvases (e.g. `85 × 60 mm`) with long or CJK/Latin bilingual labels, CJK/Latin visual-width-aware 2-line wrapping, and Okabe-Ito + filled/hollow markers (`o`/`s`/`^`/`D`) + distinct errorbar linestyles (`-`/`--`/`-.`/`:`).
4. **Independent Readback & Anti-Fabrication Verification**:
   - Parses raw PNG `pHYs` chunks, SVG `<text>` XML coordinates vs `viewBox`, and PDF `/MediaBox` + content streams; catches fabricated `*`/`**`/`***`/`p <` significance annotations lacking computed p-values in `manifest.plotted_statistics` and catches excluded-row leakage.

## Dependencies & Supported Journal Presets

- **Python**: `>= 3.8` (tested on `3.13.5`) with `matplotlib`, `numpy`, `pandas`, `Pillow`, optional `scipy`.
- **Presets**: `nature_single` (`85×60 mm`), `nature_1_5` (`120×86 mm`), `nature_double` (`175×109 mm`), `acs_single` (`82.5×60 mm`), `acs_double` (`178×112 mm`), `ieee_single` (`88.9×64 mm`), `report_wide` (`160×105 mm`), plus custom `width_mm`/`height_mm` via `figsize_from_mm()`.

## Quickstart

```bash
python3 -B scripts/inspect_case.py --case /input/case.json --task /input/task.md --input-dir /input --out /app/work/case_profile.json
python3 -B scripts/plan_viz.py --profile /app/work/case_profile.json --goal auto --journal nature_single --out /app/work/viz_plan.json
python3 -B /app/output/plot_figures.py
python3 -B scripts/inspect_figure.py --image /app/output/fig1.png --vector /app/output/fig1.pdf --vector /app/output/fig1.svg --manifest /app/output/fig1_manifest.json --out /app/work/fig1_inspection.json
python3 -B scripts/audit_output.py --result /app/output/result.json --case /input/case.json --output-dir /app/output --out /app/work/audit_report.json
```
