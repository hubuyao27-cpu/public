#!/usr/bin/env python3
"""Inspect Harbor case inputs, output_contract, SVG series structure, style/asset/term files, and runtime tools."""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import csv
import importlib.util
import json
import re
import shutil
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

SVG_NS = "http://www.w3.org/2000/svg"
XLINK_NS = "http://www.w3.org/1999/xlink"

NON_SCI_TOKEN_RE = re.compile(
    r"(?:^|[_\-\s:/])("
    r"legend|key|swatch|decor|decoration|ornament|background|bg|canvas|"
    r"frame|border|watermark|caption[-_]?box|title[-_]?bar|header[-_]?bg|"
    r"footer[-_]?bg|panel[-_]?bg|non[-_]?scientific"
    r")(?:$|[_\-\s:/])",
    re.IGNORECASE,
)

IMAGE_GEN_KEYWORDS = (
    "image_gen",
    "image-gen",
    "image_generation",
    "image-generation",
    "text_to_image",
    "text-to-image",
    "img2img",
    "image_edit",
    "image-edit",
    "dalle",
    "dall-e",
    "gpt-image",
    "imagen",
    "flux",
    "sdxl",
    "stable-diffusion",
    "stable_diffusion",
    "nano-banana",
    "nano_banana",
    "midjourney",
    "kolors",
    "wanx",
    "cogview",
    "seedream",
    "jimeng",
    "ideogram",
    "recraft",
)


def local_tag(tag: str) -> str:
    if "}" in tag:
        return tag.split("}", 1)[1]
    return tag


def parse_float(val: str | None, default: float = 0.0) -> float:
    if val is None:
        return default
    m = re.search(r"[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?", str(val))
    if not m:
        return default
    try:
        return float(m.group(0))
    except ValueError:
        return default


def parse_style_attr(style_str: str | None) -> dict[str, str]:
    result: dict[str, str] = {}
    if not style_str:
        return result
    for part in style_str.split(";"):
        if ":" in part:
            k, v = part.split(":", 1)
            k = k.strip().lower()
            v = v.strip()
            if k:
                result[k] = v
    return result


def get_visual_prop(elem: ET.Element, name: str) -> str | None:
    style_map = parse_style_attr(elem.get("style"))
    if name in style_map:
        return style_map[name]
    val = elem.get(name)
    return val.strip() if isinstance(val, str) and val.strip() else None


def parse_translate(transform: str | None) -> tuple[float, float]:
    if not transform:
        return (0.0, 0.0)
    tx, ty = 0.0, 0.0
    for m in re.finditer(r"translate\(\s*([^,\s)]+)(?:[,\s]+([^)]+))?\s*\)", transform):
        tx += parse_float(m.group(1), 0.0)
        ty += parse_float(m.group(2), 0.0) if m.group(2) else 0.0
    return (tx, ty)


def parse_viewbox(root: ET.Element) -> tuple[float, float, float, float]:
    vb = root.get("viewBox") or root.get("viewbox")
    if vb:
        nums = [parse_float(tok) for tok in re.split(r"[\s,]+", vb.strip()) if tok]
        if len(nums) == 4 and nums[2] > 0 and nums[3] > 0:
            return (nums[0], nums[1], nums[2], nums[3])
    w = parse_float(root.get("width"), 800.0)
    h = parse_float(root.get("height"), 400.0)
    return (0.0, 0.0, w if w > 0 else 800.0, h if h > 0 else 400.0)


def normalize_color(val: str | None) -> str | None:
    if not val:
        return None
    v = val.strip()
    low = v.lower()
    if low in ("none", "transparent", "inherit", "currentcolor") or low.startswith("url("):
        return None
    if re.fullmatch(r"#[0-9a-f]{3}", low):
        return "#" + "".join(c * 2 for c in low[1:]).upper()
    if re.fullmatch(r"#[0-9a-f]{6}", low):
        return low.upper()
    m = re.fullmatch(r"rgb\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\)", low)
    if m:
        r, g, b = (max(0, min(255, int(m.group(i)))) for i in (1, 2, 3))
        return f"#{r:02X}{g:02X}{b:02X}"
    return v


def extract_text_content(elem: ET.Element) -> str:
    parts = [t.strip() for t in elem.itertext() if t and t.strip()]
    return " ".join(parts).strip()


def elem_metadata_text(elem: ET.Element) -> str:
    parts = [
        elem.get("id") or "",
        elem.get("class") or "",
        elem.get("data-role") or "",
        elem.get("data-type") or "",
        elem.get("aria-label") or "",
    ]
    return " ".join(p for p in parts if p)


