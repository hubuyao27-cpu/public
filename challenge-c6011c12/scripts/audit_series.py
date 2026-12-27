#!/usr/bin/env python3
"""Non-blocking advisory auditor (always exit 0) for unified SVG series, inheritance, totals, previews, and nested output_contract."""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import inspect_case as ic  # noqa: E402
import unify_series as us  # noqa: E402

SCHEMA_META_KEYS = {
    "schema",
    "$schema",
    "title",
    "description",
    "format",
    "notes",
    "version",
    "type",
    "required",
    "required_fields",
    "fields",
    "properties",
    "items",
    "optional",
    "required_files",
    "expected_files",
    "enum",
    "default",
    "example",
    "examples",
    "additionalProperties",
}


def check_png_visual(png_path: Path) -> dict[str, Any]:
    info: dict[str, Any] = {"path": str(png_path), "exists": png_path.is_file()}
    if not png_path.is_file():
        return info
    raw = png_path.read_bytes()
    info["bytes"] = len(raw)
    info["valid_png_header"] = raw[:8] == b"\x89PNG\r\n\x1a\n"
    if not info["valid_png_header"]:
        return info
    try:
        from PIL import Image  # type: ignore
    except ImportError:
        info["decode_status"] = "unavailable"
        return info

    try:
        with Image.open(png_path) as im:
            rgb = im.convert("RGB")
            info["dimensions"] = list(rgb.size)
            extrema = rgb.getextrema()
            info["is_blank"] = all(lo == hi for lo, hi in extrema)
        info["decode_status"] = "ok"
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError) as exc:
        info["decode_status"] = "failed"
        info["decode_error"] = str(exc)
    return info


def check_svg_geometry(svg_path: Path) -> list[str]:
    warnings: list[str] = []
    try:
        root = ET.parse(svg_path).getroot()
    except Exception as exc:
        return [f"{svg_path.name}: XML parse error: {exc}"]

    vx, vy, vw, vh = ic.parse_viewbox(root)
    parent_map = {ch: p for p in root.iter() for ch in p}

    def get_offset(el: ET.Element) -> tuple[float, float]:
        ox, oy = 0.0, 0.0
        cur: ET.Element | None = el
        while cur is not None:
            tx, ty = ic.parse_translate(cur.get("transform"))
            ox += tx
            oy += ty
            cur = parent_map.get(cur)
        return (ox, oy)

    def in_defs(el: ET.Element) -> bool:
        cur: ET.Element | None = el
        while cur is not None:
            if ic.local_tag(cur.tag) in ("defs", "symbol", "marker", "clipPath"):
                return True
            cur = parent_map.get(cur)
        return False

    text_boxes: list[tuple[str, float, float, float, float]] = []
    for el in root.iter():
        if in_defs(el):
            continue
        if ic.local_tag(el.tag) == "text":
            txt = ic.extract_text_content(el)
            if not txt:
                continue
            ox, oy = get_offset(el)
            x = ic.parse_float(el.get("x"), 0.0) + ox
            y = ic.parse_float(el.get("y"), 0.0) + oy
            fs = ic.parse_float(ic.get_visual_prop(el, "font-size"), 13.0)
            w = us.estimate_text_width(txt, fs)
            anchor = (ic.get_visual_prop(el, "text-anchor") or "start").lower()
            x0 = x - w / 2.0 if anchor == "middle" else (x - w if anchor == "end" else x)
            x1 = x0 + w
            y0 = y - fs * 0.85
            y1 = y + fs * 0.20
            if x0 < vx - 4 or x1 > vx + vw + 4 or y0 < vy - 4 or y1 > vy + vh + 4:
                warnings.append(f"{svg_path.name}: text '{txt[:28]}' may clip outside viewBox")
            text_boxes.append((txt, x0, y0, x1, y1))

    for i in range(len(text_boxes)):
        t1, ax0, ay0, ax1, ay1 = text_boxes[i]
        for j in range(i + 1, len(text_boxes)):
            t2, bx0, by0, bx1, by1 = text_boxes[j]
            ix = min(ax1, bx1) - max(ax0, bx0)
            iy = min(ay1, by1) - max(ay0, by0)
            if ix > 3.0 and iy > 3.0:
                warnings.append(f"{svg_path.name}: possible text overlap between '{t1[:20]}' and '{t2[:20]}'")

    return warnings


