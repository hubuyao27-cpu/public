# Minimal Invocation Example (Illustrative Only)

Given `/input/case.json` referencing `materials/config.json` and `materials/eval_results.csv`:

```bash
python /skills/weekly-skill/scripts/ingest_ledger.py --case-json /input/case.json --out /app/work/fact_ledger.json
python /skills/weekly-skill/scripts/stats_and_tables.py --ledger /app/work/fact_ledger.json --case-dir /input --param-out /app/output/parameter_table.md --baseline-out /app/output/baseline_tables.md
python /skills/weekly-skill/scripts/verify_and_emit.py verify --ledger /app/work/fact_ledger.json --draft /app/output/methods_experiments.md --out /app/work/verify_report.json
python /skills/weekly-skill/scripts/verify_and_emit.py emit --case-json /input/case.json --ledger /app/work/fact_ledger.json --status complete --out /app/output/result.json
```

Expected `/app/output/result.json` structure (illustrative):
```json
{
  "case_id": "example-01",
  "status": "complete",
  "sources": ["materials/config.json", "materials/eval_results.csv"],
  "uncertainty": [],
  "change_records": []
}
```
