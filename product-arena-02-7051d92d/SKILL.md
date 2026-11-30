---
name: academic-prose-polish-auditor
description: Academic language polishing and provenance auditing skill for grammar, Chinglish removal, multi-venue register alignment, glossary enforcement, numeric/citation locking, and hedge-strength conservation.
---

# Academic Prose Polishing & Provenance Auditor

## Runtime Contract & Environment
- **Skill install path**: `/skills/weekly-skill`
- **Input contract**: `/input/case.json` and `task.md` (plus referenced manuscript and glossary files under `/input`)
- **Working directory**: `/app/work`
- **Output contract**: `/app/output/result.json` (preserving `case_id`, `status`, `polished_text`, `change_records`, `fact_and_source_mapping`, `terminology_audit`, `uncertainty`, and `sources`), alongside `polished_manuscript.md`, `sentence_diff_report.md`, and `provenance_audit.json`.
- **Execution budget**: 64 model requests, 900 seconds, 16384 tokens per response (including reasoning).

## CLI Reference (Matches `--help`)
```bash
python /skills/weekly-skill/scripts/polish_auditor.py \
  --input-dir /input \
  --output-dir /app/output \
  --venue-profiles /skills/weekly-skill/resources/venue_profiles.json \
  --hedge-matrix /skills/weekly-skill/resources/hedge_causality_matrix.json

# Run built-in self-test
python /skills/weekly-skill/scripts/polish_auditor.py --self-test
```

### Flags
- `--input-dir`: Input directory containing `case.json` (default: `/input`)
- `--output-dir`: Output directory for deliverables (default: `/app/output`)
- `--venue-profiles`: Path to `venue_profiles.json` (default: `/skills/weekly-skill/resources/venue_profiles.json`)
- `--hedge-matrix`: Path to `hedge_causality_matrix.json` (default: `/skills/weekly-skill/resources/hedge_causality_matrix.json`)
- `--self-test`: Run built-in self-test

## Core Pipeline
1. **Pre-flight & Integrity Audit**: Detects missing referenced materials, conflicting glossary mappings, unbalanced LaTeX braces, `[TODO]` placeholders, `??` corrupt markers, and U+FFFD replacement characters without fabricating missing data.
2. **Multi-Venue Register & Chinglish Rewrite**: Applies `resources/venue_profiles.json` across `journal_article`, `grant_proposal`, `rebuttal`, and `thesis` registers.
3. **Numeric, Citation & Pointer Lock**: Enforces multiset equality of all numbers, `[1,2]` / `\cite{...}` citations, and `Fig.` / `Table` / `Eq.` pointers before accepting any sentence edit.
4. **Hedge-Strength Conservation**: Classifies epistemic strength (`tentative`, `moderate`, `strong`) via `resources/hedge_causality_matrix.json` and reverts edits that inflate tentative claims.
5. **Line-Anchored Provenance**: Emits `sentence_diff_report.md` and `provenance_audit.json` so every edit is auditable.