def _type_matches(value: Any, expected_type: str) -> bool:
    t = expected_type.strip().lower()
    if t == "object":
        return isinstance(value, dict)
    if t == "array":
        return isinstance(value, list)
    if t == "string":
        return isinstance(value, str)
    if t == "boolean":
        return isinstance(value, bool)
    if t == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if t == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    return True


def _resolve_dot_path(data: Any, dot_path: str) -> tuple[bool, Any]:
    cur = data
    for seg in dot_path.split("."):
        if isinstance(cur, dict) and seg in cur:
            cur = cur[seg]
        else:
            return (False, None)
    return (True, cur)


def _validate_nested_contract(
    data: Any,
    contract: dict[str, Any],
    prefix: str,
    errors: list[str],
    warnings: list[str],
) -> None:
    """Recursively validate top-level & nested output_contract schemas (JSON-Schema, required_fields, dot-paths)."""
    expected_type = contract.get("type")
    if isinstance(expected_type, str) and not _type_matches(data, expected_type):
        loc = prefix or "result.json"
        errors.append(f"output_contract type mismatch at '{loc}': expected {expected_type}")
        return

    # 1. Explicit required key lists (supports dot-notation paths like 'config.style_path')
    for req_key in ("required", "required_fields"):
        req_val = contract.get(req_key)
        if isinstance(req_val, list):
            for item in req_val:
                if not isinstance(item, str):
                    continue
                found, _ = _resolve_dot_path(data, item)
                if not found:
                    full = f"{prefix}.{item}" if prefix else item
                    errors.append(f"result.json missing required output_contract field: '{full}'")
        elif isinstance(req_val, dict):
            if not isinstance(data, dict):
                errors.append(f"output_contract expects object at '{prefix or 'result.json'}'")
                return
            for k, sub_spec in req_val.items():
                full = f"{prefix}.{k}" if prefix else k
                if k not in data:
                    errors.append(f"result.json missing required output_contract field: '{full}'")
                elif isinstance(sub_spec, dict):
                    _validate_nested_contract(data[k], sub_spec, full, errors, warnings)
                elif isinstance(sub_spec, str) and sub_spec.lower() in ("object", "array", "string", "number", "integer", "boolean"):
                    if not _type_matches(data[k], sub_spec):
                        errors.append(f"output_contract type mismatch at '{full}': expected {sub_spec}")

    # 2. Nested JSON-Schema 'properties' or 'fields'
    for prop_key in ("properties", "fields"):
        props = contract.get(prop_key)
        if isinstance(props, dict) and isinstance(data, dict):
            for k, sub_spec in props.items():
                full = f"{prefix}.{k}" if prefix else k
                if k in data:
                    if isinstance(sub_spec, dict):
                        _validate_nested_contract(data[k], sub_spec, full, errors, warnings)
                elif isinstance(sub_spec, dict) and sub_spec.get("required") is True:
                    errors.append(f"result.json missing required output_contract field: '{full}'")

    # 3. Array 'items' schema
    items_spec = contract.get("items")
    if isinstance(items_spec, dict) and isinstance(data, list):
        for idx, elem in enumerate(data):
            _validate_nested_contract(elem, items_spec, f"{prefix}[{idx}]", errors, warnings)

    # 4. Direct nested template mapping (when no explicit schema keywords exist at this level)
    has_explicit_schema = any(k in contract for k in ("required", "required_fields", "properties", "fields", "items", "type"))
    if not has_explicit_schema and isinstance(data, dict):
        for k, sub_val in contract.items():
            if k in SCHEMA_META_KEYS:
                continue
            full = f"{prefix}.{k}" if prefix else k
            if k not in data:
                warnings.append(f"output_contract key '{full}' not present in result.json")
            elif isinstance(sub_val, dict):
                _validate_nested_contract(data[k], sub_val, full, errors, warnings)


