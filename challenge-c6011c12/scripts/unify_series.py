#!/usr/bin/env python3
"""Deterministic SVG series unification, whole-series reuse/inheritance, asset binding, terminology normalization, and new-figure builder."""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import copy
import csv
import json
import math
import re
import shutil
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import inspect_case as ic  # noqa: E402

SVG_NS = "http://www.w3.org/2000/svg"
XLINK_NS = "http://www.w3.org/1999/xlink"

ET.register_namespace("", SVG_NS)
ET.register_namespace("xlink", XLINK_NS)


def qn(tag: str) -> str:
    return f"{{{SVG_NS}}}{tag}"


def local_tag(tag: str) -> str:
    return ic.local_tag(tag)


def parse_float(val: Any, default: float = 0.0) -> float:
    if val is None:
        return default
    if isinstance(val, (int, float)):
        return float(val)
    return ic.parse_float(str(val), default)


def parse_style_attr(style_str: str | None) -> dict[str, str]:
    return ic.parse_style_attr(style_str)


def dump_style_attr(style_map: dict[str, str]) -> str:
    return "; ".join(f"{k}: {v}" for k, v in style_map.items() if v)


def strip_style_keys(elem: ET.Element, keys: set[str]) -> None:
    raw = elem.get("style")
    if not raw:
        return
    smap = parse_style_attr(raw)
    for k in keys:
        smap.pop(k, None)
    if smap:
        elem.set("style", dump_style_attr(smap))
    else:
        elem.attrib.pop("style", None)


def get_prop(elem: ET.Element, key: str) -> str | None:
    return ic.get_visual_prop(elem, key)


def normalize_hex(val: Any) -> str | None:
    if not val or not isinstance(val, str):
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
    named = {
        "white": "#FFFFFF",
        "black": "#000000",
        "red": "#DC2626",
        "blue": "#2563EB",
        "green": "#16A34A",
        "gray": "#64748B",
        "grey": "#64748B",
        "orange": "#EA580C",
        "yellow": "#CA8A04",
        "purple": "#7C3AED",
    }
    return named.get(low, v)


def relative_luminance(hex_color: str | None) -> float:
    if not hex_color or not re.fullmatch(r"#[0-9A-Fa-f]{6}", hex_color):
        return 0.9
    r = int(hex_color[1:3], 16) / 255.0
    g = int(hex_color[3:5], 16) / 255.0
    b = int(hex_color[5:7], 16) / 255.0

    def lin(c: float) -> float:
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)


def contrast_text_color(bg_hex: str | None, preferred_dark: str, preferred_light: str = "#FFFFFF") -> str:
    return preferred_light if relative_luminance(bg_hex) < 0.33 else preferred_dark


def parse_translate(transform: str | None) -> tuple[float, float]:
    return ic.parse_translate(transform)


def parse_viewbox(root: ET.Element) -> tuple[float, float, float, float]:
    return ic.parse_viewbox(root)


def normalize_style(raw: dict[str, Any] | None) -> dict[str, Any]:
    """Normalize arbitrary style.json schemas into a canonical reusable style config."""
    raw = raw or {}
    if str(raw.get("schema_version") or "").startswith("sci-series-style/") and all(isinstance(raw.get(k), dict) for k in ("palette", "typography", "geometry")):
        cfg = copy.deepcopy(raw)
        for k, dv in (("series_color_map", {}), ("asset_color_map", {}), ("protected_terms", []), ("term_normalization_rules", [])):
            cfg.setdefault(k, dv)
        return cfg

    pal_obj = raw.get("palette") or raw.get("colors") or {}
    typo = raw.get("typography") or raw.get("fonts") or {}
    shape = raw.get("shapes") or raw.get("geometry") or raw.get("nodes") or {}
    conn = raw.get("connectors") or raw.get("arrows") or raw.get("lines") or {}
    pal_dict: dict[str, Any] = pal_obj if isinstance(pal_obj, dict) else {}
    pal_list = [c for c in (normalize_hex(x) for x in (raw.get("series_colors") if isinstance(raw.get("series_colors"), list) else (pal_dict.get("series") if isinstance(pal_dict.get("series"), list) else (pal_obj if isinstance(pal_obj, list) else [])))) if c]
    t_dict = typo if isinstance(typo, dict) else {}
    s_dict = shape if isinstance(shape, dict) else {}
    c_dict = conn if isinstance(conn, dict) else {}

    def pick(*vals: Any, default: Any = None) -> Any:
        return next((v for v in vals if v is not None and v != ""), default)

    def phex(*vals: Any, default: str) -> str:
        return normalize_hex(pick(*vals, default=default)) or default

    background = phex(raw.get("background"), raw.get("background_color"), raw.get("canvas_background"), raw.get("bg_color"), pal_dict.get("background"), pal_dict.get("bg"), default="#FFFFFF")
    primary = phex(raw.get("primary"), raw.get("primary_color"), raw.get("node_fill"), pal_dict.get("primary"), pal_dict.get("node_fill"), s_dict.get("fill"), pal_list[0] if len(pal_list) > 0 else None, default="#DCEBF7")
    secondary = phex(raw.get("secondary"), raw.get("secondary_color"), pal_dict.get("secondary"), pal_list[1] if len(pal_list) > 1 else None, default="#E2F0D9")
    accent = phex(raw.get("accent"), raw.get("accent_color"), raw.get("highlight"), pal_dict.get("accent"), pal_dict.get("highlight"), pal_list[2] if len(pal_list) > 2 else None, default="#FCE4D6")
    neutral = phex(raw.get("neutral"), raw.get("neutral_color"), raw.get("surface"), pal_dict.get("neutral"), pal_dict.get("surface"), pal_list[3] if len(pal_list) > 3 else None, default="#F1F5F9")
    node_stroke = phex(raw.get("stroke"), raw.get("stroke_color"), raw.get("node_stroke"), raw.get("border_color"), pal_dict.get("stroke"), pal_dict.get("border"), s_dict.get("stroke"), default="#1F4E79")
    connector_color = phex(raw.get("connector_color"), raw.get("arrow_color"), raw.get("line_color"), pal_dict.get("connector"), pal_dict.get("arrow"), c_dict.get("stroke"), c_dict.get("color"), default=node_stroke)
    text_color = phex(raw.get("text_color"), raw.get("font_color"), raw.get("label_color"), pal_dict.get("text"), t_dict.get("color"), default="#1E293B")
    icon_color = phex(raw.get("icon_color"), raw.get("asset_color"), pal_dict.get("icon"), default=node_stroke)

    font_family = str(pick(raw.get("font_family"), raw.get("font"), t_dict.get("font_family"), t_dict.get("family"), default="Arial, Helvetica, sans-serif"))
    title_fs = parse_float(pick(raw.get("title_font_size"), raw.get("font_size_title"), t_dict.get("title_size"), t_dict.get("title_font_size"), default=16.0), 16.0)
    label_fs = parse_float(pick(raw.get("label_font_size"), raw.get("font_size"), raw.get("body_font_size"), t_dict.get("label_size"), t_dict.get("body_size"), t_dict.get("font_size"), default=13.0), 13.0)
    caption_fs = parse_float(pick(raw.get("caption_font_size"), raw.get("sublabel_font_size"), raw.get("small_font_size"), t_dict.get("caption_size"), t_dict.get("small_size"), default=max(10.0, round(label_fs - 2.0, 1))), 11.0)
    stroke_w = parse_float(pick(raw.get("stroke_width"), raw.get("node_stroke_width"), raw.get("line_width"), s_dict.get("stroke_width"), default=2.0), 2.0)
    conn_sw = parse_float(pick(raw.get("connector_stroke_width"), raw.get("arrow_stroke_width"), c_dict.get("stroke_width"), default=stroke_w), stroke_w)
    corner_r = parse_float(pick(raw.get("corner_radius"), raw.get("border_radius"), raw.get("rx"), raw.get("node_rx"), s_dict.get("corner_radius"), s_dict.get("rx"), default=8.0), 8.0)

    sc_raw = raw.get("stage_colors") or raw.get("role_colors") or raw.get("semantic_colors") or pal_dict.get("stages") or {}
    stage_colors = {str(k).strip().lower(): hx for k, v in sc_raw.items() if (hx := normalize_hex(v))} if isinstance(sc_raw, dict) else {}
    fill_cycle = list(dict.fromkeys(c for c in [primary, secondary, accent, neutral] + pal_list if c))

    return {
        "schema_version": "sci-series-style/v2",
        "palette": {
            "background": background, "primary": primary, "secondary": secondary, "accent": accent,
            "neutral": neutral, "node_stroke": node_stroke, "connector": connector_color,
            "text": text_color, "text_on_dark": "#FFFFFF", "icon": icon_color,
            "fill_cycle": fill_cycle, "stage_colors": stage_colors,
        },
        "typography": {
            "font_family": font_family, "title_font_size": title_fs, "label_font_size": label_fs,
            "caption_font_size": caption_fs,
            "title_font_weight": str(pick(raw.get("title_font_weight"), t_dict.get("title_weight"), default="bold")),
            "label_font_weight": str(pick(raw.get("label_font_weight"), t_dict.get("label_weight"), default="normal")),
        },
        "geometry": {
            "stroke_width": stroke_w, "connector_stroke_width": conn_sw,
            "corner_radius": corner_r, "arrow_marker_id": "unified-arrow",
        },
        "series_color_map": {}, "asset_color_map": {}, "protected_terms": [], "term_normalization_rules": [],
        "raw_source_style": raw,
    }


def slugify_id(text: str) -> str:
    s = re.sub(r"[^A-Za-z0-9_-]+", "_", text.strip().lower()).strip("_")
    return s or "item"


def resolve_asset_file(fname: str, search_dirs: list[Path]) -> Path | None:
    if not fname:
        return None
    p = Path(fname)
    if p.is_file():
        return p.resolve()
    for base_dir in search_dirs:
        if not base_dir or not base_dir.exists():
            continue
        cand = base_dir / fname
        if cand.is_file():
            return cand.resolve()
        cand2 = base_dir / p.name
        if cand2.is_file():
            return cand2.resolve()
        for found in base_dir.rglob(p.name):
            if found.is_file():
                return found.resolve()
    return None