def classify_shape_role(
    elem: ET.Element,
    parent_map: dict[ET.Element, ET.Element],
    w: float,
    h: float,
    area: float,
    canvas_area: float,
    enclosed_texts: list[str] | None = None,
) -> str:
    """Classify an SVG shape into 'background', 'non_scientific', or 'scientific'."""
    eid = (elem.get("id") or "").lower()
    if (area / max(canvas_area, 1.0) >= 0.80) or (
        ("bg" in eid or "background" in eid or "canvas" in eid) and area / max(canvas_area, 1.0) >= 0.50
    ):
        return "background"

    if (elem.get("data-scientific") or "").lower() == "false" or (elem.get("data-decorative") or "").lower() == "true":
        return "non_scientific"

    cur: ET.Element | None = elem
    while cur is not None:
        tag = local_tag(cur.tag)
        if tag == "svg":
            break
        if cur.get("class") == "unified-asset" or cur.get("data-asset-id"):
            return "non_scientific"
        meta = elem_metadata_text(cur)
        if meta and NON_SCI_TOKEN_RE.search(meta):
            return "non_scientific"
        cur = parent_map.get(cur)

    if w < 14.0 or h < 14.0:
        return "non_scientific"

    # Small color swatch boxes without enclosed text (typically legend swatches or decorative dots)
    if w <= 24.0 and h <= 24.0 and not (enclosed_texts or []):
        return "non_scientific"

    # Legend container heuristic: box whose enclosed text starts with "Legend" / "图例"
    if enclosed_texts:
        first_txt = enclosed_texts[0].strip().lower()
        if re.match(r"^(legend|图例)\b", first_txt) or first_txt in ("legend", "legend:", "图例", "图例："):
            return "non_scientific"

    return "scientific"


def infer_orientation(centers: list[tuple[float, float]]) -> str:
    if len(centers) <= 1:
        return "single"
    xs = [c[0] for c in centers]
    ys = [c[1] for c in centers]
    x_span = max(xs) - min(xs)
    y_span = max(ys) - min(ys)
    distinct_x = len({round(x / 40.0) for x in xs})
    distinct_y = len({round(y / 40.0) for y in ys})
    if distinct_x >= 2 and distinct_y >= 2 and min(x_span, y_span) > 0.35 * max(x_span, y_span, 1.0):
        return "grid"
    if x_span >= y_span * 1.15:
        return "horizontal"
    if y_span >= x_span * 1.15:
        return "vertical"
    return "horizontal" if x_span >= y_span else "vertical"