def _check_result_referenced_files(res: Any, base_dir: Path, errors: list[str], warnings: list[str]) -> None:
    def walk(obj: Any, loc: str) -> None:
        if isinstance(obj, dict):
            for k, v in obj.items():
                sub_loc = f"{loc}.{k}" if loc else k
                if isinstance(v, str) and v.strip() and (
                    k.endswith("_path") or k in ("svg", "png", "path")
                ):
                    p = Path(v)
                    if not p.is_absolute():
                        p = base_dir / p
                    if not p.is_file():
                        warnings.append(f"result.json path '{sub_loc}' does not exist on disk: {v}")
                    elif p.stat().st_size == 0:
                        errors.append(f"result.json path '{sub_loc}' is empty (0 bytes): {v}")
                else:
                    walk(v, sub_loc)
        elif isinstance(obj, list):
            for idx, item in enumerate(obj):
                walk(item, f"{loc}[{idx}]")

    walk(res, "")


def audit_result_contract(result_path: Path, case_path: Path | None) -> tuple[list[str], list[str], dict[str, Any]]:
    errors: list[str] = []
    warnings: list[str] = []
    meta: dict[str, Any] = {"checked": False}

    if not result_path.is_file():
        return ([f"Missing result.json at {result_path}"], warnings, meta)
    try:
        res = json.loads(result_path.read_text(encoding="utf-8"))
    except Exception as exc:
        return ([f"Invalid JSON in {result_path}: {exc}"], warnings, meta)

    if not isinstance(res, dict):
        return (["result.json root must be a JSON object"], warnings, meta)

    meta["checked"] = True
    meta["status"] = res.get("status")

    if not res.get("case_id"):
        errors.append("result.json missing non-empty 'case_id'")

    if res.get("status") == "partial":
        lims = res.get("limitations") or res.get("notes") or res.get("reason")
        if not lims:
            warnings.append("result.json declares status='partial' without documenting concrete 'limitations'")

    _check_result_referenced_files(res, result_path.parent, errors, warnings)

    if case_path and case_path.is_file():
        case_data = json.loads(case_path.read_text(encoding="utf-8"))
        if case_data.get("case_id") and res.get("case_id") != case_data.get("case_id"):
            errors.append(f"case_id mismatch: result={res.get('case_id')} vs case={case_data.get('case_id')}")
        oc = case_data.get("output_contract")
        if isinstance(oc, dict):
            _validate_nested_contract(res, oc, "", errors, warnings)
            for files_key in ("required_files", "expected_files"):
                req_files = oc.get(files_key)
                if isinstance(req_files, list):
                    for rf in req_files:
                        if not isinstance(rf, str):
                            continue
                        p = Path(rf)
                        if not p.is_absolute():
                            p = result_path.parent / p
                        if not p.is_file():
                            errors.append(f"output_contract required file missing: '{rf}'")
                        elif p.stat().st_size == 0:
                            errors.append(f"output_contract required file is empty: '{rf}'")

    return (errors, warnings, meta)


