---
name: scientific-literature-translator
description: Structural scientific literature translation Skill with terminology glossary locking, LaTeX/unit/citation/table parity verification, logical polarity auditing, and graceful partial degradation.
---

# Scientific Literature Translator

A structural parsing, notation-locking, and verification-driven Skill for translating scientific literature into paragraph-aligned bilingual deliverables with full source anchoring.

## Harbor Runtime Contract
- **Installed Skill Path**: `/skills/weekly-skill`
- **Inputs**: `/input/case.json` and `/input/task.md` (with material files resolved relative to `/input/`)
- **Working Directory**: `/app/work`
- **Output Path**: `/app/output/result.json` (preserving `case_id` and all `output_contract.required_fields`)
- **Execution Budget**: `64` model requests, `900` seconds wall-clock, `16384` tokens per response (including reasoning)

## Workflow
1. **Extract & Lock (`/app/work/extracted.json`)**:
   Parse `/input/case.json` and all available materials (`.txt`, `.md`, `.pdf`, `.json` glossary seeds). Extracts title/section/page/paragraph anchors, cross-page continuations, table schemas, candidate domain acronyms, LaTeX formulas, numbers, citations, and logical polarity cues. Missing or unreadable materials are logged in `uncertainty` without aborting.
   ```bash
   python /skills/weekly-skill/scripts/harbor_translator.py extract --case /input/case.json --out /app/work/extracted.json
   ```
2. **Translate with Glossary & Structural Locks**:
   Produce `/app/work/translations.json` (`{"glossary": {...}, "segments": [{"segment_id": "...", "target_text": "...", "rationale": "..."}]}`), ensuring:
   - Locked glossary terms are used consistently across title, abstract, body, captions, and tables.
   - All LaTeX math (`$...$`, `$$...$$`), chemical formulas, numeric values, units, table dimensions, and citations (`[1]`, `Eq. (4)`) are preserved verbatim.
   - Negations, concessions, and boundary conditions (`not`, `unless`, `must not exceed`, `does NOT hold`) retain exact logical polarity.
   - Degraded spans (`[OCR_CORRUPT: ...]`, `[TRUNCATED ...]`) are preserved and never fabricated.
3. **Audit & Assemble (`/app/output/result.json`)**:
   Verify formula, citation, numeric, polarity, glossary, and table shape parity; generate `manual_review_checklist`; and write `/app/output/result.json`.
   ```bash
   python /skills/weekly-skill/scripts/harbor_translator.py audit --extracted /app/work/extracted.json --translations /app/work/translations.json --out /app/output/result.json
   ```
4. **Self-Test**:
   ```bash
   python /skills/weekly-skill/scripts/harbor_translator.py selftest
   ```

## CLI Reference
Run `python /skills/weekly-skill/scripts/harbor_translator.py --help` to inspect all subcommands (`extract`, `audit`, `selftest`) and flags (`--case`, `--out`, `--extracted`, `--translations`).

## Zero False Blockers & Uncertainty Policy
- Missing files or empty PDF text layers -> set `status` to `"partial"`, record in `sources` and `uncertainty`, and translate all recoverable segments.
- Unreadable OCR or truncated boundaries -> flag in `uncertainty` and `manual_review_checklist`; never invent missing numbers or clauses.
