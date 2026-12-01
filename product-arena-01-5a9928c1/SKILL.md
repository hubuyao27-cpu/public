---
name: scientific-literature-translator
description: >
  Glossary-locked, paragraph-aligned, auditable scientific literature translation skill.
  Use when asked to translate, align, or verify scientific papers, PDFs, or technical documents
  into bilingual Chinese-English outputs with strict terminology consistency, full paragraph
  coverage, preserved numbers/units/equations/citations/negations, and page-paragraph provenance.
---

# Scientific Literature Translator (Verifiable Bilingual Workflow)

Translate scientific literature into **verifiable, paragraph-aligned bilingual output** with locked terminology, preserved quantitative/logical relations, and explicit source provenance.

## When to Use
- Translating full papers, abstracts, methods, results, figure/table captions, or specific sections.
- Producing bilingual side-by-side translations with paragraph IDs, glossary enforcement, and verification checklists.
- Handling real PDFs or text inputs under `/input/case.json` and `/input/task.md` (or user-provided paths).

## Core Guarantees
1. **Terminology Stability (术语稳)**: Extract and lock a domain glossary (`glossary.json`) before translating; mechanically verify every segment uses the locked Chinese term.
2. **Paragraph Completeness (段落全)**: Segment source text into stable IDs (`P001`, `P002`, ...) with `page` and `section` metadata; audit for missing, merged, or duplicated segments.
3. **Relation Fidelity (关系准)**: Mechanically audit numbers, units, p-values, equations, figure/table references, citations, and negation/qualifier cues.
4. **Source Verifiability (可核验)**: Every translated segment links back to `(page, paragraph_id, source_excerpt)` and records translation rationale or `[UNCERTAIN: ...]` flags. Never fabricate missing text from unreadable/scanned pages.

---

## Execution Workflow

> **Runtime Paths (Harbor / Local)**:
> - Inputs: `/input/case.json` and `/input/task.md` (if present), plus any PDF/text files under `/input/`.
> - Working dir: `/app/work` (or `./work` locally).
> - Final outputs: `/app/output/` (must include `result.json` if `case.json` specifies `output_contract` or `case_id`).
> - Skill root: locate scripts relative to this `SKILL.md` (e.g., `/skills/weekly-skill/scripts/`).

### Step 1: Inspect Input & Boundaries
1. Read `/input/task.md` and `/input/case.json` (if present) to identify:
   - `case_id`, target files, requested scope (full paper vs. specific sections), target language, and `output_contract` fields.
2. Never assume PDF content from filenames or labels; inspect the actual files.

### Step 2: Extract & Segment Source Material
Run `scripts/extract_and_segment.py` on the input PDF or text/markdown file:

```bash
python3 scripts/extract_and_segment.py \
  --input /input/<paper.pdf> \
  --out-dir /app/work/extracted
```

Outputs in `/app/work/extracted/`:
- `segments.json`: Ordered list of segments with `id` (`P001`, `P002`, ...), `page`, `section_hint`, `kind` (`heading` | `paragraph` | `caption` | `equation` | `reference`), `text`, and `extracted_cues` (numbers, citations, fig/table refs).
- `extraction_report.json`: Page-level extraction status (`ok` | `empty_or_scanned` | `low_text`), tool used (`pymupdf` / `pdftotext` / `pypdf` / `plaintext`), and warnings.

**Exception Handling (Missing Text Layer / Scanned PDFs)**:
- If `extraction_report.json` flags `empty_or_scanned` pages:
  - Attempt OCR (`tesseract` / `ocr-tool`) or render pages (`pdftoppm`) if available and within budget.
  - If pages remain unreadable, **do not guess or fabricate content**. Record those pages in `uncertainty` and set segment status to `unreadable_page`.

### Step 3: Build & Lock Domain Glossary
Before translating body paragraphs, extract key domain terms (10–40 terms depending on length) from the title, abstract, and headings, and save `/app/work/glossary.json`:

```json
{
  "terms": [
    {
      "source": "specific surface area",
      "target": "比表面积",
      "aliases": ["SSA"],
      "pos": "noun",
      "note": "材料表征标准译名，全篇统一"
    }
  ]
}
```

Rules:
- Keep standard abbreviations/acronyms in parentheses on first occurrence, e.g., `比表面积（specific surface area, SSA）`.
- Do not change a locked term mid-paper unless a distinct sense is explicitly documented in `note`.

### Step 4: Translate Segment-by-Segment (Context-Carrying)
Translate `segments.json` in sequential chunks (e.g., 8–15 segments per batch), carrying the locked `glossary.json` and the previous 1–2 segments for cross-page/cross-column continuity.

Write `/app/work/translated_segments.json` as a JSON array of objects:

```json
[
  {
    "id": "P001",
    "page": 1,
    "section": "Abstract",
    "source_text": "...",
    "target_text": "...",
    "rationale": "保留因果限定与实验条件；术语按词表锁定",
    "uncertain": false,
    "uncertainty_note": ""
  }
]
```

**Translation Rules**:
- **Never omit** numbers, units, inequalities (`<`, `>`, `±`, `~`), negations (`not`, `no`, `without`, `unless`), or citation/figure markers (`[12]`, `Fig. 3a`, `Eq. (2)`).
- Preserve LaTeX/inline math expressions verbatim or in standard `$ ... $` notation.
- For ambiguous syntax, OCR noise, or truncated cross-page text, translate the verifiable part and append `[UNCERTAIN: <reason>]` with `"uncertain": true`.

### Step 5: Mechanical Verification & Self-Correction
Run `scripts/verify_translation.py`:

```bash
python3 scripts/verify_translation.py \
  --segments /app/work/extracted/segments.json \
  --translated /app/work/translated_segments.json \
  --glossary /app/work/glossary.json \
  --out /app/work/audit_report.json
```

The verifier checks:
1. **Coverage**: Missing, extra, or out-of-order segment IDs.
2. **Terminology Consistency**: Source segment contains a glossary term, but target segment lacks the locked translation.
3. **Numeric & Unit Preservation**: Numbers/percentages/p-values in source missing from target.
4. **Citation & Figure/Table/Equation Refs**: `[n]`, `Fig.`, `Table`, `Eq.` markers missing from target.
5. **Negation & Qualifier Cues**: Source negation/restriction words flagged if target lacks corresponding Chinese negation/restriction cues.

Fix any `ERROR` or high-severity `WARNING` items in `translated_segments.json` and re-run `verify_translation.py` until clean (or document remaining edge cases in `uncertainty`).

### Step 6: Assemble Final Deliverables
Run `scripts/assemble_output.py`:

```bash
python3 scripts/assemble_output.py \
  --case /input/case.json \
  --translated /app/work/translated_segments.json \
  --glossary /app/work/glossary.json \
  --audit /app/work/audit_report.json \
  --extraction /app/work/extracted/extraction_report.json \
  --out-dir /app/output
```

Outputs in `/app/output/`:
- `result.json`: Structured JSON matching `case.json` `output_contract` (if provided), with `case_id`, `status` (`success` | `partial` | `unable_to_determine`), `translation_summary`, `bilingual_segments`, `glossary`, `audit_metrics`, `sources`, `uncertainty`, and `limitations`.
- `bilingual_translation.md`: Clean paragraph-aligned bilingual Markdown with page/section anchors and verification notes.
- `glossary.md`: Markdown table of locked terms.
