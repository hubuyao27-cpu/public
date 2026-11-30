---
name: nanopublication-atomic-provenance-harbor
description: Atomic scientific claim decomposition, verbatim evidence binding, PROV-O provenance-graph verification, locator auto-correction, table-prose conflict auditing, and multi-format (JSON-LD, TriG-in-JSON, Markdown) Nanopublication Skill for Harbor.
---

# Nanopublication Atomic Provenance & Multi-Format Harbor Skill

## Purpose
Transform scientific reading materials into **atomic, independently falsifiable Nanopublications** with:
1. **Atomic claim decomposition** (splitting compound, causal, and comparative clauses while preserving experimental conditions).
2. **Verbatim evidence binding & locator auto-correction** (exact `source_path`, `section`, `line_start`, `line_end`, `char_start`, `char_end`, plus automatic re-anchoring logged in `change_records`).
3. **Table-vs-prose & erratum conflict auditing** (never silently overwriting contested numbers).
4. **PROV-O provenance graph & multi-format export** (JSON-LD `@graph`, syntax-checked TriG-in-JSON string, and human-auditable Markdown `traceability_report.md`).

## Runtime & Harbor Environment
- **Skill path**: `/skills/weekly-skill`
- **Inputs**: `/input/case.json` and `task.md` (plus referenced material files)
- **Working directory**: `/app/work`
- **Output directory**: `/app/output` (primary deliverable: `/app/output/result.json`, plus `/app/output/traceability_report.md`)
- **Execution budget**: 64 model requests, 900 seconds, 16384 tokens per response (including reasoning). Save partial results early; never fabricate missing files or unreadable PDF text.

## Workflow
1. **Inspect `/input/case.json` & `task.md`**: Read `output_contract.required_fields`, `source_metadata`, and `materials`. Compute SHA-256 hashes for readable files; flag missing files or image-only/corrupt PDFs immediately in `uncertainty_and_gaps`.
2. **Parse prose & Markdown tables**: Extract prose sentences and Markdown table rows separately, then cross-check numeric values across prose, tables, and erratum notices.
3. **Decompose into atomic claims**: Split compound clauses (`and simultaneously`, `whereas`, `while`, `because`, `;`) into single-predicate assertions mapped to the controlled relation vocabulary (`references/schema_and_vocab.md`), preserving experimental conditions.
4. **Bind evidence & auto-correct locators**: Anchor each assertion to its minimal sufficient verbatim quote and exact character/line offsets; log any drifted-locator re-anchoring in `change_records`.
5. **Validate graph & export**: Run PROV-O graph reachability and TriG-in-JSON syntax checks, then write `/app/output/result.json` and `/app/output/traceability_report.md`.

## CLI Usage
All commands are executed via `python /skills/weekly-skill/scripts/np_graph_engine.py`:

```bash
# Run full Harbor pipeline on /input/case.json
python /skills/weekly-skill/scripts/np_graph_engine.py run --case-json /input/case.json --output-dir /app/output --work-dir /app/work

# Decompose a compound sentence into atomic claims
python /skills/weekly-skill/scripts/np_graph_engine.py decompose --text "A increases X and simultaneously reduces Y."

# Verify and auto-correct locators in an existing result.json
python /skills/weekly-skill/scripts/np_graph_engine.py verify-locators --result /app/output/result.json --materials-dir /input

# Check PROV-O graph reachability and TriG-in-JSON syntax
python /skills/weekly-skill/scripts/np_graph_engine.py graph-check --result /app/output/result.json

# Export Markdown traceability report from result.json
python /skills/weekly-skill/scripts/np_graph_engine.py export-formats --result /app/output/result.json --out-dir /app/output

# Run built-in self-test
python /skills/weekly-skill/scripts/np_graph_engine.py --self-test
```

## Failure & Uncertainty Handling
- **Missing material**: Recorded as `missing_material` in `uncertainty_and_gaps`; `status` becomes `"partial"` or `"unverifiable"`.
- **Corrupt / scanned PDF without text layer**: Never fabricate content; record `corrupt_or_unreadable_pdf` and specify OCR/human takeover.
- **Table/prose/erratum conflict**: Keep conflicting values visible, mark affected claims `status: "contested"`, and log details in `uncertainty_and_gaps`.
