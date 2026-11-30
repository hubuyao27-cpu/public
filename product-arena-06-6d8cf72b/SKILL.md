---
name: weekly-skill
description: Deep multi-format literature ingestion, evidence-anchored JSONL/Markdown knowledge cards, and cross-document/internal conflict detection with anchor integrity verification.
---

# Deep Literature Knowledge Card & Cross-Document Verification (Red)

## Purpose
Transform heterogeneous scientific materials (`.pdf`, `.md`, `.txt`, `.docx`, `.xlsx`, `.csv`, `.json`) into section-aligned, evidence-anchored Knowledge Cards (`knowledge_card.md` + `/app/work/claims.jsonl`) and a contract-verified `/app/output/result.json` with automated internal/cross-document conflict detection and verbatim anchor verification.

## Harbor Runtime Contract
- **Skill location**: `/skills/weekly-skill`
- **Inputs**: `/input/case.json`, `/input/task.md`, and material files referenced in `case.json`.
- **Working directory**: `/app/work` (stores `corpus_index.json` and `claims.jsonl`).
- **Outputs**: `/app/output/result.json` (includes `case_id` and all `output_contract.required_fields`, `status`, `sources`, `uncertainty`) and `/app/output/knowledge_card.md`.
- **Execution budget**: 64 model requests, 900 seconds wall-clock, 16384 tokens per response (including reasoning). Run deterministic extraction first to preserve token/request budget, then refine with targeted LLM synthesis.

## CLI Workflow (`harbor_lit.py`)
1. **One-shot pipeline (recommended first step)**:
   ```bash
   python /skills/weekly-skill/scripts/harbor_lit.py run-all --case /input/case.json --work-dir /app/work --out-dir /app/output
   ```
   Executes `ingest` -> `build-cards` -> `compare-verify` and writes early partial deliverables to `/app/output/result.json` and `/app/output/knowledge_card.md`.
2. **Individual stages**:
   - **Ingest**:
     ```bash
     python /skills/weekly-skill/scripts/harbor_lit.py ingest --case /input/case.json --out /app/work/corpus_index.json
     ```
   - **Build knowledge cards & JSONL claim index**:
     ```bash
     python /skills/weekly-skill/scripts/harbor_lit.py build-cards --corpus /app/work/corpus_index.json --out-jsonl /app/work/claims.jsonl --out-md /app/output/knowledge_card.md
     ```
   - **Compare & verify**:
     ```bash
     python /skills/weekly-skill/scripts/harbor_lit.py compare-verify --case /input/case.json --corpus /app/work/corpus_index.json --claims /app/work/claims.jsonl --out-json /app/output/result.json
     ```
3. **Self-test**:
   ```bash
   python /skills/weekly-skill/scripts/harbor_lit.py self-test
   ```

## Agent Refinement & Verification Rules
1. Inspect `/app/output/result.json` and `/app/output/knowledge_card.md` alongside `/input/task.md`.
2. Enrich qualitative synthesis (research question, limitations, methodological nuances) using `/app/work/corpus_index.json` without altering verified locators.
3. Re-run `compare-verify` after any manual edit to `/app/output/result.json` if needed, ensuring `case_id`, `status`, `sources`, `conflicts`, and `unreported` remain accurate.
4. **Never fabricate** data for `missing` or `corrupt` files; set `status: "partial"` (when some sources fail) or `"blocked"` (when all sources fail).

## References
- Schema & Locator Grammar: `/skills/weekly-skill/references/schema_and_locators.md`
- Knowledge Card Template: `/skills/weekly-skill/templates/knowledge_card.md`
