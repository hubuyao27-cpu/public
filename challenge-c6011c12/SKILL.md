---
name: sci-series-style-unifier
description: >
  Unify visual style, palette, typography, reusable vector/raster assets, and canonical terms across
  scientific figure series, preserving scientific content and reusing frozen configs when adding or replacing figures.
---

# Scientific Figure Series Unifier (`sci-series-style-unifier`)

Resolve skill root before running scripts (`/app/work` for scratch, `/app/output` for deliverables):
```bash
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
[ -d "$SKILL_DIR/scripts" ] || SKILL_DIR="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" 2>/dev/null && pwd)"
mkdir -p /app/work /app/output/figures /app/output/previews
```

## 1. Inspect Case, Contract & Tools
```bash
python3 -B "$SKILL_DIR/scripts/inspect_case.py" --case /input/case.json --task /input/task.md --input-dir /input --out /app/work/case_brief.json
```
Check `case_brief.json` for `case_id`, top-level/nested `output_contract` keys (`resources/output_contract_guide.md`), `series_svgs`, `asset_svgs`, `raster_files`, prior configs, and `image_gen_capabilities` from `environment/resources.yaml`.

## 2. Unify Initial SVG Series & Freeze Rules
```bash
python3 -B "$SKILL_DIR/scripts/unify_series.py" unify --from-brief /app/work/case_brief.json --out-dir /app/output/figures --style-out /app/output/style_config.json --asset-map-out /app/output/asset_mapping.json --report-out /app/work/unify_report.json
```
Applies `style.json`, binds assets via `<defs><symbol>` + `<use>`, normalizes `terms.csv`, excludes legends/background decorations from scientific node counts, and records `object_summary` (per-figure, per-class, series totals).

## 3. Add or Replace Figures (Whole-Series Reuse & Inheritance)
Pass `--reuse` and `--previous-map` (plus `--carry` for unchanged SVGs) so untouched figures copy verbatim with exact mappings preserved (even empty `[]`), replaced keys purge old mappings, and new/replaced figures lock onto frozen style tokens:
```bash
python3 -B "$SKILL_DIR/scripts/unify_series.py" unify --reuse <prev_style_config.json> --previous-map <prev_asset_mapping.json> --carry <unchanged_dir_or_json> --inputs <replaced.svg...> --add-spec <new_fig.svg=spec.json> --out-dir /app/output/figures --style-out /app/output/style_config.json --asset-map-out /app/output/asset_mapping.json
python3 -B "$SKILL_DIR/scripts/unify_series.py" add-figure --spec /app/work/spec.json --reuse <prev_style_config.json> --previous-map <prev_asset_mapping.json> --carry <unchanged_dir_or_json> --out /app/output/figures/<target>.svg --asset-map-out /app/output/asset_mapping.json --style-out /app/output/style_config.json
```

## 4. Raster Inputs & External Image-Gen Closed Loop
When the case supplies raster inputs or requires an external image-gen tool declared in `environment/resources.yaml`, follow `resources/style_and_asset_rules.md` §4:
- Use the fillable Prompt Template (reference/silhouette, exact target count & orientation, viewpoint/stroke/hex/radius lock, editable region only, locked immutable text/axes/ticks/edges, hard negative constraints).
- Read back every generated asset/figure to check silhouette, exact count, orientation, and clean edges; **never** wrap a raster bitmap (`<image>`) inside `.svg` to impersonate an editable vector.
- If no image-gen tool exists or bounded retries (<=2) still fail, degrade honestly (`"status": "partial"` + concrete `"limitations"` in `result.json`); never fabricate assets or placeholder shapes.

## 5. Render Previews, Deliver `result.json` & Advisory Audit
```bash
python3 -B "$SKILL_DIR/scripts/render_preview.py" /app/output/figures --out-dir /app/output/previews --scale 2.0
python3 -B "$SKILL_DIR/scripts/audit_series.py" --input-svgs <orig_svgs...> --output-svgs /app/output/figures/*.svg --style-config /app/output/style_config.json --asset-mapping /app/output/asset_mapping.json --previous-map <prev_map_if_any> --previews /app/output/previews/*.png --result /app/output/result.json --case /input/case.json --out /app/work/audit_report.json
```
Add `--terms <terms.csv>` if present. `audit_series.py` is strictly advisory (always exit 0); fix reported `errors` or clipping/overlap `warnings` and re-run until `"passed": true`.

## Non-Negotiable Rules
- Deliver real unified figures, PNG previews (where required), reusable configs, and `/app/output/result.json` satisfying all top-level and nested `output_contract` fields; write an early valid draft before final polish.
- Never alter scientific node counts, layout orientation, numbers/units, or connectivity; never fabricate checks. Full rules: `resources/style_and_asset_rules.md`, `resources/output_contract_guide.md`.
