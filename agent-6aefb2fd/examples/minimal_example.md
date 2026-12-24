# Minimal Illustrative Example (`sci-multistep-data-analysis`)

> **Disclaimer**: Synthetic illustrative example demonstrating the 3-step `analysis_kit` workflow; NOT an official benchmark case.

## 1. Synthetic Input (`/input/catalyst_trials.csv`)

11 raw rows (10 unique IDs + 1 case/whitespace duplicate `"s-02 "`, sentinel `-999`, censored `<0.05`, true `0`, high outlier `88.0`):

```csv
sample_id,group,yield_mg_L,temp_C
S-01,Control,12.4,25
S-02,Control,11.8,25
s-02 ,Control,11.8,25
S-03,Control,-999,25
S-04,Control,0,25
S-05,Control,13.1,25
S-06,CatalystA,24.6,25
S-07,CatalystA,<0.05,25
S-08,CatalystA,26.1,25
S-09,CatalystA,25.4,25
S-10,CatalystA,88.0,25
```

## 2. Step 1 — Inspect Case & Contract

```bash
python3 -B "$SKILL_DIR/scripts/inspect_case.py" \
  --case /input/case.json --task /input/task.md --input-dir /input --out /app/work/case_brief.json
```

## 3. Step 2 — Reproducible `/app/output/run_analysis.py`

```python
import sys
sys.dont_write_bytecode = True
sys.path.insert(0, "/skills/weekly-skill/scripts")
import analysis_kit as ak

rec = ak.ProvenanceRecorder(seed=42)
raw = ak.load_table("/input/catalyst_trials.csv", rec=rec)
cleaned, no_out, ca = ak.clean_table(
    raw, id_cols=["sample_id"], group_cols=["group"],
    dedup_keys=["sample_id"], dedup_keep="first",
    outlier_method="iqr", outlier_action="flag",
    out_csv="/app/output/cleaned_data.csv", rec=rec,
)
u = {"yield_mg_L": "mg/L"}
desc = ak.describe_vars(cleaned, ["yield_mg_L"], group="group", units=u, rec=rec)
grp = ak.compare_groups(cleaned, target="yield_mg_L", group="group", units=u, rec=rec)
sens = ak.run_sensitivity(
    ak.compare_groups, {"no_outliers": no_out}, primary_result=grp,
    target="yield_mg_L", group="group", units=u, rec=rec, name="yield_vs_outliers",
)
ak.plot_chart(cleaned, "group", "/app/output/figures/fig1_yield.png", x="group", y="yield_mg_L", ylabel="Yield (mg/L)", rec=rec)
rec.save_facts("/app/work/analysis_facts.json")
```

Run: `python3 -B /app/output/run_analysis.py`

## 4. Step 3 — Advisory Audit & Expected Excerpt

```bash
python3 -B "$SKILL_DIR/scripts/audit_output.py" \
  --case-brief /app/work/case_brief.json --output-dir /app/output --work-dir /app/work --out /app/work/output_audit.json
```

Illustrative `analysis_facts.json` excerpt:
```json
{
  "cleaning_audits": {"main": {"raw_shape": [11, 4], "cleaned_shape": [10, 6], "no_outliers_shape": [9, 6]}},
  "facts": {"group.yield_mg_L_by_group.p_value": {"value": 0.028571, "unit": "p"}, "group.yield_mg_L_by_group.cliffs_delta": {"value": 1.0, "unit": "delta"}}
}
```
Auditor output: `[audit_output] files=4 advisories(high=0, med=0) backfill=10/10 -> /app/work/output_audit.json`
