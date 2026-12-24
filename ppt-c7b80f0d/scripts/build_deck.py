#!/usr/bin/env python3
"""Build or edit an editable academic PPTX inheriting a real PPTX/POTX template with WCAG contrast & master-decor avoidance."""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

from pathlib import Path

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

import argparse
import json
import math
from typing import Any

from PIL import Image
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import PP_PLACEHOLDER
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.oxml.xmlchemy import OxmlElement
from pptx.util import Inches, Pt

from _pptx_utils import (
    EMU_PER_INCH,
    TITLE_PH_TYPES,
    box_contained_ratio,
    box_overlap_ratio,
    clamp_box_to_safe,
    compute_safe_boxes,
    emu_to_in,
    ensure_contrast,
    extract_decor_shapes,
    extract_theme_info,
    hex_to_rgb,
    load_presentation_safe,
    resolve_slide_bg_hex,
    resolve_slide_palette,
    visual_char_units,
)

CONTENT_TYPES = {PP_PLACEHOLDER.BODY, PP_PLACEHOLDER.OBJECT, PP_PLACEHOLDER.PICTURE}
REMOVABLE_EMPTY_TYPES = CONTENT_TYPES | {PP_PLACEHOLDER.SUBTITLE, PP_PLACEHOLDER.CHART, PP_PLACEHOLDER.TABLE}


def safe_set_box(shp: Any, left: int | None = None, top: int | None = None, width: int | None = None, height: int | None = None) -> None:
    ol, ot, ow, oh = shp.left, shp.top, shp.width, shp.height
    shp.left = ol if left is None else int(left)
    shp.top = ot if top is None else int(top)
    shp.width = ow if width is None else int(width)
    shp.height = oh if height is None else int(height)


def remove_shape(shp: Any) -> None:
    try:
        parent = shp._element.getparent()
        if parent is not None:
            parent.remove(shp._element)
    except Exception:
        pass


def delete_slide_by_index(prs: Presentation, idx: int) -> None:
    sld_id_lst = prs.slides._sldIdLst
    sld_ids = list(sld_id_lst)
    if not (0 <= idx < len(sld_ids)):
        return
    sld_id = sld_ids[idx]
    sid, r_id = sld_id.get("id"), sld_id.get(qn("r:id")) or getattr(sld_id, "rId", None)
    if r_id:
        try:
            prs.part.drop_rel(r_id)
        except Exception:
            pass
    sld_id_lst.remove(sld_id)
    if sid:
        for el in list(prs._element.iter()):
            if isinstance(el.tag, str) and el.tag.split("}")[-1] == "sldId" and el.getparent() is not sld_id_lst and str(el.get("id") or "") == str(sid):
                if el.getparent() is not None:
                    el.getparent().remove(el)


def clear_all_slides(prs: Presentation) -> int:
    count = len(prs.slides)
    for i in range(count - 1, -1, -1):
        delete_slide_by_index(prs, i)
    return count


def classify_layout_roles(prs: Presentation) -> dict[str, int]:
    roles: dict[str, int] = {}
    n = len(prs.slide_layouts)
    if n == 0:
        return roles
    scored = [
        (i, (lay.name or "").lower(), [ph.placeholder_format.type for ph in lay.placeholders],
         sum(1 for ph in lay.placeholders if ph.placeholder_format.type in CONTENT_TYPES and ph.height >= Inches(1.5)))
        for i, lay in enumerate(prs.slide_layouts)
    ]

    def first(pred) -> int | None:
        return next((i for i, nm, ps, mc in scored if pred(i, nm, ps, mc)), None)

    roles["title"] = first(lambda i, nm, p, mc: ("title" in nm and ("slide" in nm or "cover" in nm)) or "封面" in nm or (PP_PLACEHOLDER.CENTER_TITLE in p and PP_PLACEHOLDER.SUBTITLE in p)) or first(lambda i, nm, p, mc: PP_PLACEHOLDER.SUBTITLE in p and any(t in TITLE_PH_TYPES for t in p)) or 0
    roles["section"] = first(lambda i, nm, p, mc: any(k in nm for k in ("section", "divider", "章节", "过渡"))) or roles["title"]
    roles["two_content"] = first(lambda i, nm, p, mc: any(k in nm for k in ("two", "2", "comparison", "双栏", "对比")) and mc >= 2) or first(lambda i, nm, p, mc: mc >= 2) or min(1, n - 1)
    roles["content"] = first(lambda i, nm, p, mc: "title and content" in nm and mc >= 1) or first(lambda i, nm, p, mc: any(t in TITLE_PH_TYPES for t in p) and mc == 1 and "vertical" not in nm and "caption" not in nm) or first(lambda i, nm, p, mc: any(t in TITLE_PH_TYPES for t in p) and mc >= 1 and "vertical" not in nm) or min(1, n - 1)
    roles["title_only"] = first(lambda i, nm, p, mc: "title only" in nm) or roles["content"]
    roles["blank"] = first(lambda i, nm, p, mc: "blank" in nm or "空白" in nm or len(p) == 0) or roles["content"]
    roles["figure_focus"] = roles["two_content"] if roles["two_content"] != roles["title"] else roles["content"]
    roles["table_focus"] = roles["content"]
    roles["summary"] = roles["content"]
    return roles


