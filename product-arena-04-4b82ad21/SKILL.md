---
name: intro-related-work-taxonomy-auditor
description: >
  CARS-structured Introduction and Related Work writing and verification skill.
  Combines multi-format corpus & inline BibTeX ingestion, thematic taxonomy matrix
  generation, gap derivation, numeric/citation/contribution auditing, and Harbor
  result packaging. Trigger when drafting, revising, structuring, or auditing
  academic Introductions, Related Work sections, literature comparisons, research
  gaps, or contribution statements.
---

# Introduction & Related Work: CARS + Taxonomy & Provenance Skill

## 1. Harbor Runtime Contract
- **Skill directory**: `/skills/weekly-skill`
- **Inputs**: `/input/case.json` and `task.md` (plus referenced paper notes, drafts, or PDFs).
- **Working directory**: `/app/work`
- **Outputs**: `/app/output/result.json` (preserving all `output_contract` fields + `case_id`, `status`, `sources`, `uncertainty`, `change_records`) along with editable `/app/output/manuscript.md`, `/app/output/taxonomy_matrix.md`, and `/app/output/provenance_audit.json`.
- **Execution budget**: 64 model requests, 900 seconds, 16384 tokens per response (including reasoning). Save honest partial deliverables early; never fabricate missing metrics, citations, or experimental results.

## 2. Four-Pillar Writing Standard
1. **立得住 (Grounded Background — CARS Move 1)**: Open with concrete domain lineage, problem formulation, and operational constraints. Ban empty filler ("近年来受到广泛关注", "随着…的快速发展", "in recent years", "has attracted widespread attention").
2. **分得清 (Thematic Related Work — Taxonomy Matrix)**: Group prior works by `method_route` or `problem_setting`, never chronological paper-by-paper summaries. Compare works on shared axes: setting, dataset/eval, key metrics, applicability, and limitations.
3. **说得实 (Derived Research Gaps — CARS Move 2)**: Derive each gap from shared limitations or same-route conflicting results in `/app/work/taxonomy_matrix.md`. Tag unverified authorial judgments `[AUTHOR_JUDGMENT]`.
4. **对得上 (Aligned Contributions — CARS Move 3)**: Map every contribution bullet 1-to-1 to concrete method modules, figures/tables (`Fig.`, `Table`, `图`, `表`), and verified metrics. Tag missing/unconfirmed items `[NEEDS_CONFIRMATION]`, `[MISSING_MATERIAL]`, or `[CONFLICT]`.

## 3. Unified CLI Workbench
All operations use `/skills/weekly-skill/scripts/intro_workbench.py` (Python 3 stdlib; optional `pypdf`/`PyPDF2` fallback for PDFs):

```bash
# 1. Ingest /input/case.json, attached files, and inline BibTeX into /app/work/corpus.json
python /skills/weekly-skill/scripts/intro_workbench.py ingest --case /input/case.json --work /app/work

# 2. Build /app/work/taxonomy_matrix.json and /app/work/taxonomy_matrix.md
python /skills/weekly-skill/scripts/intro_workbench.py taxonomy --corpus /app/work/corpus.json --work /app/work

# 3. Audit draft markdown (citations, numeric %, evidence anchors, cliches)
python /skills/weekly-skill/scripts/intro_workbench.py audit --corpus /app/work/corpus.json --taxonomy /app/work/taxonomy_matrix.json --draft /app/work/draft.md --out /app/work/provenance_audit.json

# 4. Export /app/output/result.json and editable artifacts
python /skills/weekly-skill/scripts/intro_workbench.py export --case /input/case.json --corpus /app/work/corpus.json --taxonomy /app/work/taxonomy_matrix.json --draft /app/work/draft.md --audit /app/work/provenance_audit.json --out-dir /app/output

# 5. Self-test (runs full 4-stage pipeline on built-in synthetic fixtures)
python /skills/weekly-skill/scripts/intro_workbench.py selftest
```

## 4. Quality Checklist & Exception Handling
- Review [cars_checklist.md](resources/cars_checklist.md) before finalizing the draft.
- **Missing or corrupt files**: Logged in `ingest_issues` and `uncertainty`; pipeline continues with available materials and sets `status: "partial"` (or `"failed"` only if zero usable draft/sources exist).
- **Same-route metric conflicts**: Surfaced in `conflicts` and `uncertainty`; draft must report both values with source IDs.
- **Language & citation style**: Match `task.md` / `case.json` language (`zh`, `en`, or bilingual); use `[CITE:key]` placeholders so every citation is deterministically verified.
