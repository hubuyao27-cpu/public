# Academic PPT Template & Layout Adapter (`ppt-710fbc72`, v4 Lean)

Harbor Agent Skill for adapting academic papers and existing decks into a target `.pptx`/`.potx` template under Harbor's 64-request / 900s budget.

## Package Structure (9 Files)
- [SKILL.md](./SKILL.md) — Lean 3-step workflow, non-negotiable rules, and Hybrid Escape Hatch.
- [SUBMISSION.md](./SUBMISSION.md) — Challenge framing, v4 architecture, measured local test results, and honesty boundary.
- [GITHUB_URL.txt](./GITHUB_URL.txt) — Public repository URL.
- [resources/layout_rules.json](./resources/layout_rules.json) — Typography floors, CJK/Latin font fallbacks, and audit thresholds.
- [examples/minimal_example.md](./examples/minimal_example.md) — 3-step CLI commands and `deck_spec.json` snippet with `native_chart`.
- `scripts/inspect_all.py` — Unified Step 1 inspector: parses `case.json`/`task.md`/`slide-workorder.json`/`fc-list`, target template masters/layouts/polarity (`<p:bg>` + `clrMap`/`clrMapOvr`)/master decor/`safe_content_box`, starting deck text/notes/tables/images/groups/native OOXML charts (`materials/extracted_charts.json`), and paper PDF/MD/TXT/JSON (`[pXX_bYYY]` blocks, `[Schematic]` vs `[Experimental Data]` captions, tables, OCR hints).
- `scripts/adapt_deck.py` — Unified Step 2 builder: opens target `.pptx`/`.potx` natively, cleans sample slides & dangling `<p14:sectionLst>` refs, enforces per-layout WCAG ≥ 4.5:1 contrast, avoids master decor, reflows 4:3 ↔ 16:9, fits 0%-stretch figures, builds native editable tables (≥ 10pt), rebuilds native OOXML charts + embedded `.xlsx` via `python-pptx`, and writes separated speaker notes (`preserve_notes_verbatim`).
- `scripts/verify_and_emit.py` — Unified Step 3 renderer, strictly Advisory (`exit 0`) auditor, and contract emitter: exports PDF/PNG via `soffice` (honest partial fallback when absent), checks ZIP/XML/chart `.xlsx`, master inheritance, WCAG contrast, decor occlusion, bounds/overlaps, image distortion (> 1.5%), `UNMIGRATED_NATIVE_CHART`, placeholder leaks, and notes duplication, then emits `/app/output/result.json`, `evidence_map.md`, and `change_log.md`.

## Compact Schema Reference
- **`deck_spec.json`**: `{deck_title, footer_text, show_slide_numbers, preserve_notes_verbatim, preferred_latin_font, preferred_cjk_font, uncertainty, slides: [{slide_id, layout_role|layout_idx, title, subtitle, heading, bullets, figures, table, native_chart, left_column, right_column, callout, notes, source_refs}]}`.
  - `native_chart`: `{chart_id}` (auto-loaded from `extracted_charts.json`) or inline `{chart_type, title, categories, series, category_axis_title, value_axis_title, caption}`.
  - `figures`: `[{fig_id, path, caption, pdf_page, crop_bbox}]`; `table`: `{headers, rows, caption}`.
- **`/app/output/result.json`**: `{case_id, status, deliverables, template_adaptation_summary, slide_evidence_map, sources, uncertainty, change_records}` plus auto-mapped dynamic `output_contract` fields (override via `--contract-map` / `--extra-json`).

## Dependencies
Python 3.10+ (`python-pptx`, `Pillow`, `lxml`; optional `pymupdf`, `matplotlib`), optional Linux tools (`soffice`, `pdftoppm`, `pdfinfo`, `pdffonts`, `pdftotext`, `fc-list`, `tesseract`).
