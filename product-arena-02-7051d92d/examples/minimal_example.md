# Minimal Usage Example (Illustrative Only)

## Input (`case.json` + `draft.md`)
```json
{
  "case_id": "example_01",
  "target_venue": "journal_article",
  "materials": { "manuscript": "draft.md" }
}
```
`draft.md`:
> With the rapid development of catalysis, the catalyst exhibit 95.2% yield [1].

## Command
```bash
python /skills/weekly-skill/scripts/polish_auditor.py --input-dir /input --output-dir /app/output
```

## Illustrative Output (`polished_manuscript.md`)
> Driven by recent advances in catalysis, the catalyst exhibits 95.2% yield [1].