def choose_layout_index(prs: Presentation, spec: dict[str, Any], role_map: dict[str, int]) -> int:
    n = len(prs.slide_layouts)
    if isinstance(spec.get("layout_index"), int) and 0 <= spec["layout_index"] < n:
        return spec["layout_index"]
    if isinstance(spec.get("layout_name"), str):
        tgt = spec["layout_name"].strip().lower()
        for i, lay in enumerate(prs.slide_layouts):
            if (lay.name or "").strip().lower() == tgt:
                return i
    role = str(spec.get("role") or spec.get("layout_role") or "content").strip().lower()
    if role in role_map:
        return role_map[role]
    if (spec.get("figure") or spec.get("figures")) and spec.get("bullets"):
        return role_map.get("two_content", role_map.get("content", 0))
    return role_map.get("content", 0)


def apply_font_if_mapped(run: Any, font_map: dict[str, str]) -> None:
    if not font_map:
        return
    chosen = font_map.get(run.font.name) if run.font.name and run.font.name in font_map else font_map.get("_default")
    if chosen:
        run.font.name = chosen
    ea = font_map.get("_ea") or chosen
    if chosen or ea:
        rPr = run._r.get_or_add_rPr()
        for tag, tf_name in (("a:latin", chosen), ("a:ea", ea), ("a:cs", chosen)):
            if tf_name:
                node = rPr.find(qn(tag))
                if node is None:
                    node = OxmlElement(tag)
                    rPr.append(node)
                node.set("typeface", tf_name)


def estimate_font_size(lines: list[str], box_w_in: float, box_h_in: float, base_pt: float = 15.5, min_pt: float = 12.0) -> tuple[float, bool]:
    if not lines:
        return max(min_pt, base_pt), False
    uw, uh = max(40.0, (box_w_in - 0.16) * 72.0), max(24.0, (box_h_in - 0.10) * 72.0)
    for pt in (base_pt, base_pt - 1.0, base_pt - 2.0, base_pt - 3.0, min_pt):
        pt = max(pt, min_pt)
        tl = sum(max(1, math.ceil((visual_char_units(ln) * pt) / uw)) for ln in lines)
        if tl * (pt * 1.28) + max(0, len(lines) - 1) * (pt * 0.32) <= uh * 0.95:
            return round(pt, 1), False
    return round(min_pt, 1), True


def write_bullets_into_tf(
    tf: Any, bullets: list[Any], bw_in: float, bh_in: float, font_map: dict[str, str],
    text_color: RGBColor, lead_color: RGBColor, base_pt: float = 15.0, min_pt: float = 12.0,
) -> tuple[float, bool]:
    tf.clear()
    tf.word_wrap = True
    flat, items = [], []
    for b in bullets:
        if isinstance(b, str):
            items.append((0, b.strip(), None))
            flat.append(b.strip())
        elif isinstance(b, dict):
            lead = str(b.get("lead", "")).strip() or None
            txt = str(b.get("text", "")).strip()
            items.append((int(b.get("level", 0)), txt, lead))
            flat.append(f"{lead} — {txt}" if lead else txt)

    chosen_pt, ovf = estimate_font_size(flat, bw_in, bh_in, base_pt=base_pt, min_pt=max(12.0, min_pt))
    for idx, (lvl, txt, lead) in enumerate(items):
        p = tf.paragraphs[0] if idx == 0 else tf.add_paragraph()
        p.level = max(0, min(lvl, 2))
        p.space_after = Pt(5.5 if lvl == 0 else 3.0)
        pt_here = max(12.0, chosen_pt - (1.0 if lvl > 0 else 0.0))
        if lead:
            rl = p.add_run()
            rl.text = lead + " — "
            rl.font.bold, rl.font.size, rl.font.color.rgb = True, Pt(pt_here), lead_color
            apply_font_if_mapped(rl, font_map)
        rt = p.add_run()
        rt.text = txt
        rt.font.size, rt.font.color.rgb = Pt(pt_here), text_color
        apply_font_if_mapped(rt, font_map)
    return chosen_pt, ovf


def _format_fig_caption(caption: str | None, vkind: str | None) -> str | None:
    if not caption:
        return None
    cap, low = caption.strip(), caption.strip().lower()
    if vkind == "schematic_or_diagram" and not any(k in low for k in ("schematic", "diagram", "示意")):
        return f"[Schematic] {cap}"
    if vkind == "experimental_data_plot" and not any(k in low for k in ("experimental", "实测")):
        return f"[Experimental Data] {cap}"
    return cap


