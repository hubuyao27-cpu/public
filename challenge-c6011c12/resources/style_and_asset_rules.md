# Style Unification, Whole-Series Inheritance & Image-Gen Closed-Loop Rules

## 1. Scientific Content & Structural Invariants (Non-Negotiable)
When unifying, adding, or replacing figures in a series, **never alter the scientific meaning**:
1. **Scientific Node Count Parity**: Preserve the exact number of logical scientific nodes/stages as each input figure. Background canvases, legend containers, legend color swatches, borders, and decorative frames are **excluded** from scientific node counts and must never receive scientific `<use>` asset bindings.
2. **Layout Orientation Parity**: Preserve horizontal (`left -> right`), vertical (`top -> bottom`), or grid arrangements; do not transpose or reorder stages.
3. **Data, Units & Connectivity**: Preserve all numerical values, units (e.g., `37 °C`, `5% CO2`, `450 nm`, `0.5 M H2SO4`), chemical/biological names, axis ticks, and arrow directions.
4. **Canonical Terminology (`terms.csv`)**: Modify wording only according to explicit mappings in `terms.csv` (or `case.json`/`task.md`); leave all other scientific text untouched.

## 2. Vector SVG Unification Rules
Apply one canonical rule set derived from `style.json` across the entire series:
- **Color Palette**: Lock deterministic `series_color_map` and `asset_color_map` in `style_config.json` so identical roles/assets keep identical fill colors across every figure. Keep semantic differentiation across distinct roles rather than flattening all boxes to one fill.
- **Typography**: Enforce one unified `font-family` on root `<svg>` and every `<text>`/`<tspan>` (including legends and edge captions), removing conflicting inline `style="font-family:..."` overrides. Maintain 3-tier sizing (`title_font_size > label_font_size > caption_font_size`) and automatic WCAG dark/light contrast.
- **Geometry & Connectors**: Standardize scientific-node `stroke`, `stroke-width`, `rx`/`ry` corner radius, and arrow `<marker id="unified-arrow">` across the series.
- **Reusable Assets (`assets_map.json` + external `*.svg`)**:
  - Register each asset inside `<defs><symbol id="asset-<id>" viewBox="...">` with unified stroke/fill styling.
  - Instantiate via `<g class="unified-asset" data-asset-id="..."><use href="#asset-..." xlink:href="#asset-..." .../></g>`.
  - Place icons with safe padding (left for wide boxes, top-center for tall boxes) and shift text cleanly without collapsing multi-line labels or overflowing boxes.

## 3. Whole-Series Reuse & Inheritance on Add / Replace
When a task adds new figure(s) or replaces existing figure(s) in an already unified series:
1. **Freeze Confirmed Style (`--reuse <prev_style_config.json>`)**: Lock `palette`, `typography`, `geometry`, `series_color_map`, `asset_color_map`, `protected_terms`, and `term_normalization_rules`. Newly encountered original fills or new assets append deterministically without mutating any previously assigned slot.
2. **Inherit Untouched Figures (`--previous-map <prev_asset_mapping.json>` + `--carry`)**:
   - Unchanged figures are copied byte-for-byte into `/app/output/figures/` and inherit their exact per-stage bindings from `prev_asset_mapping.json`.
   - Even if an unchanged (or newly added) figure has **zero** bound assets, explicitly register `"<figure>.svg": []` in `stage_bindings` and include it in `figure_inventory` and `object_summary`—never silently drop a figure.
3. **Purge Replaced Mappings**: When replacing an existing filename (e.g., `series_b.svg`), evict its old `stage_bindings` entry completely, write the newly generated/unified bindings, and record the filename in `inheritance.replaced_figures` and `inheritance.purged_previous_keys`.
4. **Reconcile Whole-Series Counts**: Verify `asset_mapping.json -> object_summary` (`total_figures`, `total_scientific_nodes`, `total_excluded_non_scientific`, `total_bound_assets`, `per_figure`, `by_asset_type`) matches the delivered SVGs via `audit_series.py --previous-map <prev_asset_mapping.json>`.

## 4. Raster Figures & External Image-Generation Closed Loop
Use this protocol whenever input figures are raster images (`.png`/`.jpg`/`.webp`) or the case asks to invoke an external image-generation / image-editing tool declared in `environment/resources.yaml` to create unified icons or figures.

### 4.1 Capability Gate
Check `case_brief.json -> image_gen_capabilities` first:
- If `image_gen_available: true`, use only the exact tool/endpoint declared in `environment/resources.yaml` and run the template + read-back loop below.
- If `image_gen_available: false`, jump directly to **§4.4 Honest Degradation** (never invent endpoints or pretend a raster edit succeeded).

### 4.2 Fillable Structured Prompt Template (Copy & Replace `<...>`)
Freeze `style_config.json` and `asset_mapping.json` first, then keep `[STYLE LOCK]` and `[HARD NEGATIVE CONSTRAINTS]` **identical verbatim** across every asset/figure in the series:

