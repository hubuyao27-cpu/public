# `sci-multistep-data-analysis` (`agent-6aefb2fd`)

Ultralight, zero-wrapper Skill (≤ 35 KB) for multistep scientific data analysis. Two transparent utilities (`inspect_case.py`, `audit_output.py`) pair with a concise expert checklist so the Agent writes standalone Python using `pandas`, `numpy`, `scipy`, `statsmodels`, `matplotlib`, and `sqlite3`.

## Files
- `SKILL.md` — 3-step workflow & expert redlines (55–65 lines)
- `scripts/inspect_case.py` — Read-only contract, tabular, SQLite (`typeof()`), env & CJK font profiler
- `scripts/audit_output.py` — Advisory (`exit 0`) contract, numeric back-fill, PNG & SHA-256 auditor
- `examples/minimal_example.md` — Labeled synthetic example
- `SUBMISSION.md` / `GITHUB_URL.txt` — Summary & public link

## Quick Start
```bash
SKILL_DIR="/skills/weekly-skill"
mkdir -p /app/work /app/output/figures
python3 -B "$SKILL_DIR/scripts/inspect_case.py" --input-dir /input --out /app/work/case_brief.json
python3 -B /app/output/run_analysis.py
python3 -B "$SKILL_DIR/scripts/audit_output.py" --case /input/case.json --output-dir /app/output --facts /app/work/facts.json --case-brief /app/work/case_brief.json --out /app/work/audit_report.json
```
Python 3.10+ (`numpy`, `pandas`, `scipy`, `statsmodels`, `matplotlib`; optional `openpyxl`, `Pillow`). Offline, text-only, `sys.dont_write_bytecode = True`.
