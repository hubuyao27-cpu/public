# Minimal Example (`sci-multistep-data-analysis`)
> Synthetic example only — NOT an official benchmark case.

Input (`/input/trials.csv`):
```csv
sample_id,group,yield_mg_L
S01,None,0
S02,None,12.4
S03,None,-999
S04,CatA,24.8
S05,CatA,<0.05
S06,CatA,26.1
```

Steps:
1. `python3 -B "$SKILL_DIR/scripts/inspect_case.py" --input-dir /input --out /app/work/case_brief.json`
2. Write standalone `/app/output/run_analysis.py`:
```python
import json, sys; sys.dont_write_bytecode = True
import pandas as pd; from scipy import stats
df = pd.read_csv("/input/trials.csv", keep_default_na=False, na_values=[""])
y = pd.to_numeric(df["yield_mg_L"].replace({"-999": None, "<0.05": None}), errors="coerce")
g0, g1 = y[df["group"] == "None"].dropna(), y[df["group"] == "CatA"].dropna()
_, p = stats.mannwhitneyu(g1, g0)
open("/app/work/facts.json", "w").write(json.dumps({"p_value": round(float(p), 6)}, allow_nan=False))
```
3. `python3 -B "$SKILL_DIR/scripts/audit_output.py" --case /input/case.json --output-dir /app/output --facts /app/work/facts.json --out /app/work/audit_report.json`
