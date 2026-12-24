# Minimal v4 Usage Example (Illustrative Only)

> Illustrative CLI & `deck_spec.json` snippet showing the 3-step v4 pipeline and editable `native_chart` rebuild. Not a benchmark score.

## 1. 3-Step CLI Pipeline

```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
mkdir -p /app/work/materials /app/output/previews

# Step 1: Inspect case, template polarity/decor, starting deck (+ native charts), and papers
python3 -B "$SKILL_DIR/scripts/inspect_all.py" \
  --case /input/case.json --task /input/task.md --input-dir /input --out-dir /app/work

# Step 2: Build template-faithful editable PPTX from /app/work/deck_spec.json
python3 -B "$SKILL_DIR/scripts/adapt_deck.py" \
  --profile /app/work/case_profile.json --spec /app/work/deck_spec.json \
  --rules "$SKILL_DIR/resources/layout_rules.json" \
  --out /app/output/presentation.pptx --manifest /app/work/build_manifest.json

# Step 3: Render PDF/PNG, run advisory audit (exit 0), emit result.json + logs
python3 -B "$SKILL_DIR/scripts/verify_and_emit.py" \
  --pptx /app/output/presentation.pptx --case /input/case.json \
  --profile /app/work/case_profile.json --spec /app/work/deck_spec.json \
  --manifest /app/work/build_manifest.json --rules "$SKILL_DIR/resources/layout_rules.json" \
  --output-dir /app/output --work-dir /app/work
```

## 2. Minimal `deck_spec.json` Snippet (with `native_chart`)

```json
{
  "deck_title": "Hollow Catalysts for High-Current CO2 Reduction",
  "footer_text": "Catalysis Group | Academic Seminar",
  "show_slide_numbers": true,
  "preserve_notes_verbatim": false,
  "slides": [
    {
      "slide_id": "S01",
      "layout_role": "cover",
      "title": "Hollow Porous Catalysts for CO₂ Reduction",
      "subtitle": "Author Name | Academic Seminar (10 min)",
      "notes": "Open with industrial current density gap and why hollow shells solve mass transport.",
      "source_refs": ["deck:s01"]
    },
    {
      "slide_id": "S02",
      "layout_role": "two_column",
      "title": "Hollow Ni-N₄ Doubles CO Faradaic Efficiency at 300 mA/cm²",
      "left_column": {
        "heading": "Key Experimental Gains",
        "bullets": [
          {"bold_prefix": "Selectivity:", "text": "94.2% FE_CO sustained across 100–300 mA/cm²."},
          {"bold_prefix": "Stability:", "text": "Less than 2.1% decay over 40 h continuous operation."}
        ]
      },
      "right_column": {
        "native_chart": {
          "chart_id": "deck_s02_ch01",
          "caption": "Fig. 2: Rebuilt native editable chart from starting deck."
        }
      },
      "callout": "Takeaway: Pore accessibility governs selectivity above 200 mA/cm².",
      "notes": "Walk audience from 100 to 300 mA/cm² on the native bar chart; note membrane resistance caveats if asked.",
      "source_refs": ["deck:s02", "paper:p03_b004"]
    }
  ]
}
```
