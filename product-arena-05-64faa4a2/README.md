# Methods & Experiments Ledger & Authoring Skill

A Harbor-compliant Skill for authoring, auditing, and verifying academic **Methods & Experiments** sections from heterogeneous research artifacts (`config.yaml`/`json`, `model.py`, `train.log`, `eval_results.csv`, and draft notes).

## Components
- `SKILL.md`: Agent instructions & Harbor runtime contract.
- `scripts/ingest_ledger.py`: Builds `fact_ledger.json`, detects cross-source conflicts (e.g., draft vs. config/log, single-seed significance claims), and flags corrupt/empty files.
- `scripts/stats_and_tables.py`: Computes multi-seed `mean ± std` summaries from CSVs and generates `parameter_table.md` and `baseline_tables.md` (Markdown + LaTeX `booktabs`).
- `scripts/verify_and_emit.py`: Audits 6-element coverage, placeholder hygiene, and numeric grounding against `fact_ledger.json`, then emits `/app/output/result.json`.
- `resources/`: `six_elements_rubric.md`, `author_query_template.md`, `conflict_rules.yaml`, `latex_table_patterns.md`.
- `examples/minimal_example.md`: Minimal end-to-end invocation example.

## Dependencies
Python 3.10+ standard library only (zero external packages required).