def inspect_svg(svg_path: Path) -> dict[str, Any]:
    try:
        tree = ET.parse(svg_path)
        root = tree.getroot()
    except Exception as exc:
        return {"path": str(svg_path), "valid_xml": False, "error": str(exc)}

    vx, vy, vw, vh = parse_viewbox(root)
    canvas_area = max(vw * vh, 1.0)
    parent_map: dict[ET.Element, ET.Element] = {ch: p for p in root.iter() for ch in p}

    colors: set[str] = set()
    fonts: set[str] = set()
    font_sizes: set[float] = set()
    stroke_widths: set[float] = set()
    node_stroke_widths: set[float] = set()
    node_fills: set[str] = set()
    node_corner_radii: set[float] = set()
    texts: list[dict[str, Any]] = []
    raw_shapes: list[dict[str, Any]] = []
    connectors = 0
    symbols: list[str] = []
    uses: list[str] = []
    embedded_rasters: list[dict[str, Any]] = []

    def walk(elem: ET.Element, ox: float, oy: float, in_defs: bool) -> None:
        nonlocal connectors
        tag = local_tag(elem.tag)
        if tag in ("defs", "marker", "clipPath", "mask", "pattern"):
            if tag == "defs":
                for ch in elem:
                    if local_tag(ch.tag) == "symbol":
                        sid = ch.get("id")
                        if sid:
                            symbols.append(sid)
                    walk(ch, ox, oy, True)
            return

        tx, ty = parse_translate(elem.get("transform"))
        cx_off, cy_off = ox + tx, oy + ty

        if not in_defs:
            fill = normalize_color(get_visual_prop(elem, "fill"))
            stroke = normalize_color(get_visual_prop(elem, "stroke"))
            if fill:
                colors.add(fill)
            if stroke:
                colors.add(stroke)
            sw = get_visual_prop(elem, "stroke-width")
            if sw:
                sw_val = parse_float(sw, -1.0)
                if sw_val > 0:
                    stroke_widths.add(round(sw_val, 3))

            if tag == "use":
                href = elem.get("href") or elem.get(f"{{{XLINK_NS}}}href") or ""
                if href:
                    uses.append(href)

            elif tag == "image":
                href = elem.get("href") or elem.get(f"{{{XLINK_NS}}}href") or ""
                iw = parse_float(elem.get("width"), 0.0)
                ih = parse_float(elem.get("height"), 0.0)
                embedded_rasters.append(
                    {
                        "href_prefix": href[:48],
                        "is_data_uri": href.strip().lower().startswith("data:image/"),
                        "area_ratio": round((iw * ih) / canvas_area, 3),
                    }
                )

            elif tag == "text":
                txt = extract_text_content(elem)
                ff = get_visual_prop(elem, "font-family")
                fs = get_visual_prop(elem, "font-size")
                if ff:
                    fonts.add(ff)
                if fs:
                    fs_val = parse_float(fs, 0.0)
                    if fs_val > 0:
                        font_sizes.add(round(fs_val, 2))
                if txt:
                    texts.append(
                        {
                            "text": txt,
                            "x": round(parse_float(elem.get("x"), 0.0) + cx_off, 2),
                            "y": round(parse_float(elem.get("y"), 0.0) + cy_off, 2),
                            "font_family": ff,
                            "font_size": parse_float(fs, 0.0) if fs else None,
                            "fill": fill,
                        }
                    )

            elif tag in ("rect", "circle", "ellipse"):
                if tag == "rect":
                    x = parse_float(elem.get("x"), 0.0) + cx_off
                    y = parse_float(elem.get("y"), 0.0) + cy_off
                    w = parse_float(elem.get("width"), 0.0)
                    h = parse_float(elem.get("height"), 0.0)
                    area = w * h
                elif tag == "circle":
                    r = parse_float(elem.get("r"), 0.0)
                    cx = parse_float(elem.get("cx"), 0.0) + cx_off
                    cy = parse_float(elem.get("cy"), 0.0) + cy_off
                    x, y, w, h = cx - r, cy - r, 2 * r, 2 * r
                    area = 3.14159 * r * r
                else:
                    rx = parse_float(elem.get("rx"), 0.0)
                    ry = parse_float(elem.get("ry"), 0.0)
                    cx = parse_float(elem.get("cx"), 0.0) + cx_off
                    cy = parse_float(elem.get("cy"), 0.0) + cy_off
                    x, y, w, h = cx - rx, cy - ry, 2 * rx, 2 * ry
                    area = 3.14159 * rx * ry

                raw_shapes.append(
                    {
                        "elem": elem,
                        "tag": tag,
                        "bbox": [round(x, 2), round(y, 2), round(w, 2), round(h, 2)],
                        "area": area,
                        "fill": fill,
                        "stroke": stroke,
                        "stroke_width": parse_float(sw, -1.0) if sw else None,
                        "rx": parse_float(elem.get("rx"), 0.0) if tag == "rect" else None,
                    }
                )

            elif tag in ("line", "polyline", "path"):
                parent = parent_map.get(elem)
                if parent is None or not (parent.get("class") == "unified-asset" or parent.get("data-asset-id")):
                    connectors += 1

        for child in elem:
            walk(child, cx_off, cy_off, in_defs)

    walk(root, 0.0, 0.0, False)

    nodes: list[dict[str, Any]] = []
    excluded_non_scientific = 0

    for sh in raw_shapes:
        x, y, w, h = sh["bbox"]
        enclosed = [
            t["text"]
            for t in texts
            if (x - 6) <= t["x"] <= (x + w + 6) and (y - 6) <= t["y"] <= (y + h + 12)
        ]
        role = classify_shape_role(sh["elem"], parent_map, w, h, sh["area"], canvas_area, enclosed)
        if role == "background":
            continue
        if role == "non_scientific":
            excluded_non_scientific += 1
            continue
        if sh["fill"]:
            node_fills.add(sh["fill"])
        if sh["stroke_width"] is not None and sh["stroke_width"] > 0:
            node_stroke_widths.add(round(sh["stroke_width"], 3))
        if sh["rx"] is not None:
            node_corner_radii.add(round(sh["rx"], 2))
        nodes.append(
            {
                "id": sh["elem"].get("id") or f"{sh['tag']}_{len(nodes) + 1}",
                "tag": sh["tag"],
                "bbox": sh["bbox"],
                "center": [round(x + w / 2.0, 2), round(y + h / 2.0, 2)],
                "fill": sh["fill"],
                "stroke": sh["stroke"],
                "rx": sh["rx"],
                "labels": [],
            }
        )

    for t in texts:
        tx, ty = t["x"], t["y"]
        matched = False
        for n in nodes:
            nx, ny, nw, nh = n["bbox"]
            if (nx - 6) <= tx <= (nx + nw + 6) and (ny - 6) <= ty <= (ny + nh + 12):
                n["labels"].append(t["text"])
                matched = True
                break
        if not matched:
            t["outside_node"] = True

    centers = [(n["center"][0], n["center"][1]) for n in nodes]
    orientation = infer_orientation(centers)
    has_full_canvas_raster = any(
        r.get("area_ratio", 0.0) >= 0.50 or (r.get("is_data_uri") and r.get("area_ratio", 0.0) >= 0.25)
        for r in embedded_rasters
    )

    return {
        "path": str(svg_path),
        "name": svg_path.name,
        "valid_xml": True,
        "viewBox": [round(vx, 2), round(vy, 2), round(vw, 2), round(vh, 2)],
        "node_count": len(nodes),
        "excluded_non_scientific_count": excluded_non_scientific,
        "layout_orientation": orientation,
        "connector_count": connectors,
        "nodes": nodes,
        "texts": [t["text"] for t in texts],
        "colors_used": sorted(colors),
        "node_fills_used": sorted(node_fills),
        "fonts_used": sorted(fonts),
        "font_sizes_used": sorted(font_sizes),
        "stroke_widths_used": sorted(stroke_widths),
        "node_stroke_widths_used": sorted(node_stroke_widths),
        "node_corner_radii_used": sorted(node_corner_radii),
        "symbols_defined": symbols,
        "uses_referenced": uses,
        "embedded_raster_count": len(embedded_rasters),
        "has_full_canvas_raster_image": has_full_canvas_raster,
    }


