# Citation Ledger Auditor

Harbor Skill for deterministic academic reference and citation management (`product-arena-03-429cc14d`).

## Capabilities
- **Fault-Tolerant Multi-Format Parsing**: BibTeX (with unclosed-brace isolation and `file:line` diagnostics), RIS, and CNKI/plain-text numbered references.
- **Explainable Deduplication**: Merges exact DOI matches and preprint/journal or bilingual duplicates while explicitly guarding against same-author/same-year false merges (`near_miss_kept_separate`).
- **Clause-Scoped Claim-Evidence Ledger**: Anchors uncited empirical claims at sentence level and verifies each citation against its local preceding clause using IDF-weighted lexical overlap.
- **Style Synchronization**: Supports `GB/T 7714-2015` (sequential numeric `[1]`) and `APA 7th` (author-year with `2023a`/`2023b` disambiguation).

## Files
- `SKILL.md`: Harbor agent instructions and runtime contract.
- `scripts/ledger_engine.py`: Zero-dependency Python 3.9+ CLI (`audit`, `--self-test`).
- `resources/style_rules.json`: Declarative formatting and DOI validation rules.
- `examples/minimal_example.md`: Minimal reproducible input/output example.
- `GITHUB_URL.txt`: Submission repository pointer.