def audit_mapping_and_inheritance(
    acfg: dict[str, Any],
    out_infos: list[dict[str, Any]],
    prev_map_path: Path | None,
    carried_arg: list[str],
) -> tuple[list[str], list[str], dict[str, Any]]:
    """Verify per-figure mapping registration, inherited untouched mappings, purged replacements, and whole-series totals."""
    errors: list[str] = []
    warnings: list[str] = []

    stage_bindings = acfg.get("stage_bindings")
    if not isinstance(stage_bindings, dict):
        return (["asset_mapping.json missing 'stage_bindings' object"], warnings, {})

    out_by_name = {info["name"]: info for info in out_infos}
    fig_inv = acfg.get("figure_inventory") or {}
    inheritance = acfg.get("inheritance") or {}

    actual_per_fig: dict[str, dict[str, Any]] = {}
    actual_by_asset: dict[str, int] = {}
    actual_total_nodes = 0
    actual_total_excluded = 0
    actual_total_uses = 0

    for fname, info in sorted(out_by_name.items()):
        uses = info.get("uses_referenced") or []
        use_sym_ids = [u.lstrip("#") for u in uses]
        actual_total_nodes += int(info.get("node_count") or 0)
        actual_total_excluded += int(info.get("excluded_non_scientific_count") or 0)
        actual_total_uses += len(use_sym_ids)

        if fname not in stage_bindings:
            errors.append(f"asset_mapping.json silently omitted figure '{fname}' from stage_bindings (even empty figures must register [])")
            fig_binds: list[dict[str, Any]] = []
        else:
            raw_b = stage_bindings[fname]
            fig_binds = raw_b if isinstance(raw_b, list) else []
            if not isinstance(raw_b, list):
                errors.append(f"stage_bindings['{fname}'] must be a list")

        # Cross-check declared bindings against actual <use> elements in SVG
        declared_syms = [str(b.get("symbol_id") or f"asset-{b.get('asset_id', '')}") for b in fig_binds if isinstance(b, dict)]
        if sorted(declared_syms) != sorted(use_sym_ids):
            errors.append(
                f"{fname}: asset_mapping stage_bindings ({sorted(declared_syms)}) != actual SVG <use> references ({sorted(use_sym_ids)})"
            )

        fig_asset_counts: dict[str, int] = {}
        for sid in use_sym_ids:
            aid = sid[len("asset-"):] if sid.startswith("asset-") else sid
            fig_asset_counts[aid] = fig_asset_counts.get(aid, 0) + 1
            actual_by_asset[aid] = actual_by_asset.get(aid, 0) + 1

        actual_per_fig[fname] = {
            "scientific_nodes": int(info.get("node_count") or 0),
            "excluded_non_scientific": int(info.get("excluded_non_scientific_count") or 0),
            "bound_assets": len(use_sym_ids),
            "by_asset": dict(sorted(fig_asset_counts.items())),
        }

    # Detect stale orphan keys in stage_bindings not present in delivered output SVGs
    for k in sorted(stage_bindings.keys()):
        if k not in out_by_name:
            inv_entry = fig_inv.get(k) or {}
            if not inv_entry.get("carried_metadata_only"):
                warnings.append(f"stage_bindings contains stale/undelivered figure key '{k}' not in output SVGs")

    # Whole-series object_summary reconciliation
    summary = acfg.get("object_summary")
    if isinstance(summary, dict):
        if summary.get("total_figures") != len(out_by_name):
            errors.append(
                f"object_summary.total_figures ({summary.get('total_figures')}) != actual delivered figures ({len(out_by_name)})"
            )
        if summary.get("total_scientific_nodes") != actual_total_nodes:
            errors.append(
                f"object_summary.total_scientific_nodes ({summary.get('total_scientific_nodes')}) != actual scientific nodes ({actual_total_nodes})"
            )
        if summary.get("total_bound_assets") != actual_total_uses:
            errors.append(
                f"object_summary.total_bound_assets ({summary.get('total_bound_assets')}) != actual bound assets ({actual_total_uses})"
            )
        decl_by_asset = summary.get("by_asset_type") or {}
        if decl_by_asset != dict(sorted(actual_by_asset.items())):
            errors.append(
                f"object_summary.by_asset_type ({decl_by_asset}) != actual SVG asset totals ({dict(sorted(actual_by_asset.items()))})"
            )
        decl_pf = summary.get("per_figure") or {}
        for fname, act in actual_per_fig.items():
            pf_item = decl_pf.get(fname)
            if not isinstance(pf_item, dict):
                errors.append(f"object_summary.per_figure missing entry for '{fname}'")
            else:
                if pf_item.get("scientific_nodes") != act["scientific_nodes"]:
                    errors.append(
                        f"object_summary.per_figure['{fname}'].scientific_nodes ({pf_item.get('scientific_nodes')}) != actual ({act['scientific_nodes']})"
                    )
                if pf_item.get("bound_assets") != act["bound_assets"]:
                    errors.append(
                        f"object_summary.per_figure['{fname}'].bound_assets ({pf_item.get('bound_assets')}) != actual ({act['bound_assets']})"
                    )
    else:
        warnings.append("asset_mapping.json missing 'object_summary' (per-figure/per-class/series totals)")

    # Inheritance consistency against --previous-map
    inheritance_check: dict[str, Any] = {"checked": False}
    if prev_map_path and prev_map_path.is_file():
        inheritance_check["checked"] = True
        prev_cfg = json.loads(prev_map_path.read_text(encoding="utf-8"))
        prev_bindings = prev_cfg.get("stage_bindings") or {}

        replaced_set = set(inheritance.get("replaced_figures") or [])
        dropped_set = set(inheritance.get("dropped_figures") or [])
        carried_set = set(Path(c).name for c in carried_arg) | set(inheritance.get("carried_figures") or [])
        if not carried_set:
            carried_set = (set(prev_bindings.keys()) & set(out_by_name.keys())) - replaced_set - dropped_set

        verified_carried: list[str] = []
        for cf in sorted(carried_set):
            if cf not in stage_bindings:
                errors.append(f"Carried figure '{cf}' missing from updated asset_mapping.json stage_bindings")
                continue
            prev_val = prev_bindings.get(cf, [])
            cur_val = stage_bindings.get(cf, [])
            if prev_val != cur_val:
                errors.append(f"Carried unchanged figure '{cf}' mapping drifted from previous asset_mapping.json")
            else:
                verified_carried.append(cf)

        # Verify replaced keys were purged from old mapping when SVG bindings changed
        verified_replaced: list[str] = []
        purged_set = set(inheritance.get("purged_previous_keys") or [])
        for rf in sorted(replaced_set):
            if rf in prev_bindings and rf not in purged_set:
                warnings.append(f"Replaced figure '{rf}' was not recorded in inheritance.purged_previous_keys")
            verified_replaced.append(rf)

        inheritance_check.update(
            {
                "carried_verified": verified_carried,
                "replaced_verified": verified_replaced,
                "added_figures": sorted(inheritance.get("added_figures") or []),
            }
        )

    totals_info = {
        "actual_total_figures": len(out_by_name),
        "actual_total_scientific_nodes": actual_total_nodes,
        "actual_total_excluded_non_scientific": actual_total_excluded,
        "actual_total_bound_assets": actual_total_uses,
        "actual_by_asset_type": dict(sorted(actual_by_asset.items())),
        "inheritance_check": inheritance_check,
    }
    return (errors, warnings, totals_info)