def extract_asset_filenames(assets_map_data: Any) -> set[str]:
    names: set[str] = set()

    def walk(obj: Any) -> None:
        if isinstance(obj, str):
            if obj.lower().endswith(".svg"):
                names.add(Path(obj).name.lower())
        elif isinstance(obj, dict):
            for v in obj.values():
                walk(v)
        elif isinstance(obj, list):
            for item in obj:
                walk(item)

    walk(assets_map_data)
    return names


def probe_tools() -> dict[str, Any]:
    py_mods = ["PIL", "matplotlib", "cairosvg", "svglib", "lxml", "yaml", "playwright"]
    bins = ["rsvg-convert", "inkscape", "resvg", "magick", "convert", "chromium", "google-chrome", "msedge"]
    return {
        "python_modules": {m: bool(importlib.util.find_spec(m)) for m in py_mods},
        "cli_binaries": {b: shutil.which(b) for b in bins if shutil.which(b)},
    }


def load_json_safe(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        return {"_error": str(exc)}


def load_env_resources(explicit: str | None, input_dir: Path) -> dict[str, Any] | None:
    candidates = []
    if explicit:
        candidates.append(Path(explicit))
    candidates.extend(
        [
            input_dir / "environment" / "resources.yaml",
            Path("/app/environment/resources.yaml"),
            Path("/environment/resources.yaml"),
            Path("environment/resources.yaml"),
        ]
    )
    for cand in candidates:
        if cand.is_file():
            raw = cand.read_text(encoding="utf-8", errors="replace")
            data: Any = raw[:4000]
            try:
                import yaml  # type: ignore

                data = yaml.safe_load(raw)
            except Exception:
                pass
            return {"path": str(cand), "content": data, "raw_excerpt": raw[:2000]}
    return None


def _dict_is_disabled(d: dict[str, Any]) -> bool:
    if d.get("enabled") is False or d.get("available") is False:
        return True
    st = str(d.get("status") or "").strip().lower()
    return st in ("disabled", "unavailable", "false", "none", "off")


def detect_image_gen_capabilities(
    env_res: dict[str, Any] | None,
    has_svgs: bool,
    has_rasters: bool,
) -> dict[str, Any]:
    tools_found: list[str] = []
    if env_res:
        content = env_res.get("content")

        def walk_obj(obj: Any, path_prefix: str = "") -> None:
            if isinstance(obj, dict):
                if _dict_is_disabled(obj):
                    return
                for k, v in obj.items():
                    k_low = str(k).lower()
                    cur_path = f"{path_prefix}.{k}" if path_prefix else str(k)
                    if isinstance(v, dict) and _dict_is_disabled(v):
                        continue
                    if any(kw in k_low for kw in IMAGE_GEN_KEYWORDS):
                        if v not in (False, None, "", [], {}) and not (
                            isinstance(v, str) and v.strip().lower() in ("false", "none", "disabled", "null", "off")
                        ):
                            tools_found.append(cur_path)
                    walk_obj(v, cur_path)
            elif isinstance(obj, list):
                for idx, item in enumerate(obj):
                    walk_obj(item, f"{path_prefix}[{idx}]")
            elif isinstance(obj, str):
                low = obj.lower()
                if any(kw in low for kw in IMAGE_GEN_KEYWORDS):
                    tools_found.append(obj.strip()[:80])

        if isinstance(content, (dict, list)):
            walk_obj(content)
        else:
            raw_lines = str(env_res.get("raw_excerpt") or content or "").splitlines()
            for idx, line in enumerate(raw_lines):
                stripped = line.strip()
                if not stripped or stripped.startswith("#"):
                    continue
                low = stripped.lower()
                if not any(kw in low for kw in IMAGE_GEN_KEYWORDS):
                    continue
                if any(tok in low for tok in ("false", "none", "disabled", "null")):
                    continue
                # Look ahead in indented child block for enabled: false / available: false
                base_indent = len(line) - len(line.lstrip())
                block_disabled = False
                for nxt in raw_lines[idx + 1 :]:
                    if not nxt.strip() or nxt.strip().startswith("#"):
                        continue
                    nxt_indent = len(nxt) - len(nxt.lstrip())
                    if nxt_indent <= base_indent:
                        break
                    nlow = nxt.strip().lower()
                    if re.search(r"\b(enabled|available)\s*:\s*(false|no|off|0)\b", nlow):
                        block_disabled = True
                        break
                if not block_disabled:
                    tools_found.append(stripped[:80])

    dedup_tools = sorted(set(tools_found))
    available = len(dedup_tools) > 0
    if has_svgs and not has_rasters:
        mode = "vector_svg"
    elif has_rasters and not has_svgs:
        mode = "raster_image_gen" if available else "raster_restricted_partial"
    elif has_rasters and has_svgs:
        mode = "hybrid_svg_and_raster" if available else "vector_svg_with_raster_limit"
    else:
        mode = "vector_svg"

    return {
        "env_resources_found": env_res is not None,
        "image_gen_available": available,
        "image_gen_tools": dedup_tools,
        "recommended_mode": mode,
    }


def inspect_terms_csv(path: Path) -> dict[str, Any]:
    rows: list[dict[str, str]] = []
    headers: list[str] = []
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh)
            headers = list(reader.fieldnames or [])
            for row in reader:
                rows.append({k: (v or "").strip() for k, v in row.items() if k is not None})
    except Exception as exc:
        return {"path": str(path), "error": str(exc)}
    return {"path": str(path), "headers": headers, "row_count": len(rows), "sample_rows": rows[:20]}


