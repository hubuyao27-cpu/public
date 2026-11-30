# Minimal Example (Illustrative)

## Sample Input (`case.json`)
```json
{
  "case_id": "demo_case",
  "target_style": "GB/T 7714-2015",
  "manuscript_path": "manuscript.md",
  "library_paths": ["library.bib"]
}
```

## Sample Manuscript (`manuscript.md`)
```markdown
CO2 hydrogenation over Cu/ZnO/Al2O3 achieved optimal selectivity at 240 °C and 5 MPa.
```

## Sample BibTeX Fixture (`library.bib`)
```bibtex
@article{zhang2024kinetic,
  author = {Zhang, Wei and Liu, Yang},
  title = {Kinetic optimization of Cu/ZnO/Al2O3 catalysts at 240 C and 5 MPa},
  journal = {Applied Catalysis B: Environmental},
  year = {2024},
  volume = {342},
  pages = {123456},
  doi = {10.1016/j.apcatb.2023.123456},
  abstract = {Kinetic studies show Cu/ZnO/Al2O3 achieves optimal methanol selectivity at 240 C and 5 MPa.}
}
```

## Command
```bash
python /skills/weekly-skill/scripts/ledger_engine.py audit --case-dir /input --work-dir /app/work --output-dir /app/output
```
