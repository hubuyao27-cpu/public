---
name: academic-ppt-template-adapter
description: >
  Adapt academic papers or existing decks into a target PPTX/POTX template with true
  master/theme/logo inheritance, WCAG contrast, decor-safe reflow, 0%-stretch figures,
  editable native OOXML charts, separated speaker notes, and advisory verification.
---

# Academic PPT Template & Layout Adapter

Adapt research papers and starting decks into a target editable `.pptx`/`.potx` template under Harbor's 64-request / 900s budget using 3 lean scripts (`python3 -B`). Keep intermediates in `/app/work`, deliverables in `/app/output`. Resolve `SKILL_DIR`:

```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
[ -d "$SKILL_DIR/scripts" ] || SKILL_DIR="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" 2>/dev/null && pwd)"
```

## Non-Negotiable Rules
1. **True Template Inheritance**: Always open the target `.pptx`/`.potx` (`Presentation(template_path)`), preserving `slideMasters`, `slideLayouts`, theme, and master logos/bars; clear template sample slides and unused empty placeholders.
2. **WCAG Contrast & Decor Safety**: Enforce ≥ 4.5:1 text contrast (≥ 3.0:1 for ≥ 18pt) per layout polarity (`dark` cover/dividers vs `light` content), stay inside `safe_content_box` (avoid master headers/footers/logos), and keep `resources/layout_rules.json` typography floors (body ≥ 12pt, tables ≥ 10pt, captions ≥ 9.5pt).
3. **Visual Fidelity & Native Charts**: Reflow 4:3 ↔ 16:9 with 0%-stretch `contain` figures and native editable tables. Rebuild extractable charts via `native_chart` (`chart_id` from `extracted_charts.json`) so OOXML charts + embedded `.xlsx` stay 100% editable; log unsupported chart types in `uncertainty`—never drop or fabricate data.
4. **Claim-First Slides & Separated Notes**: One clear claim per slide, ≤ 5 scannable bullets per zone; keep spoken transitions/Q&A in `notes` (never echo slide bullets; set `preserve_notes_verbatim: true` when required). Match exact `case_id`, language, slide count, and zero `TODO`/`TBD`/`Click to add` leaks.
5. **Honest Rendering & Advisory Audit**: Never fabricate PDF/PNG outputs or missing figures; log limits in `uncertainty`. `verify_and_emit.py` is strictly Advisory (`exit 0`).

## 3-Step Workflow

### Step 1: Unified Case, Template, Deck & Paper Inspection
```bash
python3 -B "$SKILL_DIR/scripts/inspect_all.py" \
  --case /input/case.json --task /input/task.md --input-dir /input --out-dir /app/work
```
Read `/app/work/brief.md` and `/input/task.md` (plus `materials/source_deck.md`, `materials/extracted_charts.json`, `materials/source_paper.md` as needed) for `case_id`, `output_contract_keys`, layout indices/polarity, `safe_content_box`, `[Schematic]` vs `[Experimental Data]` captions, and extractable `chart_id`s. If `ocr_recommended_pages` is non-empty, OCR or inspect those pages before citing values.

### Step 2: Author `/app/work/deck_spec.json` & Adapt Deck
Draft `/app/work/deck_spec.json` (see `examples/minimal_example.md` and `README.md`) with real layout roles (`cover`, `section`, `title_content`, `two_column`, `picture_caption`), `native_chart`, `figures`, `table`, `callout`, `source_refs` (`paper:pXX_bYYY` / `deck:sXX`), and separated `notes`, then build:
```bash
python3 -B "$SKILL_DIR/scripts/adapt_deck.py" \
  --profile /app/work/case_profile.json --spec /app/work/deck_spec.json \
  --rules "$SKILL_DIR/resources/layout_rules.json" \
  --out /app/output/<OUTPUT_PPTX>.pptx --manifest /app/work/build_manifest.json
```
- **Hybrid Escape Hatch**: For custom visual polish or complex diagram adjustments, apply a short `python-pptx` script directly on `/app/output/<OUTPUT_PPTX>.pptx` (preserving masters/theme/decor safety), then run Step 3 (works with or without `--manifest`).

### Step 3: Render, Advisory Audit & Emit Contract-Complete Outputs
```bash
python3 -B "$SKILL_DIR/scripts/verify_and_emit.py" \
  --pptx /app/output/<OUTPUT_PPTX>.pptx --case /input/case.json \
  --profile /app/work/case_profile.json --spec /app/work/deck_spec.json \
  --manifest /app/work/build_manifest.json --rules "$SKILL_DIR/resources/layout_rules.json" \
  --output-dir /app/output --work-dir /app/work
```
Exports real `.pdf` + `.png` (via `soffice` when installed), checks XML/ZIP/chart `.xlsx`, master inheritance, WCAG contrast, master decor occlusion, bounds/overlaps, image distortion (> 1.5%), unmigrated native charts, empty placeholders/leaks, and duplicated notes, then emits `/app/output/result.json`, `evidence_map.md`, and `change_log.md`. Inspect `flagged_slides` and preview PNGs:
- Fix actionable defects (`low_color_contrast`, `master_decor_occlusion`, `shape_overlap`, `image_aspect_distortion`, `UNMIGRATED_NATIVE_CHART`, `placeholder_token_leak`) in **at most 1 refinement pass** (before step 50).
- If `contract_warnings` reports unmapped `output_contract` keys, re-run Step 3 once with `--contract-map` or `--extra-json`. Never loop on environmental font notices.

## Edge Cases
- **`.potx` / sample slides / `<p14:sectionLst>`**: Handled automatically by `inspect_all.py` and `adapt_deck.py`.
- **4:3 ↔ 16:9 / dark-light mixed themes**: Reflows into target `safe_content_box` and resolves `<p:bg>` + `p:clrMap`/`p:clrMapOvr` per layout.
- **Missing `soffice` or missing source figure**: Honestly emits `status: "partial"`, `pdf_path: null`, and logs the gap in `uncertainty`.
