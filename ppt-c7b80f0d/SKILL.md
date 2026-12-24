---
name: paper-to-academic-ppt
description: >
  Convert scientific papers or research materials into claim-driven, evidence-traceable,
  template-faithful editable academic presentations (.pptx) with WCAG dark/light contrast,
  master-decor avoidance, separate speaker notes, real PDF/PNG previews, and slide-level
  provenance back to paper figures, tables, equations, and sections.
---

# Paper to Academic PPT (`paper-to-academic-ppt`)

Turn continuous papers into discrete, claim-driven, verifiable, template-faithful `.pptx` decks within Harbor budgets (64 calls / 900s).

## Core Guardrails
1. **1 Claim per Slide**: Rewrite into `Problem -> Method -> Evidence -> Limitations/Takeaway` for the target audience, duration, and slide limit—never slice paragraphs onto slides.
2. **Evidence & Attribution Fidelity**: Keep exact numbers/units/IDs. Label `[Schematic]` vs `[Experimental Data]`, and **never attribute prior-work/baseline metrics to the paper's proposed method**.
3. **True Template Inheritance**: Inherit the supplied `.pptx`/`.potx` (or `starting-deck.pptx`), preserving master/layouts/polarity (`dark`/`light` WCAG contrast ≥ 4.5:1) and `safe_content_box` away from master headers/footers/logos.
4. **Zero-Stretch & Legible Visuals**: Scale images strictly with `contain` (`0%` stretch, ≤ 1.5% distortion), use editable native tables (≥ 10pt), keep body text ≥ 12pt, and prune unused empty placeholders.
5. **Non-Parrot Speaker Notes**: Put transitions, spoken emphasis, boundary conditions, and Q&A backups into Speaker Notes—never copy-paste slide bullets.

## Setup
```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
[ -d "$SKILL_DIR/scripts" ] || SKILL_DIR="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" 2>/dev/null && pwd)"
mkdir -p /app/work/paper /app/output/previews
```

## 5-Step Happy Path

### Step 1: Inspect Contract, Constraints, Template Polarity & Safe Boxes
```bash
python3 -B "$SKILL_DIR/scripts/inspect_case.py" \
  --case /input/case.json --task /input/task.md --input-dir /input --out /app/work/case_brief.json
```
Read `/input/task.md` and `/app/work/case_brief.json` for `case_id`, all `output_contract` root keys, mode (`create` vs `edit`/`adapt`), slide/time/audience limits, per-layout `dark`/`light` polarity, `safe_content_box`, and `missing_template_fonts`.

### Step 2: Extract Paper Structure, Figures, Tables & Attribution Guards
```bash
python3 -B "$SKILL_DIR/scripts/extract_paper.py" "<PAPER_PATH>" --out-dir /app/work/paper --dpi 200
```
Read `/app/work/paper/paper_digest.md` (`[pXX_bYYY]` anchors, Figure Registry with `[Schematic]`/`[Experimental Data]`, Table Registry with `[PROPOSED]`/`[BASELINE]` row tags, equations, and Attribution Guard).
- If `status == "failed"` (encrypted/corrupt PDF), do **not** fabricate slides; report honestly in `/app/output/result.json`.
- If `ocr_recommended_pages` is non-empty, inspect `ocr_text_by_page` and never guess illegible numbers.

### Step 3: Plan Narrative & Build/Edit Native PPTX
Consult `$SKILL_DIR/resources/deck_plan_schema.json` and `narrative_and_qa_rules.json`, write `/app/work/deck_plan.json` (3–5 concise bullets/slide, exact anchors, separate `speaker_notes`), then run:
```bash
python3 -B "$SKILL_DIR/scripts/build_deck.py" \
  --plan /app/work/deck_plan.json --template "<TEMPLATE_PPTX>" \
  --paper-index /app/work/paper/paper_index.json \
  --out /app/output/presentation.pptx --report /app/work/build_report.json
```
*(In `edit`/`adapt` mode pass `--starting-deck "<STARTING_DECK_PPTX>"`; pass `--font-map '<JSON>'` only if template fonts are missing on host.)*

### Step 4: Render Previews & Fix `flagged_slides`
```bash
python3 -B "$SKILL_DIR/scripts/render_and_inspect.py" \
  --pptx /app/output/presentation.pptx --out-pdf /app/output/presentation.pdf \
  --preview-dir /app/output/previews --contact-sheet /app/work/previews_contact_sheet.png \
  --out-report /app/work/render_report.json
```
Checks empty placeholders, unfinished tokens (`Click to add`/`TODO`/`TBD`/`[placeholder]`), text overflow, out-of-bounds, shape/master-decor overlaps, >1.5% image stretch, <4.5:1 WCAG contrast, small fonts, and notes repetition. If `flagged_slides` is non-empty, fix only the listed slides in `deck_plan.json` and re-run Steps 3–4 once.

### Step 5: Emit `result.json` & Advisory Compliance Audit
Write `/app/output/result.json` with exact `case_id`, every `output_contract` root key, `status`, slide-by-slide `sources`, honest `uncertainty`, and `change_records`. Then run the non-blocking (always exit 0) audit:
```bash
python3 -B "$SKILL_DIR/scripts/audit_output.py" \
  --result /app/output/result.json --case /input/case.json \
  --pptx /app/output/presentation.pptx --paper-index /app/work/paper/paper_index.json \
  --render-report /app/work/render_report.json --out /app/work/audit_report.json
```
Fix any reported `errors` (missing contract key, nonexistent `Fig.`/`Table` ID, leaked placeholder token) and review `flagged_slides` before finishing.

## Honesty & Edge-Case Rules
- **Unextractable Figure / Bitmap Formula**: Never invent plots or numbers; cite original `Fig. N`/`Eq. (k)` and log in `uncertainty`.
- **Conflicting Paper Values**: Keep exact source values with `[pXX_bYYY]` anchors; explain discrepancies in speaker notes and `uncertainty`.
- **Missing LibreOffice**: Never fake PDF export; keep `pdf_exported: false` and record it transparently in `uncertainty`.