def main() -> None:
    parser = argparse.ArgumentParser(description="Non-blocking advisory auditor (always exit 0) for unified scientific figure series.")
    parser.add_argument("--input-svgs", nargs="*", default=[], help="Original input series SVGs")
    parser.add_argument("--output-svgs", nargs="*", default=[], help="Unified output SVGs")
    parser.add_argument("--style-config", default=None, help="Path to unified style_config.json or style.json")
    parser.add_argument("--asset-mapping", default=None, help="Path to unified asset_mapping.json")
    parser.add_argument("--previous-map", default=None, help="Optional prior asset_mapping.json to verify inheritance consistency")
    parser.add_argument("--carried", nargs="*", default=[], help="Optional unchanged/carried figure filenames or paths")
    parser.add_argument("--terms", default=None, help="Path to terms.csv (if provided by case)")
    parser.add_argument("--previews", nargs="*", default=[], help="Optional rendered PNG preview files")
    parser.add_argument("--result", default=None, help="Optional path to /app/output/result.json")
    parser.add_argument("--case", default=None, help="Optional path to /input/case.json")
    parser.add_argument("--out", default=None, help="Optional output audit JSON path")
    args = parser.parse_args()

    errors: list[str] = []
    warnings: list[str] = []

    in_infos = {Path(p).name: ic.inspect_svg(Path(p)) for p in args.input_svgs if Path(p).is_file()}
    out_paths = [Path(p) for p in args.output_svgs]
    out_infos: list[dict[str, Any]] = []

    all_fonts: set[str] = set()
    all_node_strokes: set[float] = set()
    all_node_radii: set[float] = set()
    all_node_fills: set[str] = set()
    all_uses: list[str] = []
    all_out_texts: list[str] = []

    for op in out_paths:
        if not op.is_file():
            errors.append(f"Missing output SVG: {op}")
            continue
        info = ic.inspect_svg(op)
        out_infos.append(info)
        if not info.get("valid_xml"):
            errors.append(f"Invalid XML in output SVG {op.name}: {info.get('error')}")
            continue
        if info.get("has_full_canvas_raster_image"):
            errors.append(
                f"{op.name}: wraps a large/base64 raster <image> inside SVG (forbidden impersonation of editable vector SVG)"
            )
        all_fonts.update(info.get("fonts_used") or [])
        all_node_strokes.update(info.get("node_stroke_widths_used") or [])
        all_node_radii.update(info.get("node_corner_radii_used") or [])
        all_node_fills.update(info.get("node_fills_used") or [])
        all_uses.extend(info.get("uses_referenced") or [])
        all_out_texts.extend(info.get("texts") or [])

        warnings.extend(check_svg_geometry(op))

        if op.name in in_infos:
            inp = in_infos[op.name]
            if inp.get("node_count") != info.get("node_count"):
                errors.append(
                    f"{op.name}: scientific node_count changed ({inp.get('node_count')} -> {info.get('node_count')})"
                )
            if inp.get("layout_orientation") != info.get("layout_orientation"):
                warnings.append(
                    f"{op.name}: layout_orientation shifted ({inp.get('layout_orientation')} -> {info.get('layout_orientation')})"
                )
            in_nums = set(re.findall(r"\b\d+(?:\.\d+)?\b", " ".join(inp.get("texts") or [])))
            out_nums = set(re.findall(r"\b\d+(?:\.\d+)?\b", " ".join(info.get("texts") or [])))
            missing_nums = sorted(in_nums - out_nums)
            if missing_nums:
                warnings.append(f"{op.name}: numeric tokens not found in output texts: {missing_nums}")

    # Cross-figure visual consistency
    if len(all_fonts) > 1:
        warnings.append(f"Multiple font families detected across series: {sorted(all_fonts)}")
    if len(all_node_strokes) > 1:
        warnings.append(f"Multiple scientific-node stroke widths detected across series: {sorted(all_node_strokes)}")
    if len(all_node_radii) > 1:
        warnings.append(f"Multiple rect corner radii detected across series: {sorted(all_node_radii)}")

    # Style config conformance check
    if args.style_config:
        sp = Path(args.style_config)
        if not sp.is_file():
            errors.append(f"Missing style config: {sp}")
        else:
            scfg = json.loads(sp.read_text(encoding="utf-8"))
            expected_ff = (scfg.get("typography") or {}).get("font_family") or scfg.get("font_family")
            if expected_ff and all_fonts and expected_ff not in all_fonts:
                warnings.append(f"Expected font_family '{expected_ff}' not found in output SVGs: {sorted(all_fonts)}")
            expected_sw = (scfg.get("geometry") or {}).get("stroke_width")
            if expected_sw is not None and all_node_strokes:
                exp_sw_f = round(float(expected_sw), 3)
                drift_sw = [w for w in sorted(all_node_strokes) if abs(w - exp_sw_f) > 0.05]
                if drift_sw:
                    warnings.append(f"Node stroke widths {drift_sw} drift from frozen style_config stroke_width={exp_sw_f}")
            pal = scfg.get("palette") or {}
            allowed_fills = set(pal.get("fill_cycle") or [])
            allowed_fills.update((pal.get("stage_colors") or {}).values())
            allowed_fills.update((scfg.get("series_color_map") or {}).values())
            allowed_fills.update((scfg.get("asset_color_map") or {}).values())
            if allowed_fills and all_node_fills:
                off_palette = sorted(f for f in all_node_fills if f not in allowed_fills)
                if off_palette:
                    warnings.append(f"Node fills outside frozen style_config palette: {off_palette}")

    # Asset mapping, inheritance & whole-series totals check
    mapping_metrics: dict[str, Any] = {}
    if args.asset_mapping:
        ap = Path(args.asset_mapping)
        if not ap.is_file():
            errors.append(f"Missing asset mapping: {ap}")
        else:
            acfg = json.loads(ap.read_text(encoding="utf-8"))
            if out_infos:
                m_errs, m_warns, mapping_metrics = audit_mapping_and_inheritance(
                    acfg,
                    out_infos,
                    Path(args.previous_map) if args.previous_map else None,
                    args.carried,
                )
                errors.extend(m_errs)
                warnings.extend(m_warns)
            if (acfg.get("assets") or {}) and out_infos and not all_uses:
                warnings.append("Assets were declared in asset_mapping.json, but no <use> references appear in output SVGs")

    # Terms normalization check
    if args.terms and Path(args.terms).is_file():
        pairs, _ = us.load_terms(Path(args.terms))
        joined = "\n".join(all_out_texts)
        for src, dst in pairs:
            if src == dst:
                continue
            if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9\s\-/]*[A-Za-z0-9]", src) or re.fullmatch(r"[A-Za-z0-9]+", src):
                pat = re.compile(rf"(?<![A-Za-z0-9]){re.escape(src)}(?![A-Za-z0-9])", flags=re.IGNORECASE)
            else:
                pat = re.compile(re.escape(src))
            if src.lower() not in dst.lower() and pat.search(joined):
                warnings.append(f"Non-canonical term '{src}' still present in output (expected '{dst}')")

    # PNG previews check
    preview_checks = []
    for pr in args.previews:
        pchk = check_png_visual(Path(pr))
        preview_checks.append(pchk)
        if not pchk.get("exists"):
            errors.append(f"Missing PNG preview: {pr}")
        elif not pchk.get("valid_png_header"):
            errors.append(f"Invalid PNG header: {pr}")
        elif pchk.get("decode_status") == "failed":
            errors.append(f"Cannot decode PNG preview: {pr}: {pchk['decode_error']}")
        elif pchk.get("decode_status") == "unavailable":
            warnings.append(f"PNG preview decoding not verified (Pillow unavailable): {pr}")
        elif pchk.get("is_blank"):
            errors.append(f"Blank/flat PNG preview: {pr}")

    # result.json & dynamic nested output_contract check
    contract_meta: dict[str, Any] = {}
    if args.result:
        r_errs, r_warns, contract_meta = audit_result_contract(
            Path(args.result), Path(args.case) if args.case else None
        )
        errors.extend(r_errs)
        warnings.extend(r_warns)

    report = {
        "advisory": True,
        "passed": len(errors) == 0,
        "error_count": len(errors),
        "warning_count": len(warnings),
        "errors": errors,
        "warnings": warnings,
        "series_metrics": {
            "output_svg_count": len(out_infos),
            "fonts_across_series": sorted(all_fonts),
            "node_stroke_widths_across_series": sorted(all_node_strokes),
            "node_corner_radii_across_series": sorted(all_node_radii),
            "node_fills_across_series": sorted(all_node_fills),
            "asset_uses_count": len(all_uses),
            "mapping_totals": mapping_metrics,
            "contract_check": contract_meta,
            "previews_checked": preview_checks,
        },
    }

    if args.out:
        op_out = Path(args.out)
        op_out.parent.mkdir(parents=True, exist_ok=True)
        op_out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print(json.dumps(report, ensure_ascii=False, indent=2))
    # Strictly non-blocking Advisory auditor: always exit 0
    sys.exit(0)


if __name__ == "__main__":
    main()