def normalize_assets_map(raw: Any, base_dirs: list[Path] | Path | None) -> dict[str, Any]:
    """Normalize diverse assets_map.json or prior asset_mapping.json into canonical v2 structure."""
    search_dirs: list[Path] = []
    if isinstance(base_dirs, Path):
        search_dirs = [base_dirs]
    elif isinstance(base_dirs, list):
        search_dirs = [d for d in base_dirs if d is not None]

    if isinstance(raw, dict) and str(raw.get("schema_version") or "").startswith("sci-series-assets/") and isinstance(raw.get("assets"), dict):
        cfg = copy.deepcopy(raw)
        cfg["schema_version"] = "sci-series-assets/v2"
        cfg.setdefault("stage_bindings", {})
        cfg.setdefault("figure_inventory", {})
        for info in cfg["assets"].values():
            rp = info.get("resolved_path")
            if not rp or not Path(rp).is_file():
                found = resolve_asset_file(str(info.get("file") or ""), search_dirs)
                if found:
                    info["resolved_path"] = str(found)
        return cfg

    assets: dict[str, dict[str, Any]] = {}

    def register(stage_key: str, file_ref: str, keywords: list[str] | None = None, asset_id: str | None = None) -> None:
        resolved = resolve_asset_file(file_ref, search_dirs)
        aid = slugify_id(asset_id or Path(file_ref).stem or stage_key)
        kw_set: list[str] = []
        for candidate in [stage_key, aid, Path(file_ref).stem, Path(file_ref).stem.replace("_", " ")] + (keywords or []):
            c = str(candidate).strip().lower()
            if c and c not in kw_set:
                kw_set.append(c)
            for tok in re.split(r"[\s_\-/]+", c):
                if len(tok) >= 3 and tok not in kw_set:
                    kw_set.append(tok)

        if aid in assets:
            if stage_key and stage_key not in assets[aid]["stages"]:
                assets[aid]["stages"].append(stage_key)
            for kw in kw_set:
                if kw not in assets[aid]["match_keywords"]:
                    assets[aid]["match_keywords"].append(kw)
            if not assets[aid].get("resolved_path") and resolved:
                assets[aid]["resolved_path"] = str(resolved)
            return

        assets[aid] = {
            "asset_id": aid,
            "symbol_id": f"asset-{aid}",
            "file": file_ref,
            "resolved_path": str(resolved) if resolved else None,
            "stages": [stage_key] if stage_key else [],
            "match_keywords": kw_set,
        }

    def ingest(obj: Any) -> None:
        if isinstance(obj, list):
            for item in obj:
                if isinstance(item, dict):
                    stage = str(item.get("stage") or item.get("role") or item.get("target") or item.get("id") or "")
                    fref = str(item.get("file") or item.get("asset") or item.get("svg") or item.get("path") or "")
                    kws = item.get("keywords") or item.get("match_keywords") or item.get("labels") or item.get("targets") or []
                    if isinstance(kws, str):
                        kws = [kws]
                    if fref:
                        register(stage, fref, [str(x) for x in kws], item.get("id") or item.get("asset_id"))
        elif isinstance(obj, dict):
            for container_key in ("assets", "mapping", "mappings", "bindings", "stage_assets", "objects"):
                if container_key in obj and isinstance(obj[container_key], (dict, list)):
                    ingest(obj[container_key])
            skip_keys = {
                "assets", "mapping", "mappings", "bindings", "stage_assets", "objects",
                "schema_version", "notes", "description", "stage_bindings",
                "figure_inventory", "object_summary", "inheritance", "raw_source_assets_map",
            }
            for k, v in obj.items():
                if k in skip_keys:
                    continue
                if isinstance(v, str) and v.lower().endswith(".svg"):
                    register(k, v)
                elif isinstance(v, dict):
                    fref = str(v.get("file") or v.get("asset") or v.get("svg") or v.get("path") or "")
                    kws = v.get("keywords") or v.get("match_keywords") or v.get("stages") or v.get("targets") or v.get("labels") or []
                    if isinstance(kws, str):
                        kws = [kws]
                    if fref:
                        register(k, fref, [str(x) for x in kws], v.get("asset_id") or v.get("id") or k)

    if raw:
        ingest(raw)

    return {
        "schema_version": "sci-series-assets/v2",
        "assets": assets,
        "stage_bindings": {},
        "figure_inventory": {},
        "raw_source_assets_map": raw or {},
    }


def merge_asset_configs(base_cfg: dict[str, Any], extra_cfg: dict[str, Any] | None) -> dict[str, Any]:
    """Merge extra asset definitions onto a base/inherited asset config without disturbing existing IDs."""
    merged = copy.deepcopy(base_cfg)
    if not extra_cfg:
        return merged
    for aid, info in (extra_cfg.get("assets") or {}).items():
        if aid not in merged["assets"]:
            merged["assets"][aid] = copy.deepcopy(info)
        else:
            dst = merged["assets"][aid]
            if not dst.get("resolved_path") and info.get("resolved_path"):
                dst["resolved_path"] = info["resolved_path"]
            for st in info.get("stages") or []:
                if st not in dst["stages"]:
                    dst["stages"].append(st)
            for kw in info.get("match_keywords") or []:
                if kw not in dst["match_keywords"]:
                    dst["match_keywords"].append(kw)
    return merged


def ensure_asset_color_map(style_cfg: dict[str, Any], assets_cfg: dict[str, Any]) -> dict[str, str]:
    """Freeze existing asset-to-fill slots and deterministically assign any newly added assets."""
    fill_cycle = style_cfg["palette"]["fill_cycle"]
    stage_colors = style_cfg["palette"].get("stage_colors") or {}
    existing = dict(style_cfg.get("asset_color_map") or {})

    for aid in sorted((assets_cfg.get("assets") or {}).keys()):
        info = assets_cfg["assets"][aid]
        if aid not in existing:
            chosen = info.get("color_slot")
            if not chosen:
                for st in info.get("stages") or []:
                    if st.strip().lower() in stage_colors:
                        chosen = stage_colors[st.strip().lower()]
                        break
            if not chosen:
                chosen = fill_cycle[len(existing) % len(fill_cycle)]
            existing[aid] = chosen
        info["color_slot"] = existing[aid]

    style_cfg["asset_color_map"] = existing
    return existing


def load_terms(terms_path: Path | None) -> tuple[list[tuple[str, str]], list[str]]:
    """Load replacement pairs (source -> canonical) and protected canonical terms from terms.csv or JSON."""
    if not terms_path or not terms_path.is_file():
        return ([], [])

    pairs: list[tuple[str, str]] = []
    protected: list[str] = []

    if terms_path.suffix.lower() == ".json":
        data = json.loads(terms_path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            for k, v in data.items():
                if isinstance(v, str) and k.strip() and v.strip():
                    pairs.append((k.strip(), v.strip()))
                    protected.append(v.strip())
        elif isinstance(data, list):
            for item in data:
                if isinstance(item, dict):
                    src = item.get("source") or item.get("raw") or item.get("variant") or item.get("old") or item.get("alias")
                    dst = item.get("canonical") or item.get("target") or item.get("standard") or item.get("new") or item.get("preferred")
                    if src and dst:
                        pairs.append((str(src).strip(), str(dst).strip()))
                        protected.append(str(dst).strip())
        return (sorted(pairs, key=lambda x: len(x[0]), reverse=True), sorted(set(protected)))

    with terms_path.open("r", encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.reader(fh))
    if not rows:
        return ([], [])

    header = [c.strip().lower() for c in rows[0]]
    src_aliases = {"source", "raw", "variant", "old", "alias", "from", "before", "wrong", "nonstandard", "original", "term", "input"}
    dst_aliases = {"canonical", "target", "standard", "new", "preferred", "to", "after", "right", "replacement", "unified", "output", "normalized"}

    src_idx: int | None = None
    dst_idx: int | None = None
    has_header = False

    for i, col in enumerate(header):
        if col in src_aliases and src_idx is None:
            src_idx = i
            has_header = True
        elif col in dst_aliases and dst_idx is None:
            dst_idx = i
            has_header = True

    start_row = 1 if has_header else 0
    if src_idx is None and dst_idx is None:
        if len(rows[0]) >= 2:
            if any(w in " ".join(header) for w in ("term", "name", "label", "word", "src", "dst", "std")):
                start_row = 1
            src_idx, dst_idx = 0, 1
        else:
            for r in rows[start_row:]:
                if r and r[0].strip():
                    protected.append(r[0].strip())
            return ([], sorted(set(protected)))

    for r in rows[start_row:]:
        if src_idx is not None and dst_idx is not None and len(r) > max(src_idx, dst_idx):
            s = r[src_idx].strip()
            d = r[dst_idx].strip()
            if s and d:
                if s != d:
                    pairs.append((s, d))
                protected.append(d)

    pairs.sort(key=lambda x: len(x[0]), reverse=True)
    return (pairs, sorted(set(protected)))


def merge_terms(
    frozen_rules: list[dict[str, str]] | None,
    frozen_protected: list[str] | None,
    new_pairs: list[tuple[str, str]],
    new_protected: list[str],
) -> tuple[list[tuple[str, str]], list[str]]:
    merged_map: dict[str, str] = {}
    for rule in frozen_rules or []:
        s = str(rule.get("from") or "").strip()
        d = str(rule.get("to") or "").strip()
        if s and d and s != d:
            merged_map[s] = d
    for s, d in new_pairs:
        if s and d and s != d:
            merged_map[s] = d
    pairs = sorted(merged_map.items(), key=lambda x: len(x[0]), reverse=True)
    prot = sorted(set(frozen_protected or []) | set(new_protected) | set(merged_map.values()))
    return (pairs, prot)


def apply_term_replacements(text: str, pairs: list[tuple[str, str]]) -> tuple[str, list[dict[str, str]]]:
    if not text or not pairs:
        return (text, [])
    updated = text
    applied: list[dict[str, str]] = []
    for src, dst in pairs:
        if not src or src == dst:
            continue
        if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9\s\-/]*[A-Za-z0-9]", src) or re.fullmatch(r"[A-Za-z0-9]+", src):
            pattern = re.compile(rf"(?<![A-Za-z0-9]){re.escape(src)}(?![A-Za-z0-9])", flags=re.IGNORECASE)
        else:
            pattern = re.compile(re.escape(src))
        new_text, count = pattern.subn(dst, updated)
        if count > 0 and new_text != updated:
            updated = new_text
            applied.append({"from": src, "to": dst, "count": str(count)})
    return (updated, applied)