def fit_picture_in_box(
    slide: Any, img_path: Path, left: int, top: int, width: int, height: int,
    caption: str | None, font_map: dict[str, str], caption_color: RGBColor, visual_kind: str | None = None,
) -> dict[str, Any]:
    cap_txt = _format_fig_caption(caption, visual_kind)
    cap_pt = 10.5
    if cap_txt:
        cl = min(3, max(1, math.ceil((visual_char_units(cap_txt) * cap_pt) / max(48.0, (max(1.0, width / EMU_PER_INCH) - 0.1) * 72.0))))
        cap_h = int(Inches(max(0.34, (cl * cap_pt * 1.28 + 8.0) / 72.0)))
    else:
        cap_h = 0
    gap = int(Inches(0.06)) if cap_txt else 0
    avail_h, avail_w = max(int(Inches(0.8)), height - cap_h - gap), max(int(Inches(0.8)), width)

    with Image.open(img_path) as im:
        iw, ih = im.size
    nat_ar = iw / max(ih, 1)
    scale = min(avail_w / max(iw, 1), avail_h / max(ih, 1))
    pic_w, pic_h = max(1, int(round(iw * scale))), max(1, int(round(ih * scale)))
    pic_left, pic_top = left + (avail_w - pic_w) // 2, top + (avail_h - pic_h) // 2
    slide.shapes.add_picture(str(img_path), pic_left, pic_top, width=pic_w, height=pic_h)
    dist_pct = round(abs((pic_w / max(pic_h, 1)) - nat_ar) / max(nat_ar, 1e-6) * 100.0, 3)

    if cap_txt:
        ctop = pic_top + pic_h + gap
        tb = slide.shapes.add_textbox(left, ctop, width, min(cap_h, max(int(Inches(0.30)), (top + height) - ctop)))
        tf = tb.text_frame
        tf.word_wrap = True
        p = tf.paragraphs[0]
        p.alignment = PP_ALIGN.CENTER
        r = p.add_run()
        r.text, r.font.size, r.font.italic, r.font.color.rgb = cap_txt, Pt(cap_pt), True, caption_color
        apply_font_if_mapped(r, font_map)

    return {
        "image_path": str(img_path), "native_px": [iw, ih],
        "placed_in": [round(pic_w / EMU_PER_INCH, 3), round(pic_h / EMU_PER_INCH, 3)],
        "distortion_pct": dist_pct, "aspect_preserved": dist_pct <= 1.5, "visual_kind": visual_kind,
    }


def add_native_table(
    slide: Any, table_spec: dict[str, Any], left: int, top: int, width: int, height: int,
    palette: dict[str, Any], font_map: dict[str, str],
) -> dict[str, Any]:
    headers = [str(h) for h in table_spec.get("headers", [])]
    rows = [[str(c) for c in r] for r in table_spec.get("rows", [])]
    if not headers and rows:
        headers, rows = rows[0], rows[1:]
    ncols = max(len(headers), max((len(r) for r in rows), default=0))
    nrows = (1 if headers else 0) + len(rows)
    if ncols == 0 or nrows == 0:
        return {"inserted": False, "reason": "empty_table"}

    cap_txt, cap_pt = str(table_spec.get("caption") or "").strip(), 10.5
    if cap_txt:
        cl = min(3, max(1, math.ceil((visual_char_units(cap_txt) * cap_pt) / max(48.0, (max(1.0, width / EMU_PER_INCH) - 0.1) * 72.0))))
        cap_h = int(Inches(max(0.36, (cl * cap_pt * 1.28 + 8.0) / 72.0)))
    else:
        cap_h = 0
    gap = int(Inches(0.08)) if cap_txt else 0
    max_h = max(int(Inches(1.0)), height - cap_h - gap)
    tbl_h = min(max_h, max(int(Inches(1.0)), int(Inches(0.46 if nrows <= 6 else 0.38)) * nrows))

    tbl = slide.shapes.add_table(nrows, ncols, left, top, width, tbl_h).table
    weights = [max(4.5, min(28.0, max((visual_char_units(v, bold=True) for v in (([headers[c]] if c < len(headers) else []) + [r[c] for r in rows if c < len(r)])), default=6.0))) for c in range(ncols)]
    tot_w = sum(weights) or 1.0
    for c, wt in enumerate(weights):
        tbl.columns[c].width = int(width * (wt / tot_w))

    body_pt = 11.5 if (nrows <= 6 and ncols <= 5) else (10.5 if (nrows <= 9 and ncols <= 7) else 10.0)
    hi_rows = set(table_spec.get("highlight_rows") or [])

    def fill_cell(cell: Any, text: str, bg: RGBColor, fg: RGBColor, bold: bool, align: Any) -> None:
        cell.fill.solid()
        cell.fill.fore_color.rgb = bg
        cell.vertical_anchor = MSO_ANCHOR.MIDDLE
        tf = cell.text_frame
        tf.word_wrap = True
        p = tf.paragraphs[0]
        p.alignment = align
        r = p.add_run()
        r.text, r.font.bold, r.font.size, r.font.color.rgb = text, bold, Pt(body_pt), fg
        apply_font_if_mapped(r, font_map)

    rcur = 0
    if headers:
        for c in range(ncols):
            fill_cell(tbl.cell(0, c), headers[c] if c < len(headers) else "", palette["tbl_header_bg"], palette["tbl_header_fg"], True, PP_ALIGN.LEFT if c == 0 else PP_ALIGN.CENTER)
        rcur = 1
    for r_i, rvals in enumerate(rows):
        lead_l = (rvals[0] if rvals else "").lower()
        is_prop = (r_i in hi_rows) or any(k in lead_l for k in ("ours", "proposed", "本文", "所提"))
        bg = palette["tbl_zebra_bg"] if r_i % 2 == 1 else palette["tbl_row_bg"]
        for c in range(ncols):
            fill_cell(tbl.cell(rcur + r_i, c), rvals[c] if c < len(rvals) else "", bg, palette["tbl_cell_fg"], is_prop, PP_ALIGN.LEFT if c == 0 else PP_ALIGN.CENTER)

    if cap_txt:
        ctop = top + tbl_h + gap
        tb = slide.shapes.add_textbox(left, ctop, width, min(cap_h, max(int(Inches(0.30)), (top + height) - ctop)))
        tf = tb.text_frame
        tf.word_wrap = True
        r = tf.paragraphs[0].add_run()
        r.text, r.font.size, r.font.italic, r.font.color.rgb = cap_txt, Pt(cap_pt), True, palette["caption_rgb"]
        apply_font_if_mapped(r, font_map)

    return {"inserted": True, "rows": nrows, "cols": ncols, "font_pt": body_pt}