def main() -> None:
    parser = argparse.ArgumentParser(description="Inspect case contract, SVG series, assets, style, and terms.")
    parser.add_argument("--case", default="/input/case.json", help="Path to case.json")
    parser.add_argument("--task", default="/input/task.md", help="Path to task.md")
    parser.add_argument("--input-dir", default="/input", help="Root input directory")
    parser.add_argument("--env-resources", default=None, help="Optional path to environment/resources.yaml")
    parser.add_argument("--out", default=None, help="Optional output JSON path")
    args = parser.parse_args()

    input_dir = Path(args.input_dir)
    case_path = Path(args.case)
    task_path = Path(args.task)

    case_data = load_json_safe(case_path) if case_path.is_file() else {}
    task_text = task_path.read_text(encoding="utf-8", errors="replace") if task_path.is_file() else ""

    all_files = sorted([p for p in input_dir.rglob("*") if p.is_file()]) if input_dir.exists() else []
    style_files: list[Path] = []
    assets_map_files: list[Path] = []
    prior_style_configs: list[Path] = []
    prior_asset_mappings: list[Path] = []
    term_files: list[Path] = []
    all_svgs: list[Path] = []
    raster_files: list[Path] = []
    other_files: list[Path] = []

    resolved_case = case_path.resolve() if case_path.exists() else None
    resolved_task = task_path.resolve() if task_path.exists() else None

    for p in all_files:
        if p.resolve() in {resolved_case, resolved_task}:
            continue
        low = p.name.lower()
        suf = p.suffix.lower()
        if suf == ".svg":
            all_svgs.append(p)
        elif suf in (".json", ".yaml", ".yml") and "style" in low:
            style_files.append(p)
            if "style_config" in low or "prev" in low or "confirmed" in low:
                prior_style_configs.append(p)
        elif suf in (".json", ".yaml", ".yml") and ("asset" in low or "icon" in low or "map" in low):
            assets_map_files.append(p)
            if "asset_mapping" in low or "prev" in low or "confirmed" in low:
                prior_asset_mappings.append(p)
        elif suf in (".csv", ".tsv") or ("term" in low or "glossary" in low):
            term_files.append(p)
        elif suf in (".png", ".jpg", ".jpeg", ".webp"):
            raster_files.append(p)
        else:
            other_files.append(p)

    known_asset_names: set[str] = set()
    assets_map_payloads: dict[str, Any] = {}
    for am in assets_map_files:
        payload = load_json_safe(am)
        assets_map_payloads[str(am)] = payload
        known_asset_names |= extract_asset_filenames(payload)

    series_svgs: list[Path] = []
    asset_svgs: list[Path] = []
    for s in all_svgs:
        parts_low = {part.lower() for part in s.parts}
        if s.name.lower() in known_asset_names or "assets" in parts_low or "icons" in parts_low:
            asset_svgs.append(s)
        else:
            series_svgs.append(s)

    if not series_svgs and asset_svgs:
        series_svgs = asset_svgs
        asset_svgs = []

    style_payloads = {str(sf): load_json_safe(sf) for sf in style_files}
    term_summaries = [inspect_terms_csv(tf) for tf in term_files if tf.suffix.lower() in (".csv", ".tsv")]

    series_info = [inspect_svg(p) for p in series_svgs]
    asset_info = [inspect_svg(p) for p in asset_svgs]
    env_res = load_env_resources(args.env_resources, input_dir)
    img_caps = detect_image_gen_capabilities(env_res, bool(series_svgs), bool(raster_files))

    brief = {
        "case_id": case_data.get("case_id") if isinstance(case_data, dict) else None,
        "case_keys": sorted(case_data.keys()) if isinstance(case_data, dict) else [],
        "output_contract": case_data.get("output_contract") if isinstance(case_data, dict) else None,
        "case_metadata": {
            k: v
            for k, v in (case_data.items() if isinstance(case_data, dict) else [])
            if k not in ("output_contract",)
        },
        "task_md_excerpt": task_text[:3000],
        "environment_resources": env_res,
        "image_gen_capabilities": img_caps,
        "tools_available": probe_tools(),
        "inputs": {
            "series_svgs": [str(p) for p in series_svgs],
            "asset_svgs": [str(p) for p in asset_svgs],
            "style_files": [str(p) for p in style_files],
            "assets_map_files": [str(p) for p in assets_map_files],
            "prior_style_configs": [str(p) for p in prior_style_configs],
            "prior_asset_mappings": [str(p) for p in prior_asset_mappings],
            "term_files": [str(p) for p in term_files],
            "raster_files": [str(p) for p in raster_files],
            "other_files": [str(p) for p in other_files],
        },
        "style_payloads": style_payloads,
        "assets_map_payloads": assets_map_payloads,
        "terms_summary": term_summaries,
        "series_analysis": series_info,
        "asset_analysis": asset_info,
    }

    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(brief, ensure_ascii=False, indent=2), encoding="utf-8")

    summary = {
        "case_id": brief["case_id"],
        "output_contract_keys": (
            sorted(brief["output_contract"].keys())
            if isinstance(brief["output_contract"], dict)
            else brief["output_contract"]
        ),
        "series_count": len(series_info),
        "series_overview": [
            {
                "name": s.get("name"),
                "viewBox": s.get("viewBox"),
                "node_count": s.get("node_count"),
                "excluded_non_scientific": s.get("excluded_non_scientific_count", 0),
                "orientation": s.get("layout_orientation"),
                "fonts": s.get("fonts_used"),
                "colors": s.get("colors_used"),
            }
            for s in series_info
        ],
        "asset_svgs": [p.name for p in asset_svgs],
        "style_files": [p.name for p in style_files],
        "assets_map_files": [p.name for p in assets_map_files],
        "term_files": [p.name for p in term_files],
        "raster_files": [p.name for p in raster_files],
        "image_gen_capabilities": img_caps,
        "brief_written": args.out,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
