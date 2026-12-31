# `sci-multistep-data-analysis` (`agent-6aefb2fd`)

Lean, zero-DSL 3-script Skill for multistep scientific data analysis (case/SQLite profiling, importable `analysis_kit` library for reversible cleaning, assumption-checked stats, sensitivity analysis & 300-DPI visual QA, and non-blocking report/contract reconciliation).

## Package Structure

- `SKILL.md` — Concise 3-step Agent workflow (≤ 75 lines)
- `SUBMISSION.md` — Motivation, lean architecture & verified test summary
- `GITHUB_URL.txt` — Public repository link
- `resources/statistical_routing_matrix.json` — Assumption checks, routing & effect sizes
- `examples/minimal_example.md` — Labeled synthetic illustrative walkthrough
- `scripts/inspect_case.py` — Step 1: Contract, tabular & read-only SQLite profiler (`.json` + `.md`)
- `scripts/analysis_kit.py` — Step 2: Cleaning, read-only SQL, stats, sensitivity & 300-DPI plot library
- `scripts/audit_output.py` — Step 3: Non-blocking (`exit 0`) contract, numeric back-fill & PNG auditor

## Dependencies & Quick Start

Requires Python 3.10+ (`numpy`, `pandas`, `scipy`, `matplotlib`; optional `openpyxl`). Offline-ready; zero network/API keys.

```bash
SKILL_DIR="/skills/weekly-skill"
mkdir -p /app/work /app/output/figures
python3 -B "$SKILL_DIR/scripts/inspect_case.py" --case /input/case.json --task /input/task.md --input-dir /input --out /app/work/case_brief.json
python3 -B /app/output/run_analysis.py
python3 -B "$SKILL_DIR/scripts/audit_output.py" --case-brief /app/work/case_brief.json --output-dir /app/output --work-dir /app/work --out /app/work/output_audit.json
```

## Safety Guarantees

- **Read-only inputs**: Raw files are never mutated; SQLite enforces `?mode=ro` + `PRAGMA query_only=ON` and single `SELECT`/`WITH` queries only.
- **No silent distortion**: Sentinels (`-999`, `NA`) and `<LOD`/`ND` are separated from true `0`; `group_cols`/`id_cols` preserve literal `"None"`/`"NA"`/`"ND"`; mixed units raise `MIXED_UNITS_DETECTED`.
- **Strict RFC 8259 JSON & hygiene**: All scripts set `sys.dont_write_bytecode = True`, reject/sanitize `NaN`/`Infinity`, and `audit_output.py` always exits `0`.