def write_speaker_notes(slide: Any, notes_spec: Any) -> str:
    if not notes_spec:
        return ""
    if isinstance(notes_spec, str):
        text = notes_spec.strip()
    elif isinstance(notes_spec, dict):
        keys = (("Transition", "transition"), ("Key Emphasis", "emphasis"), ("Conditions & Limitations", "conditions_or_limitations"), ("Q&A Backup Evidence", "qa_backup"), ("Timing", "timing"))
        parts = [f"[{lbl}] {notes_spec[k]}" for lbl, k in keys if notes_spec.get(k)]
        known = {k for _, k in keys}
        parts += [f"[{k}] {v}" for k, v in notes_spec.items() if k not in known and v]
        text = "\n".join(parts).strip()
    else:
        text = str(notes_spec).strip()
    if text:
        tf = slide.notes_slide.notes_text_frame
        tf.clear()
        tf.text = text
    return text


def resolve_figure_path(fig_spec: dict[str, Any], paper_index: dict[str, Any] | None) -> tuple[Path | None, str | None, str | None]:
    exp = fig_spec.get("image_path")
    if exp and Path(exp).exists():
        return Path(exp), fig_spec.get("caption"), fig_spec.get("visual_kind")
    fref = str(fig_spec.get("figure_id") or fig_spec.get("figure_ref") or "").strip().lower()
    if paper_index and fref:
        for f in paper_index.get("figures", []):
            fid, fnum = str(f.get("figure_id", "")).strip().lower(), str(f.get("figure_num", "")).strip().lower()
            if fref == fid or fref == fnum or fref.endswith(f" {fnum}"):
                ip = f.get("image_path")
                badge = f.get("visual_badge") or f.get("visual_kind", "figure")
                cap = fig_spec.get("caption") or f"{f['figure_id']} (p.{f['page']}, {badge}): {f.get('caption', '')[:140]}"
                return (Path(ip) if ip and Path(ip).exists() else None), cap, f.get("visual_kind")
    return None, fig_spec.get("caption"), fig_spec.get("visual_kind")


def _title_hits_blocking_decor(t_box: tuple[float, float, float, float], decor_shapes: list[dict[str, Any]], w_in: float) -> bool:
    for d in decor_shapes:
        dl, dt, dw, dh = d["box_in"]
        db = (dl, dt, dl + dw, dt + dh)
        if d["zone"] == "header" and dw > w_in * 0.70 and box_contained_ratio(t_box, db) >= 0.70:
            continue
        if box_overlap_ratio(t_box, db) > 0.02:
            return True
    return False


