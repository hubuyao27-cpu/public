# Minimal Usage Example (Synthetic Demo)

## 1. Input (`/input/assay.csv`)
```text
Sample_ID,Date,Element,Conc,Temp,Batch
" S-001 ",2025/03/01,Na,"12.5 mg/L","25.0 ± 1.5 °C",B1
"s-001",2025-03-01,Na,"12.5 μg/mL","25.0 ± 1.5 °C",B1
"S-002",2025.03.02,K,"<0.05 mg/L","20–30 °C",B1
"S-003",2025-03-03,Ca,"0.00","0 °C",B2
"S-004",2025-03-04,Mg,"−999","ND",B2
```

## 2. Declarative Run (`/app/work/rules.json`)
```json
{
  "case_id": "SYN-CLEAN-V4",
  "primary_source": "/app/work/snapshots/assay.csv",
  "output_path": "/app/output/cleaned_table.csv",
  "primary_keys": ["Sample_ID", "Batch"],
  "format_rules": {"date_columns": ["Date"]},
  "missing_semantics": {"exclude_columns": ["Element"], "preserve_zero_literal": true},
  "unit_conversions": {
    "Conc": {"source_unit": "mg/L", "target_unit": "mg/L", "precision_digits": 3},
    "Temp": {"source_unit": "°C", "target_unit": "K", "precision_digits": 2}
  },
  "qc_rules": {"Conc": {"min": 0, "max": 1000, "allow_zero": true, "action": "flag_only", "reason": "Ceiling."}},
  "duplicate_policy": {"key_columns": ["Sample_ID", "Batch"], "sort_output": true}
}
```
```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
python3 -B "$SKILL_DIR/scripts/inspect_inputs.py" --input-dir /input --work-dir /app/work
python3 -B "$SKILL_DIR/scripts/clean_engine.py" --rules /app/work/rules.json --work-dir /app/work --out-dir /app/output
python3 -B "$SKILL_DIR/scripts/verify_and_emit.py" --work-dir /app/work --out-dir /app/output --case /input/case.json
```
Result: `Na` preserved; `S-001`/`s-001` dedup (`12.500`, `298.15 ± 1.50`); `S-002` `<0.050` (`below_lod`) & `293.15–303.15`; `S-003` `0.000` & `273.15`; `S-004` blanks `−999`/`ND`; exit `0`.

## 3. Hybrid (`import clean_engine`)
```python
import sys; sys.path.insert(0, "/skills/weekly-skill/scripts")
import clean_engine as ce
assert ce.convert_unit_text("25.0 ± 1.5 °C", target_unit="°F", precision_digits=1)["value"] == "77.0 ± 2.7"
```
Audit: `python3 -B "$SKILL_DIR/scripts/verify_and_emit.py" --cleaned-csv /app/output/custom.csv --work-dir /app/work --out-dir /app/output --case /input/case.json`
