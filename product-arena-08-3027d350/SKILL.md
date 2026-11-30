---
name: sci-doc-parser
description: >
  Multi-backend scientific literature parser (PDF, XML/JATS, HTML, LaTeX) with adaptive
  two-column XY-Cut reading order, span-level sub/superscript preservation, booktabs and
  cross-page table Markdown reconstruction, block-index provenance, structural/discrepancy
  auditing, and honest OCR/corrupt fallback for Harbor.
---

# Scientific Literature Parser & Structural Auditor (`sci-doc-parser`)

Parse scientific documents into reading-order-faithful, structurally decomposed, and source-grounded outputs under Harbor runtime constraints.

## Harbor Runtime & Execution Budget
- **Skill location**: `/skills/weekly-skill`
- **Case input**: `/input/case.json` and `/input/task.md` (always inspect actual files; never infer content from filenames).
- **Working directory**: `/app/work` (intermediate `block_index.json`, `parsed_document.md`, `audit_report.json`, and `ocr/` PNGs).
- **Final output**: `/app/output/result.json` containing `case_id`, all `output_contract` fields, `status`, `sources`, `uncertainty`, and `change_records`.
- **Budget**: 64 model requests, 900 seconds, 16384 tokens per response (including reasoning). Run `parse_and_audit.py` once to generate compact `[docXX:pXX_bYYY]`-indexed Markdown (`parsed_document.md`) instead of loading raw PDF dumps into context.

## CLI Reference (matches `--help`)

Run end-to-end parsing and structural auditing:
```bash
python3 /skills/weekly-skill/scripts/parse_and_audit.py \
  --case /input/case.json \
  --input-dir /input \
  --work-dir /app/work \
  --out-dir /app/output \
  --dpi 300
```

Run built-in self-test:
```bash
python3 /skills/weekly-skill/scripts/parse_and_audit.py --self-test
```

### Flags
- `--case`: Path to `case.json` (default: `/input/case.json`).
- `--input-dir`: Input directory containing source documents (default: `/input`).
- `--work-dir`: Working directory for intermediate artifacts (default: `/app/work`).
- `--out-dir`: Output directory for `result.json` (default: `/app/output`).
- `--dpi`: DPI for rendering scanned or garbled PDF pages (default: `300`).
- `--self-test`: Run built-in multi-backend and structural audit self-test and exit 0 on pass.

## Core Capabilities & Honesty Guarantees
1. **Multi-Backend Dispatch**: Routes `.pdf` (PyMuPDF span-level + geometric table + OCR fallback), `.xml` (JATS/TEI), `.html`/`.htm` (BeautifulSoup), and `.tex` (LaTeX).
2. **Reading Order & Layout**: Adaptive two-column XY-Cut ordering, end-of-line hyphenation repair, and running header/footer stripping with `printed_page` tracking.
3. **Tables, Equations, Figures & References**: Reconstructs booktabs/grid tables into 2D rows + Markdown, merges cross-page continuation tables, preserves sub/superscripts (`_{...}`, `^{...}`), and indexes every block with `[docXX:pXX_bYYY]`.
4. **Structural & Cross-Modal Audit**: Checks table rectangularity, equation parenthesis balance, and token-matched numerical consistency between body prose and table cells (`conflict_in_source`).
5. **Zero Fabrication**: Missing files, encrypted PDFs, image-only scans without `tesseract`, and garbled font layers (`\ufffd` / control characters) are logged in `uncertainty` with `human_handoff` paths and `status: "partial"` or `"failed"`.
