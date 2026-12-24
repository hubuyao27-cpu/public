# `sci-data-viz` — Ultra-Light Scientific Data Visualization Skill

Minimal, transparent, zero-wrapper skill for reproducible publication-grade figures with native `pandas`/`numpy`/`scipy`/`matplotlib`/`sqlite3`.

| Path | Role |
| :--- | :--- |
| `SKILL.md` | 60-line 3-step workflow & expert plotting rules |
| `scripts/inspect_case.py` | Read-only case/contract/SQLite/tabular & font inspector |
| `scripts/audit_output.py` | Advisory auditor (`exit 0`): `result.json`, PNG/PDF/SVG, significance & leakage |
| `SUBMISSION.md` | Summary (好任务 / 好作品 / 好效果) |
| `GITHUB_URL.txt` | Public GitHub link |

## Usage
```bash
python3 -B scripts/inspect_case.py --input-dir /input --out /app/work/case_brief.json
# Write & run standalone /app/output/plot_figures.py
python3 -B scripts/audit_output.py --case /input/case.json --output-dir /app/output --out /app/work/audit_report.json
```

Python `3.10+` with `pandas`, `numpy`, `matplotlib`, `Pillow` (optional `scipy`, `pymupdf`, `openpyxl`). Outputs: `>=300 DPI PNG`, TrueType `PDF`/`SVG`, `*_manifest.json`, strict RFC 8259 `result.json`.