def build_asset_symbol(asset_info: dict[str, Any], style: dict[str, Any]) -> ET.Element | None:
    resolved = asset_info.get("resolved_path")
    if not resolved or not Path(resolved).is_file():
        return None
    try:
        atree = ET.parse(resolved)
        aroot = atree.getroot()
    except Exception:
        return None

    vx, vy, vw, vh = parse_viewbox(aroot)
    sym = ET.Element(qn("symbol"))
    sym.set("id", asset_info["symbol_id"])
    sym.set("viewBox", f"{vx:g} {vy:g} {vw:g} {vh:g}")

    icon_stroke = style["palette"]["icon"]
    icon_fill = style["palette"]["primary"]

    def recolor_asset_elem(el: ET.Element) -> None:
        tag = local_tag(el.tag)
        if tag in ("path", "rect", "circle", "ellipse", "polygon", "polyline", "line"):
            orig_fill = get_prop(el, "fill")
            orig_stroke = get_prop(el, "stroke")
            strip_style_keys(el, {"fill", "stroke", "stroke-width"})
            if orig_fill and orig_fill.lower() != "none":
                hx = normalize_hex(orig_fill)
                el.set("fill", icon_fill if (hx and relative_luminance(hx) > 0.65) else icon_stroke)
            elif orig_fill and orig_fill.lower() == "none":
                el.set("fill", "none")

            if orig_stroke and orig_stroke.lower() != "none":
                el.set("stroke", icon_stroke)
                sw = parse_float(get_prop(el, "stroke-width"), 2.0)
                el.set("stroke-width", f"{max(1.2, min(sw, 3.0)):g}")
            elif not orig_fill:
                el.set("stroke", icon_stroke)
                el.set("fill", "none")

        for ch in el:
            recolor_asset_elem(ch)

    for child in list(aroot):
        if local_tag(child.tag) in ("defs", "title", "desc", "metadata"):
            continue
        cloned = copy.deepcopy(child)
        recolor_asset_elem(cloned)
        sym.append(cloned)

    return sym


def ensure_defs(root: ET.Element, style: dict[str, Any], symbols: list[ET.Element]) -> ET.Element:
    defs = None
    for ch in root:
        if local_tag(ch.tag) == "defs":
            defs = ch
            break
    if defs is None:
        defs = ET.Element(qn("defs"))
        root.insert(0, defs)

    sym_ids = {s.get("id") for s in symbols if s.get("id")}
    arrow_id = style["geometry"]["arrow_marker_id"]
    for ch in list(defs):
        cid = ch.get("id")
        if cid == arrow_id or cid in sym_ids:
            defs.remove(ch)

    marker = ET.Element(qn("marker"))
    marker.set("id", arrow_id)
    marker.set("viewBox", "0 0 10 10")
    marker.set("refX", "9")
    marker.set("refY", "5")
    marker.set("markerWidth", "7")
    marker.set("markerHeight", "7")
    marker.set("orient", "auto-start-reverse")
    arrow_path = ET.SubElement(marker, qn("path"))
    arrow_path.set("d", "M 0 1 L 10 5 L 0 9 z")
    arrow_path.set("fill", style["palette"]["connector"])
    defs.append(marker)

    for sym in symbols:
        defs.append(copy.deepcopy(sym))

    return defs


def resolve_explicit_asset(req_asset: str, assets_cfg: dict[str, Any]) -> dict[str, Any] | None:
    if not req_asset:
        return None
    assets = assets_cfg.get("assets") or {}
    if req_asset in assets:
        return assets[req_asset]
    req_low = req_asset.strip().lower()
    req_slug = slugify_id(Path(req_asset).stem)
    if req_slug in assets:
        return assets[req_slug]
    for info in assets.values():
        if Path(str(info.get("file") or "")).name.lower() == Path(req_low).name:
            return info
        if any(str(st).strip().lower() == req_low for st in (info.get("stages") or [])):
            return info
    return None


def match_asset_for_node(node_id: str, node_labels: list[str], assets_cfg: dict[str, Any]) -> dict[str, Any] | None:
    assets = assets_cfg.get("assets") or {}
    if not assets:
        return None
    haystack = " ".join([node_id] + node_labels).lower()
    haystack_tokens = set(re.split(r"[^a-z0-9\u4e00-\u9fff]+", haystack))

    best_score = 0
    best_asset = None
    for info in assets.values():
        score = 0
        for st in info.get("stages") or []:
            st_low = st.strip().lower()
            if not st_low:
                continue
            if st_low == node_id.lower() or any(st_low == lb.strip().lower() for lb in node_labels):
                score = max(score, 100)
            elif st_low in haystack:
                score = max(score, 70)
        for kw in info.get("match_keywords") or []:
            kw_low = kw.strip().lower()
            if not kw_low or len(kw_low) < 3:
                continue
            if kw_low in haystack_tokens:
                score = max(score, 60)
            elif kw_low in haystack:
                score = max(score, 45)
        if score > best_score:
            best_score = score
            best_asset = info

    return best_asset if best_score >= 45 else None


def estimate_text_width(text: str, font_size: float) -> float:
    total = 0.0
    for ch in text:
        total += 0.95 if ord(ch) > 127 else 0.56
    return total * font_size


def collect_series_color_map(
    svg_paths: list[Path],
    style: dict[str, Any],
    existing_map: dict[str, str] | None = None,
) -> dict[str, str]:
    """Build or extend a deterministic cross-series fill map while freezing existing mappings."""
    cmap = dict(existing_map or {})
    fill_counts: dict[str, int] = {}
    for p in svg_paths:
        info = ic.inspect_svg(p)
        if not info.get("valid_xml"):
            continue
        for node in info.get("nodes") or []:
            fill = normalize_hex(node.get("fill"))
            if fill and fill not in cmap:
                fill_counts[fill] = fill_counts.get(fill, 0) + 1

    cycle = style["palette"]["fill_cycle"]
    sorted_new = [c for c, _ in sorted(fill_counts.items(), key=lambda kv: (-kv[1], kv[0]))]
    for orig in sorted_new:
        cmap[orig] = cycle[len(cmap) % len(cycle)]
    return cmap


