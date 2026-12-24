---
name: academic-ppt-builder
description: >
  Evidence-grounded academic PPTX generation, non-destructive editing, and cross-template
  adaptation with lossless native OOXML chart + embedded .xlsx migration, dark/light WCAG
  contrast & decorative-zone audit, LibreOffice PDF/PNG export, and slide-level provenance.
---

# Academic Presentation Generation & Editing (`academic-ppt-builder`)

Deliver native editable academic decks (`/app/output/presentation.pptx`) with master inheritance, lossless native OOXML chart preservation/migration, verified numeric/figure provenance, and real PDF/PNG rendering under Harbor's `64`-request / `900s` budget.

## Core Rules
1. **Claim-First & Spoken Notes**: One clear takeaway claim per content slide, 3–5 concise bullets (never pasted paragraphs), and spoken `speaker_notes` with transitions (do not repeat bullets verbatim).
2. **Evidence Fidelity**: Copy numbers/units verbatim from `/input`; never fabricate missing figures or guess numbers from bitmap-only plots. Log genuine gaps in `exceptions`.
3. **Master & Native OOXML Chart Fidelity**: Always open the supplied `target-template.pptx` / `starting-deck.pptx`. Preserve native OOXML charts (`ppt/charts/chart*.xml` + embedded `.xlsx`) verbatim in `edit` mode or migrate them losslessly in `adapt` mode—never rasterize or silently drop them.
4. **Advisory Audit, Early Delivery**: Build an honest deck early, run non-blocking audit (`exit 0`), and refine only flagged slides.

## Path Setup
```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
[ -d "$SKILL_DIR/scripts" ] || SKILL_DIR="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" 2>/dev/null && pwd)"
mkdir -p /app/work/snapshots /app/work/extracted_figures /app/output/previews
```

## 5-Step Workflow

### 1. Inspect Case, Layouts, Dark/Light Polarity & Native Charts
```bash
python3 -B "$SKILL_DIR/scripts/inspect_case.py" --input-dir /input --work-dir /app/work --out /app/work/case_profile.json
```
Read `/app/work/case_brief.md` (and `/input/task.md` / `slide-workorder.json`) to verify `case_id`, `mode` (`generate` | `edit` | `adapt`), `target_slide_count`, audience/duration/language, template layout indices + `bg_polarity` (`dark`/`light`) + `safe_content_box_in`, and every native OOXML chart + `.xlsx` workbook in `starting-deck.pptx`.

### 2. Extract Grounded Text, Tables, Figures & Chart Inventory
```bash
python3 -B "$SKILL_DIR/scripts/extract_assets.py" --input-dir /input --work-dir /app/work --out /app/work/evidence_index.json
```
Read `/app/work/evidence_brief.md`: use original files for figures, native tables for verified data tables, and `native_chart` migration for OOXML charts.

### 3. Author `/app/work/deck_spec.json` & Build / Edit / Adapt
Write `/app/work/deck_spec.json` per `$SKILL_DIR/resources/deck_spec_schema.json`:
- **`generate`** (`action: "create"`): Select `layout_index` matching dark/light role, add `claim`, `bullets`, `figure`/`table`, `duration_seconds`, `speaker_notes`, and `evidence_refs`.
- **`edit`** (`action: "keep" | "edit" | "add" | "delete"`): Set 1-based `source_slide_index`. `keep` slides stay 100% untouched XML (incl. charts, `.xlsx`, master). `edit` updates only specified text/notes/assets without overwriting native charts. Auto-saves snapshot; revert anytime via `--rollback /app/work/snapshots/starting_baseline.pptx`.
- **`adapt`** (cross-template migration): Map slides via `source_slide_index` onto `target-template.pptx`. Native OOXML charts on mapped source slides auto-migrate losslessly into the target safe content box; or declare explicitly:
  ```json
  "native_chart": {"source_slide_index": 3, "chart_index": 0, "caption": "Fig. 2: Verified trend."}
  ```
  Use `"native_charts": [...]` for multiple charts on one slide, or `"preserve_source_charts": false` only if intentionally removed.

```bash
python3 -B "$SKILL_DIR/scripts/build_or_edit_deck.py" \
  --spec /app/work/deck_spec.json --profile /app/work/case_profile.json \
  --out-pptx /app/output/presentation.pptx --work-dir /app/work
```

### 4. Advisory OOXML Audit & Real PDF/PNG Rendering (`exit 0`)
```bash
python3 -B "$SKILL_DIR/scripts/render_and_audit.py" \
  --pptx /app/output/presentation.pptx --pdf-out /app/output/presentation.pdf \
  --previews-dir /app/output/previews --profile /app/work/case_profile.json \
  --spec /app/work/deck_spec.json --diff-log /app/work/diff_log.json --out /app/work/audit_report.json
```
Read `/app/work/audit_summary.md` (and inspect `/app/output/previews/slide-*.png` if vision is available). Fix actionable warnings (`UNMIGRATED_NATIVE_CHART`, `CORRUPT_CHART_WORKBOOK`, `wcag_low_contrast`, `master_decoration_occlusion`, `speaker_notes_verbatim_overlap`, `slide_count_mismatch`, `estimated_text_overflow`, `out_of_bounds`, `shape_overlap`, `empty_placeholder`, `unresolved_placeholder_token`, `image_aspect_distortion`, `missing_evidence_ref`) in 1–2 quick passes; ignore pure environmental font notices.

### 5. Emit Contract-Compliant `/app/output/result.json` & Logs
```bash
python3 -B "$SKILL_DIR/scripts/emit_result.py" \
  --profile /app/work/case_profile.json --spec /app/work/deck_spec.json \
  --evidence /app/work/evidence_index.json --diff-log /app/work/diff_log.json \
  --audit /app/work/audit_report.json --output-dir /app/output
```
Verify `/app/output/result.json` has exact `case_id`, all 7 required root fields (`case_id`, `status`, `editable_source`, `export_artifact`, `content_map`, `compliance_checks`, `exceptions`) plus any extra `output_contract` fields, and `evidence_map.md` / `change_log.md` / `speaker_notes.md`.

## Honesty Boundaries
- Missing figure/chart: omit cleanly and log in `exceptions`; never insert dummy boxes or fabricated curves.
- Bitmap-only figure: keep locked aspect ratio; never invent raw table values from pixels.
- Renderer unavailable: set `status: "partial"` and log in `exceptions`; never fabricate a PDF.
