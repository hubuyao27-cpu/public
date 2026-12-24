#!/usr/bin/env python3
"""Step 3: Build, non-destructively edit, or adapt native editable PPTX presentations
while preserving slide masters, layouts, aspect ratios, native OOXML charts (+ embedded
.xlsx), dark/light contrast, pre-edit snapshots, and slide-by-slide diff logs.
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse, copy, datetime, os, posixpath, re, shutil, tempfile, zipfile
from pathlib import Path
from typing import Any

from lxml import etree as LET
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE, PP_PLACEHOLDER
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt

from common import (
    CHART_GRAPHIC_URI, CHART_REL_TYPE, NS_A, NS_C, NS_CT, NS_P, NS_R, NS_REL,
    atomic_write_json, check_embedded_xlsx, classify_bg_polarity, compact_text,
    detect_decorative_zones, emu_to_in, ensure_dir, estimate_text_height_pt,
    extract_theme_color_map, get_ordered_slide_parts, has_python_pkg, in_to_emu,
    local_tag, read_json, rels_path_for, resolve_default_text_rgb, resolve_rel_target,
    resolve_slide_or_layout_bg_rgb, scan_pptx_native_charts, sha256_file, wcag_contrast_ratio,
)

CHROME_PH = {PP_PLACEHOLDER.DATE, PP_PLACEHOLDER.FOOTER, PP_PLACEHOLDER.SLIDE_NUMBER, PP_PLACEHOLDER.HEADER}
TITLE_PH = {PP_PLACEHOLDER.TITLE, PP_PLACEHOLDER.CENTER_TITLE}
CONTENT_PH = {PP_PLACEHOLDER.BODY, PP_PLACEHOLDER.OBJECT}
DEFAULT_CT = {
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "xlsm": "application/vnd.ms-excel.sheet.macroEnabled.12",
    "xls": "application/vnd.ms-excel",
    "rels": "application/vnd.openxmlformats-package.relationships+xml",
    "xml": "application/xml", "png": "image/png", "jpeg": "image/jpeg", "jpg": "image/jpeg",
}


def _exc(category: str, severity: str, slide_id: str, message: str, mitigation: str = "") -> dict[str, str]:
    d = {"category": category, "severity": severity, "slide_id": slide_id, "message": message}
    if mitigation:
        d["mitigation"] = mitigation
    return d


def parse_hex_color(hex_str: str | None, fallback: tuple[int, int, int]) -> RGBColor:
    if hex_str and isinstance(hex_str, str):
        s = hex_str.strip().lstrip("#")
        if len(s) == 6:
            try:
                return RGBColor(int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
            except ValueError:
                pass
    return RGBColor(*fallback)


def clear_all_slides(prs: Presentation) -> None:
    sld_id_lst = prs.slides._sldIdLst
    for idx in range(len(sld_id_lst) - 1, -1, -1):
        sld_id = sld_id_lst[idx]
        prs.part.drop_rel(sld_id.rId)
        sld_id_lst.remove(sld_id)


def capture_slide_snapshot(slide: Any, slide_number: int, charts_on_slide: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    title_txt, texts, shapes_map = "", [], {}
    image_count = table_count = chart_count = 0
    for sh in slide.shapes:
        if sh.has_text_frame:
            t = sh.text_frame.text.strip()
            shapes_map[sh.name] = compact_text(t, 200)
            if t:
                texts.append(t)
            if not title_txt and (sh == slide.shapes.title or (sh.is_placeholder and sh.placeholder_format.idx == 0)):
                title_txt = compact_text(t, 160)
        if sh.shape_type == 13:
            image_count += 1
        if sh.has_table:
            table_count += 1
        if sh.has_chart:
            chart_count += 1
    notes = slide.notes_slide.notes_text_frame.text.strip() if (slide.has_notes_slide and slide.notes_slide.notes_text_frame) else ""
    return {
        "slide_number": slide_number, "layout_name": slide.slide_layout.name, "title": title_txt,
        "text_preview": compact_text(" | ".join(texts), 300), "image_count": image_count,
        "table_count": table_count, "chart_count": chart_count,
        "chart_parts": [c.get("chart_part") for c in (charts_on_slide or []) if c.get("chart_part")],
        "speaker_notes_preview": compact_text(notes, 200), "shapes": shapes_map,
    }


def get_slide_visual_ctx(slide: Any, theme_rgb_map: dict[str, tuple[int, int, int]], slide_w: float, slide_h: float) -> dict[str, Any]:
    bg_rgb = resolve_slide_or_layout_bg_rgb(slide, theme_rgb_map)
    polarity = classify_bg_polarity(bg_rgb)
    need_fg = wcag_contrast_ratio(resolve_default_text_rgb(slide, theme_rgb_map), bg_rgb) < 4.5
    deco_zones, safe_box = detect_decorative_zones(slide.slide_layout, slide_w, slide_h)
    dark = polarity == "dark"
    return {
        "bg_rgb": bg_rgb, "bg_polarity": polarity, "need_fg_override": need_fg,
        "fg_rgb": RGBColor(244, 247, 252) if dark else RGBColor(24, 34, 48),
        "caption_rgb": RGBColor(203, 213, 225) if dark else RGBColor(71, 85, 105),
        "callout_bg": RGBColor(30, 41, 59) if dark else RGBColor(238, 244, 252),
        "callout_fg": RGBColor(248, 250, 252) if dark else RGBColor(24, 42, 68),
        "callout_border": RGBColor(96, 165, 250) if dark else None,
        "deco_zones": deco_zones, "safe_box": safe_box,
    }


def choose_layout(prs: Presentation, slide_spec: dict[str, Any], has_native_chart: bool = False) -> Any:
    layouts = prs.slide_layouts
    if not layouts:
        raise RuntimeError("Template presentation has no slide layouts.")
    lay_idx = slide_spec.get("layout_index")
    if isinstance(lay_idx, int) and 0 <= lay_idx < len(layouts):
        return layouts[lay_idx]
    lay_name = str(slide_spec.get("layout_name") or "").strip().lower()
    if lay_name:
        for exact in (True, False):
            for lay in layouts:
                nm = lay.name.strip().lower()
                if (nm == lay_name) if exact else (lay_name in nm):
                    return lay
    role = str(slide_spec.get("narrative_role") or "").lower()
    has_two = bool(slide_spec.get("right_bullets")) or (
        bool(slide_spec.get("bullets")) and bool(slide_spec.get("figure") or slide_spec.get("table") or has_native_chart)
    )
    if role in ("title", "cover", "closing", "ending"):
        for lay in layouts:
            if any(k in lay.name.lower() for k in ("title slide", "cover", "封面")):
                return lay
        return layouts[0]
    if role in ("section", "divider"):
        for lay in layouts:
            if any(k in lay.name.lower() for k in ("section", "过渡", "章节")):
                return lay
    if has_two:
        for lay in layouts:
            if any(k in lay.name.lower() for k in ("two", "comparison", "两栏", "对比")) or sum(
                1 for p in lay.placeholders if p.placeholder_format.type in CONTENT_PH
            ) >= 2:
                return lay
    for lay in layouts:
        if any(k in lay.name.lower() for k in ("title and content", "content", "内容")):
            return lay
    for lay in layouts:
        phs = list(lay.placeholders)
        if any(p.placeholder_format.type in TITLE_PH for p in phs) and any(p.placeholder_format.type in CONTENT_PH for p in phs):
            return lay
    return layouts[min(1, len(layouts) - 1)]


def normalize_bullet_item(item: Any) -> tuple[str, str, int]:
    if isinstance(item, dict):
        return (str(item.get("bold_prefix") or "").strip(), str(item.get("text") or "").strip(), int(item.get("level") or 0))
    return ("", str(item or "").strip(), 0)


def choose_fitted_font_pt(
    items: list[tuple[str, str, int]], box_w: float, box_h: float, pref_pt: float, min_pt: float, sp_after: float = 5.0
) -> tuple[float, bool]:
    avail_h = max(18.0, box_h * 72.0)
    pt = pref_pt
    while pt >= min_pt:
        paras = [((f"{bp} {txt}" if bp else txt), max(min_pt, pt - lvl * 1.5), sp_after) for bp, txt, lvl in items]
        if estimate_text_height_pt(paras, box_w)[0] <= avail_h * 0.96:
            return pt, False
        pt = round(pt - 1.0, 1)
    return min_pt, True


def capture_existing_text_style(tf: Any) -> dict[str, Any]:
    style: dict[str, Any] = {"font_name": None, "font_size_pt": None, "color_rgb": None}
    for para in tf.paragraphs:
        for obj in [para, *para.runs]:
            f = obj.font
            if not f:
                continue
            if not style["font_name"] and f.name:
                style["font_name"] = f.name
            if not style["font_size_pt"] and f.size:
                style["font_size_pt"] = round(f.size.pt, 1)
            try:
                if not style["color_rgb"] and f.color and f.color.rgb:
                    style["color_rgb"] = f.color.rgb
            except Exception:
                pass
    return style


def write_bullets_to_frame(
    tf: Any, raw_bullets: list[Any], box_w: float, box_h: float, preferred_pt: float = 16.0, min_pt: float = 12.0,
    preserve_style: dict[str, Any] | None = None, space_after_pt: float = 6.0, fallback_rgb: RGBColor | None = None,
) -> dict[str, Any]:
    items = [it for it in (normalize_bullet_item(b) for b in raw_bullets) if it[0] or it[1]]
    if not items:
        return {"written": 0, "font_pt": preferred_pt, "tight_fit": False}
    st = preserve_style or {}
    chosen_pt, tight = choose_fitted_font_pt(items, box_w, box_h, st.get("font_size_pt") or preferred_pt, min_pt, space_after_pt)
    tf.clear()
    tf.word_wrap = True
    fname, crgb = st.get("font_name"), st.get("color_rgb") or fallback_rgb
    for idx, (bp, txt, lvl) in enumerate(items):
        p = tf.paragraphs[0] if idx == 0 else tf.add_paragraph()
        p.level, p.space_after = max(0, min(3, lvl)), Pt(space_after_pt)
        lpt = max(min_pt, chosen_pt - lvl * 1.5)
        for is_bold, seg in ((True, bp + (" " if (txt and not bp.endswith(("：", " "))) else "")) if bp else (False, ""), (False, txt)):
            if not seg:
                continue
            r = p.add_run()
            r.text, r.font.size = seg, Pt(lpt)
            if is_bold:
                r.font.bold = True
            if fname:
                r.font.name = fname
            if crgb:
                r.font.color.rgb = crgb
    return {"written": len(items), "font_pt": chosen_pt, "tight_fit": tight}


def write_single_text(
    tf: Any, text: str, box_w: float, box_h: float, preferred_pt: float, min_pt: float,
    bold: bool = False, preserve_style: dict[str, Any] | None = None, fallback_rgb: RGBColor | None = None,
) -> bool:
    st = preserve_style or {}
    chosen_pt, tight = choose_fitted_font_pt([("", text, 0)], box_w, box_h, st.get("font_size_pt") or preferred_pt, min_pt, 2.0)
    tf.clear()
    tf.word_wrap = True
    r = tf.paragraphs[0].add_run()
    r.text, r.font.size = text, Pt(chosen_pt)
    if bold:
        r.font.bold = True
    if st.get("font_name"):
        r.font.name = st["font_name"]
    crgb = st.get("color_rgb") or fallback_rgb
    if crgb:
        r.font.color.rgb = crgb
    return tight


def get_image_size_px(img_path: Path) -> tuple[int, int] | None:
    if not has_python_pkg("PIL"):
        return None
    try:
        from PIL import Image
        with Image.open(img_path) as im:
            return im.size
    except Exception:
        return None


def add_caption_box(slide: Any, caption: str, left: float, top: float, width: float, height: float, cap_rgb: RGBColor) -> None:
    tf = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height)).text_frame
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = Inches(0.04)
    tf.margin_top = tf.margin_bottom = Inches(0.02)
    p = tf.paragraphs[0]
    p.alignment = PP_ALIGN.CENTER
    r = p.add_run()
    r.text, r.font.size, r.font.italic, r.font.color.rgb = caption, Pt(10.5), True, cap_rgb


def insert_figure_in_box(
    slide: Any, fig_spec: dict[str, Any], box_in: list[float], exceptions: list[dict[str, Any]],
    slide_id: str, search_roots: list[Path], cap_rgb: RGBColor,
) -> bool:
    raw_path = str(fig_spec.get("path") or "").strip()
    if not raw_path:
        exceptions.append(_exc("missing_figure", "warning", slide_id, f"Slide {slide_id} figure lacks path; skipped.", "Documented in exceptions."))
        return False
    img_path = Path(raw_path)
    if not img_path.exists():
        for root in search_roots:
            cand = (root / raw_path).resolve()
            if cand.exists():
                img_path = cand
                break
    if not img_path.exists():
        exceptions.append(_exc("missing_figure", "warning", slide_id, f"Figure not found: {raw_path}; skipped without placeholder.", "Verify path."))
        return False
    left, top, width, height = box_in
    caption = str(fig_spec.get("caption") or "").strip()
    cap_h = 0.52 if caption else 0.0
    zone_h = max(0.8, height - cap_h - (0.08 if caption else 0.0))
    px = get_image_size_px(img_path)
    if px and px[0] > 0 and px[1] > 0:
        ar = px[0] / px[1]
        dw, dh = (width, width / ar) if ar > (width / zone_h) else (zone_h * ar, zone_h)
        dl, dt = left + (width - dw) / 2.0, top + (zone_h - dh) / 2.0
        slide.shapes.add_picture(str(img_path), Inches(dl), Inches(dt), width=Inches(dw), height=Inches(dh))
        cap_top = dt + dh + 0.05
    else:
        pic = slide.shapes.add_picture(str(img_path), Inches(left), Inches(top), width=Inches(width))
        if emu_to_in(pic.height) > zone_h:
            scale = zone_h / emu_to_in(pic.height)
            pic.height, pic.width = Inches(zone_h), Inches(emu_to_in(pic.width) * scale)
        cap_top = top + emu_to_in(pic.height) + 0.05
    if caption:
        add_caption_box(slide, caption, left, cap_top, width, cap_h, cap_rgb)
    return True


def insert_table_in_box(slide: Any, tbl_spec: dict[str, Any], box_in: list[float], accent_rgb: RGBColor, cap_rgb: RGBColor) -> bool:
    headers = [str(h) for h in tbl_spec.get("headers") or []]
    rows = [[str(c) for c in r] for r in tbl_spec.get("rows") or []]
    n_cols = max(len(headers), max((len(r) for r in rows), default=0))
    if n_cols == 0:
        return False
    all_rows = ([headers + [""] * (n_cols - len(headers))] if headers else []) + [r + [""] * (n_cols - len(r)) for r in rows]
    n_rows = len(all_rows)
    left, top, width, height = box_in
    caption = str(tbl_spec.get("caption") or "").strip()
    cap_h = 0.46 if caption else 0.0
    row_h = min(0.56, max(0.35, max(1.2, height - cap_h - (0.12 if caption else 0.0)) / max(1, n_rows)))
    tbl_h = round(row_h * n_rows, 3)
    cell_pt = 12.0 if row_h >= 0.42 and n_cols <= 5 else (10.5 if row_h >= 0.36 else 9.5)
    tbl = slide.shapes.add_table(n_rows, n_cols, Inches(left), Inches(top), Inches(width), Inches(tbl_h)).table
    for ci in range(n_cols):
        tbl.columns[ci].width = Inches(width / n_cols)
    for ri in range(n_rows):
        tbl.rows[ri].height = Inches(row_h)
    hdr_rgb = accent_rgb if wcag_contrast_ratio((255, 255, 255), (accent_rgb[0], accent_rgb[1], accent_rgb[2])) >= 4.5 else RGBColor(25, 58, 96)
    for ri, rvals in enumerate(all_rows):
        is_hdr = bool(headers) and ri == 0
        for ci, val in enumerate(rvals):
            cell = tbl.cell(ri, ci)
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            cell.margin_left = cell.margin_right = Inches(0.06)
            cell.margin_top = cell.margin_bottom = Inches(0.03)
            cell.fill.solid()
            cell.fill.fore_color.rgb = hdr_rgb if is_hdr else (RGBColor(246, 248, 252) if ri % 2 == 1 else RGBColor(255, 255, 255))
            cell.text_frame.word_wrap = True
            p = cell.text_frame.paragraphs[0]
            p.alignment = PP_ALIGN.LEFT if ci == 0 else PP_ALIGN.CENTER
            r = p.add_run()
            r.text, r.font.size = val, Pt(cell_pt)
            if is_hdr:
                r.font.bold, r.font.color.rgb = True, RGBColor(255, 255, 255)
            else:
                r.font.color.rgb = RGBColor(28, 36, 48)
    if caption:
        add_caption_box(slide, caption, left, top + tbl_h + 0.10, width, cap_h, cap_rgb)
    return True


def add_callout_banner(slide: Any, text: str, accent_rgb: RGBColor, vctx: dict[str, Any]) -> None:
    sl, st, sw, sh = vctx["safe_box"]
    rect = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(sl), Inches(round(st + sh - 0.50, 3)), Inches(sw), Inches(0.46))
    rect.fill.solid()
    rect.fill.fore_color.rgb = vctx["callout_bg"]
    rect.line.color.rgb = vctx["callout_border"] or accent_rgb
    rect.line.width = Pt(1.0)
    tf = rect.text_frame
    tf.word_wrap, tf.vertical_anchor = True, MSO_ANCHOR.MIDDLE
    tf.margin_left = tf.margin_right = Inches(0.14)
    tf.margin_top = tf.margin_bottom = Inches(0.04)
    r = tf.paragraphs[0].add_run()
    r.text, r.font.size, r.font.bold, r.font.color.rgb = text, Pt(11.5), True, vctx["callout_fg"]


def prune_unused_placeholders(slide: Any, used_ids: set[int]) -> None:
    for sh in list(slide.shapes):
        if not sh.is_placeholder or sh.shape_id in used_ids:
            continue
        try:
            if sh.placeholder_format.type in CHROME_PH:
                continue
        except Exception:
            continue
        if (sh.has_text_frame and sh.text_frame.text.strip()) or sh.shape_type == 13 or sh.has_table or sh.has_chart:
            continue
        if sh._element.getparent() is not None:
            sh._element.getparent().remove(sh._element)


def fit_box_aspect(box_in: list[float], ar: float | None, has_cap: bool) -> tuple[list[float], list[float] | None]:
    l, t, w, h = box_in
    cap_h = 0.46 if has_cap else 0.0
    zh = max(0.8, h - cap_h - (0.06 if has_cap else 0.0))
    ratio = ar if (ar and 0.25 <= ar <= 4.5) else 1.55
    dw, dh = (w, w / ratio) if ratio > (w / zh) else (zh * ratio, zh)
    dl, dt = l + (w - dw) / 2.0, t + (zh - dh) / 2.0
    return [round(dl, 3), round(dt, 3), round(dw, 3), round(dh, 3)], ([round(l, 3), round(dt + dh + 0.05, 3), round(w, 3), round(cap_h, 3)] if has_cap else None)


def collect_slide_chart_requests(
    sl_spec: dict[str, Any], mode: str, starting_charts_by_slide: dict[int, list[dict[str, Any]]],
    default_src_pptx: Path | None, search_roots: list[Path], exceptions: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    sid = str(sl_spec.get("slide_id") or "S??")
    raw_reqs = ([sl_spec["native_chart"]] if isinstance(sl_spec.get("native_chart"), dict) else []) + [
        r for r in (sl_spec.get("native_charts") or []) if isinstance(r, dict)
    ]
    resolved, scan_cache = [], {}

    def _charts_for(p: Path) -> list[dict[str, Any]]:
        k = p.resolve().as_posix()
        if k not in scan_cache:
            scan_cache[k] = scan_pptx_native_charts(p)
        return scan_cache[k]

    if raw_reqs:
        for req in raw_reqs:
            src_p = default_src_pptx
            if req.get("source_pptx"):
                cand = Path(str(req["source_pptx"]))
                if not cand.exists():
                    for r in search_roots:
                        t = (r / str(req["source_pptx"])).resolve()
                        if t.exists():
                            cand = t
                            break
                src_p = cand
            if not src_p or not src_p.exists():
                exceptions.append(_exc("missing_native_chart", "warning", sid, f"Source PPTX missing for native_chart on {sid}."))
                continue
            all_ch = _charts_for(src_p)
            src_sidx = req.get("source_slide_index") or sl_spec.get("source_slide_index")
            want_part, want_cidx = str(req.get("chart_part") or "").lstrip("/"), int(req.get("chart_index") or 0)
            matched = next((c for c in all_ch if want_part and c["chart_part"].lstrip("/") == want_part), None)
            if matched is None and isinstance(src_sidx, int):
                on_sl = [c for c in all_ch if c["source_slide_index"] == src_sidx]
                if 0 <= want_cidx < len(on_sl):
                    matched = on_sl[want_cidx]
            if matched is None:
                exceptions.append(_exc("missing_native_chart", "warning", sid, f"Native chart (slide={src_sidx}, idx={want_cidx}) not found in {src_p.name}."))
                continue
            resolved.append({"source_pptx": src_p.resolve(), "src_chart": matched, "box_in": req.get("box_in"), "caption": str(req.get("caption") or "").strip()})
        return resolved

    src_idx = sl_spec.get("source_slide_index")
    if mode == "adapt" and isinstance(src_idx, int) and sl_spec.get("preserve_source_charts", True) is not False and not sl_spec.get("figure") and default_src_pptx and default_src_pptx.exists():
        for ch in starting_charts_by_slide.get(src_idx, []):
            resolved.append({"source_pptx": default_src_pptx.resolve(), "src_chart": ch, "box_in": None, "caption": ""})
    return resolved


def populate_new_slide(
    prs: Presentation, slide: Any, spec: dict[str, Any], accent_rgb: RGBColor, theme_rgb_map: dict[str, tuple[int, int, int]],
    exceptions: list[dict[str, Any]], search_roots: list[Path], planned_charts: list[dict[str, Any]],
    output_slide_number: int, migration_tasks: list[dict[str, Any]],
) -> None:
    sid = str(spec.get("slide_id") or f"S{output_slide_number:02d}")
    sw, sh = emu_to_in(prs.slide_width), emu_to_in(prs.slide_height)
    vctx = get_slide_visual_ctx(slide, theme_rgb_map, sw, sh)
    safe_l, safe_t, safe_w, safe_h = vctx["safe_box"]
    safe_b = safe_t + safe_h
    fg_fb = vctx["fg_rgb"] if vctx["need_fg_override"] else None
    used_ids: set[int] = set()

    title_ph = subtitle_ph = None
    content_phs, picture_phs = [], []
    for ph in slide.placeholders:
        try:
            pt = ph.placeholder_format.type
        except Exception:
            continue
        if pt in TITLE_PH and title_ph is None:
            title_ph = ph
        elif pt == PP_PLACEHOLDER.SUBTITLE and subtitle_ph is None:
            subtitle_ph = ph
        elif pt in CONTENT_PH:
            content_phs.append(ph)
        elif pt == PP_PLACEHOLDER.PICTURE:
            picture_phs.append(ph)
    content_phs.sort(key=lambda s: (s.left, s.top))

    has_callout = bool(spec.get("callout"))
    content_top = max(safe_t, 1.42)
    content_bottom = (safe_b - 0.58) if has_callout else safe_b
    content_h = max(2.0, round(content_bottom - content_top, 3))

    title_text = str(spec.get("title") or "").strip()
    if title_text:
        if title_ph is not None:
            used_ids.add(title_ph.shape_id)
            pref = 32.0 if str(spec.get("narrative_role") or "").lower() in ("title", "cover") else 24.0
            write_single_text(title_ph.text_frame, title_text, emu_to_in(title_ph.width), emu_to_in(title_ph.height), pref, 18.0, True, capture_existing_text_style(title_ph.text_frame), fg_fb)
        else:
            tb = slide.shapes.add_textbox(Inches(safe_l), Inches(0.4), Inches(safe_w), Inches(0.85))
            used_ids.add(tb.shape_id)
            write_single_text(tb.text_frame, title_text, safe_w, 0.85, 24.0, 18.0, True, fallback_rgb=vctx["fg_rgb"])
            exceptions.append(_exc("slot_fallback", "info", sid, "Layout lacked title placeholder; added safe-margin textbox.", "Kept within safe margins."))

    subtitle_text = str(spec.get("subtitle") or "").strip()
    if subtitle_text:
        if subtitle_ph is not None:
            used_ids.add(subtitle_ph.shape_id)
            write_single_text(subtitle_ph.text_frame, subtitle_text, emu_to_in(subtitle_ph.width), emu_to_in(subtitle_ph.height), 16.0, 12.0, False, capture_existing_text_style(subtitle_ph.text_frame), fg_fb)
        elif str(spec.get("narrative_role") or "").lower() in ("title", "cover"):
            tb = slide.shapes.add_textbox(Inches(safe_l), Inches(sh * 0.54), Inches(safe_w), Inches(1.1))
            used_ids.add(tb.shape_id)
            write_single_text(tb.text_frame, subtitle_text, safe_w, 1.1, 16.0, 12.0, fallback_rgb=vctx["fg_rgb"])

    bullets, right_bullets = spec.get("bullets") or [], spec.get("right_bullets") or []
    fig_spec, tbl_spec = spec.get("figure"), spec.get("table")
    has_two = bool(bullets and (right_bullets or fig_spec or tbl_spec or planned_charts))

    if bullets:
        if content_phs:
            ph = content_phs[0]
            used_ids.add(ph.shape_id)
            ol, ot, ow, oh = emu_to_in(ph.left), emu_to_in(ph.top), emu_to_in(ph.width), emu_to_in(ph.height)
            nl, nt = max(ol, safe_l), max(ot, content_top)
            nw, nh = min(ow, (safe_l + safe_w) - nl), min(oh, content_bottom - nt)
            if has_two and len(content_phs) == 1 and not picture_phs and nw > safe_w * 0.56:
                nw = round(safe_w * 0.46, 3)
            if any(abs(a - b) > 0.02 for a, b in ((nl, ol), (nt, ot), (nw, ow), (nh, oh))):
                ph.left, ph.top, ph.width, ph.height = Inches(nl), Inches(nt), Inches(max(1.8, nw)), Inches(max(1.5, nh))
            res = write_bullets_to_frame(ph.text_frame, bullets, emu_to_in(ph.width), emu_to_in(ph.height), 16.0, 12.0, capture_existing_text_style(ph.text_frame), fallback_rgb=fg_fb)
            if res["tight_fit"]:
                exceptions.append(_exc("tight_text_fit", "warning", sid, "Bullets approached placeholder height at 12pt.", "Auto-fitted to 12pt."))
        else:
            bw = round(safe_w * 0.46, 3) if has_two else safe_w
            tb = slide.shapes.add_textbox(Inches(safe_l), Inches(content_top), Inches(bw), Inches(content_h))
            used_ids.add(tb.shape_id)
            write_bullets_to_frame(tb.text_frame, bullets, bw, content_h, 15.5, 12.0, fallback_rgb=vctx["fg_rgb"])

    if right_bullets:
        if len(content_phs) >= 2:
            ph2 = content_phs[1]
            used_ids.add(ph2.shape_id)
            ol2, ot2, ow2, oh2 = emu_to_in(ph2.left), emu_to_in(ph2.top), emu_to_in(ph2.width), emu_to_in(ph2.height)
            nh2 = min(oh2, content_bottom - ot2)
            if abs(nh2 - oh2) > 0.02:
                ph2.left, ph2.top, ph2.width, ph2.height = Inches(ol2), Inches(ot2), Inches(ow2), Inches(max(1.5, nh2))
            write_bullets_to_frame(ph2.text_frame, right_bullets, emu_to_in(ph2.width), emu_to_in(ph2.height), 16.0, 12.0, capture_existing_text_style(ph2.text_frame), fallback_rgb=fg_fb)
        else:
            lx, bw = round(safe_l + safe_w * 0.50, 3), round(safe_w * 0.50, 3)
            tb = slide.shapes.add_textbox(Inches(lx), Inches(content_top), Inches(bw), Inches(content_h))
            used_ids.add(tb.shape_id)
            write_bullets_to_frame(tb.text_frame, right_bullets, bw, content_h, 15.5, 12.0, fallback_rgb=vctx["fg_rgb"])

    def resolve_visual_box(custom_box: Any) -> list[float]:
        if isinstance(custom_box, list) and len(custom_box) == 4:
            return [float(x) for x in custom_box]
        for ph_cand in ([picture_phs[0]] if picture_phs else []) + ([content_phs[1]] if (bullets and len(content_phs) >= 2 and not right_bullets) else []):
            l, t, w, h = emu_to_in(ph_cand.left), emu_to_in(ph_cand.top), emu_to_in(ph_cand.width), emu_to_in(ph_cand.height)
            if w > 1.0 and h > 1.0:
                nl, nt = max(l, safe_l), max(t, content_top)
                return [round(nl, 3), round(nt, 3), round(min(w, safe_l + safe_w - nl), 3), round(min(h, max(1.5, content_bottom - nt)), 3)]
        if bullets:
            return [round(safe_l + safe_w * 0.49, 3), round(content_top, 3), round(safe_w * 0.51, 3), round(content_h, 3)]
        return [round(safe_l, 3), round(content_top, 3), round(safe_w, 3), round(content_h, 3)]

    if isinstance(fig_spec, dict):
        insert_figure_in_box(slide, fig_spec, resolve_visual_box(fig_spec.get("box_in")), exceptions, sid, search_roots, vctx["caption_rgb"])
    if isinstance(tbl_spec, dict):
        tbox = resolve_visual_box(tbl_spec.get("box_in"))
        if isinstance(fig_spec, dict) and not tbl_spec.get("box_in"):
            tbox = [safe_l, round(content_top + content_h * 0.52, 3), safe_w, round(content_h * 0.46, 3)]
        insert_table_in_box(slide, tbl_spec, tbox, accent_rgb, vctx["caption_rgb"])

    if planned_charts:
        base_v, n_ch = resolve_visual_box(None), len(planned_charts)
        for ci, creq in enumerate(planned_charts):
            if isinstance(creq.get("box_in"), list) and len(creq["box_in"]) == 4:
                slot = [float(x) for x in creq["box_in"]]
            elif n_ch == 1:
                slot = base_v
            else:
                sub_w = round((base_v[2] - 0.22 * (n_ch - 1)) / n_ch, 3)
                slot = [round(base_v[0] + ci * (sub_w + 0.22), 3), base_v[1], sub_w, base_v[3]]
            cap = creq.get("caption") or ""
            fitted, cap_b = fit_box_aspect(slot, creq["src_chart"].get("aspect_ratio"), bool(cap))
            if cap and cap_b:
                add_caption_box(slide, cap, cap_b[0], cap_b[1], cap_b[2], cap_b[3], vctx["caption_rgb"])
            migration_tasks.append({"slide_id": sid, "output_slide_number": output_slide_number, "source_pptx": creq["source_pptx"], "src_chart": creq["src_chart"], "target_box_in": fitted})

    if has_callout:
        add_callout_banner(slide, str(spec["callout"]).strip(), accent_rgb, vctx)
    if str(spec.get("speaker_notes") or "").strip():
        slide.notes_slide.notes_text_frame.text = str(spec["speaker_notes"]).strip()
    prune_unused_placeholders(slide, used_ids)


def apply_targeted_edit_to_slide(
    prs: Presentation, slide: Any, spec: dict[str, Any], accent_rgb: RGBColor,
    theme_rgb_map: dict[str, tuple[int, int, int]], exceptions: list[dict[str, Any]], search_roots: list[Path],
) -> None:
    sid = str(spec.get("slide_id") or "S??")
    sw, sh = emu_to_in(prs.slide_width), emu_to_in(prs.slide_height)
    vctx = get_slide_visual_ctx(slide, theme_rgb_map, sw, sh)
    chart_boxes = [[emu_to_in(s.left), emu_to_in(s.top), emu_to_in(s.width), emu_to_in(s.height)] for s in slide.shapes if s.has_chart]

    for se in spec.get("slot_edits") or []:
        tgt = next((s for s in slide.shapes if se.get("placeholder_idx") is not None and s.is_placeholder and s.placeholder_format.idx == int(se["placeholder_idx"])), None)
        if tgt is None and se.get("shape_name"):
            tgt = next((s for s in slide.shapes if s.name == se["shape_name"]), None)
        if tgt is not None and tgt.has_text_frame and not tgt.has_chart:
            st = capture_existing_text_style(tgt.text_frame)
            if se.get("bullets"):
                write_bullets_to_frame(tgt.text_frame, se["bullets"], emu_to_in(tgt.width), emu_to_in(tgt.height), preserve_style=st)
            elif "text" in se:
                write_single_text(tgt.text_frame, str(se["text"]), emu_to_in(tgt.width), emu_to_in(tgt.height), st.get("font_size_pt") or 16.0, 11.0, preserve_style=st)

    if spec.get("title"):
        t_sh = slide.shapes.title or next((s for s in slide.shapes if s.is_placeholder and s.placeholder_format.idx == 0), None)
        if t_sh is not None and t_sh.has_text_frame:
            st = capture_existing_text_style(t_sh.text_frame)
            write_single_text(t_sh.text_frame, str(spec["title"]), emu_to_in(t_sh.width), emu_to_in(t_sh.height), st.get("font_size_pt") or 24.0, 18.0, True, st)

    if spec.get("bullets"):
        body_sh = next((s for s in slide.shapes if s != slide.shapes.title and not s.has_chart and s.is_placeholder and s.placeholder_format.type in CONTENT_PH), None)
        if body_sh is None:
            cands = [s for s in slide.shapes if s.has_text_frame and not s.has_chart and s != slide.shapes.title]
            body_sh = max(cands, key=lambda s: s.width * s.height) if cands else None
        if body_sh is not None:
            st = capture_existing_text_style(body_sh.text_frame)
            write_bullets_to_frame(body_sh.text_frame, spec["bullets"], emu_to_in(body_sh.width), emu_to_in(body_sh.height), st.get("font_size_pt") or 16.0, 12.0, st)

    if isinstance(spec.get("figure"), dict):
        fig = spec["figure"]
        box_in = fig.get("box_in")
        if not box_in:
            old_pics = [s for s in slide.shapes if s.shape_type == 13]
            if old_pics:
                op = old_pics[0]
                box_in = [emu_to_in(op.left), emu_to_in(op.top), emu_to_in(op.width), emu_to_in(op.height)]
                if op._element.getparent() is not None:
                    op._element.getparent().remove(op._element)
            elif chart_boxes:
                cb = chart_boxes[0]
                box_in = [0.6, 1.5, max(2.8, cb[0] - 0.85), round(sh - 2.2, 3)] if cb[0] > sw * 0.42 else [round(cb[0] + cb[2] + 0.25, 3), 1.5, max(2.8, sw - (cb[0] + cb[2] + 0.85)), round(sh - 2.2, 3)]
            else:
                box_in = [round(sw * 0.52, 3), 1.45, round(sw * 0.43, 3), round(sh - 2.1, 3)]
        insert_figure_in_box(slide, fig, box_in, exceptions, sid, search_roots, vctx["caption_rgb"])

    if isinstance(spec.get("table"), dict):
        insert_table_in_box(slide, spec["table"], spec["table"].get("box_in") or [0.65, 1.55, round(sw - 1.3, 3), round(sh - 2.3, 3)], accent_rgb, vctx["caption_rgb"])
    if spec.get("callout"):
        add_callout_banner(slide, str(spec["callout"]), accent_rgb, vctx)
    if "speaker_notes" in spec and spec["speaker_notes"] is not None:
        slide.notes_slide.notes_text_frame.text = str(spec["speaker_notes"])


# ---------------- Lossless OOXML Native Chart Migration Engine ----------------

def _read_ct_maps(ct_bytes: bytes) -> tuple[dict[str, str], dict[str, str]]:
    defaults, overrides = {}, {}
    for ch in LET.fromstring(ct_bytes):
        tag = local_tag(ch.tag)
        if tag == "Default":
            defaults[ch.attrib.get("Extension", "").lower()] = ch.attrib.get("ContentType", "")
        elif tag == "Override":
            overrides[ch.attrib.get("PartName", "").lstrip("/")] = ch.attrib.get("ContentType", "")
    return defaults, overrides


def _allocate_unique_part(src_part: str, used: set[str]) -> str:
    norm = src_part.lstrip("/")
    if norm not in used:
        used.add(norm)
        return norm
    d, (stem, ext) = posixpath.dirname(norm), posixpath.splitext(posixpath.basename(norm))
    m = re.match(r"^(.*?)(\d+)$", stem)
    prefix, num = (m.group(1), int(m.group(2))) if m else (stem, 1)
    while True:
        cand = f"{d}/{prefix}{num}{ext}" if d else f"{prefix}{num}{ext}"
        if cand not in used:
            used.add(cand)
            return cand
        num += 1


def _infer_content_type(part: str, defs: dict[str, str], ovrs: dict[str, str]) -> tuple[bool, str]:
    norm = part.lstrip("/")
    if norm in ovrs:
        return True, ovrs[norm]
    low = norm.lower()
    if "/charts/chart" in low and low.endswith(".xml"):
        return True, "application/vnd.openxmlformats-officedocument.drawingml.chart+xml"
    if "/charts/style" in low and low.endswith(".xml"):
        return True, "application/vnd.ms-office.chartstyle+xml"
    if "/charts/colors" in low and low.endswith(".xml"):
        return True, "application/vnd.ms-office.chartcolorstyle+xml"
    if "/drawings/" in low and low.endswith(".xml"):
        return True, "application/vnd.openxmlformats-officedocument.drawingml.chartshapes+xml"
    ext = posixpath.splitext(low)[1].lstrip(".")
    if ext in defs:
        return False, defs[ext]
    if ext in DEFAULT_CT:
        return False, DEFAULT_CT[ext]
    return True, "application/octet-stream"


def _ensure_content_type(ct_root: Any, dst_part: str, is_ovr: bool, ctype: str) -> None:
    norm, ext = dst_part.lstrip("/"), posixpath.splitext(dst_part)[1].lstrip(".").lower()
    if not is_ovr and ext:
        if ext not in {c.attrib.get("Extension", "").lower() for c in ct_root if local_tag(c.tag) == "Default"}:
            LET.SubElement(ct_root, f"{{{NS_CT}}}Default", Extension=ext, ContentType=ctype)
        return
    if norm not in {c.attrib.get("PartName", "").lstrip("/") for c in ct_root if local_tag(c.tag) == "Override"}:
        LET.SubElement(ct_root, f"{{{NS_CT}}}Override", PartName="/" + norm, ContentType=ctype)


def migrate_native_charts_ooxml(out_pptx: Path, migration_tasks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not migration_tasks:
        return []
    with zipfile.ZipFile(out_pptx, "r") as zf:
        out_files = {n: zf.read(n) for n in zf.namelist()}
        out_slide_parts = get_ordered_slide_parts(zf)
    used, ct_root, migrated_log = set(out_files.keys()), LET.fromstring(out_files["[Content_Types].xml"]), []
    src_zips: dict[str, zipfile.ZipFile] = {}
    src_ct_cache: dict[str, tuple[dict[str, str], dict[str, str]]] = {}

    def _copy_tree(zf_src: zipfile.ZipFile, sdef: dict[str, str], sovr: dict[str, str], src_part: str, log: list[dict[str, str]]) -> str:
        ns = src_part.lstrip("/")
        dst = _allocate_unique_part(ns, used)
        out_files[dst] = zf_src.read(ns)
        is_ovr, ctype = _infer_content_type(ns, sdef, sovr)
        _ensure_content_type(ct_root, dst, is_ovr, ctype)
        srp = rels_path_for(ns)
        if srp in zf_src.namelist():
            r_root = LET.fromstring(zf_src.read(srp))
            for rel in r_root:
                if local_tag(rel.tag) != "Relationship" or rel.attrib.get("TargetMode", "").lower() == "external":
                    continue
                tgt = rel.attrib.get("Target", "")
                csrc = resolve_rel_target(ns, tgt) if tgt else ""
                if csrc and csrc in zf_src.namelist():
                    cdst = _copy_tree(zf_src, sdef, sovr, csrc, log)
                    rel.attrib["Target"] = posixpath.relpath(cdst, posixpath.dirname(dst))
                    log.append({"src": csrc, "dst": cdst, "rel_type": rel.attrib.get("Type", "")})
            drp = rels_path_for(dst)
            used.add(drp)
            out_files[drp] = LET.tostring(r_root, xml_declaration=True, encoding="UTF-8", standalone=True)
        return dst

    try:
        for task in migration_tasks:
            out_snum = int(task["output_slide_number"])
            if not (1 <= out_snum <= len(out_slide_parts)):
                continue
            dst_sp = out_slide_parts[out_snum - 1]
            src_key = Path(task["source_pptx"]).as_posix()
            if src_key not in src_zips:
                src_zips[src_key] = zipfile.ZipFile(task["source_pptx"], "r")
                src_ct_cache[src_key] = _read_ct_maps(src_zips[src_key].read("[Content_Types].xml"))
            zf_src, (sdef, sovr) = src_zips[src_key], src_ct_cache[src_key]
            sc = task["src_chart"]
            if sc["chart_part"] not in zf_src.namelist() or sc["slide_part"] not in zf_src.namelist():
                continue
            found_gf = None
            for gf in LET.fromstring(zf_src.read(sc["slide_part"])).iter(f"{{{NS_P}}}graphicFrame"):
                gd = gf.find(f".//{{{NS_A}}}graphicData")
                cr = gd.find(f"{{{NS_C}}}chart") if (gd is not None and gd.attrib.get("uri") == CHART_GRAPHIC_URI) else None
                if cr is not None and cr.attrib.get(f"{{{NS_R}}}id") == sc["r_id"]:
                    found_gf = gf
                    break
            if found_gf is None:
                continue

            copied: list[dict[str, str]] = []
            dst_cp = _copy_tree(zf_src, sdef, sovr, sc["chart_part"], copied)
            dst_srp = rels_path_for(dst_sp)
            rels_root = LET.fromstring(out_files[dst_srp]) if dst_srp in out_files else LET.Element(f"{{{NS_REL}}}Relationships", nsmap={None: NS_REL})
            max_r = max((int(m.group(1)) for c in rels_root if (m := re.match(r"^rId(\d+)$", c.attrib.get("Id", "")))), default=0)
            new_rid = f"rId{max_r + 1}"
            LET.SubElement(rels_root, f"{{{NS_REL}}}Relationship", Id=new_rid, Type=CHART_REL_TYPE, Target=posixpath.relpath(dst_cp, posixpath.dirname(dst_sp)))
            out_files[dst_srp] = LET.tostring(rels_root, xml_declaration=True, encoding="UTF-8", standalone=True)
            used.add(dst_srp)

            dst_sroot = LET.fromstring(out_files[dst_sp])
            sp_tree = dst_sroot.find(f"{{{NS_P}}}cSld/{{{NS_P}}}spTree")
            if sp_tree is None:
                continue
            new_gf = copy.deepcopy(found_gf)
            new_id = max((int(e.attrib["id"]) for e in dst_sroot.iter() if local_tag(e.tag) == "cNvPr" and e.attrib.get("id", "").isdigit()), default=1) + 1
            cnv = new_gf.find(f"./{{{NS_P}}}nvGraphicFramePr/{{{NS_P}}}cNvPr")
            if cnv is not None:
                cnv.attrib["id"], cnv.attrib["name"] = str(new_id), f"Migrated Chart {new_id}"
            cr_new = new_gf.find(f".//{{{NS_C}}}chart")
            if cr_new is not None:
                cr_new.attrib[f"{{{NS_R}}}id"] = new_rid
            xfrm = new_gf.find(f"./{{{NS_P}}}xfrm")
            if xfrm is None:
                xfrm = LET.Element(f"{{{NS_P}}}xfrm")
                new_gf.insert(1, xfrm)
            off = xfrm.find(f"{{{NS_A}}}off") if xfrm.find(f"{{{NS_A}}}off") is not None else LET.SubElement(xfrm, f"{{{NS_A}}}off")
            ext = xfrm.find(f"{{{NS_A}}}ext") if xfrm.find(f"{{{NS_A}}}ext") is not None else LET.SubElement(xfrm, f"{{{NS_A}}}ext")
            bl, bt, bw, bh = task["target_box_in"]
            off.attrib["x"], off.attrib["y"] = str(in_to_emu(bl)), str(in_to_emu(bt))
            ext.attrib["cx"], ext.attrib["cy"] = str(in_to_emu(bw)), str(in_to_emu(bh))
            sp_tree.append(new_gf)
            out_files[dst_sp] = LET.tostring(dst_sroot, xml_declaration=True, encoding="UTF-8", standalone=True)

            mig_wbs = [{"src": c["src"], "dst": c["dst"], **check_embedded_xlsx(out_files[c["dst"]])} for c in copied if c["dst"].lower().endswith((".xlsx", ".xlsm"))]
            migrated_log.append({
                "slide_id": task["slide_id"], "output_slide_number": out_snum, "source_slide_index": sc["source_slide_index"],
                "source_chart_part": sc["chart_part"], "dest_chart_part": dst_cp, "chart_types": sc.get("chart_types") or [],
                "series_count": sc.get("series_count") or 0, "box_in": task["target_box_in"],
                "copied_related_parts": copied, "embedded_workbooks": mig_wbs,
            })
    finally:
        for zf_s in src_zips.values():
            zf_s.close()

    out_files["[Content_Types].xml"] = LET.tostring(ct_root, xml_declaration=True, encoding="UTF-8", standalone=True)
    ensure_dir(out_pptx.parent)
    fd, tmp_name = tempfile.mkstemp(prefix=".tmp_pptx_", suffix=".pptx", dir=str(out_pptx.parent))
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        with zipfile.ZipFile(tmp_path, "w", compression=zipfile.ZIP_DEFLATED) as zout:
            for name, data in out_files.items():
                zout.writestr(name, data)
        tmp_path.replace(out_pptx)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
    return migrated_log


def main() -> int:
    ap = argparse.ArgumentParser(description="Generate, non-destructively edit, or adapt academic PPTX.")
    ap.add_argument("--spec")
    ap.add_argument("--profile", default="/app/work/case_profile.json")
    ap.add_argument("--out-pptx", default="/app/output/presentation.pptx")
    ap.add_argument("--work-dir", default="/app/work")
    ap.add_argument("--rollback", default=None)
    args = ap.parse_args()

    out_pptx, work_dir = Path(args.out_pptx), ensure_dir(Path(args.work_dir))
    snap_dir = ensure_dir(work_dir / "snapshots")
    if args.rollback:
        snap = Path(args.rollback)
        if not snap.exists():
            print(f"[build_or_edit_deck] ERROR: rollback snapshot not found: {snap}", file=sys.stderr)
            return 2
        ensure_dir(out_pptx.parent)
        shutil.copy2(snap, out_pptx)
        print(f"[build_or_edit_deck] rolled_back={snap.as_posix()} -> {out_pptx.as_posix()}")
        return 0
    if not args.spec:
        print("[build_or_edit_deck] ERROR: --spec is required unless --rollback is used.", file=sys.stderr)
        return 2

    spec = read_json(Path(args.spec))
    profile = read_json(Path(args.profile)) if Path(args.profile).exists() else {}
    mode = str(spec.get("mode") or profile.get("mode") or "generate").lower()
    template_path = Path(t) if (t := spec.get("template_path") or profile.get("template_path")) else None
    starting_path = Path(s) if (s := spec.get("starting_deck_path") or profile.get("starting_deck_path")) else None
    search_roots = [Path(args.spec).resolve().parent, work_dir, work_dir / "extracted_figures"]
    if profile.get("input_dir"):
        inp = Path(profile["input_dir"])
        search_roots.extend([inp, inp / "artifacts", inp / "figures"])
    tcols = ((profile.get("template_info") or {}).get("theme") or {}).get("colors") or {}
    accent_rgb = parse_hex_color(tcols.get("accent1") or tcols.get("dk2"), (31, 78, 121))

    exceptions: list[dict[str, Any]] = list(spec.get("exceptions") or [])
    diff_entries, migration_tasks = [], []
    snapshot_saved, master_preserved = None, True
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")

    starting_before_map: dict[int, dict[str, Any]] = {}
    starting_charts_by_slide: dict[int, list[dict[str, Any]]] = {}
    if starting_path and starting_path.exists():
        snap_file = snap_dir / f"pre_{mode}_{ts}.pptx"
        shutil.copy2(starting_path, snap_file)
        snapshot_saved = snap_file.as_posix()
        for ch in scan_pptx_native_charts(starting_path):
            starting_charts_by_slide.setdefault(int(ch["source_slide_index"]), []).append(ch)
        for idx, sl in enumerate(Presentation(str(starting_path)).slides, start=1):
            starting_before_map[idx] = capture_slide_snapshot(sl, idx, starting_charts_by_slide.get(idx))

    if mode == "edit" and starting_path and starting_path.exists():
        prs = Presentation(str(starting_path))
        theme_rgb_map = extract_theme_color_map(prs)
        orig_els = list(prs.slides._sldIdLst)
        orig_slides = {i + 1: prs.slides[i] for i in range(len(prs.slides))}
        orig_el_map = {i + 1: orig_els[i] for i in range(len(orig_els))}
        desired_els: list[Any] = []

        for sl_spec in spec.get("slides") or []:
            act, src_idx = str(sl_spec.get("action") or "keep").lower(), sl_spec.get("source_slide_index")
            sid, reason = str(sl_spec.get("slide_id") or f"S{len(diff_entries) + 1:02d}"), str(sl_spec.get("edit_reason") or "")
            if act == "delete" and isinstance(src_idx, int) and src_idx in orig_slides:
                diff_entries.append({"slide_id": sid, "action": "delete", "source_slide_index": src_idx, "output_slide_number": None, "before": starting_before_map.get(src_idx), "after": None, "reason": reason or "Deleted."})
            elif act == "keep" and isinstance(src_idx, int) and src_idx in orig_slides:
                desired_els.append(orig_el_map[src_idx])
                snap_obj = starting_before_map.get(src_idx)
                diff_entries.append({"slide_id": sid, "action": "keep", "source_slide_index": src_idx, "output_slide_number": len(desired_els), "before": snap_obj, "after": snap_obj, "unchanged": True, "reason": reason or "Preserved verbatim."})
            elif act == "edit" and isinstance(src_idx, int) and src_idx in orig_slides:
                so = orig_slides[src_idx]
                apply_targeted_edit_to_slide(prs, so, sl_spec, accent_rgb, theme_rgb_map, exceptions, search_roots)
                desired_els.append(orig_el_map[src_idx])
                on = len(desired_els)
                for creq in collect_slide_chart_requests(sl_spec, "edit", starting_charts_by_slide, starting_path, search_roots, exceptions):
                    vctx = get_slide_visual_ctx(so, theme_rgb_map, emu_to_in(prs.slide_width), emu_to_in(prs.slide_height))
                    slot = creq.get("box_in") or [round(vctx["safe_box"][0] + vctx["safe_box"][2] * 0.49, 3), 1.45, round(vctx["safe_box"][2] * 0.51, 3), round(vctx["safe_box"][3] - 0.2, 3)]
                    fitted, cap_b = fit_box_aspect(slot, creq["src_chart"].get("aspect_ratio"), bool(creq.get("caption")))
                    if creq.get("caption") and cap_b:
                        add_caption_box(so, creq["caption"], cap_b[0], cap_b[1], cap_b[2], cap_b[3], vctx["caption_rgb"])
                    migration_tasks.append({"slide_id": sid, "output_slide_number": on, "source_pptx": creq["source_pptx"], "src_chart": creq["src_chart"], "target_box_in": fitted})
                diff_entries.append({"slide_id": sid, "action": "edit", "source_slide_index": src_idx, "output_slide_number": on, "before": starting_before_map.get(src_idx), "after": capture_slide_snapshot(so, on, starting_charts_by_slide.get(src_idx)), "unchanged": False, "reason": reason or "Targeted edit."})
            elif act in ("add", "create"):
                planned = collect_slide_chart_requests(sl_spec, "edit", starting_charts_by_slide, starting_path, search_roots, exceptions)
                nsl = prs.slides.add_slide(choose_layout(prs, sl_spec, bool(planned)))
                desired_els.append(prs.slides._sldIdLst[-1])
                on = len(desired_els)
                populate_new_slide(prs, nsl, sl_spec, accent_rgb, theme_rgb_map, exceptions, search_roots, planned, on, migration_tasks)
                diff_entries.append({"slide_id": sid, "action": "add", "source_slide_index": None, "output_slide_number": on, "before": None, "after": capture_slide_snapshot(nsl, on), "unchanged": False, "reason": reason or "Added slide."})

        sld_lst, keep_set = prs.slides._sldIdLst, set(desired_els)
        for el in list(sld_lst):
            if el not in keep_set:
                prs.part.drop_rel(el.rId)
                sld_lst.remove(el)
        for el in desired_els:
            sld_lst.remove(el)
            sld_lst.append(el)
    else:
        if template_path and template_path.exists():
            prs = Presentation(str(template_path))
            clear_all_slides(prs)
        elif starting_path and starting_path.exists():
            prs = Presentation(str(starting_path))
            clear_all_slides(prs)
            exceptions.append(_exc("template_fallback", "info", "DECK", "Inherited master from starting-deck.pptx.", "Preserved starting master."))
        else:
            prs = Presentation()
            prs.slide_width, prs.slide_height, master_preserved = Inches(13.333), Inches(7.5), False
            exceptions.append(_exc("missing_template", "warning", "DECK", "No template found; fell back to 16:9 blank deck."))
        theme_rgb_map, out_num = extract_theme_color_map(prs), 0
        for sl_spec in spec.get("slides") or []:
            act, src_idx = str(sl_spec.get("action") or "create").lower(), sl_spec.get("source_slide_index")
            sid = str(sl_spec.get("slide_id") or f"S{out_num + 1:02d}")
            if act == "delete":
                diff_entries.append({"slide_id": sid, "action": "delete", "source_slide_index": src_idx, "output_slide_number": None, "before": starting_before_map.get(src_idx) if isinstance(src_idx, int) else None, "after": None, "reason": str(sl_spec.get("edit_reason") or "Excluded.")})
                continue
            planned = collect_slide_chart_requests(sl_spec, mode, starting_charts_by_slide, starting_path, search_roots, exceptions)
            nsl = prs.slides.add_slide(choose_layout(prs, sl_spec, bool(planned)))
            out_num += 1
            populate_new_slide(prs, nsl, sl_spec, accent_rgb, theme_rgb_map, exceptions, search_roots, planned, out_num, migration_tasks)
            diff_entries.append({"slide_id": sid, "action": "adapt" if mode == "adapt" and src_idx else act, "source_slide_index": src_idx, "output_slide_number": out_num, "before": starting_before_map.get(src_idx) if isinstance(src_idx, int) else None, "after": capture_slide_snapshot(nsl, out_num), "unchanged": False, "reason": str(sl_spec.get("edit_reason") or f"{mode} slide")})

    ensure_dir(out_pptx.parent)
    prs.save(str(out_pptx))
    migrated_charts = migrate_native_charts_ooxml(out_pptx, migration_tasks)
    if migrated_charts:
        by_on: dict[int, list[dict[str, Any]]] = {}
        for mc in migrated_charts:
            by_on.setdefault(int(mc["output_slide_number"]), []).append(mc)
        for entry in diff_entries:
            on = entry.get("output_slide_number")
            if isinstance(on, int) and on in by_on:
                entry["migrated_charts"] = by_on[on]
                if isinstance(entry.get("after"), dict):
                    entry["after"]["chart_count"] = int(entry["after"].get("chart_count", 0)) + len(by_on[on])
                    entry["after"]["chart_parts"] = [c["dest_chart_part"] for c in by_on[on]]

    diff_log = {
        "case_id": spec.get("case_id") or profile.get("case_id") or "UNKNOWN_CASE", "mode": mode, "timestamp": ts,
        "change_summary": spec.get("change_summary") or "",
        "template_used": template_path.as_posix() if template_path and template_path.exists() else None,
        "starting_deck_used": starting_path.as_posix() if starting_path and starting_path.exists() else None,
        "snapshot_before_edit": snapshot_saved, "baseline_snapshot": profile.get("baseline_snapshot_path"),
        "output_pptx": out_pptx.as_posix(), "output_sha256": sha256_file(out_pptx),
        "output_slide_count": len(prs.slides), "master_preserved": master_preserved,
        "migrated_charts": migrated_charts, "slide_diffs": diff_entries, "build_exceptions": exceptions,
    }
    atomic_write_json(work_dir / "diff_log.json", diff_log)
    print(f"[build_or_edit_deck] mode={mode} slides={len(prs.slides)} migrated_charts={len(migrated_charts)} master_preserved={master_preserved} exceptions={len(exceptions)} out={out_pptx.as_posix()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
