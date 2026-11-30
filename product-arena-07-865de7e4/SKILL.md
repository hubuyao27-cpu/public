---
name: latex-authoring-compile-pipeline
description: Structural LaTeX AST, tabular arity, float label-order, bibliography, and package-conflict pre-flight, safe-autofix, and multi-round compilation pipeline with provenance tracking.
---

# LaTeX Authoring, Structural Audit & Compilation Pipeline

## Runtime & Budget Contract
- **Skill Location**: `/skills/weekly-skill`
- **Inputs**: `/input/case.json` and `task.md` (plus case source materials under `/input`). Read actual files directly; never fabricate missing files, citations, or scientific data.
- **Workspace**: `/app/work` (copy/edit all `.tex`, `.bib`, `.cls`, `.sty` files here).
- **Outputs**: `/app/output/` containing editable `.tex`/`.bib` deliverables, compiled `.pdf`/`.png` previews when TeX is available, and `/app/output/result.json` with `case_id`, all `output_contract` fields, honest `status`, `sources`, `uncertainty`, `change_records`, and toolchain reproducibility metadata.
- **Budget**: 64 model requests, 900 seconds, 16384 tokens per response. Save honest partial deliverables early and refine incrementally.

## Workflow
1. **Inspect Inputs & Stage Workspace**: Read `/input/case.json` and `task.md`, and copy source `.tex`/`.bib`/template files into `/app/work`.
2. **Structural Pre-Flight Audit**:
   Run `python3 /skills/weekly-skill/scripts/tex_pipeline.py audit --work-dir /app/work`
   Detects:
   - Unclosed or mismatched `\begin{...}` / `\end{...}` environments and missing `\input`/`\include` files
   - `tabular`/`tabularx`/`longtable` column-spec vs row-cell arity mismatches (accounting for `\multicolumn`) and `\resizebox` table scaling anti-patterns
   - `\label` placed before `\caption` inside `table`/`figure` floats
   - `.bib` duplicate keys, missing required fields (`author`/`editor`, `title`, `year`), undefined `\cite`, and undefined `\ref`/`\eqref`/`\cref`
   - Package conflicts (`natbib`+`biblatex`, `cleveref` before `hyperref`, missing `booktabs`/`amsmath`) and CJK/engine requirements (`xelatex` vs `pdflatex`)
3. **Safe Mechanical Autofix**:
   Run `python3 /skills/weekly-skill/scripts/tex_pipeline.py autofix --work-dir /app/work --dry-run` (then without `--dry-run` to apply) to strip UTF-8 BOMs and insert missing `\usepackage{booktabs}` / `\usepackage{amsmath}` with unified diffs.
4. **Targeted Semantic Edits**:
   Fix remaining structural issues and fulfill `task.md` requirements (equations, wide tables, cross-references, citations, template adaptation). Consult `/skills/weekly-skill/references/error_catalog.md`. Mark any missing materials or unverified citations explicitly in `uncertainty`.
5. **Multi-Round Compilation & Diagnostics**:
   Run `python3 /skills/weekly-skill/scripts/tex_pipeline.py compile --work-dir /app/work --engine auto --rounds 3`
   Inspect categorized `log_errors` (`file:line` + root-cause category) and `log_warnings` from `.log` and `.blg`. If TeX binaries are absent (`status: "toolchain_unavailable"`), report planned commands and static audit honestly.
6. **Diff & Output Packaging**:
   Run `diff-report` to record edits, copy final editable `.tex`/`.bib`/`.pdf` artifacts to `/app/output/`, and run `package-output` to emit `/app/output/result.json`.

## CLI Reference (`scripts/tex_pipeline.py`)
Every command and flag below matches `python3 scripts/tex_pipeline.py <command> --help`:
- `audit --work-dir WORK_DIR [--main MAIN]`
- `autofix --work-dir WORK_DIR [--dry-run]`
- `compile --work-dir WORK_DIR [--main MAIN] [--engine {auto,pdflatex,xelatex,lualatex}] [--rounds ROUNDS]`
- `diff-report --orig-dir ORIG_DIR --work-dir WORK_DIR`
- `package-output [--case-json CASE_JSON] --out OUT --payload PAYLOAD`
- `self-test`
