# Output Contract & Delivery Guide

Always inspect `/input/case.json` and `/input/task.md` before choosing output paths or JSON keys. Match declared top-level and nested `output_contract` fields **exactly**.

## 1. Dynamic `output_contract` Resolution
Check `/app/work/case_brief.json` (from `inspect_case.py`) for:
- `case_id`: copy verbatim into `/app/output/result.json`.
- `output_contract`: may declare requirements in any of these forms—all checked dynamically by `audit_series.py`:
  - Flat required field lists (`required_fields` / `required`) including dot-paths (e.g., `"deliverables.figures"`, `"style_summary.font_family"`).
  - Nested JSON-Schema objects (`properties` + `required` + array `items` at any depth).
  - Nested field dictionaries (`required_fields: {"deliverables": {"required": [...]}}`) and `required_files` / `expected_files` lists.

## 2. Standard Deliverable Layout (when `output_contract` leaves subpaths open)
- Unified editable SVGs: `/app/output/figures/<name>.svg` (including byte-for-byte carried unchanged figures).
- Rendered PNG previews: `/app/output/previews/<name>.png` (or exact sibling paths if contracted).
- Frozen reusable style config: `/app/output/style_config.json` (`palette`, `typography`, `geometry`, `series_color_map`, `asset_color_map`, `protected_terms`, `term_normalization_rules`, `reused_from`).
- Whole-series reusable asset mapping: `/app/output/asset_mapping.json` (`assets`, `stage_bindings` with explicit `[]` for zero-asset figures, `figure_inventory`, `object_summary` excluding legends/decorations, and `inheritance`).
- Delivery metadata: `/app/output/result.json`.

## 3. Recommended `/app/output/result.json` Structure
Match `output_contract` key names and nesting first; include concise provenance and honest status:

```json
{
  "case_id": "<exact case_id from /input/case.json>",
  "status": "completed",
  "image_gen_available": false,
  "unified_figures": [
    {
      "name": "series_a",
      "svg_path": "/app/output/figures/series_a.svg",
      "png_path": "/app/output/previews/series_a.png",
      "action": "carried",
      "scientific_node_count": 3,
      "layout_orientation": "horizontal",
      "assets_bound": ["sample_tube", "incubator", "plate_reader"]
    }
  ],
  "style_config_path": "/app/output/style_config.json",
  "asset_mapping_path": "/app/output/asset_mapping.json",
  "style_summary": {
    "font_family": "Arial, Helvetica, sans-serif",
    "palette": ["#DCEBF7", "#E2F0D9", "#FCE4D6"],
    "stroke_width": 2.0,
    "corner_radius": 8.0
  },
  "audit_summary": {
    "passed": true,
    "error_count": 0,
    "warning_count": 0
  },
  "limitations": []
}
```

## 4. Partial / Restricted Delivery (`status: "partial"`)
When a raster-only requirement lacks an image-generation tool in `environment/resources.yaml` or fails bounded read-back verification:
- Set `"status": "partial"`, `"image_gen_available": false` (or exact tool name), and populate `"limitations"` with structured `{scope, reason, action_taken}` items.
- Verify every path referenced in `result.json` actually exists and is non-empty on disk before finishing.
