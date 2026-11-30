---
name: literature-kg-provenance-builder
description: Incremental, provenance-anchored scientific literature knowledge graph builder with homonym/condition-conflict resolution, two-tier concept-instance alignment, and subgraph query export.
---

# Literature Knowledge Graph Construction Skill

## Purpose
Constructs an evidence-bound, incrementally updatable knowledge graph from independent scientific papers (`/input/case.json`, `corpus-manifest.json`, `primary-material.json`, `secondary-material.json`, `material.json`). Preserves monotonic node IDs (`E0001+`), links shared concepts via `INSTANCE_OF` while isolating experimental conditions, resolves homonyms and conflicts across 4 conflict classes, verifies verbatim JATS paragraph provenance, and exports `result.json`, `kg_export.json`, and `kg_summary.md`.

## Runtime & Budget Contract
- **Skill install path**: `/skills/weekly-skill`
- **Input path**: `/input/case.json` (plus `task.md`, `corpus-manifest.json`, `material.json`, and paper JSONs)
- **Work directory**: `/app/work` (`kg_state.json` persistent incremental state)
- **Output path**: `/app/output/result.json` (plus `kg_export.json` and `kg_summary.md`)
- **Execution budget**: 64 model requests, 900 seconds, 16384 tokens per response (including reasoning).

## CLI Usage
All commands and flags match `python /skills/weekly-skill/scripts/red_kg_cli.py --help`:

```bash
# Full build + conflict resolution + provenance verification + export
python /skills/weekly-skill/scripts/red_kg_cli.py \
  --input-dir /input \
  --work-dir /app/work \
  --output-dir /app/output

# Incrementally append a new paper while preserving existing node IDs
python /skills/weekly-skill/scripts/red_kg_cli.py \
  --input-dir /input \
  --work-dir /app/work \
  --output-dir /app/output \
  --incremental-add /path/to/new_paper.json

# Run built-in self-test
python /skills/weekly-skill/scripts/red_kg_cli.py --self-test
```

## Core Guarantees
1. **Strict Source Isolation**: Root DOI/title/authors belong only to `paper_1` and never bleed into `paper_2`.
2. **JATS Paragraph Positioning**: Every node and edge carries `source_id`, `paragraph_id` (JATS ID, never fabricated PDF page numbers), and a verbatim `quote`.
3. **Homonym & Condition Guard**: Shared generic terms align at `CONCEPT:` level via `INSTANCE_OF`, while distinct synthesis/experimental conditions and homonyms (e.g., `MPC` = Model Predictive Control vs Mesoporous Carbon) are blocked from merging.
4. **Honest Uncertainty**: Missing/corrupt files and unreported measurements produce `status: "partial"` or `unreported_or_undetermined` with zero fabricated data.
