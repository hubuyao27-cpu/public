#!/usr/bin/env python3
"""Shared lightweight PPTX/POTX theme, WCAG contrast, master-decor safe-box, and text utilities."""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import io
import re
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.dml import MSO_FILL
from pptx.enum.shapes import PP_PLACEHOLDER

EMU_PER_INCH = 914400.0
NS = {
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
}
CJK_RE = re.compile(r"[\u3400-\u9fff\uf900-\ufaff\u3000-\u303f\uff00-\uffef]")
PLACEHOLDER_TOKEN_RE = re.compile(
    r"(?:click\s+to\s+add|单击此处添加|点击添加|\b(?:TODO|TBD|FIXME|XXX)\b|"
    r"(?:\[|<)\s*placeholder\s*(?:\]|>)|^\s*placeholder\s*$|"
    r"\bplaceholder\s+(?:text|figure|image|title|content)\b|\blorem\s+ipsum\b|\[insert\s+[^\]]+\])",
    re.I,
)
FOOTER_PH_TYPES = {PP_PLACEHOLDER.FOOTER, PP_PLACEHOLDER.SLIDE_NUMBER, PP_PLACEHOLDER.DATE}
TITLE_PH_TYPES = {PP_PLACEHOLDER.TITLE, PP_PLACEHOLDER.CENTER_TITLE}


def emu_to_in(val: int | None) -> float:
    return round((val or 0) / EMU_PER_INCH, 3)


def load_presentation_safe(path: Path) -> Presentation:
    """Open .pptx or .potx safely in python-pptx."""
    if path.suffix.lower() != ".potx":
        return Presentation(str(path))
    buf = io.BytesIO()
    with zipfile.ZipFile(path, "r") as zin, zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "[Content_Types].xml":
                data = data.decode("utf-8", errors="replace").replace(
                    "application/vnd.openxmlformats-officedocument.presentationml.template.main+xml",
                    "application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml",
                ).encode("utf-8")
            zout.writestr(item, data)
    buf.seek(0)
    return Presentation(buf)


