---
name: sci-figure-text-bilingual
description: >
  Scientific figure text correction, scientific symbol/formula refinement, long-title reflow,
  element deletion, and EN-ZH bilingual/Chinese figure typography using hybrid deterministic
  SVG/solid-box typesetting and image-editing models with Unicode/glyph guards and anti-swap QC.
---

# Scientific Figure Text Correction & EN-ZH Bilingual Typography (`sci-figure-text-bilingual`)

## Non-Negotiable Rules
1. **Language & Order Lock**: Follow the exact target language and stacking order (`en`, `zh`, `zh-en`, `en-zh`, or `bilingual`) in `/input/task.md` and `/input/capability_scope.json`. Never switch an English figure to Chinese just because `task.md` is in Chinese, and never emit extra unrequested versions.
2. **Terminology & Unicode Codepoint Lock**: Copy `/input/terms.json` verbatim. Keep every qualifier, unit, subscript/superscript, and exact Unicode codepoint—never silently swap lookalikes (`μ U+03BC`/`µ U+00B5`, `− U+2212`/`- U+002D`, `° U+00B0`/`º U+00BA`, `Δ U+0394`/`∆ U+2206`, `Ω U+03A9`/`Ω U+2126`, `Å U+00C5`/`Å U+212B`, or NFC vs NFD accents).
3. **Preserve Non-Targets & Anti-Swap**: Separate target edits from untouched labels (`operation: "preserve"`). Keep canvas size, DPI, alpha transparency, colors, arrows, and layout intact. Verify every edited label against its own ID/box so labels are never swapped.
4. **Early Checkpoint & Honesty**: Save a valid draft in `/app/output/` before step 45 matching `/input/case.json` `output_contract`. Report real verification methods and honest `uncertainty`—never fabricate checks or outputs.

```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
[ -d "$SKILL_DIR/scripts" ] || SKILL_DIR="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" 2>/dev/null && pwd)"
mkdir -p /app/work/qc /app/output
```

## 5-Step Workflow

### 1. Inspect Case, Language, Fonts & Resources
```bash
python3 "$SKILL_DIR/scripts/inspect_case.py" --case /input/case.json --task /input/task.md --input-dir /input --out /app/work/case_brief.json
```
Check `output_contract_fields` (incl. nested keys), `source_kind` (`svg` vs `raster`), `recommended_strategy`, `target_language_hint`, `unicode_risks`, `font_glyph_probe`, `svg_fast_path_ready`, and `resources_yaml_found` (secrets redacted).

### 2. Build Edit Plan, Unicode Guard & Prompt Draft
```bash
python3 "$SKILL_DIR/scripts/build_prompt_plan.py" --brief /app/work/case_brief.json --rules "$SKILL_DIR/resources/editing_rules.json" --out-prompt /app/work/prompt_draft.md --out-labels-tpl /app/work/labels_check_template.json
```
Read `/app/work/prompt_draft.md` for verbatim `terms.json`, lossless wrap hints (protecting `number + unit`, `2.0 × 10⁻³ M`, `(2.0 ± 0.1) ms`, `p < 0.05`), bilingual order, and `U+XXXX` homoglyph warnings.

### 3. Execute Optimal Edit Route
- **Route A — Static SVG (`source_kind == svg`, `svg_fast_path_ready == true`)**: Write `/app/work/plan.json` (`id`, `before`, pixel `box`, `fill`, target text) and run:
  ```bash
  python3 "$SKILL_DIR/scripts/deterministic_edit.py" svg --case /input/case.json --plan /app/work/plan.json --out-dir /app/work/det_svg
  ```
  Checks XML safety, `fontTools` glyphs, anti-swap positions, DP wrap, untouched XML bytes, renders via `inkscape` → `rsvg-convert` → `resvg` → `cairosvg`, and verifies `outside_changed_pixels == 0`. Fall back to Route C if unsupported.
- **Route B — Verified Solid-Color PNG Boxes** (when `task.md` permits deterministic editing):
  1. Probe boxes: `python3 "$SKILL_DIR/scripts/deterministic_edit.py" probe-boxes --image /input/original.png --out /app/work/probed_boxes.json`
  2. Visually confirm each target box holds **only** old text on uniform `#RRGGBB` (`"confirmed_text_only": true`), write `/app/work/plan.json`, and run:
     ```bash
     python3 "$SKILL_DIR/scripts/deterministic_edit.py" png-boxes --plan /app/work/plan.json --out-dir /app/work/det_png
     ```
     Preserves DPI/ICC/alpha with 0% spelling error and 0 outside pixel drift. On `unsafe_background` or `missing_glyph`, switch to Route C.
- **Route C — Image-Editing Model (Complex/Textured PNGs & Deletions)**: Call the tool in `environment/resources.yaml` with `/input/original.png` and your finalized Step-2 prompt (include exact `U+XXXX` symbols, character-by-character acronyms, wrap plan, preserved labels, and strict non-target lock). Save to `/app/work/round1_figure.png`.
  - *Optional Pixel Lock* (when aligned): `python3 "$SKILL_DIR/scripts/deterministic_edit.py" lock-outside --original /input/original.png --candidate /app/work/round1_figure.png --rois "x0,y0,x1,y1;..." --out /app/work/round1_locked.png`
  - *Hybrid Overlay* (stubborn CJK/formulas): have the model **only remove text** into `/app/work/blank.png`, then run `deterministic_edit.py png-boxes --blank-image /app/work/blank.png --lock-outside`.

### 4. Visual QC & Targeted Retry (Max 2 Retries)
```bash
python3 "$SKILL_DIR/scripts/visual_qc.py" --original /input/original.png --candidate /app/work/round1_figure.png --out-dir /app/work/qc --mode auto
```
Pass `--plan /app/work/plan.json` whenever box coordinates exist to enable per-ID anti-swap OCR, 1px border-clipping, contrast, DPI, and alpha-transparency checks. Inspect `qc_report.json`, `qc_compare.png`, and `qc_crops.png`; fix any typo, codepoint swap, wrong language/order, overflow, or drift. Copy best verified output to `/app/output/figure.png` (and `figure.svg` if contracted).

### 5. Write Deliverables & Run Advisory Audit
Populate `/app/output/labels_check.json` (honor any schema in `task.md`, else fill `labels_check_template.json` honestly for target + `preserve` items) and `/app/output/result.json` (exact `case_id`, all `output_contract` fields, `status`, `model_used`, `iterations`, honest `uncertainty`).
```bash
python3 "$SKILL_DIR/scripts/audit_output.py" --result /app/output/result.json --case /input/case.json --out /app/work/audit_report.json
```
Advisory (`exit 0`): resolve reported errors/warnings (recursive `output_contract`, `terms.json`, Unicode swaps, `preserve` drift, swapped IDs) until `"passed": true`.

## Edge Cases
- Missing source image or unavailable image model: never fake outputs; write honest `result.json` (`"status": "failed"`/`"partial"`) with exact diagnostics in `uncertainty`.
- No OCR backend: inspect `qc_compare.png` and `qc_crops.png` directly, or record `"verification_method": "pixel_diff_and_geometry_qc"` honestly.
