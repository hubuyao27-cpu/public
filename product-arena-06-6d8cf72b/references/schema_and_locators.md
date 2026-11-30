# Schema & Locator Grammar

## Canonical Locator Format
Every extracted section, parameter, table row, or claim MUST carry a deterministic locator:
- Text/Section block: `<filename>#p<page>:sec=<section_slug>`
- Table row: `<filename>#p<page>:sec=<section_slug>:table=<table_idx>:row=<row_idx>`
- Unavailable source: `<relative_path>`

## `result.json` Required Structure
- `case_id` (string): Must match `/input/case.json`.
- `status` (string): `"ok"` | `"partial"` | `"blocked"`.
- `sources` (list): Per-file health (`ok`, `missing`, `corrupt`, `empty`), SHA-256, page count, parser backend.
- `sections` (list): Section-aligned summaries with canonical locators.
- `parameters` (list): Extracted experimental/methodological parameters with values, units, locators, and verbatim quotes.
- `claims` (list): Evidence-anchored findings with `locator` and `evidence_quote`.
- `conflicts` (list): Internal (same-doc) or cross-document numerical/methodological discrepancies with `source_a`, `source_b`, `locator_a`, `locator_b`, and `detail`.
- `unreported` (list): Explicitly disclosed unstudied/unreported items + unavailable source notices.
- `uncertainty` (list): Explicit boundary/confidence notes.