def hex_to_rgb(hex_str: str | None, fallback: tuple[int, int, int] = (255, 255, 255)) -> RGBColor:
    if hex_str and isinstance(hex_str, str):
        s = hex_str.strip().lstrip("#")
        if re.fullmatch(r"[0-9A-Fa-f]{6}", s):
            return RGBColor(int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
    return RGBColor(*fallback)


def rgb_to_hex(rgb: RGBColor) -> str:
    return f"#{rgb[0]:02X}{rgb[1]:02X}{rgb[2]:02X}"


def relative_luminance(rgb: RGBColor) -> float:
    vals = [c / 255.0 for c in (rgb[0], rgb[1], rgb[2])]
    lin = [v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in vals]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def hex_luminance(hex_str: str | None) -> float:
    return relative_luminance(hex_to_rgb(hex_str, (255, 255, 255)))


def contrast_ratio(c1: RGBColor, c2: RGBColor) -> float:
    l1, l2 = relative_luminance(c1), relative_luminance(c2)
    return round((max(l1, l2) + 0.05) / (min(l1, l2) + 0.05), 2)


def mix_rgb(base: RGBColor, target: RGBColor, w: float) -> RGBColor:
    w = max(0.0, min(1.0, w))
    return RGBColor(*(max(0, min(255, int(round(base[i] * (1 - w) + target[i] * w)))) for i in range(3)))


def ensure_contrast(fg: RGBColor, bg: RGBColor, min_ratio: float = 4.5) -> RGBColor:
    if contrast_ratio(fg, bg) >= min_ratio:
        return fg
    target = RGBColor(248, 250, 252) if relative_luminance(bg) < 0.35 else RGBColor(15, 23, 42)
    for w in (0.2, 0.35, 0.5, 0.65, 0.8, 0.92, 1.0):
        cand = mix_rgb(fg, target, w)
        if contrast_ratio(cand, bg) >= min_ratio:
            return cand
    return target


def resolve_slide_palette(eff_bg_hex: str | None, theme_colors: dict[str, str]) -> dict[str, Any]:
    """Compute WCAG >= 4.5:1 palette for a dark or light slide background."""
    bg_rgb = hex_to_rgb(eff_bg_hex or theme_colors.get("lt1"), (255, 255, 255))
    is_dark = relative_luminance(bg_rgb) < 0.32
    accent = hex_to_rgb(theme_colors.get("accent1"), (31, 78, 121))
    white, ink = RGBColor(255, 255, 255), RGBColor(15, 23, 42)

    if is_dark:
        title_rgb = ensure_contrast(white, bg_rgb, 7.0)
        text_rgb = ensure_contrast(hex_to_rgb(theme_colors.get("lt1"), (244, 247, 251)), bg_rgb, 7.0)
        accent_txt = ensure_contrast(mix_rgb(accent, white, 0.45), bg_rgb, 4.8)
        caption_rgb = ensure_contrast(RGBColor(208, 218, 232), bg_rgb, 4.8)
        footer_rgb = ensure_contrast(RGBColor(196, 208, 224), bg_rgb, 4.6)
        callout_bg = mix_rgb(bg_rgb, accent, 0.28)
        if contrast_ratio(callout_bg, bg_rgb) < 1.18:
            callout_bg = mix_rgb(bg_rgb, white, 0.14)
        callout_txt = ensure_contrast(title_rgb, callout_bg, 5.5)
        th_bg = accent if contrast_ratio(accent, bg_rgb) >= 1.35 else mix_rgb(bg_rgb, white, 0.22)
        th_fg = ensure_contrast(white if contrast_ratio(white, th_bg) >= contrast_ratio(ink, th_bg) else ink, th_bg, 5.0)
        tr_bg, tz_bg = mix_rgb(bg_rgb, white, 0.08), mix_rgb(bg_rgb, white, 0.15)
        tc_fg = ensure_contrast(text_rgb, tz_bg, 5.5)
    else:
        title_rgb = ensure_contrast(hex_to_rgb(theme_colors.get("dk2"), (20, 45, 76)), bg_rgb, 6.0)
        text_rgb = ensure_contrast(hex_to_rgb(theme_colors.get("dk1"), (28, 35, 45)), bg_rgb, 7.0)
        accent_txt = ensure_contrast(accent, bg_rgb, 4.8)
        caption_rgb = ensure_contrast(RGBColor(75, 85, 99), bg_rgb, 4.8)
        footer_rgb = ensure_contrast(RGBColor(82, 92, 106), bg_rgb, 4.6)
        callout_bg = mix_rgb(accent, white, 0.88)
        callout_txt = ensure_contrast(accent_txt, callout_bg, 5.0)
        th_bg = accent
        if relative_luminance(th_bg) < 0.36:
            for frac in (0.0, 0.15, 0.30, 0.45):
                cand = mix_rgb(accent, RGBColor(0, 0, 0), frac)
                if contrast_ratio(white, cand) >= 5.0:
                    th_bg = cand
                    break
            th_fg = white
        else:
            th_fg = ensure_contrast(ink, th_bg, 5.0)
        tr_bg, tz_bg = white, mix_rgb(accent, white, 0.91)
        tc_fg = ensure_contrast(text_rgb, tz_bg, 5.5)

    return {
        "bg_rgb": bg_rgb, "bg_hex": rgb_to_hex(bg_rgb), "is_dark": is_dark,
        "polarity": "dark" if is_dark else "light",
        "title_rgb": title_rgb, "text_rgb": text_rgb, "accent_rgb": accent,
        "accent_text_rgb": accent_txt, "caption_rgb": caption_rgb, "footer_rgb": footer_rgb,
        "callout_bg": callout_bg, "callout_text": callout_txt,
        "tbl_header_bg": th_bg, "tbl_header_fg": th_fg,
        "tbl_row_bg": tr_bg, "tbl_zebra_bg": tz_bg, "tbl_cell_fg": tc_fg,
    }


def resolve_scheme_color(val: str, theme_colors: dict[str, str], clr_map: dict[str, str]) -> str | None:
    if not val:
        return None
    return theme_colors.get(clr_map.get(val, val)) or theme_colors.get(val)


def _apply_color_mods(hex_str: str | None, node: ET.Element) -> str | None:
    if not hex_str:
        return None
    rgb = hex_to_rgb(hex_str)
    r, g, b = rgb[0], rgb[1], rgb[2]
    for ch in node:
        tag, vs = ch.tag.split("}")[-1], ch.attrib.get("val")
        if not vs:
            continue
        try:
            f = int(vs) / 100000.0
        except ValueError:
            continue
        if tag == "tint":
            r, g, b = [int(round(c * f + 255 * (1 - f))) for c in (r, g, b)]
        elif tag == "shade":
            r, g, b = [int(round(c * f)) for c in (r, g, b)]
        elif tag == "lumMod":
            r, g, b = [max(0, min(255, int(round(c * f)))) for c in (r, g, b)]
        elif tag == "lumOff":
            r, g, b = [max(0, min(255, int(round(c + 255 * f)))) for c in (r, g, b)]
    return f"#{r:02X}{g:02X}{b:02X}"


def _color_from_fill(node: ET.Element | None, colors: dict[str, str], cmap: dict[str, str]) -> str | None:
    if node is None:
        return None
    srgb = node.find("a:srgbClr", NS)
    if srgb is not None and srgb.attrib.get("val"):
        return _apply_color_mods("#" + srgb.attrib["val"].upper(), srgb)
    sch = node.find("a:schemeClr", NS)
    if sch is not None and sch.attrib.get("val"):
        return _apply_color_mods(resolve_scheme_color(sch.attrib["val"], colors, cmap), sch)
    return None


def merge_clr_map_override(blob: bytes, base_map: dict[str, str]) -> dict[str, str]:
    eff = dict(base_map)
    try:
        ovr = ET.fromstring(blob).find(".//p:clrMapOvr/a:overrideClrMapping", NS)
        if ovr is not None:
            eff.update(ovr.attrib)
    except Exception:
        pass
    return eff


def extract_bg_hex_from_xml(blob: bytes, colors: dict[str, str], cmap: dict[str, str]) -> str | None:
    try:
        bg = ET.fromstring(blob).find(".//p:cSld/p:bg", NS)
        if bg is None:
            return None
        for path in (".//p:bgPr/a:solidFill", "p:bgRef", ".//p:bgPr/a:gradFill/a:gsLst/a:gs"):
            found = _color_from_fill(bg.find(path, NS), colors, cmap)
            if found:
                return found
    except Exception:
        pass
    return None


def _full_bleed_bg(container: Any, w_emu: int, h_emu: int, colors: dict[str, str], cmap: dict[str, str]) -> str | None:
    try:
        for sh in container.shapes:
            if not getattr(sh, "is_placeholder", False) and (sh.width or 0) >= w_emu * 0.90 and (sh.height or 0) >= h_emu * 0.90:
                c = _color_from_fill(ET.fromstring(ET.tostring(sh._element, encoding="utf-8")).find(".//p:spPr/a:solidFill", NS), colors, cmap)
                if c:
                    return c
    except Exception:
        pass
    return None


def extract_theme_info(prs: Presentation) -> dict[str, Any]:
    info: dict[str, Any] = {"theme_name": None, "major_font": None, "minor_font": None, "major_ea": None, "minor_ea": None, "colors": {}, "clr_map": {}, "master_bg_hex": "#FFFFFF"}
    try:
        master = prs.slide_masters[0]
        m_blob = master.part.blob
        cmap = ET.fromstring(m_blob).find(".//p:clrMap", NS)
        if cmap is not None:
            info["clr_map"] = dict(cmap.attrib)
        for rel in master.part.rels.values():
            if "theme" not in str(rel.reltype).lower():
                continue
            root = ET.fromstring(rel.target_part.blob)
            info["theme_name"] = root.attrib.get("name")
            cs = root.find(".//a:clrScheme", NS)
            if cs is not None:
                for ch in cs:
                    srgb, sysc = ch.find("a:srgbClr", NS), ch.find("a:sysClr", NS)
                    val = srgb.attrib.get("val") if srgb is not None else (sysc.attrib.get("lastClr") or sysc.attrib.get("val") if sysc is not None else None)
                    if val and len(val) == 6:
                        info["colors"][ch.tag.split("}")[-1]] = "#" + val.upper()
            fs = root.find(".//a:fontScheme", NS)
            if fs is not None:
                for grp, pfx in (("majorFont", "major"), ("minorFont", "minor")):
                    nd = fs.find(f"a:{grp}", NS)
                    if nd is None:
                        continue
                    lat, ea = nd.find("a:latin", NS), nd.find("a:ea", NS)
                    if lat is not None and lat.attrib.get("typeface"):
                        info[f"{pfx}_font"] = lat.attrib["typeface"]
                    if ea is not None and ea.attrib.get("typeface"):
                        info[f"{pfx}_ea"] = ea.attrib["typeface"]
                    if not info[f"{pfx}_ea"]:
                        for fn in nd.findall("a:font", NS):
                            if fn.attrib.get("script") in ("Hans", "Hant") and fn.attrib.get("typeface"):
                                info[f"{pfx}_ea"] = fn.attrib["typeface"]
                                break
            break
        info["master_bg_hex"] = (
            extract_bg_hex_from_xml(m_blob, info["colors"], info["clr_map"])
            or _full_bleed_bg(master, prs.slide_width, prs.slide_height, info["colors"], info["clr_map"])
            or resolve_scheme_color("bg1", info["colors"], info["clr_map"])
            or info["colors"].get("lt1") or "#FFFFFF"
        )
    except Exception:
        pass
    return info


def resolve_layout_bg_hex(layout: Any, theme_info: dict[str, Any], sw: int, sh: int) -> str:
    colors, bmap = theme_info.get("colors") or {}, theme_info.get("clr_map") or {}
    try:
        blob = layout.part.blob
        emap = merge_clr_map_override(blob, bmap)
        bg = extract_bg_hex_from_xml(blob, colors, emap) or _full_bleed_bg(layout, sw, sh, colors, emap)
        if bg:
            return bg
        if emap != bmap:
            ob = resolve_scheme_color("bg1", colors, emap)
            if ob:
                return ob
    except Exception:
        pass
    return theme_info.get("master_bg_hex") or "#FFFFFF"


def resolve_slide_bg_hex(slide: Any, theme_info: dict[str, Any], sw: int, sh: int) -> str:
    colors, bmap = theme_info.get("colors") or {}, theme_info.get("clr_map") or {}
    try:
        lmap = merge_clr_map_override(slide.slide_layout.part.blob, bmap)
        blob = slide.part.blob
        emap = merge_clr_map_override(blob, lmap)
        bg = extract_bg_hex_from_xml(blob, colors, emap) or _full_bleed_bg(slide, sw, sh, colors, emap)
        if bg:
            return bg
        if emap != lmap:
            ob = resolve_scheme_color("bg1", colors, emap)
            if ob:
                return ob
    except Exception:
        pass
    return resolve_layout_bg_hex(slide.slide_layout, theme_info, sw, sh)


def resolve_shape_fill_rgb(shape: Any, fallback_bg: RGBColor) -> RGBColor:
    try:
        if shape.fill.type == MSO_FILL.SOLID and shape.fill.fore_color and shape.fill.fore_color.rgb is not None:
            return shape.fill.fore_color.rgb
    except Exception:
        pass
    return fallback_bg


def extract_decor_shapes(container: Any, w_in: float, h_in: float, fallback_bg: RGBColor | None = None) -> list[dict[str, Any]]:
    decor: list[dict[str, Any]] = []
    for sh in container.shapes:
        if getattr(sh, "is_placeholder", False):
            continue
        left, top, width, height = emu_to_in(sh.left), emu_to_in(sh.top), emu_to_in(sh.width), emu_to_in(sh.height)
        if width <= 0.02 or height <= 0.02 or (width >= w_in * 0.90 and height >= h_in * 0.90) or (width * height >= w_in * h_in * 0.65):
            continue
        zone = "body_decor"
        if top + height <= h_in * 0.22:
            if width < w_in * 0.30 and left >= w_in * 0.65:
                zone = "top_right_logo"
            elif width < w_in * 0.30 and left + width <= w_in * 0.35:
                zone = "top_left_logo"
            else:
                zone = "header"
        elif top >= h_in * 0.80:
            if width < w_in * 0.30 and left >= w_in * 0.65:
                zone = "bottom_right_logo"
            elif width < w_in * 0.30 and left + width <= w_in * 0.35:
                zone = "bottom_left_logo"
            else:
                zone = "footer"
        elif left + width <= w_in * 0.14:
            zone = "left_rail"
        elif left >= w_in * 0.86:
            zone = "right_rail"
        fill_hex = None
        if fallback_bg is not None:
            fr = resolve_shape_fill_rgb(sh, fallback_bg)
            if fr != fallback_bg:
                fill_hex = rgb_to_hex(fr)
        decor.append({"name": sh.name or "decor", "zone": zone, "box_in": [left, top, width, height], "fill_hex": fill_hex})
    return decor


def box_overlap_ratio(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
    ix0, iy0, ix1, iy1 = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
    if ix1 <= ix0 or iy1 <= iy0:
        return 0.0
    min_a = min(max(1e-6, (a[2] - a[0]) * (a[3] - a[1])), max(1e-6, (b[2] - b[0]) * (b[3] - b[1])))
    return ((ix1 - ix0) * (iy1 - iy0)) / min_a


def box_contained_ratio(inner: tuple[float, float, float, float], outer: tuple[float, float, float, float]) -> float:
    ix0, iy0, ix1, iy1 = max(inner[0], outer[0]), max(inner[1], outer[1]), min(inner[2], outer[2]), min(inner[3], outer[3])
    if ix1 <= ix0 or iy1 <= iy0:
        return 0.0
    return ((ix1 - ix0) * (iy1 - iy0)) / max(1e-6, (inner[2] - inner[0]) * (inner[3] - inner[1]))


def compute_safe_boxes(w_in: float, h_in: float, layout: Any, decor_shapes: list[dict[str, Any]]) -> tuple[dict[str, float], dict[str, float]]:
    """Compute safe_title_box & safe_content_box avoiding master/layout headers, footers, logos & rails."""
    pad = 0.10
    left_b, right_b, header_bot, footer_top = 0.50, w_in - 0.50, 0.32, h_in - 0.52
    title_ph, body_phs = None, []
    for ph in layout.placeholders:
        pt = ph.placeholder_format.type
        if pt in TITLE_PH_TYPES and title_ph is None:
            title_ph = ph
        elif pt in (PP_PLACEHOLDER.BODY, PP_PLACEHOLDER.OBJECT, PP_PLACEHOLDER.PICTURE) and emu_to_in(ph.height) >= 1.5:
            body_phs.append(ph)
        elif pt in FOOTER_PH_TYPES and emu_to_in(ph.top) > h_in * 0.72:
            footer_top = min(footer_top, emu_to_in(ph.top) - pad)

    title_raw = (emu_to_in(title_ph.left), emu_to_in(title_ph.top), emu_to_in(title_ph.left) + emu_to_in(title_ph.width), emu_to_in(title_ph.top) + emu_to_in(title_ph.height)) if title_ph else None
    top_corner_bot = header_bot
    enclosing_header_bg: str | None = None

    for d in decor_shapes:
        dl, dt, dw, dh = d["box_in"]
        z = d["zone"]
        if z == "header":
            # Detect intentional full-width header banner enclosing the template's Title placeholder
            if title_raw and dw > w_in * 0.70 and box_contained_ratio(title_raw, (dl, dt, dl + dw, dt + dh)) >= 0.70:
                enclosing_header_bg = d.get("fill_hex")
                top_corner_bot = max(top_corner_bot, dt + dh + pad)
            else:
                header_bot = max(header_bot, dt + dh + pad)
        elif z in ("footer", "bottom_left_logo", "bottom_right_logo"):
            footer_top = min(footer_top, dt - pad)
        elif z == "left_rail":
            left_b = max(left_b, dl + dw + pad)
        elif z == "right_rail":
            right_b = min(right_b, dl - pad)
        elif z in ("top_right_logo", "top_left_logo"):
            top_corner_bot = max(top_corner_bot, dt + dh + pad)

    if title_ph is not None:
        tl = max(left_b, title_raw[0])
        tt = title_raw[1] if enclosing_header_bg else max(header_bot, title_raw[1])
        tr = min(right_b, title_raw[2])
        th = max(0.55, title_raw[3] - title_raw[1])
    else:
        tl, tt, tr, th = left_b, max(0.35, header_bot), right_b, min(0.85, h_in * 0.12)

    for d in decor_shapes:
        dl, dt, dw, dh = d["box_in"]
        if (min(tt + th, dt + dh) - max(tt, dt)) > 0.05:
            if d["zone"] == "top_right_logo":
                tr = min(tr, dl - pad)
            elif d["zone"] == "top_left_logo":
                tl = max(tl, dl + dw + pad)

    safe_title: dict[str, Any] = {"left_in": round(tl, 3), "top_in": round(tt, 3), "width_in": round(max(2.5, tr - tl), 3), "height_in": round(th, 3)}
    if enclosing_header_bg:
        safe_title["enclosing_header_bg"] = enclosing_header_bg

    c_top = max(tt + th + 0.14, header_bot, top_corner_bot)
    c_left, c_right, c_bot = left_b, right_b, footer_top
    if body_phs:
        c_left = max(left_b, min(emu_to_in(p.left) for p in body_phs))
        c_right = min(right_b, max(emu_to_in(p.left) + emu_to_in(p.width) for p in body_phs))
        c_top = max(c_top, min(emu_to_in(p.top) for p in body_phs))
        c_bot = min(footer_top, max(emu_to_in(p.top) + emu_to_in(p.height) for p in body_phs))

    safe_content = {"left_in": round(c_left, 3), "top_in": round(c_top, 3), "width_in": round(max(3.0, c_right - c_left), 3), "height_in": round(max(1.8, c_bot - c_top), 3)}
    return safe_title, safe_content


def clamp_box_to_safe(left: int, top: int, width: int, height: int, safe_box: dict[str, float]) -> tuple[int, int, int, int]:
    sl = int(round(safe_box["left_in"] * EMU_PER_INCH))
    st = int(round(safe_box["top_in"] * EMU_PER_INCH))
    sr = int(round((safe_box["left_in"] + safe_box["width_in"]) * EMU_PER_INCH))
    sb = int(round((safe_box["top_in"] + safe_box["height_in"]) * EMU_PER_INCH))
    nl, nt = max(sl, left), max(st, top)
    nr = min(sr, max(nl + int(0.6 * EMU_PER_INCH), left + width))
    nb = min(sb, max(nt + int(0.4 * EMU_PER_INCH), top + height))
    return nl, nt, max(int(0.5 * EMU_PER_INCH), nr - nl), max(int(0.35 * EMU_PER_INCH), nb - nt)


def visual_char_units(text: str, bold: bool = False) -> float:
    u = sum(1.05 if CJK_RE.match(c) else (0.28 if c.isspace() else (0.32 if c in "ilI1.,;:'|!" else (0.78 if c in "WMmw@#%&" else (0.64 if c.isupper() else 0.52)))) for c in text)
    return u * (1.06 if bold else 1.0)


def notes_repetition_metrics(slide_text: str, notes_text: str) -> dict[str, Any]:
    stop = {"the", "and", "for", "with", "that", "this", "from", "are", "was", "were", "into", "over", "slide", "fig", "table"}
    tok = lambda s: {t for t in re.findall(r"[A-Za-z0-9]+|[\u4e00-\u9fff]", s.lower()) if (len(t) > 1 or ord(t[0]) > 127) and t not in stop}
    ts, tn = tok(slide_text), tok(notes_text)
    if not ts or not tn:
        return {"jaccard": 0.0, "slide_coverage": 0.0, "is_repetitive": False}
    inter = len(ts & tn)
    jac = round(inter / max(len(ts | tn), 1), 3)
    cov = round(inter / max(len(ts), 1), 3)
    return {"jaccard": jac, "slide_coverage": cov, "is_repetitive": (jac >= 0.52) or (cov >= 0.72 and len(ts) >= 8)}