def populate_slide(
    slide: Any, spec: dict[str, Any], slide_w: int, slide_h: int, theme_info: dict[str, Any],
    master_decor: list[dict[str, Any]], font_map: dict[str, str], paper_index: dict[str, Any] | None,
) -> dict[str, Any]:
    warnings, adaptations = [], []
    w_in, h_in = emu_to_in(slide_w), emu_to_in(slide_h)
    eff_bg_hex = resolve_slide_bg_hex(slide, theme_info, slide_w, slide_h)
    palette = resolve_slide_palette(eff_bg_hex, theme_info.get("colors") or {})
    all_decor = master_decor + extract_decor_shapes(slide.slide_layout, w_in, h_in, palette["bg_rgb"])
    safe_title_box, safe_content_box = compute_safe_boxes(w_in, h_in, slide.slide_layout, all_decor)

    title_color = ensure_contrast(palette["title_rgb"], hex_to_rgb(safe_title_box["enclosing_header_bg"]), 4.8) if safe_title_box.get("enclosing_header_bg") else palette["title_rgb"]

    title_ph, subtitle_ph, footer_ph = None, None, None
    body_phs, other_phs = [], []
    for ph in slide.placeholders:
        pt = ph.placeholder_format.type
        if pt in TITLE_PH_TYPES and title_ph is None:
            title_ph = ph
        elif pt == PP_PLACEHOLDER.SUBTITLE and subtitle_ph is None:
            subtitle_ph = ph
        elif pt in CONTENT_TYPES and ph.height >= Inches(1.5):
            body_phs.append(ph)
        elif pt == PP_PLACEHOLDER.FOOTER:
            footer_ph = ph
        elif pt in REMOVABLE_EMPTY_TYPES:
            other_phs.append(ph)
    body_phs.sort(key=lambda s: (s.left, s.top))
    used_phs: set[int] = set()

    # 1. Title
    title_text = str(spec.get("title") or "").strip()
    if title_text:
        if title_ph is not None and title_ph.has_text_frame:
            t_raw = (emu_to_in(title_ph.left), emu_to_in(title_ph.top), emu_to_in(title_ph.left + title_ph.width), emu_to_in(title_ph.top + title_ph.height))
            if _title_hits_blocking_decor(t_raw, all_decor, w_in):
                safe_set_box(title_ph, int(safe_title_box["left_in"] * EMU_PER_INCH), int(safe_title_box["top_in"] * EMU_PER_INCH), int(safe_title_box["width_in"] * EMU_PER_INCH), int(safe_title_box["height_in"] * EMU_PER_INCH))
                adaptations.append("Trimmed title placeholder to avoid master/layout decor")
            tf = title_ph.text_frame
            tf.clear()
            tf.word_wrap = True
            r = tf.paragraphs[0].add_run()
            r.text, r.font.color.rgb = title_text, title_color
            if len(title_text) > 72:
                r.font.size = Pt(20)
                adaptations.append("Reduced long title to 20pt")
            elif len(title_text) > 52:
                r.font.size = Pt(22)
            apply_font_if_mapped(r, font_map)
            used_phs.add(title_ph.shape_id)
        else:
            tb = slide.shapes.add_textbox(int(safe_title_box["left_in"] * EMU_PER_INCH), int(safe_title_box["top_in"] * EMU_PER_INCH), int(safe_title_box["width_in"] * EMU_PER_INCH), int(safe_title_box["height_in"] * EMU_PER_INCH))
            tf = tb.text_frame
            tf.word_wrap = True
            r = tf.paragraphs[0].add_run()
            r.text, r.font.bold, r.font.size, r.font.color.rgb = title_text, True, Pt(24 if len(title_text) <= 55 else 20), title_color
            apply_font_if_mapped(r, font_map)
            adaptations.append("Added WCAG-safe title textbox inside safe_title_box")

    # 2. Subtitle
    sub_text = str(spec.get("subtitle") or "").strip()
    if sub_text:
        if subtitle_ph is not None and subtitle_ph.has_text_frame:
            tf = subtitle_ph.text_frame
            tf.clear()
            tf.word_wrap = True
            r = tf.paragraphs[0].add_run()
            r.text, r.font.color.rgb = sub_text, palette["text_rgb"]
            apply_font_if_mapped(r, font_map)
            used_phs.add(subtitle_ph.shape_id)
        elif body_phs:
            bp0 = body_phs[0]
            safe_set_box(bp0, *clamp_box_to_safe(bp0.left, bp0.top, bp0.width, bp0.height, safe_content_box))
            tf = bp0.text_frame
            tf.clear()
            tf.word_wrap = True
            r = tf.paragraphs[0].add_run()
            r.text, r.font.size, r.font.color.rgb = sub_text, Pt(16), palette["text_rgb"]
            apply_font_if_mapped(r, font_map)
            used_phs.add(bp0.shape_id)

    # Safe content coordinates
    s_left, s_top = int(round(safe_content_box["left_in"] * EMU_PER_INCH)), int(round(safe_content_box["top_in"] * EMU_PER_INCH))
    s_w = int(round(safe_content_box["width_in"] * EMU_PER_INCH))
    s_bot = int(round((safe_content_box["top_in"] + safe_content_box["height_in"]) * EMU_PER_INCH))
    s_h = max(int(Inches(2.0)), s_bot - s_top)

    bullets, right_bullets = spec.get("bullets") or [], spec.get("right_bullets") or []
    figs_list = spec.get("figures") or ([spec["figure"]] if spec.get("figure") else [])
    table_spec = spec.get("table")
    callout = str(spec.get("takeaway") or spec.get("callout") or "").strip()

    callout_h = int(Inches(0.46)) if callout else 0
    callout_top = s_bot - callout_h if callout else s_bot
    content_safe = dict(safe_content_box)
    if callout:
        s_h = max(int(Inches(1.8)), callout_top - s_top - int(Inches(0.10)))
        content_safe["height_in"] = round(s_h / EMU_PER_INCH, 3)

    for bp in body_phs:
        cl = clamp_box_to_safe(bp.left, bp.top, bp.width, bp.height, content_safe)
        if cl != (bp.left, bp.top, bp.width, bp.height):
            safe_set_box(bp, *cl)

    fig_info: Any = None
    table_info: Any = None
    has_visual = bool(figs_list or table_spec)

    def place_visual(rx: int, ry: int, rw: int, rh: int) -> None:
        nonlocal fig_info, table_info
        rx, ry, rw, rh = clamp_box_to_safe(rx, ry, rw, rh, content_safe)
        if figs_list:
            placed, n_f, gutter = [], len(figs_list), int(Inches(0.14))
            cols = 1 if n_f == 1 else 2
            cw, ch = (rw - gutter * (cols - 1)) // cols, (rh - gutter * (math.ceil(n_f / cols) - 1)) // math.ceil(n_f / cols)
            for i_f, fs in enumerate(figs_list):
                rr, cc = divmod(i_f, cols)
                fx, fy = rx + cc * (cw + gutter), ry + rr * (ch + gutter)
                img_p, cap, vk = resolve_figure_path(fs, paper_index)
                if img_p:
                    placed.append(fit_picture_in_box(slide, img_p, fx, fy, cw, ch, cap, font_map, palette["caption_rgb"], vk))
                else:
                    warnings.append(f"Figure image not found for {fs.get('figure_id') or fs.get('image_path')}; inserted provenance notice.")
                    tb = slide.shapes.add_textbox(fx, fy, cw, ch)
                    tb.text_frame.word_wrap = True
                    r = tb.text_frame.paragraphs[0].add_run()
                    r.text, r.font.size, r.font.italic, r.font.color.rgb = f"[Source figure unavailable — cite paper: {cap or fs.get('figure_id')}]", Pt(12), True, palette["caption_rgb"]
                    apply_font_if_mapped(r, font_map)
            fig_info = placed[0] if len(placed) == 1 else placed
        elif table_spec:
            table_info = add_native_table(slide, table_spec, rx, ry, rw, rh, palette, font_map)

    # 3. Content allocation
    if bullets and has_visual:
        if len(body_phs) >= 2:
            lb, rb = body_phs[0], body_phs[1]
            pt, ovf = write_bullets_into_tf(lb.text_frame, bullets, lb.width / EMU_PER_INCH, lb.height / EMU_PER_INCH, font_map, palette["text_rgb"], palette["accent_text_rgb"], base_pt=14.5)
            used_phs.add(lb.shape_id)
            if ovf:
                warnings.append(f"Left bullets dense at {pt}pt.")
            place_visual(rb.left, rb.top, rb.width, rb.height)
        elif body_phs:
            bp0 = body_phs[0]
            bx, by, bw, bh = bp0.left, bp0.top, bp0.width, bp0.height
            safe_set_box(bp0, bx, by, int(bw * 0.44), bh)
            pt, ovf = write_bullets_into_tf(bp0.text_frame, bullets, bp0.width / EMU_PER_INCH, bh / EMU_PER_INCH, font_map, palette["text_rgb"], palette["accent_text_rgb"], base_pt=14.5)
            used_phs.add(bp0.shape_id)
            if ovf:
                warnings.append(f"Split left bullets dense at {pt}pt.")
            place_visual(bx + int(bw * 0.47), by, int(bw * 0.53), bh)
            adaptations.append("Split single template body placeholder (44% text / 53% visual) inside safe_content_box")
        else:
            lw = int(s_w * 0.44)
            tb = slide.shapes.add_textbox(s_left, s_top, lw, s_h)
            pt, ovf = write_bullets_into_tf(tb.text_frame, bullets, lw / EMU_PER_INCH, s_h / EMU_PER_INCH, font_map, palette["text_rgb"], palette["accent_text_rgb"], base_pt=14.5)
            if ovf:
                warnings.append(f"Left bullets dense at {pt}pt.")
            place_visual(s_left + int(s_w * 0.47), s_top, int(s_w * 0.53), s_h)
    elif bullets and right_bullets:
        if len(body_phs) >= 2:
            write_bullets_into_tf(body_phs[0].text_frame, bullets, body_phs[0].width / EMU_PER_INCH, body_phs[0].height / EMU_PER_INCH, font_map, palette["text_rgb"], palette["accent_text_rgb"])
            write_bullets_into_tf(body_phs[1].text_frame, right_bullets, body_phs[1].width / EMU_PER_INCH, body_phs[1].height / EMU_PER_INCH, font_map, palette["text_rgb"], palette["accent_text_rgb"])
            used_phs.update({body_phs[0].shape_id, body_phs[1].shape_id})
        else:
            hw = int(s_w * 0.48)
            if body_phs:
                safe_set_box(body_phs[0], s_left, s_top, hw, s_h)
                write_bullets_into_tf(body_phs[0].text_frame, bullets, hw / EMU_PER_INCH, s_h / EMU_PER_INCH, font_map, palette["text_rgb"], palette["accent_text_rgb"])
                used_phs.add(body_phs[0].shape_id)
            else:
                write_bullets_into_tf(slide.shapes.add_textbox(s_left, s_top, hw, s_h).text_frame, bullets, hw / EMU_PER_INCH, s_h / EMU_PER_INCH, font_map, palette["text_rgb"], palette["accent_text_rgb"])
            write_bullets_into_tf(slide.shapes.add_textbox(s_left + int(s_w * 0.52), s_top, hw, s_h).text_frame, right_bullets, hw / EMU_PER_INCH, s_h / EMU_PER_INCH, font_map, palette["text_rgb"], palette["accent_text_rgb"])
            adaptations.append("Created balanced 2-column layout inside safe_content_box")
    elif has_visual:
        if body_phs:
            rx = min(bp.left for bp in body_phs)
            ry = min(bp.top for bp in body_phs)
            rw = max(bp.left + bp.width for bp in body_phs) - rx
            rh = max(bp.top + bp.height for bp in body_phs) - ry
        else:
            rx, ry, rw, rh = s_left, s_top, s_w, s_h
        place_visual(rx, ry, rw, rh)
    elif bullets:
        if body_phs:
            bp = body_phs[0]
            pt, ovf = write_bullets_into_tf(bp.text_frame, bullets, bp.width / EMU_PER_INCH, bp.height / EMU_PER_INCH, font_map, palette["text_rgb"], palette["accent_text_rgb"], base_pt=15.5)
            used_phs.add(bp.shape_id)
            if ovf:
                warnings.append(f"Body placeholder dense at {pt}pt.")
        else:
            tb = slide.shapes.add_textbox(s_left, s_top, s_w, s_h)
            pt, ovf = write_bullets_into_tf(tb.text_frame, bullets, s_w / EMU_PER_INCH, s_h / EMU_PER_INCH, font_map, palette["text_rgb"], palette["accent_text_rgb"], base_pt=15.5)
            if ovf:
                warnings.append(f"Content box dense at {pt}pt.")

    # 4. Callout / takeaway strip
    if callout:
        tb = slide.shapes.add_textbox(s_left, callout_top, s_w, callout_h)
        tb.fill.solid()
        tb.fill.fore_color.rgb = palette["callout_bg"]
        tf = tb.text_frame
        tf.word_wrap, tf.vertical_anchor = True, MSO_ANCHOR.MIDDLE
        tf.margin_left, tf.margin_right = Inches(0.12), Inches(0.10)
        r = tf.paragraphs[0].add_run()
        r.text, r.font.size, r.font.bold, r.font.color.rgb = callout, Pt(11.0), True, palette["callout_text"]
        apply_font_if_mapped(r, font_map)

    # 5. Footer
    if spec.get("footer") and footer_ph is not None and footer_ph.has_text_frame:
        tf = footer_ph.text_frame
        tf.clear()
        r = tf.paragraphs[0].add_run()
        r.text, r.font.size, r.font.color.rgb = str(spec["footer"]), Pt(10.0), palette["footer_rgb"]
        apply_font_if_mapped(r, font_map)
        used_phs.add(footer_ph.shape_id)

    # 6. Prune unused empty placeholders
    pruned = 0
    for ph in [subtitle_ph] + body_phs + other_phs:
        if ph is not None and ph.shape_id not in used_phs and not (ph.has_text_frame and ph.text_frame.text.strip()):
            remove_shape(ph)
            pruned += 1
    if pruned:
        adaptations.append(f"Pruned {pruned} unused empty placeholder(s)")

    notes_written = write_speaker_notes(slide, spec.get("speaker_notes"))
    return {
        "title": title_text, "role": spec.get("role", "content"),
        "layout_name": slide.slide_layout.name if slide.slide_layout else None,
        "effective_bg_hex": eff_bg_hex, "theme_polarity": palette["polarity"],
        "safe_content_box": safe_content_box, "has_notes": bool(notes_written), "notes_chars": len(notes_written),
        "figure": fig_info, "table": table_info, "sources": spec.get("sources", []),
        "adaptations": adaptations, "warnings": warnings,
    }


