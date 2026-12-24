---
name: scientific-data-cleaning
description: >-
  Deterministic scientific data cleaning and quality reporting for published tables, experimental sheets,
  and workorders. Covers UTF-16/encoding post-decode audits, literal 0 vs semantic missingness guards,
  affine-safe Decimal unit conversions (scalars, mean ± SD, intervals), order-invariant deduplication,
  and verbatim table-report verification with zero statistical imputation.
---

# Scientific Data Cleaning & Provenance (`scientific-data-cleaning`)

Clean scientific tables deterministically from dictionaries, unit/QC specs, and workorders using read-only snapshots, `Decimal` math, order-invariant dedup, and verbatim report audits.

## Non-Negotiable Rules
1. **Preserve Originals**: Never edit `/input/`; operate only on `/app/work/snapshots/`.
2. **Zero Imputation**: Never impute missing/`<LOD`/`>ULOQ`/`ND`/`-999`/Excel errors via mean, median, mode, regression, or interpolation. Keep literal `0`/`0.00` and domain tokens (`Na`, `None`) distinct from missingness.
3. **Ground in Case Files**: Read `/input/case.json` (`output_contract`), `/input/task.md`, dictionaries, and workorders first; never assume unlisted files.
4. **Exact Math & Honesty**: Use `Decimal` conversions (`mean ± SD` error terms scale only, never add affine offsets). Never hand-edit verified counts or emit `TODO`/`TBD`/`placeholder`. Save valid outputs early (before step 45/64).

## Skill Root & Directories
```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
[ -d "$SKILL_DIR/scripts" ] || SKILL_DIR="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" 2>/dev/null && pwd)"
mkdir -p /app/work /app/output
```

## 3-Step Workflow

### Step 1: Inspect, Snapshot & Post-Decode Audit
```bash
python3 -B "$SKILL_DIR/scripts/inspect_inputs.py" --input-dir /input --work-dir /app/work
```
*(Optional: `--case <path> --task <path>`.)* Read `/app/work/case_brief.md` and `/app/work/case_profile.json` (read full files if `truncated: true`):
- Confirm `case_id`, `output_contract`, target headers/order, precision, and missing encoding.
- Review `encoding_audit` (UTF-8-BOM/GB18030/CP1252/UTF-16 LE & BE BOM or BOM-less; NUL/`U+FFFD`/controls/BOM/mojibake), Excel `sheet_names`, preamble/units rows, ragged lines, `unreadable_files`, and `ambiguous_domain_tokens` (`Na`, `None`, `-999`, `ND`).

### Step 2: Clean via `clean_engine.py` (DSL or `import clean_engine`)
**Declarative path**: Write `/app/work/rules.json` ([cleaning_rules_schema.json](./resources/cleaning_rules_schema.json), [minimal_example.md](./examples/minimal_example.md)) and run:
```bash
python3 -B "$SKILL_DIR/scripts/clean_engine.py" --rules /app/work/rules.json --work-dir /app/work --out-dir /app/output
```
- **Guards**: `column_renames` runs **FIRST** (all other blocks use post-rename headers). `preserve_zero_literal: true` blocks zero sentinels; `unit_column`, `primary_keys`, and `exclude_columns` protect `Na`/`None`/units; unknown units stay intact and audited (`unit_conversion_unresolved`).
- **Units & Dedup**: Precedence `inline > unit_column > source_unit > units_row` (case-sensitive `M`/`mM`/`MPa`/`mPa`/`mS`/`ms`; affine-safe `°C`/`K`/`°F` for scalars, `<LOD`, `mean ± SD`, intervals). Dedup (`keep_most_complete`/timestamp, `sort_output`) is order-invariant and logs `duplicate_conflicts`.
- **Multi-table**: Use distinct `output_path` per table with `--tag <t1>`, `--tag <t2>`.
- **Hybrid Python (`import clean_engine`)**: For joins, splitting `mean ± SD`, or custom transforms, write a reproducible script adding `"$SKILL_DIR/scripts"` to `sys.path` and importing `clean_engine` (`detect_encoding_with_audit`, `load_table`, `convert_unit_text`, `deduplicate_rows`, `parse_date_iso`, `format_decimal`) from `/app/work/snapshots/` -> `/app/output/<target>.csv`.

### Step 3: Advisory Verify, Report & Emit `result.json`
```bash
python3 -B "$SKILL_DIR/scripts/verify_and_emit.py" --work-dir /app/work --out-dir /app/output --case /input/case.json
```
- Strictly **Advisory** (`exit 0`). Recomputes counts verbatim from final CSV and emits `data_quality_report.md` (SHA-256, encoding audit, stats, rules, conflicts), `reproducibility_log.md`, `audit_report.json`, `contract_audit.json`, and `result.json` mapped to flat/nested `output_contract`.
- **Flags**: `--tag <t1> --extra-tag <t2>` (multi-table), `--cleaned-csv <path>` (hybrid), `--report-out <path>`, `--contract-map k=v`, `--extra-json <path>`, `--no-result`. Fix `errors` until `contract_audit.passed: true`.

## Scope, Dependencies & Limits
- **In Scope**: Deterministic cleaning, post-decode encoding audit/repair, zero vs missingness guards, affine-safe `Decimal` conversions, order-invariant dedup, QC flagging, verbatim reporting.
- **Out of Scope**: Statistical modeling, imputation/population inference, plotting, DB ops.
- **Limits**: CSV/TSV/JSON use Python 3.10+ stdlib; `.xlsx`/`.xlsm` needs `openpyxl` (no `.xls`); molar-mass conversions need explicit `factor`; multi-row headers need `combine_header_rows`.
