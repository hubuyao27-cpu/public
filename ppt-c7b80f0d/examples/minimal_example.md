# Minimal End-to-End Example (Synthetic Illustration Only)

> **Notice**: All inputs, numbers, and outputs below are a **synthetic example** illustrating the Skill interface. They do **not** represent any official Harbor test case or formal evaluation result.

## 1. Synthetic Input Directory (`/input`)
```text
/input/
├── case.json
├── task.md
├── paper.pdf
└── artifacts/
    ├── slide-workorder.json
    └── target-template.pptx
```

Example `/input/case.json`:
```json
{
  "case_id": "SYN-PAPER2PPT-01",
  "audience": "domain_peers",
  "duration_minutes": 8,
  "slide_count": 6,
  "output_contract": ["case_id", "status", "editable_source", "export_artifact", "content_map", "compliance_checks", "exceptions"]
}
```

## 2. 5-Step CLI Sequence
```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
mkdir -p /app/work/paper /app/output/previews

python3 -B "$SKILL_DIR/scripts/inspect_case.py" --case /input/case.json --task /input/task.md --input-dir /input --out /app/work/case_brief.json
python3 -B "$SKILL_DIR/scripts/extract_paper.py" /input/paper.pdf --out-dir /app/work/paper --dpi 200
python3 -B "$SKILL_DIR/scripts/build_deck.py" --plan /app/work/deck_plan.json --template /input/artifacts/target-template.pptx --paper-index /app/work/paper/paper_index.json --out /app/output/presentation.pptx --report /app/work/build_report.json
python3 -B "$SKILL_DIR/scripts/render_and_inspect.py" --pptx /app/output/presentation.pptx --out-pdf /app/output/presentation.pdf --preview-dir /app/output/previews --contact-sheet /app/work/previews_contact_sheet.png --out-report /app/work/render_report.json
python3 -B "$SKILL_DIR/scripts/audit_output.py" --result /app/output/result.json --case /input/case.json --pptx /app/output/presentation.pptx --paper-index /app/work/paper/paper_index.json --render-report /app/work/render_report.json --out /app/work/audit_report.json
```

## 3. Sample `deck_plan.json` Snippet (Synthetic)
```json
{
  "mode": "create",
  "keep_existing_slides": false,
  "slides": [
    {
      "role": "figure_focus",
      "layout_index": 1,
      "title": "Membrane Flux Doubles at 353 K Without Selectivity Loss",
      "bullets": [
        {"lead": "Proposed gain", "text": "Permeance rises from 42.1 to 86.4 GPU at 353 K (Fig. 2)."},
        {"lead": "Selectivity", "text": "CO2/N2 separation factor stays at 38.5 ± 1.2 (Table 1)."},
        {"lead": "Boundary", "text": "Dry feed at 2.0 bar; humid feed degrades flux by 11%."}
      ],
      "figure": {
        "figure_id": "Fig. 2",
        "caption": "Fig. 2 (p.4, [Experimental Data]): CO2 permeance (GPU) vs. temperature (298–373 K).",
        "visual_kind": "experimental_data_plot"
      },
      "takeaway": "Source: Fig. 2 & Table 1 [p04_b008, p04_b011]",
      "speaker_notes": {
        "transition": "Having reviewed the pore-engineering synthesis, let us inspect measured transport.",
        "emphasis": "Highlight the flat selectivity curve above 333 K addressing the Robeson trade-off.",
        "conditions_or_limitations": "Dry binary gas feed only; wet-gas endurance beyond 72 h untested.",
        "qa_backup": "Cite n=3 coupons in Section 3.1 [p04_b006] if asked about error bars.",
        "timing": "75s"
      },
      "sources": [{"block_id": "p04_b008", "page": 4, "section": "3.1 Gas Permeation", "ref": "Fig. 2"}]
    }
  ]
}
```

## 4. Sample `/app/output/result.json` (Synthetic)
```json
{
  "case_id": "SYN-PAPER2PPT-01",
  "status": "completed",
  "editable_source": "/app/output/presentation.pptx",
  "export_artifact": {"pdf": "/app/output/presentation.pdf", "previews": ["/app/output/previews/slide_01.png"]},
  "content_map": [{"slide_number": 4, "claim": "Membrane flux doubles at 353 K", "paper_refs": ["Fig. 2 [Experimental Data]", "Table 1", "p04_b008"]}],
  "compliance_checks": {"template_master_preserved": true, "slide_count": 6, "flagged_slides": 0},
  "exceptions": [],
  "sources": [{"slide_number": 4, "page": 4, "block_id": "p04_b008", "ref": "Fig. 2"}],
  "uncertainty": [],
  "change_records": ["Inherited target-template.pptx master, dark/light polarity, and safe_content_box.", "Exported PDF/PNGs and verified zero flagged slides."]
}
```
