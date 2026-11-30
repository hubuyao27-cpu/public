# Minimal Illustrative Example (Not a Formal Case Output)

## Illustrative Input (`/input/case.json`)
```json
{
  "case_id": "example_01",
  "references": [
    {"id": "chen_2023", "method_route": "dense", "year": 2023, "metrics": {"recall": "82.5%"}, "limitations": "High index RAM"},
    {"id": "wang_2024", "method_route": "sparse", "year": 2024, "metrics": {"recall": "79.0%"}, "limitations": "Vocabulary mismatch"}
  ],
  "paper_metrics": {"recall": "86.1%"}
}
```

## Illustrative CLI Invocation
```bash
python /skills/weekly-skill/scripts/intro_workbench.py ingest --case /input/case.json --work /app/work
python /skills/weekly-skill/scripts/intro_workbench.py taxonomy --corpus /app/work/corpus.json --work /app/work
python /skills/weekly-skill/scripts/intro_workbench.py audit --corpus /app/work/corpus.json --taxonomy /app/work/taxonomy_matrix.json --draft /app/work/draft.md --out /app/work/provenance_audit.json
python /skills/weekly-skill/scripts/intro_workbench.py export --case /input/case.json --corpus /app/work/corpus.json --taxonomy /app/work/taxonomy_matrix.json --draft /app/work/draft.md --audit /app/work/provenance_audit.json --out-dir /app/output
```

## Illustrative Output (`/app/output/result.json`)
```json
{
  "case_id": "example_01",
  "status": "success",
  "sources": 2,
  "uncertainty": []
}
```