def count_assets_by_type(bindings: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for b in bindings:
        aid = str(b.get("asset_id") or "")
        if aid:
            counts[aid] = counts.get(aid, 0) + 1
    return dict(sorted(counts.items()))


def unify_single_svg(
    svg_path: Path,
    out_path: Path,
    style: dict[str, Any],
    series_color_map: dict[str, str],
    assets_cfg: dict[str, Any],
    term_pairs: list[tuple[str, str]],
) -> dict[str, Any]:
    tree = ET.parse(svg_path)
    root = tree.getroot()
    vx, vy, vw, vh = parse_viewbox(root)
    canvas_area = max(vw * vh, 1.0)

    root.set("viewBox", f"{vx:g} {vy:g} {vw:g} {vh:g}")
    if not root.get("width"):
        root.set("width", f"{vw:g}")
    if not root.get("height"):
        root.set("height", f"{vh:g}")
    root.set("font-family", style["typography"]["font_family"])

    symbols: list[ET.Element] = []
    for info in (assets_cfg.get("assets") or {}).values():
        sym = build_asset_symbol(info, style)
        if sym is not None:
            symbols.append(sym)
    ensure_defs(root, style, symbols)

    # Remove any previous unified-asset overlays before inspecting & re-binding
    for el in list(root.iter()):
        for ch in list(el):
            if ch.get("class") == "unified-asset":
                el.remove(ch)

    parent_map: dict[ET.Element, ET.Element] = {child: parent for parent in root.iter() for child in parent}

    def get_abs_offset(el: ET.Element) -> tuple[float, float]:
        ox, oy = 0.0, 0.0
        cur: ET.Element | None = el
        while cur is not None:
            tx, ty = parse_translate(cur.get("transform"))
            ox += tx
            oy += ty
            cur = parent_map.get(cur)
        return (ox, oy)

    def inside_defs(el: ET.Element) -> bool:
        cur: ET.Element | None = el
        while cur is not None:
            if local_tag(cur.tag) in ("defs", "symbol", "marker", "clipPath", "mask"):
                return True
            cur = parent_map.get(cur)
        return False

    def inside_non_scientific_group(el: ET.Element) -> bool:
        cur: ET.Element | None = el
        while cur is not None and local_tag(cur.tag) != "svg":
            meta = ic.elem_metadata_text(cur)
            if meta and ic.NON_SCI_TOKEN_RE.search(meta):
                return True
            cur = parent_map.get(cur)
        return False

    # Pass 1a: Collect all texts and connectors first (so shape classification can see enclosed texts)
    text_elems: list[dict[str, Any]] = []
    connectors: list[ET.Element] = []
    raw_shapes: list[dict[str, Any]] = []

    for el in root.iter():
        if inside_defs(el):
            continue
        tag = local_tag(el.tag)
        ox, oy = get_abs_offset(el)

        if tag == "text":
            tx = parse_float(el.get("x"), 0.0)
            ty = parse_float(el.get("y"), 0.0)
            orig_fs = parse_float(get_prop(el, "font-size"), style["typography"]["label_font_size"])
            text_elems.append(
                {
                    "elem": el,
                    "abs_x": tx + ox,
                    "abs_y": ty + oy,
                    "local_x": tx,
                    "local_y": ty,
                    "orig_font_size": orig_fs,
                    "text": ic.extract_text_content(el),
                    "in_non_sci": inside_non_scientific_group(el),
                    "node": None,
                }
            )
        elif tag in ("rect", "circle", "ellipse"):
            if tag == "rect":
                x = parse_float(el.get("x"), 0.0)
                y = parse_float(el.get("y"), 0.0)
                w = parse_float(el.get("width"), 0.0)
                h = parse_float(el.get("height"), 0.0)
                area = w * h
                local_box = (x, y, w, h)
                abs_box = (x + ox, y + oy, w, h)
            elif tag == "circle":
                cx = parse_float(el.get("cx"), 0.0)
                cy = parse_float(el.get("cy"), 0.0)
                r = parse_float(el.get("r"), 0.0)
                w, h = 2 * r, 2 * r
                area = 3.14159 * r * r
                local_box = (cx - r, cy - r, w, h)
                abs_box = (cx - r + ox, cy - r + oy, w, h)
            else:
                cx = parse_float(el.get("cx"), 0.0)
                cy = parse_float(el.get("cy"), 0.0)
                rx = parse_float(el.get("rx"), 0.0)
                ry = parse_float(el.get("ry"), 0.0)
                w, h = 2 * rx, 2 * ry
                area = 3.14159 * rx * ry
                local_box = (cx - rx, cy - ry, w, h)
                abs_box = (cx - rx + ox, cy - ry + oy, w, h)

            raw_shapes.append(
                {
                    "elem": el,
                    "tag": tag,
                    "local_box": local_box,
                    "abs_box": abs_box,
                    "w": w,
                    "h": h,
                    "area": area,
                    "offset": (ox, oy),
                    "orig_fill": normalize_hex(get_prop(el, "fill")),
                }
            )
        elif tag in ("line", "polyline", "path"):
            parent = parent_map.get(el)
            if parent is not None and (parent.get("class") == "unified-asset" or parent.get("data-asset-id")):
                continue
            if inside_non_scientific_group(el):
                continue
            connectors.append(el)

    # Pass 1b: Classify background, non-scientific (legend/decor), and scientific nodes
    bg_found = False
    nodes: list[dict[str, Any]] = []
    non_sci_shapes: list[dict[str, Any]] = []

    for sh in raw_shapes:
        ax, ay, w, h = sh["abs_box"]
        enclosed = [
            t["text"]
            for t in text_elems
            if t["text"] and (ax - 6) <= t["abs_x"] <= (ax + w + 6) and (ay - 6) <= t["abs_y"] <= (ay + h + 12)
        ]
        role = ic.classify_shape_role(sh["elem"], parent_map, w, h, sh["area"], canvas_area, enclosed)
        if role == "background":
            bg_found = True
            strip_style_keys(sh["elem"], {"fill", "stroke"})
            sh["elem"].set("fill", style["palette"]["background"])
            sh["elem"].set("stroke", "none")
        elif role == "non_scientific":
            non_sci_shapes.append(sh)
            # Keep non-scientific legend/swatch shapes harmonious without counting as scientific nodes
            el = sh["elem"]
            if w <= 24.0 and h <= 24.0 and sh["orig_fill"] and sh["orig_fill"] in series_color_map:
                strip_style_keys(el, {"fill", "stroke", "stroke-width"})
                el.set("fill", series_color_map[sh["orig_fill"]])
                el.set("stroke", style["palette"]["node_stroke"])
                el.set("stroke-width", "1.2")
            elif sh["tag"] == "rect" and w > 24.0 and h > 24.0:
                # Subtle unified border for legend container boxes
                if get_prop(el, "stroke"):
                    strip_style_keys(el, {"stroke", "stroke-width", "rx", "ry"})
                    el.set("stroke", style["palette"]["node_stroke"])
                    el.set("stroke-width", "1")
                    el.set("rx", f"{min(style['geometry']['corner_radius'], 6.0):g}")
                    el.set("ry", f"{min(style['geometry']['corner_radius'], 6.0):g}")
        else:
            nodes.append(
                {
                    "elem": sh["elem"],
                    "tag": sh["tag"],
                    "id": sh["elem"].get("id") or f"node_{len(nodes) + 1}",
                    "local_box": sh["local_box"],
                    "abs_box": sh["abs_box"],
                    "offset": sh["offset"],
                    "orig_fill": sh["orig_fill"],
                    "texts": [],
                }
            )

    if not bg_found:
        bg_rect = ET.Element(qn("rect"))
        bg_rect.set("id", "unified-background")
        bg_rect.set("x", f"{vx:g}")
        bg_rect.set("y", f"{vy:g}")
        bg_rect.set("width", f"{vw:g}")
        bg_rect.set("height", f"{vh:g}")
        bg_rect.set("fill", style["palette"]["background"])
        bg_rect.set("stroke", "none")
        insert_idx = 1 if len(root) > 0 and local_tag(root[0].tag) == "defs" else 0
        root.insert(insert_idx, bg_rect)

    # Pass 2: Normalize terms on all text elements & associate texts to scientific nodes
    term_replacements_log: list[dict[str, str]] = []
    for tinfo in text_elems:
        tel = tinfo["elem"]
        for sub in tel.iter():
            if sub.text:
                nt, applied = apply_term_replacements(sub.text, term_pairs)
                if applied:
                    sub.text = nt
                    term_replacements_log.extend(applied)
            if sub is not tel and sub.tail:
                nt, applied = apply_term_replacements(sub.tail, term_pairs)
                if applied:
                    sub.tail = nt
                    term_replacements_log.extend(applied)

        full_txt = ic.extract_text_content(tel)
        tinfo["text"] = full_txt

        # Mark text inside any non-scientific legend box so it won't be treated as title
        ax, ay = tinfo["abs_x"], tinfo["abs_y"]
        for ns in non_sci_shapes:
            nx, ny, nw, nh = ns["abs_box"]
            if nw > 24 and nh > 24 and (nx - 4) <= ax <= (nx + nw + 4) and (ny - 4) <= ay <= (ny + nh + 8):
                tinfo["in_non_sci"] = True
                break

        if not tinfo["in_non_sci"]:
            for n in nodes:
                nx, ny, nw, nh = n["abs_box"]
                if (nx - 6) <= ax <= (nx + nw + 6) and (ny - 6) <= ay <= (ny + nh + 12):
                    n["texts"].append(tinfo)
                    tinfo["node"] = n
                    break

    # Pass 3: Apply unified style to scientific nodes + bind reusable SVG symbols
    stage_colors = style["palette"]["stage_colors"]
    fill_cycle = style["palette"]["fill_cycle"]
    node_stroke = style["palette"]["node_stroke"]
    sw = style["geometry"]["stroke_width"]
    rx_val = style["geometry"]["corner_radius"]
    asset_color_map = ensure_asset_color_map(style, assets_cfg)
    bindings: list[dict[str, Any]] = []

    for idx, n in enumerate(nodes):
        el = n["elem"]
        labels = [t["text"] for t in n["texts"] if t.get("text")]
        hay = " ".join([n["id"]] + labels).lower()

        matched_asset = match_asset_for_node(n["id"], labels, assets_cfg)

        chosen_fill = None
        for sk, scol in stage_colors.items():
            if sk in hay:
                chosen_fill = scol
                break
        if not chosen_fill and matched_asset and matched_asset["asset_id"] in asset_color_map:
            chosen_fill = asset_color_map[matched_asset["asset_id"]]
        if not chosen_fill:
            if n["orig_fill"] and n["orig_fill"] in series_color_map:
                chosen_fill = series_color_map[n["orig_fill"]]
            else:
                chosen_fill = fill_cycle[idx % len(fill_cycle)]

        strip_style_keys(el, {"fill", "stroke", "stroke-width", "rx", "ry"})
        el.set("fill", chosen_fill)
        el.set("stroke", node_stroke)
        el.set("stroke-width", f"{sw:g}")
        if n["tag"] == "rect":
            el.set("rx", f"{rx_val:g}")
            el.set("ry", f"{rx_val:g}")
        n["unified_fill"] = chosen_fill
        n["has_left_icon"] = False
        n["icon_reserve_w"] = 0.0

        if matched_asset and matched_asset.get("resolved_path"):
            lx, ly, lw, lh = n["local_box"]
            icon_size = max(18.0, min(lh * 0.44, lw * 0.24, 34.0))

            if lw >= 115.0 and (lh < 96.0 or lw >= lh * 1.4):
                ix = lx + 10.0
                iy = ly + (lh - icon_size) / 2.0
                placement = "left"
                icon_right = ix + icon_size + 8.0
                avail_cx = (icon_right + (lx + lw - 8.0)) / 2.0
                n["has_left_icon"] = True
                n["icon_reserve_w"] = icon_size + 20.0
                for tinfo in n["texts"]:
                    tel = tinfo["elem"]
                    anchor = (get_prop(tel, "text-anchor") or "start").lower()
                    if anchor == "middle":
                        tel.set("x", f"{avail_cx:g}")
                    elif anchor == "start" and tinfo["local_x"] < icon_right:
                        tel.set("x", f"{icon_right:g}")
            else:
                ix = lx + (lw - icon_size) / 2.0
                iy = ly + 7.0
                placement = "top-center"
                icon_bottom = iy + icon_size + 4.0
                if n["texts"]:
                    fs = style["typography"]["label_font_size"]
                    min_ty = min(t["local_y"] for t in n["texts"])
                    max_ty = max(t["local_y"] for t in n["texts"])
                    needed_shift = max(0.0, (icon_bottom + fs * 0.95) - min_ty)
                    max_allowed_shift = max(0.0, (ly + lh - 6.0) - max_ty)
                    shift_y = min(needed_shift, max_allowed_shift)
                    if shift_y > 0.5:
                        for tinfo in n["texts"]:
                            tinfo["local_y"] += shift_y
                            tinfo["elem"].set("y", f"{tinfo['local_y']:g}")

            use_group = ET.Element(qn("g"))
            use_group.set("class", "unified-asset")
            use_group.set("data-asset-id", matched_asset["asset_id"])
            use_group.set("data-node-id", n["id"])
            use_el = ET.SubElement(use_group, qn("use"))
            sym_ref = f"#{matched_asset['symbol_id']}"
            use_el.set("href", sym_ref)
            use_el.set(f"{{{XLINK_NS}}}href", sym_ref)
            use_el.set("x", f"{ix:g}")
            use_el.set("y", f"{iy:g}")
            use_el.set("width", f"{icon_size:g}")
            use_el.set("height", f"{icon_size:g}")

            parent = parent_map.get(el, root)
            children = list(parent)
            try:
                pos = children.index(el) + 1
            except ValueError:
                pos = len(children)
            parent.insert(pos, use_group)

            bindings.append(
                {
                    "node_id": n["id"],
                    "node_labels": labels,
                    "asset_id": matched_asset["asset_id"],
                    "symbol_id": matched_asset["symbol_id"],
                    "file": matched_asset["file"],
                    "placement": placement,
                    "bbox": [round(ix, 2), round(iy, 2), round(icon_size, 2), round(icon_size, 2)],
                }
            )

    # Pass 4: Unify connectors & arrows
    conn_color = style["palette"]["connector"]
    conn_sw = style["geometry"]["connector_stroke_width"]
    arrow_ref = f"url(#{style['geometry']['arrow_marker_id']})"
    for cel in connectors:
        orig_marker = cel.get("marker-end") or parse_style_attr(cel.get("style")).get("marker-end")
        orig_fill = get_prop(cel, "fill")
        strip_style_keys(cel, {"stroke", "stroke-width", "marker-end", "fill"})
        if local_tag(cel.tag) == "path" and orig_fill and orig_fill.lower() != "none" and not get_prop(cel, "stroke"):
            cel.set("fill", conn_color)
        else:
            cel.set("fill", "none")
            cel.set("stroke", conn_color)
            cel.set("stroke-width", f"{conn_sw:g}")
            if orig_marker:
                cel.set("marker-end", arrow_ref)

    # Pass 5: Unify typography across ALL texts (nodes, titles, edges, legends)
    ff = style["typography"]["font_family"]
    title_fs = style["typography"]["title_font_size"]
    label_fs = style["typography"]["label_font_size"]
    caption_fs = style["typography"]["caption_font_size"]
    pref_text = style["palette"]["text"]
    pref_light = style["palette"]["text_on_dark"]

    outside_sizes = [t["orig_font_size"] for t in text_elems if t["node"] is None and not t["in_non_sci"]]
    max_outside_fs = max(outside_sizes) if outside_sizes else 0.0

    for tinfo in text_elems:
        tel = tinfo["elem"]
        strip_style_keys(tel, {"font-family", "font-size", "fill", "font-weight"})
        tel.set("font-family", ff)

        if tinfo["node"] is None:
            is_title = (not tinfo["in_non_sci"]) and (
                (tinfo["abs_y"] <= vy + vh * 0.20)
                or (tinfo["orig_font_size"] >= max(label_fs + 1.5, max_outside_fs - 0.5) and max_outside_fs > 0)
            )
            fs = title_fs if is_title else caption_fs
            if is_title and tinfo["text"]:
                est_tw = estimate_text_width(tinfo["text"], fs)
                if est_tw > vw - 24.0 and est_tw > 0:
                    fs = max(12.0, round(fs * ((vw - 24.0) / est_tw), 1))
            tel.set("font-size", f"{fs:g}")
            if is_title:
                tel.set("font-weight", style["typography"]["title_font_weight"])
            tel.set("fill", contrast_text_color(style["palette"]["background"], pref_text, pref_light))
        else:
            n = tinfo["node"]
            node_texts = n["texts"]
            is_sub = len(node_texts) > 1 and tinfo is not node_texts[0] and tinfo["orig_font_size"] < node_texts[0]["orig_font_size"]
            fs = caption_fs if is_sub else label_fs

            avail_w = max(n["local_box"][2] - 16.0 - n.get("icon_reserve_w", 0.0), 24.0)
            est_w = estimate_text_width(tinfo["text"], fs)
            if est_w > avail_w and est_w > 0:
                fs = max(9.5, round(fs * (avail_w / est_w), 1))

            tel.set("font-size", f"{fs:g}")
            tel.set("font-weight", style["typography"]["label_font_weight"])
            tel.set("fill", contrast_text_color(n["unified_fill"], pref_text, pref_light))

        for tspan in tel.findall(f".//{qn('tspan')}"):
            strip_style_keys(tspan, {"font-family", "fill"})
            tspan.set("font-family", ff)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    if hasattr(ET, "indent"):
        ET.indent(tree, space="  ")
    tree.write(out_path, encoding="utf-8", xml_declaration=True)

    centers = [(n["abs_box"][0] + n["abs_box"][2] / 2.0, n["abs_box"][1] + n["abs_box"][3] / 2.0) for n in nodes]
    orientation = ic.infer_orientation(centers)

    return {
        "input": str(svg_path),
        "output": str(out_path),
        "node_count": len(nodes),
        "scientific_node_count": len(nodes),
        "excluded_non_scientific_count": len(non_sci_shapes),
        "layout_orientation": orientation,
        "connector_count": len(connectors),
        "asset_bindings": bindings,
        "asset_counts_by_type": count_assets_by_type(bindings),
        "term_replacements": term_replacements_log,
        "font_family": ff,
        "palette_applied": sorted({n["unified_fill"] for n in nodes}),
    }


def build_new_figure(
    spec: dict[str, Any],
    style: dict[str, Any],
    assets_cfg: dict[str, Any],
    term_pairs: list[tuple[str, str]],
    out_path: Path,
) -> dict[str, Any]:
    """Generate a brand-new or replacement editable SVG strictly reusing confirmed style & asset rules."""
    orientation = str(spec.get("orientation") or "horizontal").lower()
    nodes_spec = spec.get("nodes") or []
    edges_spec = spec.get("edges") or []
    title_raw = str(spec.get("title") or "")
    title, _ = apply_term_replacements(title_raw, term_pairs)

    n_count = max(len(nodes_spec), 1)
    box_w = parse_float(spec.get("node_width"), 185.0)
    box_h = parse_float(spec.get("node_height"), 76.0)
    gap = parse_float(spec.get("gap"), 50.0)
    pad_x = 36.0
    top_pad = 64.0 if title else 36.0
    bot_pad = 36.0

    if orientation == "vertical":
        vw = parse_float(spec.get("width"), max(420.0, box_w + 2 * pad_x + 100.0))
        vh = parse_float(spec.get("height"), top_pad + n_count * box_h + (n_count - 1) * gap + bot_pad)
    elif orientation == "grid":
        cols = int(spec.get("cols") or math.ceil(math.sqrt(n_count)))
        rows = math.ceil(n_count / max(cols, 1))
        vw = parse_float(spec.get("width"), 2 * pad_x + cols * box_w + (cols - 1) * gap)
        vh = parse_float(spec.get("height"), top_pad + rows * box_h + (rows - 1) * gap + bot_pad)
    else:
        vw = parse_float(spec.get("width"), 2 * pad_x + n_count * box_w + (n_count - 1) * gap)
        vh = parse_float(spec.get("height"), top_pad + box_h + bot_pad + 16.0)

    root = ET.Element(qn("svg"))
    root.set("viewBox", f"0 0 {vw:g} {vh:g}")
    root.set("width", f"{vw:g}")
    root.set("height", f"{vh:g}")
    root.set("font-family", style["typography"]["font_family"])

    symbols: list[ET.Element] = []
    for info in (assets_cfg.get("assets") or {}).values():
        sym = build_asset_symbol(info, style)
        if sym is not None:
            symbols.append(sym)
    ensure_defs(root, style, symbols)

    bg = ET.SubElement(root, qn("rect"))
    bg.set("id", "unified-background")
    bg.set("x", "0")
    bg.set("y", "0")
    bg.set("width", f"{vw:g}")
    bg.set("height", f"{vh:g}")
    bg.set("fill", style["palette"]["background"])
    bg.set("stroke", "none")

    if title:
        t_fs = style["typography"]["title_font_size"]
        est_tw = estimate_text_width(title, t_fs)
        if est_tw > vw - 24.0 and est_tw > 0:
            t_fs = max(12.0, round(t_fs * ((vw - 24.0) / est_tw), 1))
        t_el = ET.SubElement(root, qn("text"))
        t_el.set("x", f"{vw / 2.0:g}")
        t_el.set("y", "34")
        t_el.set("text-anchor", "middle")
        t_el.set("font-family", style["typography"]["font_family"])
        t_el.set("font-size", f"{t_fs:g}")
        t_el.set("font-weight", style["typography"]["title_font_weight"])
        t_el.set("fill", contrast_text_color(style["palette"]["background"], style["palette"]["text"]))
        t_el.text = title

    positions: dict[str, tuple[float, float, float, float]] = {}
    stage_colors = style["palette"]["stage_colors"]
    fill_cycle = style["palette"]["fill_cycle"]
    asset_color_map = ensure_asset_color_map(style, assets_cfg)
    bindings: list[dict[str, Any]] = []

    cols = int(spec.get("cols") or math.ceil(math.sqrt(n_count))) if orientation == "grid" else n_count

    for idx, nspec in enumerate(nodes_spec):
        nid = str(nspec.get("id") or f"stage_{idx + 1}")
        label_raw = str(nspec.get("label") or nid)
        sub_raw = str(nspec.get("sublabel") or "")
        label, _ = apply_term_replacements(label_raw, term_pairs)
        sublabel, _ = apply_term_replacements(sub_raw, term_pairs)
        role = str(nspec.get("role") or nspec.get("stage") or "").lower()

        if orientation == "vertical":
            nx = (vw - box_w) / 2.0
            ny = top_pad + idx * (box_h + gap)
        elif orientation == "grid":
            r, c = divmod(idx, max(cols, 1))
            nx = pad_x + c * (box_w + gap)
            ny = top_pad + r * (box_h + gap)
        else:
            nx = pad_x + idx * (box_w + gap)
            ny = top_pad

        positions[nid] = (nx, ny, box_w, box_h)

        req_asset = str(nspec.get("asset") or "")
        matched = resolve_explicit_asset(req_asset, assets_cfg) if req_asset else None
        if matched is None and nspec.get("asset") is not False:
            matched = match_asset_for_node(nid, [label, sublabel, role], assets_cfg)

        fill = (
            stage_colors.get(role)
            or (asset_color_map.get(matched["asset_id"]) if matched else None)
            or fill_cycle[idx % len(fill_cycle)]
        )
        rect = ET.SubElement(root, qn("rect"))
        rect.set("id", nid)
        rect.set("x", f"{nx:g}")
        rect.set("y", f"{ny:g}")
        rect.set("width", f"{box_w:g}")
        rect.set("height", f"{box_h:g}")
        rect.set("rx", f"{style['geometry']['corner_radius']:g}")
        rect.set("ry", f"{style['geometry']['corner_radius']:g}")
        rect.set("fill", fill)
        rect.set("stroke", style["palette"]["node_stroke"])
        rect.set("stroke-width", f"{style['geometry']['stroke_width']:g}")

        text_cx = nx + box_w / 2.0
        avail_w = box_w - 16.0
        if matched and matched.get("resolved_path"):
            icon_size = min(box_h * 0.44, 30.0)
            ix = nx + 10.0
            iy = ny + (box_h - icon_size) / 2.0
            ug = ET.SubElement(root, qn("g"))
            ug.set("class", "unified-asset")
            ug.set("data-asset-id", matched["asset_id"])
            ug.set("data-node-id", nid)
            uel = ET.SubElement(ug, qn("use"))
            sym_ref = f"#{matched['symbol_id']}"
            uel.set("href", sym_ref)
            uel.set(f"{{{XLINK_NS}}}href", sym_ref)
            uel.set("x", f"{ix:g}")
            uel.set("y", f"{iy:g}")
            uel.set("width", f"{icon_size:g}")
            uel.set("height", f"{icon_size:g}")
            text_cx = (ix + icon_size + 8.0 + nx + box_w - 8.0) / 2.0
            avail_w = max(box_w - icon_size - 28.0, 24.0)
            node_lbls = [label] + ([sublabel] if sublabel else [])
            bindings.append(
                {
                    "node_id": nid,
                    "node_labels": node_lbls,
                    "asset_id": matched["asset_id"],
                    "symbol_id": matched["symbol_id"],
                    "file": matched["file"],
                    "placement": "left",
                    "bbox": [round(ix, 2), round(iy, 2), round(icon_size, 2), round(icon_size, 2)],
                }
            )

        t_fill = contrast_text_color(fill, style["palette"]["text"], style["palette"]["text_on_dark"])
        lbl_fs = style["typography"]["label_font_size"]
        est_lw = estimate_text_width(label, lbl_fs)
        if est_lw > avail_w and est_lw > 0:
            lbl_fs = max(9.5, round(lbl_fs * (avail_w / est_lw), 1))
        lbl_el = ET.SubElement(root, qn("text"))
        lbl_el.set("x", f"{text_cx:g}")
        lbl_el.set("y", f"{ny + (box_h * 0.44 if sublabel else box_h * 0.56):g}")
        lbl_el.set("text-anchor", "middle")
        lbl_el.set("font-family", style["typography"]["font_family"])
        lbl_el.set("font-size", f"{lbl_fs:g}")
        lbl_el.set("font-weight", style["typography"]["label_font_weight"])
        lbl_el.set("fill", t_fill)
        lbl_el.text = label

        if sublabel:
            sub_fs = style["typography"]["caption_font_size"]
            est_sw = estimate_text_width(sublabel, sub_fs)
            if est_sw > avail_w and est_sw > 0:
                sub_fs = max(9.0, round(sub_fs * (avail_w / est_sw), 1))
            sub_el = ET.SubElement(root, qn("text"))
            sub_el.set("x", f"{text_cx:g}")
            sub_el.set("y", f"{ny + box_h * 0.72:g}")
            sub_el.set("text-anchor", "middle")
            sub_el.set("font-family", style["typography"]["font_family"])
            sub_el.set("font-size", f"{sub_fs:g}")
            sub_el.set("fill", t_fill)
            sub_el.text = sublabel

    if not edges_spec and len(nodes_spec) > 1:
        edges_spec = [
            {"from": str(nodes_spec[i].get("id") or f"stage_{i + 1}"), "to": str(nodes_spec[i + 1].get("id") or f"stage_{i + 2}")}
            for i in range(len(nodes_spec) - 1)
        ]

    arrow_ref = f"url(#{style['geometry']['arrow_marker_id']})"
    for edge in edges_spec:
        src_id = str(edge.get("from") or "")
        dst_id = str(edge.get("to") or "")
        if src_id not in positions or dst_id not in positions:
            continue
        sx, sy, sw_b, sh_b = positions[src_id]
        dx, dy, dw_b, dh_b = positions[dst_id]
        if abs(dx - sx) >= abs(dy - sy):
            x1, y1 = (sx + sw_b, sy + sh_b / 2.0) if dx >= sx else (sx, sy + sh_b / 2.0)
            x2, y2 = (dx - 2.0, dy + dh_b / 2.0) if dx >= sx else (dx + dw_b + 2.0, dy + dh_b / 2.0)
        else:
            x1, y1 = (sx + sw_b / 2.0, sy + sh_b) if dy >= sy else (sx + sw_b / 2.0, sy)
            x2, y2 = (dx + dw_b / 2.0, dy - 2.0) if dy >= sy else (dx + dw_b / 2.0, dy + dh_b + 2.0)

        line = ET.SubElement(root, qn("line"))
        line.set("x1", f"{x1:g}")
        line.set("y1", f"{y1:g}")
        line.set("x2", f"{x2:g}")
        line.set("y2", f"{y2:g}")
        line.set("stroke", style["palette"]["connector"])
        line.set("stroke-width", f"{style['geometry']['connector_stroke_width']:g}")
        line.set("marker-end", arrow_ref)

        elabel_raw = str(edge.get("label") or "")
        if elabel_raw:
            elabel, _ = apply_term_replacements(elabel_raw, term_pairs)
            et_el = ET.SubElement(root, qn("text"))
            et_el.set("x", f"{(x1 + x2) / 2.0:g}")
            et_el.set("y", f"{(y1 + y2) / 2.0 - 6.0:g}")
            et_el.set("text-anchor", "middle")
            et_el.set("font-family", style["typography"]["font_family"])
            et_el.set("font-size", f"{style['typography']['caption_font_size']:g}")
            et_el.set("fill", contrast_text_color(style["palette"]["background"], style["palette"]["text"]))
            et_el.text = elabel

    tree = ET.ElementTree(root)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if hasattr(ET, "indent"):
        ET.indent(tree, space="  ")
    tree.write(out_path, encoding="utf-8", xml_declaration=True)

    return {
        "mode": "add-figure",
        "output": str(out_path),
        "node_count": len(nodes_spec),
        "scientific_node_count": len(nodes_spec),
        "excluded_non_scientific_count": 0,
        "orientation": orientation,
        "layout_orientation": orientation,
        "asset_bindings": bindings,
        "asset_counts_by_type": count_assets_by_type(bindings),
    }


def parse_carry_sources(carry_arg: str | None, carry_svgs: list[str] | None) -> dict[str, Path]:
    """Parse --carry (JSON list/dict or dir or SVG file) and --carry-svgs into {target_name: source_path}."""
    sources: dict[str, Path] = {}

    def add_path(p_str: str, target_name: str | None = None) -> None:
        p = Path(p_str)
        name = target_name or p.name
        sources[name] = p

    if carry_arg:
        cp = Path(carry_arg)
        if cp.is_dir():
            for sp in sorted(cp.glob("*.svg")):
                sources[sp.name] = sp
        elif cp.is_file() and cp.suffix.lower() == ".svg":
            sources[cp.name] = cp
        elif cp.is_file():
            payload = json.loads(cp.read_text(encoding="utf-8"))
            if isinstance(payload, list):
                for item in payload:
                    if isinstance(item, str):
                        add_path(item)
                    elif isinstance(item, dict):
                        p_val = item.get("path") or item.get("svg_path") or item.get("source")
                        if p_val:
                            add_path(str(p_val), item.get("name") or item.get("output_name"))
            elif isinstance(payload, dict):
                container = payload.get("unchanged") or payload.get("carry") or payload.get("figures")
                if isinstance(container, list):
                    for item in container:
                        if isinstance(item, str):
                            add_path(item)
                        elif isinstance(item, dict):
                            p_val = item.get("path") or item.get("svg_path") or item.get("source")
                            if p_val:
                                add_path(str(p_val), item.get("name") or item.get("output_name"))
                elif isinstance(container, dict):
                    for k, v in container.items():
                        if isinstance(v, str):
                            add_path(v, k)
                else:
                    for k, v in payload.items():
                        if isinstance(v, str) and v.lower().endswith(".svg"):
                            add_path(v, k)

    for item in carry_svgs or []:
        add_path(item)

    return sources


def build_object_summary(
    stage_bindings: dict[str, list[dict[str, Any]]],
    figure_inventory: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Compute per-figure, per-asset-class, and whole-series scientific object summaries."""
    per_figure: dict[str, dict[str, Any]] = {}
    by_asset_type: dict[str, int] = {}
    total_nodes = 0
    total_excluded = 0
    total_bound = 0

    for fname in sorted(stage_bindings.keys()):
        binds = stage_bindings.get(fname) or []
        inv = figure_inventory.get(fname) or {}
        sci_nodes = int(inv.get("scientific_node_count") or 0)
        excl_cnt = int(inv.get("excluded_non_scientific_count") or 0)
        fig_by_asset = count_assets_by_type(binds)
        total_nodes += sci_nodes
        total_excluded += excl_cnt
        total_bound += len(binds)
        for aid, cnt in fig_by_asset.items():
            by_asset_type[aid] = by_asset_type.get(aid, 0) + cnt
        per_figure[fname] = {
            "scientific_nodes": sci_nodes,
            "excluded_non_scientific": excl_cnt,
            "bound_assets": len(binds),
            "by_asset": fig_by_asset,
        }

    return {
        "total_figures": len(stage_bindings),
        "total_scientific_nodes": total_nodes,
        "total_excluded_non_scientific": total_excluded,
        "total_bound_assets": total_bound,
        "per_figure": per_figure,
        "by_asset_type": dict(sorted(by_asset_type.items())),
    }


def apply_carry_and_inheritance(
    out_dir: Path,
    target_names: set[str],
    prev_stage_bindings: dict[str, list[dict[str, Any]]],
    prev_figure_inventory: dict[str, dict[str, Any]],
    carry_sources: dict[str, Path],
    dropped_names: set[str],
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, dict[str, Any]], list[str]]:
    """Copy unchanged figures verbatim and inherit their exact mappings (registering [] even when empty)."""
    stage_bindings: dict[str, list[dict[str, Any]]] = {}
    figure_inventory: dict[str, dict[str, Any]] = {}
    carried_figures: list[str] = []

    candidate_names = (
        set(carry_sources.keys())
        | set(prev_stage_bindings.keys())
        | set(prev_figure_inventory.keys())
    ) - target_names - dropped_names

    for fname in sorted(candidate_names):
        dst = out_dir / fname
        src = carry_sources.get(fname)
        if src is None or not src.is_file():
            prev_out = (prev_figure_inventory.get(fname) or {}).get("output_path")
            if prev_out and Path(prev_out).is_file():
                src = Path(prev_out)
            elif dst.is_file():
                src = dst

        copied = False
        if src is not None and src.is_file():
            out_dir.mkdir(parents=True, exist_ok=True)
            if not dst.exists() or src.resolve() != dst.resolve():
                shutil.copy2(src, dst)
                copied = True

        inherited_binds = copy.deepcopy(prev_stage_bindings.get(fname, []))
        stage_bindings[fname] = inherited_binds  # Explicitly register [] even when figure has zero bindings

        if dst.is_file():
            inspected = ic.inspect_svg(dst)
            figure_inventory[fname] = {
                "action": "carried",
                "inherited": True,
                "copied_verbatim": copied or (src is not None and src.is_file()),
                "source_path": str(src) if src else str(dst),
                "output_path": str(dst),
                "scientific_node_count": int(inspected.get("node_count") or 0),
                "excluded_non_scientific_count": int(inspected.get("excluded_non_scientific_count") or 0),
                "bound_asset_count": len(inherited_binds),
                "asset_counts_by_type": count_assets_by_type(inherited_binds),
                "layout_orientation": inspected.get("layout_orientation") or "unknown",
            }
        else:
            prev_inv = copy.deepcopy(prev_figure_inventory.get(fname) or {})
            figure_inventory[fname] = {
                "action": "carried",
                "inherited": True,
                "carried_metadata_only": True,
                "source_path": prev_inv.get("source_path"),
                "output_path": prev_inv.get("output_path"),
                "scientific_node_count": int(prev_inv.get("scientific_node_count") or 0),
                "excluded_non_scientific_count": int(prev_inv.get("excluded_non_scientific_count") or 0),
                "bound_asset_count": len(inherited_binds),
                "asset_counts_by_type": count_assets_by_type(inherited_binds),
                "layout_orientation": prev_inv.get("layout_orientation") or "unknown",
            }
        carried_figures.append(fname)

    return (stage_bindings, figure_inventory, carried_figures)


def parse_add_spec_item(item: str) -> tuple[str, Path]:
    if "=" in item:
        name_part, path_part = item.split("=", 1)
        p = Path(path_part.strip())
        fname = name_part.strip()
        if not fname.lower().endswith(".svg"):
            fname += ".svg"
        return (fname, p)
    p = Path(item)
    spec = json.loads(p.read_text(encoding="utf-8"))
    fname = str(spec.get("output_name") or spec.get("filename") or f"{p.stem}.svg")
    if not fname.lower().endswith(".svg"):
        fname += ".svg"
    return (fname, p)


def main() -> None:
    parser = argparse.ArgumentParser(description="Unify scientific SVG series or add/replace figures reusing frozen style & asset maps.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_unify = sub.add_parser("unify", help="Unify SVG series (supports whole-series --reuse / --previous-map / --carry / --add-spec)")
    p_unify.add_argument("--inputs", nargs="*", default=[], help="Input series SVG files to unify or replace")
    p_unify.add_argument("--from-brief", default=None, help="Auto-load inputs/style/assets/terms from inspect_case.py brief JSON")
    p_unify.add_argument("--style", default=None, help="Path to style.json")
    p_unify.add_argument("--reuse", default=None, help="Path to previous confirmed style_config.json to freeze and reuse")
    p_unify.add_argument("--assets-map", default=None, help="Path to assets_map.json")
    p_unify.add_argument("--previous-map", default=None, help="Path to previous confirmed asset_mapping.json for whole-series inheritance")
    p_unify.add_argument("--assets-dir", default=None, help="Directory holding external asset SVG files")
    p_unify.add_argument("--terms", default=None, help="Path to terms.csv or glossary JSON")
    p_unify.add_argument("--carry", default=None, help="JSON manifest, directory, or SVG of unchanged figures to carry verbatim")
    p_unify.add_argument("--carry-svgs", nargs="*", default=[], help="Direct list of unchanged SVG paths to carry verbatim")
    p_unify.add_argument("--add-spec", nargs="*", default=[], help="New/replacement figure spec JSON(s) (path or name.svg=path)")
    p_unify.add_argument("--drop", nargs="*", default=[], help="Optional figure filenames to drop from inherited mapping")
    p_unify.add_argument("--out-dir", required=True, help="Directory for unified SVG files")
    p_unify.add_argument("--output-map", default=None, help="Optional JSON mapping input basename -> output filename")
    p_unify.add_argument("--style-out", default=None, help="Path to write reusable style_config.json")
    p_unify.add_argument("--asset-map-out", default=None, help="Path to write reusable asset_mapping.json")
    p_unify.add_argument("--report-out", default=None, help="Path to write unification report JSON")

    p_add = sub.add_parser("add-figure", help="Generate a newly added/replaced SVG reusing frozen style & asset mapping")
    p_add.add_argument("--spec", required=True, help="JSON spec describing the new/replaced figure")
    p_add.add_argument("--style", default=None, help="Path to confirmed style_config.json or style.json")
    p_add.add_argument("--reuse", default=None, help="Alias for --style (frozen style_config.json)")
    p_add.add_argument("--assets-map", default=None, help="Path to confirmed asset_mapping.json or assets_map.json")
    p_add.add_argument("--previous-map", default=None, help="Alias for --assets-map with full whole-series inheritance")
    p_add.add_argument("--assets-dir", default=None, help="Directory holding external asset SVG files")
    p_add.add_argument("--terms", default=None, help="Optional terms.csv path")
    p_add.add_argument("--carry", default=None, help="Optional unchanged figure manifest/dir to carry into output directory")
    p_add.add_argument("--carry-svgs", nargs="*", default=[], help="Optional direct list of unchanged SVG paths to carry")
    p_add.add_argument("--drop", nargs="*", default=[], help="Optional figure filenames to drop from inherited mapping")
    p_add.add_argument("--out", required=True, help="Output SVG file path")
    p_add.add_argument("--asset-map-out", default=None, help="Optional path to write updated whole-series asset_mapping.json")
    p_add.add_argument("--style-out", default=None, help="Optional path to write frozen style_config.json")

    args = parser.parse_args()

    if args.command == "unify":
        svg_paths = [Path(x) for x in args.inputs]
        reuse_path = Path(args.reuse) if args.reuse else None
        style_path = Path(args.style) if args.style else None
        prev_map_path = Path(args.previous_map) if args.previous_map else None
        assets_map_path = Path(args.assets_map) if args.assets_map else None
        terms_path = Path(args.terms) if args.terms else None

        if args.from_brief:
            brief = json.loads(Path(args.from_brief).read_text(encoding="utf-8"))
            inv = brief.get("inputs") or {}
            if not svg_paths and not args.add_spec:
                svg_paths = [Path(x) for x in (inv.get("series_svgs") or [])]
            if not reuse_path and not style_path and inv.get("style_files"):
                style_path = Path(inv["style_files"][0])
            if not prev_map_path and not assets_map_path and inv.get("assets_map_files"):
                assets_map_path = Path(inv["assets_map_files"][0])
            if not terms_path and inv.get("term_files"):
                terms_path = Path(inv["term_files"][0])

        # 1. Style (frozen when --reuse provided)
        if reuse_path and reuse_path.is_file():
            style_cfg = normalize_style(json.loads(reuse_path.read_text(encoding="utf-8")))
            style_cfg["reused_from"] = str(reuse_path)
        else:
            raw_style = json.loads(style_path.read_text(encoding="utf-8")) if (style_path and style_path.is_file()) else {}
            style_cfg = normalize_style(raw_style)

        # 2. Asset library & previous bindings
        search_dirs = [
            d
            for d in [
                Path(args.assets_dir) if args.assets_dir else None,
                prev_map_path.parent if prev_map_path else None,
                assets_map_path.parent if assets_map_path else None,
                svg_paths[0].parent if svg_paths else None,
                Path("."),
            ]
            if d is not None
        ]

        prev_stage_bindings: dict[str, list[dict[str, Any]]] = {}
        prev_figure_inventory: dict[str, dict[str, Any]] = {}
        if prev_map_path and prev_map_path.is_file():
            prev_raw = json.loads(prev_map_path.read_text(encoding="utf-8"))
            assets_cfg = normalize_assets_map(prev_raw, search_dirs)
            prev_stage_bindings = copy.deepcopy(prev_raw.get("stage_bindings") or {})
            prev_figure_inventory = copy.deepcopy(prev_raw.get("figure_inventory") or {})
        else:
            assets_cfg = normalize_assets_map({}, search_dirs)

        if assets_map_path and assets_map_path.is_file():
            extra_assets = normalize_assets_map(json.loads(assets_map_path.read_text(encoding="utf-8")), search_dirs)
            assets_cfg = merge_asset_configs(assets_cfg, extra_assets)
            if not prev_map_path:
                assets_cfg["raw_source_assets_map"] = extra_assets.get("raw_source_assets_map") or {}

        ensure_asset_color_map(style_cfg, assets_cfg)

        # 3. Terms (merge onto frozen rules when reusing)
        new_pairs, new_prot = load_terms(terms_path)
        term_pairs, protected_terms = merge_terms(
            style_cfg.get("term_normalization_rules"),
            style_cfg.get("protected_terms"),
            new_pairs,
            new_prot,
        )

        # 4. Extend frozen series_color_map without mutating existing mappings
        series_color_map = collect_series_color_map(svg_paths, style_cfg, style_cfg.get("series_color_map"))

        out_dir = Path(args.out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        name_map: dict[str, str] = {}
        if args.output_map and Path(args.output_map).is_file():
            name_map = json.loads(Path(args.output_map).read_text(encoding="utf-8"))

        unify_targets = [(sp, name_map.get(sp.name, sp.name)) for sp in svg_paths]
        spec_targets = [parse_add_spec_item(item) for item in (args.add_spec or [])]
        all_target_names = {tname for _, tname in unify_targets} | {tname for tname, _ in spec_targets}
        dropped_names = set(args.drop or [])

        # 5. Carry unchanged figures verbatim and inherit their mappings (including empty [])
        carry_sources = parse_carry_sources(args.carry, args.carry_svgs)
        stage_bindings, figure_inventory, carried_figures = apply_carry_and_inheritance(
            out_dir,
            all_target_names,
            prev_stage_bindings,
            prev_figure_inventory,
            carry_sources,
            dropped_names,
        )

        replaced_figures: list[str] = []
        added_figures: list[str] = []
        purged_previous_keys: list[str] = []
        results: list[dict[str, Any]] = []

        # 6. Process unified/replaced SVG inputs
        for sp, target_name in unify_targets:
            was_prev = target_name in prev_stage_bindings or target_name in prev_figure_inventory
            if was_prev:
                replaced_figures.append(target_name)
                purged_previous_keys.append(target_name)
                action = "replaced"
            elif prev_map_path or reuse_path:
                added_figures.append(target_name)
                action = "added"
            else:
                action = "unified"

            out_svg = out_dir / target_name
            res = unify_single_svg(sp, out_svg, style_cfg, series_color_map, assets_cfg, term_pairs)
            res["action"] = action
            results.append(res)

            stage_bindings[target_name] = res["asset_bindings"]
            figure_inventory[target_name] = {
                "action": action,
                "inherited": False,
                "source_path": str(sp),
                "output_path": str(out_svg),
                "scientific_node_count": res["scientific_node_count"],
                "excluded_non_scientific_count": res["excluded_non_scientific_count"],
                "bound_asset_count": len(res["asset_bindings"]),
                "asset_counts_by_type": res["asset_counts_by_type"],
                "layout_orientation": res["layout_orientation"],
            }

        # 7. Process newly generated/replaced spec figures
        for target_name, spec_path in spec_targets:
            was_prev = target_name in prev_stage_bindings or target_name in prev_figure_inventory
            if was_prev:
                replaced_figures.append(target_name)
                purged_previous_keys.append(target_name)
                action = "replaced"
            else:
                added_figures.append(target_name)
                action = "added"

            spec = json.loads(spec_path.read_text(encoding="utf-8"))
            out_svg = out_dir / target_name
            res = build_new_figure(spec, style_cfg, assets_cfg, term_pairs, out_svg)
            res["action"] = action
            results.append(res)

            stage_bindings[target_name] = res["asset_bindings"]
            figure_inventory[target_name] = {
                "action": action,
                "inherited": False,
                "source_path": str(spec_path),
                "output_path": str(out_svg),
                "scientific_node_count": res["scientific_node_count"],
                "excluded_non_scientific_count": res["excluded_non_scientific_count"],
                "bound_asset_count": len(res["asset_bindings"]),
                "asset_counts_by_type": res["asset_counts_by_type"],
                "layout_orientation": res["layout_orientation"],
            }

        # Deterministic key ordering & whole-series object summary
        assets_cfg["stage_bindings"] = {k: stage_bindings[k] for k in sorted(stage_bindings.keys())}
        assets_cfg["figure_inventory"] = {k: figure_inventory[k] for k in sorted(figure_inventory.keys())}
        assets_cfg["object_summary"] = build_object_summary(assets_cfg["stage_bindings"], assets_cfg["figure_inventory"])
        assets_cfg["inheritance"] = {
            "previous_map_path": str(prev_map_path) if prev_map_path else None,
            "carried_figures": sorted(carried_figures),
            "replaced_figures": sorted(set(replaced_figures)),
            "added_figures": sorted(set(added_figures)),
            "purged_previous_keys": sorted(set(purged_previous_keys)),
            "dropped_figures": sorted(dropped_names),
        }

        style_cfg["series_color_map"] = series_color_map
        style_cfg["protected_terms"] = protected_terms
        style_cfg["term_normalization_rules"] = [{"from": s, "to": d} for s, d in term_pairs]

        if args.style_out:
            so = Path(args.style_out)
            so.parent.mkdir(parents=True, exist_ok=True)
            so.write_text(json.dumps(style_cfg, ensure_ascii=False, indent=2), encoding="utf-8")

        if args.asset_map_out:
            ao = Path(args.asset_map_out)
            ao.parent.mkdir(parents=True, exist_ok=True)
            ao.write_text(json.dumps(assets_cfg, ensure_ascii=False, indent=2), encoding="utf-8")

        report = {
            "status": "ok",
            "figures_processed": len(results),
            "figures_carried": len(carried_figures),
            "total_series_figures": assets_cfg["object_summary"]["total_figures"],
            "object_summary": assets_cfg["object_summary"],
            "inheritance": assets_cfg["inheritance"],
            "style_config_written": args.style_out,
            "asset_mapping_written": args.asset_map_out,
            "figures": results,
        }
        if args.report_out:
            ro = Path(args.report_out)
            ro.parent.mkdir(parents=True, exist_ok=True)
            ro.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

        print(json.dumps(report, ensure_ascii=False, indent=2))

    elif args.command == "add-figure":
        style_src = args.reuse or args.style
        if not style_src:
            parser.error("add-figure requires --reuse or --style")
        spec_path = Path(args.spec)
        spec = json.loads(spec_path.read_text(encoding="utf-8"))
        style_path = Path(style_src)
        style_cfg = normalize_style(json.loads(style_path.read_text(encoding="utf-8")))
        style_cfg["reused_from"] = str(style_path)

        prev_map_arg = args.previous_map or args.assets_map
        prev_map_path = Path(prev_map_arg) if prev_map_arg else None
        search_dirs = [
            d
            for d in [
                Path(args.assets_dir) if args.assets_dir else None,
                prev_map_path.parent if prev_map_path else None,
                spec_path.parent,
                Path("."),
            ]
            if d is not None
        ]

        prev_stage_bindings: dict[str, list[dict[str, Any]]] = {}
        prev_figure_inventory: dict[str, dict[str, Any]] = {}
        if prev_map_path and prev_map_path.is_file():
            raw_am = json.loads(prev_map_path.read_text(encoding="utf-8"))
            assets_cfg = normalize_assets_map(raw_am, search_dirs)
            prev_stage_bindings = copy.deepcopy(raw_am.get("stage_bindings") or {})
            prev_figure_inventory = copy.deepcopy(raw_am.get("figure_inventory") or {})
        else:
            assets_cfg = normalize_assets_map({}, search_dirs)

        ensure_asset_color_map(style_cfg, assets_cfg)

        new_pairs, new_prot = load_terms(Path(args.terms) if args.terms else None)
        term_pairs, protected_terms = merge_terms(
            style_cfg.get("term_normalization_rules"),
            style_cfg.get("protected_terms"),
            new_pairs,
            new_prot,
        )

        out_path = Path(args.out)
        target_name = out_path.name
        carry_sources = parse_carry_sources(args.carry, args.carry_svgs)
        dropped_names = set(args.drop or [])
        stage_bindings, figure_inventory, carried_figures = apply_carry_and_inheritance(
            out_path.parent,
            {target_name},
            prev_stage_bindings,
            prev_figure_inventory,
            carry_sources,
            dropped_names,
        )

        was_prev = target_name in prev_stage_bindings or target_name in prev_figure_inventory
        res = build_new_figure(spec, style_cfg, assets_cfg, term_pairs, out_path)
        res["action"] = "replaced" if was_prev else "added"

        stage_bindings[target_name] = res["asset_bindings"]
        figure_inventory[target_name] = {
            "action": res["action"],
            "inherited": False,
            "source_path": str(spec_path),
            "output_path": str(out_path),
            "scientific_node_count": res["scientific_node_count"],
            "excluded_non_scientific_count": res["excluded_non_scientific_count"],
            "bound_asset_count": len(res["asset_bindings"]),
            "asset_counts_by_type": res["asset_counts_by_type"],
            "layout_orientation": res["layout_orientation"],
        }

        assets_cfg["stage_bindings"] = {k: stage_bindings[k] for k in sorted(stage_bindings.keys())}
        assets_cfg["figure_inventory"] = {k: figure_inventory[k] for k in sorted(figure_inventory.keys())}
        assets_cfg["object_summary"] = build_object_summary(assets_cfg["stage_bindings"], assets_cfg["figure_inventory"])
        assets_cfg["inheritance"] = {
            "previous_map_path": str(prev_map_path) if prev_map_path else None,
            "carried_figures": sorted(carried_figures),
            "replaced_figures": [target_name] if was_prev else [],
            "added_figures": [] if was_prev else [target_name],
            "purged_previous_keys": [target_name] if was_prev else [],
            "dropped_figures": sorted(dropped_names),
        }

        if args.asset_map_out:
            ao = Path(args.asset_map_out)
            ao.parent.mkdir(parents=True, exist_ok=True)
            ao.write_text(json.dumps(assets_cfg, ensure_ascii=False, indent=2), encoding="utf-8")
            res["asset_mapping_written"] = str(ao)

        if args.style_out:
            style_cfg["protected_terms"] = protected_terms
            style_cfg["term_normalization_rules"] = [{"from": s, "to": d} for s, d in term_pairs]
            so = Path(args.style_out)
            so.parent.mkdir(parents=True, exist_ok=True)
            so.write_text(json.dumps(style_cfg, ensure_ascii=False, indent=2), encoding="utf-8")
            res["style_config_written"] = str(so)

        res["object_summary"] = assets_cfg["object_summary"]
        res["inheritance"] = assets_cfg["inheritance"]
        print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
