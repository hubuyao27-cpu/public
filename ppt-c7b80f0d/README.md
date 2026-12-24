# Paper to Academic PPT (`paper-to-academic-ppt`)

A lightweight, deterministic, and advisory-audited Agent Skill for converting scientific papers into claim-driven, evidence-traceable, template-faithful editable academic presentations (`.pptx`) with WCAG dark/light contrast adaptation, master-decor avoidance, zero-stretch figures, separate speaker notes, and rendered PDF/PNG verification.

## Directory Layout
```text
.
├── SKILL.md                          # Concise 5-step Skill instructions for Agent/Harbor execution
├── SUBMISSION.md                     # Challenge submission overview (好任务 / 好作品 / 好效果)
├── README.md                         # Usage, dependencies, architecture, and limitations
├── GITHUB_URL.txt                    # Public GitHub repository link
├── scripts/
│   ├── _pptx_utils.py                # Shared theme/<p:bg>/clrMapOvr, WCAG contrast, master-decor safe-box & notes overlap helpers
│   ├── inspect_case.py               # Contract, workorder, PPTX/POTX template polarity, safe_content_box, and font probe
│   ├── extract_paper.py              # Reading-order PDF/MD/JSON extraction, [Schematic]/[Experimental Data] badges & Proposed-vs-Baseline attribution
│   ├── build_deck.py                 # Native template-inheriting PPTX builder & starting-deck editor (WCAG >= 4.5:1, 0%-stretch images, tables >= 10pt)
│   ├── render_and_inspect.py         # LibreOffice PDF/PNG export (or honest Pillow layout preview) + concise flagged_slides visual/content checks
│   └── audit_output.py               # Strictly non-blocking (advisory exit 0) contract, citation, attribution, placeholder & notes-parrot audit
├── resources/
│   ├── deck_plan_schema.json         # Declarative schema for deck_plan.json
│   └── narrative_and_qa_rules.json   # Narrative blueprints, visual/density guardrails, exception matrix
└── examples/
    └── minimal_example.md            # Synthetic end-to-end invocation and schema illustration
```

## Dependencies
- **Python 3.10+**: `python-pptx`, `pymupdf` (`fitz`), `Pillow`, `numpy`, `lxml`
- **System CLI tools (Harbor container preinstalled)**:
  - `soffice` / `libreoffice` (`office-renderer`) for real `.pptx -> .pdf` export
  - `pdftoppm` / `pdftotext` (`pdf-render-tool`, `pdf-text-tool`) as fallback utilities
  - `tesseract` (`ocr-tool`) for scanned/low-text-density PDF pages
  - `fc-list` (`font-discovery`) for template font availability auditing

## Quick Start
All scripts set `sys.dont_write_bytecode = True` and are invoked with `python3 -B`. See [SKILL.md](./SKILL.md) for the exact 5-step Harbor workflow and [examples/minimal_example.md](./examples/minimal_example.md) for a synthetic example.

```bash
# 1. Inspect input contract, template dark/light polarity, master decor safe_content_box, and fonts
python3 -B scripts/inspect_case.py --case /input/case.json --task /input/task.md --input-dir /input --out /app/work/case_brief.json

# 2. Extract paper digest, [pXX_bYYY] anchors, [Schematic]/[Experimental Data] figures, tables & Proposed-vs-Baseline guard
python3 -B scripts/extract_paper.py /input/paper.pdf --out-dir /app/work/paper --dpi 200

# 3. Build editable PPTX inheriting the real template (or --starting-deck for edit/adapt mode)
python3 -B scripts/build_deck.py --plan /app/work/deck_plan.json --template /input/artifacts/target-template.pptx --paper-index /app/work/paper/paper_index.json --out /app/output/presentation.pptx --report /app/work/build_report.json

# 4. Export PDF + PNG previews and inspect concise flagged_slides
python3 -B scripts/render_and_inspect.py --pptx /app/output/presentation.pptx --out-pdf /app/output/presentation.pdf --preview-dir /app/output/previews --contact-sheet /app/work/previews_contact_sheet.png --out-report /app/work/render_report.json

# 5. Run strictly advisory (exit 0) compliance audit on result.json and presentation
python3 -B scripts/audit_output.py --result /app/output/result.json --case /input/case.json --pptx /app/output/presentation.pptx --paper-index /app/work/paper/paper_index.json --render-report /app/work/render_report.json --out /app/work/audit_report.json
```

## Known Limits & Honesty Policy
- Never fabricates data for encrypted, corrupted, or scanned/low-text-density PDF pages; emits explicit `ocr_recommended_pages` and `uncertainty` guidance.
- Never synthesizes fake plots when a paper figure cannot be extracted; inserts a provenance notice citing the paper's `Fig. N` and logs the gap.
- Never fakes a PDF export when LibreOffice is absent; sets `pdf_exported: false` and renders an honestly labeled Pillow geometry preview for layout verification.
- All inspection and audit scripts exit `0` (strictly advisory, no `--allow-partial` or placeholder fallbacks) so DeepSeek never burns step budgets on hard gates.
