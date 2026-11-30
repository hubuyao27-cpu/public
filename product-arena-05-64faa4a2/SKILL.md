---
name: methods-experiments-ledger-authoring
description: Provenance-grounded Methods & Experiments authoring Skill with deterministic Fact & Conflict Ledger ingestion, multi-seed statistical table synthesis, 6-element coverage audit, and numeric grounding gate.
---

# Methods & Experiments Ledger & Authoring Skill

Installed at `/skills/weekly-skill`. Designed for the Harbor DeepSeek Harness (`64` model requests, `900s` wall-clock, `16384` tokens/response).

## Runtime Contract & Paths
- **Input**: `/input/case.json` and `task.md` (read actual files; never assume content from filenames).
- **Workspace**: `/app/work` for `fact_ledger.json` and `verify_report.json`.
- **Output**: `/app/output/result.json` (preserving all `output_contract` fields and `case_id`) plus editable artifacts (`methods_experiments.md`, `parameter_table.md`, `baseline_tables.md`, `reproducibility_checklist.md`).

## Execution Workflow
1. **Ingest & Detect Cross-Source Conflicts**:
   ```bash
   python /skills/weekly-skill/scripts/ingest_ledger.py --case-json /input/case.json --out /app/work/fact_ledger.json
   ```
   Parses `.json`, `.yaml`/`.yml`, `.py` AST defaults, `.log`/`.txt` key-values & OOM/warn lines, `.csv` paths, and `.md` draft claims; detects cross-source conflicts and corrupt/empty files without crashing.
2. **Compute Multi-Seed Statistics & Synthesize Tables**:
   ```bash
   python /skills/weekly-skill/scripts/stats_and_tables.py --ledger /app/work/fact_ledger.json --case-dir /input --param-out /app/output/parameter_table.md --baseline-out /app/output/baseline_tables.md
   ```
   Generates `parameter_table.md` and Markdown + LaTeX (`booktabs`) `mean ± std` tables per `/skills/weekly-skill/resources/latex_table_patterns.md`.
3. **Author `/app/output/methods_experiments.md`**:
   - Follow `/skills/weekly-skill/resources/six_elements_rubric.md` (Method Steps, Experimental Setup, Parameters & Provenance, Datasets & Splits, Controlled Baselines & Stats, Reproducibility & Concrete Limitations).
   - Tag facts with `[src:<filename>]`. Resolve conflicts in favor of ground-truth configs/logs/code.
   - Never fabricate missing numbers; mark gaps with `[NEEDS_AUTHOR_CONFIRMATION: ...]` per `/skills/weekly-skill/resources/author_query_template.md`.
4. **Verify Numeric Grounding & 6-Element Coverage, then Emit `result.json`**:
   ```bash
   python /skills/weekly-skill/scripts/verify_and_emit.py verify --ledger /app/work/fact_ledger.json --draft /app/output/methods_experiments.md --out /app/work/verify_report.json
   python /skills/weekly-skill/scripts/verify_and_emit.py emit --case-json /input/case.json --ledger /app/work/fact_ledger.json --status complete --out /app/output/result.json
   ```
   Use `--status partial` if required materials are missing or corrupted.
5. **Self-Test**:
   ```bash
   python /skills/weekly-skill/scripts/verify_and_emit.py self-test
   ```
