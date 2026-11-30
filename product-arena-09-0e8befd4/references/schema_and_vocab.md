# Schema, Controlled Vocabulary & Minimal Example

## Controlled Relation Vocabulary
`increases`, `decreases`, `stabilizes`, `achieves`, `yields`, `retains`, `causes`, `correlates_with`, `inhibits`, `catalyzes`, `outperforms`, `contradicts`, `not_reported`, `states`.

## Output Contract (`result.json`)
- `case_id`: Case identifier from `/input/case.json`.
- `status`: `"success" | "partial" | "unverifiable" | "refused"`.
- `nanopublications`: List of atomic Nanopublication objects (`nanopub_uri`, `claim_id`, `status`, `assertion`, `provenance`, `pubinfo`).
- `provenance_summary`: Counts, SHA-256 source nodes, `source_metadata`, `tables_parsed`, `controlled_vocabulary`.
- `uncertainty_and_gaps`: Explicit list of missing files, unreadable PDFs, table-prose conflicts, errata, and unreported parameters.
- `change_records`: Audit log of locator auto-corrections and normalization events.
- `formats`: Synchronized `jsonld_graph` (`@context`, `@graph`) and `trig_serialization` (validated TriG string inside JSON; no `.trig` files written on disk).

## Illustrative Example (Not Formal Case Output)
Input sentence:
> "At 473 K, Catalyst A achieves 0.42 g_MeOH and retains 94% selectivity."

Decomposed atomic assertions:
1. `Catalyst A achieves 0.42 g_MeOH` (`relation: "achieves"`, `conditions: ["At 473 K", "0.42 g_MeOH"]`)
2. `Catalyst A retains 94% selectivity` (`relation: "retains"`, `conditions: ["At 473 K", "94%"]`)
