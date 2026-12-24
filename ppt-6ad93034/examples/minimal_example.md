# Minimal Usage Example (Synthetic Demo Only — Not an Official Case)

## 1. 5-Step Invocation (`generate` / `edit` / `adapt`)

```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
mkdir -p /app/work/snapshots /app/work/extracted_figures /app/output/previews
python3 -B "$SKILL_DIR/scripts/inspect_case.py" --input-dir /input --work-dir /app/work --out /app/work/case_profile.json
python3 -B "$SKILL_DIR/scripts/extract_assets.py" --input-dir /input --work-dir /app/work --out /app/work/evidence_index.json
python3 -B "$SKILL_DIR/scripts/build_or_edit_deck.py" --spec /app/work/deck_spec.json --profile /app/work/case_profile.json --out-pptx /app/output/presentation.pptx --work-dir /app/work
python3 -B "$SKILL_DIR/scripts/render_and_audit.py" --pptx /app/output/presentation.pptx --pdf-out /app/output/presentation.pdf --previews-dir /app/output/previews --profile /app/work/case_profile.json --spec /app/work/deck_spec.json --diff-log /app/work/diff_log.json --out /app/work/audit_report.json
python3 -B "$SKILL_DIR/scripts/emit_result.py" --profile /app/work/case_profile.json --spec /app/work/deck_spec.json --evidence /app/work/evidence_index.json --diff-log /app/work/diff_log.json --audit /app/work/audit_report.json --output-dir /app/output
```

## 2. Illustrative `/app/work/deck_spec.json` (`adapt` + Native OOXML Chart)

```json
{
  "case_id": "SYN-SLIDES",
  "mode": "adapt",
  "audience": "Peer reviewers",
  "language": "en",
  "target_slide_count": 2,
  "total_duration_minutes": 3,
  "change_summary": "Adapted onto target-template.pptx with lossless native chart + .xlsx migration.",
  "slides": [
    {
      "slide_id": "S01", "action": "create", "source_slide_index": 1, "layout_index": 0,
      "narrative_role": "title", "title": "Low-Pressure Membrane Separation",
      "subtitle": "Synthetic Demo | 3 min", "speaker_notes": "Introduce industrial separation context.",
      "duration_seconds": 30, "evidence_refs": [{"source_id": "MAT_S01", "location": "material.json:title"}]
    },
    {
      "slide_id": "S02", "action": "create", "source_slide_index": 3, "layout_index": 1,
      "narrative_role": "key_result", "claim": "30 min crosslinking raises selectivity by 18.4%.",
      "title": "Crosslinking Raises Selectivity by 18.4%",
      "bullets": [{"bold_prefix": "Selectivity:", "text": "CO2/N2 rises from 32.6 to 38.6 (Table 1)."}],
      "native_chart": {"source_slide_index": 3, "chart_index": 0, "caption": "Fig. 1 (Native Chart)"},
      "speaker_notes": "Highlight the 30-min optimum versus 45-min over-crosslinking.",
      "duration_seconds": 150,
      "evidence_refs": [{"source_id": "NATIVE_CHART_01", "location": "starting-deck.pptx:slide_3:ppt/charts/chart1.xml"}]
    }
  ]
}
```

## 3. Illustrative `/app/output/result.json` Excerpt

```json
{
  "case_id": "SYN-SLIDES", "status": "completed",
  "editable_source": {"path": "/app/output/presentation.pptx", "exists": true, "mode": "adapt", "slide_count": 2, "master_preserved": true},
  "export_artifact": {"pdf_path": "/app/output/presentation.pdf", "pdf_exists": true, "pdf_pages": 2, "preview_pngs": ["/app/output/previews/slide-01.png", "/app/output/previews/slide-02.png"]},
  "content_map": ["... 2 slides with claim, chart_refs, notes, evidence_refs ..."],
  "compliance_checks": {"slide_count_match": true, "template_inheritance": true, "zip_xml_integrity": true, "native_charts": {"expected_chart_count": 1, "output_chart_count": 1, "unmigrated_count": 0, "embedded_xlsx_readable_count": 1}},
  "exceptions": []
}
```