```text
[TASK & MODE]
Generate/unify <ASSET_OR_FIGURE_NAME> for scientific figure series <SERIES_ID>. Strict visual unification only; zero scientific invention.

[REFERENCE & SILHOUETTE]
- Reference Image / Style Sheet: <REF_IMAGE_PATH_OR_ID>
- Silhouette Lock: match exact outline geometry, proportions, and recognizable silhouette of <OBJECT_OR_PANEL_SILHOUETTE>.

[TARGET OBJECTS, EXACT COUNT & ORIENTATION]
- Target Objects & Exact Counts: <EXACT_LIST, e.g., sample_tube x1, incubator x2, plate_reader x1>
- Orientation & Flow Direction: <horizontal left-to-right | vertical top-to-bottom | front-facing | facing right>; exact facing/arrow flow = <FLOW_DIRECTION>.

[STYLE LOCK (FROZEN FROM style_config.json)]
- Viewpoint / Projection: <flat 2D orthographic | front elevation | clean 30-deg isometric>
- Line Weight & Corner Radius: uniform outline stroke = <STROKE_WIDTH>px, rounded corner radius = <CORNER_RADIUS>px, clean flat vector aesthetic (no photorealistic noise/textures).
- Locked Hex Palette: background=<BG_HEX>, primary=<PRIMARY_HEX>, secondary=<SECONDARY_HEX>, accent=<ACCENT_HEX>, stroke=<STROKE_HEX>, icon=<ICON_HEX>, text=<TEXT_HEX>.
- Typography Style: <FONT_FAMILY>, crisp high-contrast sans-serif.

[EDITABLE REGION ONLY]
- Allowed Modification Zone: <ONLY_SPECIFIED_MASK_OR_ICON_SLOTS, e.g., icon symbols inside stages 1-3 and outer box styling only>.
- Output Canvas & Alpha: <transparent PNG alpha channel for standalone reusable icon | solid <BG_HEX> canvas with >=5% outer margin for full figure>.

[IMMUTABLE / PROTECTED LAYER LOCK]
- Protected Text, Numbers & Units (verbatim): <EXACT_LABELS_NUMBERS_UNITS_TO_KEEP>
- Protected Axes, Ticks & Connectivity: keep exact axis bounds/tick marks <AXIS_TICKS_OR_NONE>, exact arrow connections <SRC->DST_LIST>, and frozen protected layers <PROTECTED_LAYERS>.

[HARD NEGATIVE CONSTRAINTS]
- Do NOT generate any extra text, captions, annotations, or gibberish letters.
- Do NOT add extra icons, extra objects, extra arrows, or invented legends/colorbars.
- Do NOT add watermarks, borders, signatures, drop-shadows, gradients, or cluttered backgrounds.
- Do NOT crop silhouettes or alter protected numbers, units, axes, ticks, or flow direction.
```

### 4.3 Mandatory Read-Back Inspection Checklist
Before accepting any generated raster asset or unified raster figure, inspect the actual output image (via image read/inspection + Pillow pixel check):
1. **Silhouette Fidelity**: Does the generated icon/object match the reference silhouette, viewpoint, line weight, corner radius, and locked hex palette?
2. **Exact Count & Orientation**: Does the object count match the specification exactly (no duplicates/omissions), and is the facing/layout orientation preserved?
3. **Clean Transparent / Background Edges**: For reusable icons, verify clean alpha edges without jagged halo/fringing or cropped borders; for full figures, verify non-blank variance, sharp readability, and zero edge clipping.
4. **Immutable Content Preservation**: Confirm all locked text, numbers, units, axes, ticks, and connections remain intact without hallucinated text/legends/watermarks.
5. **Strict Anti-Impersonation Ban**: **NEVER** wrap an entire raster bitmap (`<image href="data:image/png;base64,...">` or large linked raster) inside an `.svg` file to masquerade as an editable vector SVG. Real `.svg` deliverables must remain genuine editable vector primitives (`audit_series.py` flags full-canvas `<image>` embeds as errors).
6. **Bounded Retry**: If any check fails, tighten only the failed clause in the prompt and retry at most **2 times** per asset/figure so the 64-step budget is preserved.

### 4.4 Honest Degradation & `result.json` Limitation Protocol
When `environment/resources.yaml` exposes **no** image-generation tool for a raster-only requirement, OR when a generated raster region still fails read-back inspection after 2 retries:
1. **Never fabricate** image generation, never fake editable SVGs by embedding rasters, and never emit placeholder boxes/dummy text pretending full completion.
2. **Deliver all valid artifacts** that can be truthfully produced: frozen `style_config.json`, `asset_mapping.json` (with explicit object inventory), filled structured prompt specs (saved under `/app/output/` or `/app/work/` as appropriate), and any editable SVG figures that were cleanly unified.
3. **Record honest status in `/app/output/result.json`**:
   - Set `"status": "partial"` (unless the case contract defines a specific partial enum).
   - Set `"image_gen_available": false` (or record the exact tool/model name attempted).
   - Add concrete objects to `"limitations"`, each containing:
     - `"scope"`: affected figure or asset filename,
     - `"reason"`: e.g., `"No image-generation tool declared in environment/resources.yaml"` or `"Read-back failed after 2 retries: object count mismatch / halo on alpha edge"`,
     - `"action_taken"`: exact fallback executed (e.g., `"Retained original raster unmodified; exported frozen style_config.json, asset_mapping.json, and structured generation prompt"`).
