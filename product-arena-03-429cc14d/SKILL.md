---
name: citation-ledger-auditor
description: Deterministic academic reference parser, explainable deduplication graph, sentence/clause-level claim-evidence ledger, and Harbor-compliant citation synchronizer for GB/T 7714-2015 and APA 7th.
---

# Citation Ledger Auditor (`citation-ledger-auditor`)

A low-friction, provenance-first Harbor Skill installed at `/skills/weekly-skill` for academic manuscript citation insertion, sequential renumbering, explainable deduplication, `GB/T 7714-2015` / `APA 7th` formatting, and clause-level claim-evidence verification.

## Runtime Contract & Execution Budget
- **Skill path**: `/skills/weekly-skill`
- **Inputs**: `/input/case.json` and `task.md` (with manuscript and bibliography files in `/input/`)
- **Working directory**: `/app/work`
- **Outputs**: `/app/output/result.json` (containing `case_id` and all `output_contract` fields), `/app/output/manuscript_edited.md`, `/app/output/bibliography.md`, `/app/output/audit_ledger.json`
- **Budget**: 64 model requests, 900 seconds, 16384 tokens per response. Save partial deliverables early; never fabricate missing DOIs, years, or bibliographic metadata.

## Workflow
1. **Inspect**: Read `/input/case.json` and `task.md` to confirm `target_style`, `manuscript_path`, and `library_paths`.
2. **Run Deterministic Ledger Engine**:
   ```bash
   python /skills/weekly-skill/scripts/ledger_engine.py audit --case-dir /input --work-dir /app/work --output-dir /app/output
   ```
3. **Review Audit Ledger**: Check `/app/output/audit_ledger.json` and `result.json["uncertainties_and_manual_review"]` for:
   - `CLAIM_MISMATCH`: Clause-level claim lacks evidence in the cited paper's title/abstract
   - `DANGLING_KEY`: Unresolved in-text citation marker
   - `PARSE_CORRUPT`: Fault-isolated syntax error with `file:line` location
   - `MISSING_METADATA` / `INVALID_DOI_FORMAT`: Incomplete or malformed bibliographic fields
   - `near_miss_kept_separate`: Same-author/same-year pairs intentionally kept distinct
4. **Self-Test**:
   ```bash
   python /skills/weekly-skill/scripts/ledger_engine.py --self-test
   ```

## CLI Reference (`ledger_engine.py`)
- `ledger_engine.py audit --case-dir <dir> --work-dir <dir> --output-dir <dir>`: Execute full parsing, deduplication, clause-level claim-evidence verification, synchronization, and output generation.
- `ledger_engine.py --self-test`: Run built-in unit & regression tests and exit 0 on pass.