def apply_edit_operations(prs: Presentation, plan: dict[str, Any], theme_info: dict[str, Any], master_decor: list[dict[str, Any]], font_map: dict[str, str], paper_index: dict[str, Any] | None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    role_map, diffs, manifest = classify_layout_roles(prs), [], []
    for snum in sorted({int(x) for x in plan.get("delete_slides", []) if int(x) >= 1}, reverse=True):
        if 1 <= snum <= len(prs.slides):
            delete_slide_by_index(prs, snum - 1)
            diffs.append({"slide_number": snum, "action": "deleted", "reason": "Removed per deck_plan.delete_slides"})

    for upd in plan.get("update_slides", []):
        snum = int(upd["slide_number"])
        if not (1 <= snum <= len(prs.slides)):
            diffs.append({"slide_number": snum, "action": "skipped_out_of_range"})
            continue
        slide = prs.slides[snum - 1]
        palette = resolve_slide_palette(resolve_slide_bg_hex(slide, theme_info, prs.slide_width, prs.slide_height), theme_info.get("colors") or {})
        changed = []
        if upd.get("title") is not None:
            for sh in slide.shapes:
                if sh.is_placeholder and sh.placeholder_format.type in TITLE_PH_TYPES and sh.has_text_frame:
                    sh.text_frame.clear()
                    r = sh.text_frame.paragraphs[0].add_run()
                    r.text, r.font.color.rgb = str(upd["title"]), palette["title_rgb"]
                    apply_font_if_mapped(r, font_map)
                    changed.append("title")
                    break
        if isinstance(upd.get("bullets"), list):
            for sh in slide.shapes:
                if sh.is_placeholder and sh.placeholder_format.type in CONTENT_TYPES and sh.has_text_frame:
                    write_bullets_into_tf(sh.text_frame, upd["bullets"], sh.width / EMU_PER_INCH, sh.height / EMU_PER_INCH, font_map, palette["text_rgb"], palette["accent_text_rgb"])
                    changed.append("bullets")
                    break
        if "speaker_notes" in upd:
            write_speaker_notes(slide, upd["speaker_notes"])
            changed.append("speaker_notes")
        diffs.append({"slide_number": snum, "action": "updated", "changed_fields": changed, "reason": upd.get("reason", "Targeted revision"), "sources": upd.get("sources", [])})

    for spec in plan.get("append_slides", []):
        slide = prs.slides.add_slide(prs.slide_layouts[choose_layout_index(prs, spec, role_map)])
        info = populate_slide(slide, spec, prs.slide_width, prs.slide_height, theme_info, master_decor, font_map, paper_index)
        info["slide_number"] = len(prs.slides)
        manifest.append(info)
        diffs.append({"slide_number": len(prs.slides), "action": "appended", "title": info["title"], "sources": spec.get("sources", [])})
    return manifest, diffs


def main() -> None:
    parser = argparse.ArgumentParser(description="Build or edit academic PPTX inheriting real template/starting deck.")
    parser.add_argument("--plan", required=True)
    parser.add_argument("--template")
    parser.add_argument("--starting-deck")
    parser.add_argument("--paper-index")
    parser.add_argument("--font-map")
    parser.add_argument("--out", required=True)
    parser.add_argument("--report", default="/app/work/build_report.json")
    args = parser.parse_args()

    plan = json.loads(Path(args.plan).read_text(encoding="utf-8"))
    paper_index = json.loads(Path(args.paper_index).read_text(encoding="utf-8")) if args.paper_index and Path(args.paper_index).exists() else None
    font_map: dict[str, str] = {}
    if args.font_map:
        p_fm = Path(args.font_map)
        font_map = json.loads(p_fm.read_text(encoding="utf-8")) if p_fm.exists() else json.loads(args.font_map)

    mode = str(plan.get("mode") or ("edit" if args.starting_deck and not plan.get("slides") else "create")).lower()
    change_records: list[str] = []

    if mode in ("edit", "adapt") and args.starting_deck and Path(args.starting_deck).exists():
        prs, source_pptx = load_presentation_safe(Path(args.starting_deck)), args.starting_deck
        change_records.append(f"Loaded starting deck '{args.starting_deck}' ({len(prs.slides)} initial slides) for targeted editing.")
    elif args.template and Path(args.template).exists():
        prs, source_pptx = load_presentation_safe(Path(args.template)), args.template
        if not plan.get("keep_existing_slides", False):
            removed = clear_all_slides(prs)
            if removed:
                change_records.append(f"Cleared {removed} sample slide(s) from template '{args.template}' preserving Slide Master, layouts, theme, and footers.")
        else:
            change_records.append(f"Loaded template '{args.template}' preserving existing slides.")
    else:
        prs, source_pptx = Presentation(), None
        prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
        change_records.append("No template PPTX supplied; initialized standard 16:9 presentation.")

    theme_info = extract_theme_info(prs)
    w_in, h_in = emu_to_in(prs.slide_width), emu_to_in(prs.slide_height)
    master_decor = extract_decor_shapes(prs.slide_masters[0], w_in, h_in, hex_to_rgb(theme_info.get("master_bg_hex"))) if prs.slide_masters else []
    role_map, manifest, deck_diff = classify_layout_roles(prs), [], []

    if mode in ("edit", "adapt") and (plan.get("update_slides") or plan.get("delete_slides") or plan.get("append_slides")):
        manifest, deck_diff = apply_edit_operations(prs, plan, theme_info, master_decor, font_map, paper_index)
    else:
        for idx, spec in enumerate(plan.get("slides") or [], start=1):
            l_idx = choose_layout_index(prs, spec, role_map)
            slide = prs.slides.add_slide(prs.slide_layouts[l_idx])
            info = populate_slide(slide, spec, prs.slide_width, prs.slide_height, theme_info, master_decor, font_map, paper_index)
            info["slide_number"], info["layout_index"] = idx, l_idx
            manifest.append(info)

    if font_map:
        change_records.append(f"Applied font compatibility mapping: {font_map}")
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(out_path))

    all_warnings = [{"slide_number": m["slide_number"], "warning": w} for m in manifest for w in m.get("warnings", [])]
    rep_path = Path(args.report)
    rep_path.parent.mkdir(parents=True, exist_ok=True)
    rep_path.write_text(json.dumps({
        "status": "completed", "mode": mode, "source_pptx": source_pptx, "output_pptx": str(out_path),
        "total_slides": len(prs.slides), "slide_size_in": [w_in, h_in], "theme_colors": theme_info.get("colors", {}),
        "master_decor_count": len(master_decor), "font_map_applied": font_map, "slides_manifest": manifest,
        "deck_diff": deck_diff, "change_records": change_records, "warnings": all_warnings,
    }, indent=2, ensure_ascii=False), encoding="utf-8")

    print(json.dumps({
        "status": "completed", "output_pptx": str(out_path), "total_slides": len(prs.slides),
        "polarities": [m.get("theme_polarity") for m in manifest],
        "warnings_count": len(all_warnings), "warnings": all_warnings[:8], "report_path": str(rep_path),
    }, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
