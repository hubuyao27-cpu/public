#!/usr/bin/env python3
"""Shared helpers for Academic Presentation Generation & Editing Skill."""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import hashlib, importlib.util, io, json, math, os, posixpath, re, shutil, subprocess, tempfile, unicodedata, zipfile
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

EMU_PER_INCH, EMU_PER_PT = 914400, 12700
NS_P = "http://schemas.openxmlformats.org/presentationml/2006/main"
NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS_C = "http://schemas.openxmlformats.org/drawingml/2006/chart"
NS_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
NS_CT = "http://schemas.openxmlformats.org/package/2006/content-types"
CHART_GRAPHIC_URI = "http://schemas.openxmlformats.org/drawingml/2006/chart"
CHART_REL_TYPE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/chart"
CHART_PLOT_TAGS = {
    "barChart", "bar3DChart", "lineChart", "line3DChart", "scatterChart", "pieChart", "pie3DChart",
    "ofPieChart", "areaChart", "area3DChart", "doughnutChart", "radarChart", "bubbleChart",
    "stockChart", "surfaceChart", "surface3DChart",
}
PLACEHOLDER_TOKEN_RE = re.compile(
    r"(?:\bTODO\b|\bTBD\b|\bFIXME\b|\bXXX\b|Lorem\s+ipsum|Click\s+to\s+add|"
    r"\[insert\s+[^\]]+\]|\[placeholder[^\]]*\]|待补充|占位符|此处插入)",
    re.IGNORECASE,
)
DEFAULT_CLRMAP = {
    "bg1": "lt1", "tx1": "dk1", "bg2": "lt2", "tx2": "dk2", "accent1": "accent1", "accent2": "accent2",
    "accent3": "accent3", "accent4": "accent4", "accent5": "accent5", "accent6": "accent6",
    "hlink": "hlink", "folHlink": "folHlink",
}


def ensure_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path


def read_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def read_text_safe(path: Path, max_chars: int | None = None) -> str:
    text = path.read_text(encoding="utf-8", errors="replace")
    return text[:max_chars] + f"\n...[truncated {len(text) - max_chars} chars]" if max_chars and len(text) > max_chars else text


def atomic_write_text(path: Path, content: str) -> None:
    ensure_dir(path.parent)
    fd, tmp_name = tempfile.mkstemp(prefix=".tmp_", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(content)
        tmp_path.replace(path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def atomic_write_json(path: Path, data: Any, indent: int = 2) -> None:
    atomic_write_text(path, json.dumps(data, ensure_ascii=False, indent=indent) + "\n")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def emu_to_in(val: int | float | None) -> float:
    return 0.0 if val is None else round(float(val) / EMU_PER_INCH, 3)


def in_to_emu(val: float) -> int:
    return int(round(float(val) * EMU_PER_INCH))


def emu_to_pt(val: int | float | None) -> float:
    return 0.0 if val is None else round(float(val) / EMU_PER_PT, 2)


def has_python_pkg(pkg_name: str) -> bool:
    return importlib.util.find_spec(pkg_name) is not None


def find_executable(names: list[str]) -> str | None:
    for name in names:
        found = shutil.which(name)
        if found:
            return found
    return None


def probe_environment() -> dict[str, Any]:
    py_pkgs = {p: has_python_pkg(p) for p in ("pptx", "fitz", "PIL", "lxml", "matplotlib", "pdfplumber", "pypdf")}
    cli_tools = {
        "soffice": find_executable(["soffice", "libreoffice"]),
        "pdftoppm": find_executable(["pdftoppm"]),
        "pdftotext": find_executable(["pdftotext"]),
        "pdfimages": find_executable(["pdfimages"]),
        "fc_list": find_executable(["fc-list"]),
        "tesseract": find_executable(["tesseract"]),
    }
    fonts: list[str] = []
    if cli_tools["fc_list"]:
        try:
            proc = subprocess.run([cli_tools["fc_list"], ":", "family"], capture_output=True, text=True, timeout=10, check=False)
            if proc.returncode == 0:
                seen: set[str] = set()
                for line in proc.stdout.splitlines():
                    for fam in line.split(","):
                        c = fam.strip()
                        if c and c not in seen:
                            seen.add(c)
                fonts = sorted(seen)
        except Exception:
            fonts = []
    return {
        "python_packages": py_pkgs,
        "cli_tools": cli_tools,
        "installed_font_count": len(fonts),
        "installed_fonts_sample": fonts[:60],
        "installed_fonts_all": fonts,
    }


def char_visual_width(ch: str) -> float:
    if unicodedata.east_asian_width(ch) in ("W", "F"):
        return 1.85
    if ch.isupper():
        return 1.15
    if ch in "ilI1.,;:|!'`":
        return 0.55
    if ch in "mwMW@":
        return 1.35
    return 0.95


def text_visual_units(text: str) -> float:
    return sum(char_visual_width(ch) for ch in text)


def estimate_text_height_pt(
    paragraphs: list[tuple[str, float, float]], box_width_in: float, margin_lr_in: float = 0.18, margin_tb_in: float = 0.10
) -> tuple[float, int]:
    usable_w_pt = max(24.0, (box_width_in - margin_lr_in) * 72.0)
    total_h_pt, total_lines = margin_tb_in * 72.0, 0
    for raw_text, font_pt, space_after in paragraphs:
        fp = max(6.0, font_pt)
        units_per_line = max(4.0, usable_w_pt / (fp * 0.54))
        for sub in (raw_text.splitlines() or [""]):
            n_lines = max(1, int(math.ceil(text_visual_units(sub) / units_per_line)))
            total_lines += n_lines
            total_h_pt += n_lines * (fp * 1.24)
        total_h_pt += max(0.0, space_after)
    return round(total_h_pt, 1), total_lines


def compact_text(text: str, max_len: int = 160) -> str:
    s = re.sub(r"\s+", " ", (text or "")).strip()
    return s if len(s) <= max_len else s[: max_len - 3] + "..."


def has_placeholder_tokens(text: str) -> list[str]:
    return list({m.group(0) for m in PLACEHOLDER_TOKEN_RE.finditer(text)}) if text else []


def safe_rel_or_abs(path: Path, base: Path | None = None) -> str:
    if base is not None:
        try:
            return path.resolve().relative_to(base.resolve()).as_posix()
        except Exception:
            pass
    return path.as_posix()


# ---------------- OOXML / ZIP Native Chart & Integrity Helpers ----------------

def local_tag(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def rels_path_for(part_path: str) -> str:
    norm = part_path.lstrip("/")
    d, b = posixpath.dirname(norm), posixpath.basename(norm)
    return f"{d}/_rels/{b}.rels" if d else f"_rels/{b}.rels"


def resolve_rel_target(base_part: str, target: str) -> str:
    if not target:
        return ""
    if target.startswith("/"):
        return posixpath.normpath(target).lstrip("/")
    d = posixpath.dirname(base_part.lstrip("/"))
    return posixpath.normpath(posixpath.join(d, target) if d else target).lstrip("/")


def read_rels_map(zf: zipfile.ZipFile, part_path: str) -> dict[str, dict[str, str]]:
    rp = rels_path_for(part_path)
    if rp not in zf.namelist():
        return {}
    out: dict[str, dict[str, str]] = {}
    try:
        root = ET.fromstring(zf.read(rp))
    except Exception:
        return out
    for rel in root:
        if local_tag(rel.tag) != "Relationship":
            continue
        rid, tgt, mode = rel.attrib.get("Id", ""), rel.attrib.get("Target", ""), rel.attrib.get("TargetMode", "")
        out[rid] = {
            "id": rid, "type": rel.attrib.get("Type", ""), "target": tgt, "target_mode": mode,
            "resolved": tgt if mode.lower() == "external" else resolve_rel_target(part_path, tgt),
        }
    return out


def get_ordered_slide_parts(zf: zipfile.ZipFile) -> list[str]:
    names = set(zf.namelist())
    if "ppt/presentation.xml" in names:
        try:
            pres_rels = read_rels_map(zf, "ppt/presentation.xml")
            root = ET.fromstring(zf.read("ppt/presentation.xml"))
            ordered = [
                pres_rels[el.attrib.get(f"{{{NS_R}}}id", "")]["resolved"]
                for el in root.findall(f".//{{{NS_P}}}sldIdLst/{{{NS_P}}}sldId")
                if el.attrib.get(f"{{{NS_R}}}id", "") in pres_rels
                and pres_rels[el.attrib.get(f"{{{NS_R}}}id", "")]["resolved"] in names
            ]
            if ordered:
                return ordered
        except Exception:
            pass
    slides = [n for n in names if re.match(r"^ppt/slides/slide\d+\.xml$", n)]
    slides.sort(key=lambda s: int(re.search(r"(\d+)\.xml$", s).group(1)))
    return slides


def check_embedded_xlsx(blob: bytes) -> dict[str, Any]:
    try:
        with zipfile.ZipFile(io.BytesIO(blob), "r") as xzf:
            if xzf.testzip() is not None:
                return {"xlsx_readable": False, "sheet_count": 0, "error": "corrupt_zip_entry"}
            xnames = xzf.namelist()
            sheets = [n for n in xnames if re.match(r"^xl/worksheets/sheet\d+\.xml$", n)]
            return {"xlsx_readable": "xl/workbook.xml" in xnames, "sheet_count": len(sheets)}
    except Exception as exc:
        return {"xlsx_readable": False, "sheet_count": 0, "error": str(exc)[:120]}


def scan_pptx_native_charts(pptx_path: Path) -> list[dict[str, Any]]:
    """Scan all slides in presentation order for native OOXML charts & embedded workbooks."""
    charts: list[dict[str, Any]] = []
    if not pptx_path.exists():
        return charts
    with zipfile.ZipFile(pptx_path, "r") as zf:
        names = set(zf.namelist())
        for s_idx, sp in enumerate(get_ordered_slide_parts(zf), start=1):
            slide_rels = read_rels_map(zf, sp)
            try:
                s_root = ET.fromstring(zf.read(sp))
            except Exception:
                continue
            chart_on_slide = 0
            for gf in s_root.iter(f"{{{NS_P}}}graphicFrame"):
                gdata = gf.find(f".//{{{NS_A}}}graphicData")
                if gdata is None or gdata.attrib.get("uri") != CHART_GRAPHIC_URI:
                    continue
                c_ref = gdata.find(f"{{{NS_C}}}chart")
                if c_ref is None:
                    continue
                rid = c_ref.attrib.get(f"{{{NS_R}}}id", "")
                chart_part = (slide_rels.get(rid) or {}).get("resolved") or ""
                cnv = gf.find(f"./{{{NS_P}}}nvGraphicFramePr/{{{NS_P}}}cNvPr")
                shape_id = int(cnv.attrib["id"]) if cnv is not None and cnv.attrib.get("id", "").isdigit() else None
                shape_name = cnv.attrib.get("name", f"Chart {chart_on_slide + 1}") if cnv is not None else f"Chart {chart_on_slide + 1}"

                box_in = [0.0, 0.0, 0.0, 0.0]
                xfrm = gf.find(f"./{{{NS_P}}}xfrm")
                if xfrm is not None:
                    off, ext = xfrm.find(f"{{{NS_A}}}off"), xfrm.find(f"{{{NS_A}}}ext")
                    if off is not None and ext is not None:
                        box_in = [emu_to_in(int(off.attrib.get("x", 0))), emu_to_in(int(off.attrib.get("y", 0))),
                                  emu_to_in(int(ext.attrib.get("cx", 0))), emu_to_in(int(ext.attrib.get("cy", 0)))]
                ar = round(box_in[2] / box_in[3], 4) if box_in[3] > 0 else None

                chart_types, series_count, series_names, chart_title = [], 0, [], ""
                if chart_part and chart_part in names:
                    try:
                        c_root = ET.fromstring(zf.read(chart_part))
                        t_el = c_root.find(f".//{{{NS_C}}}chart/{{{NS_C}}}title")
                        if t_el is not None:
                            chart_title = compact_text(" ".join(t.text.strip() for t in t_el.iter(f"{{{NS_A}}}t") if t.text and t.text.strip()), 120)
                        plot_area = c_root.find(f".//{{{NS_C}}}chart/{{{NS_C}}}plotArea")
                        if plot_area is not None:
                            for child in plot_area:
                                tag = local_tag(child.tag)
                                if tag in CHART_PLOT_TAGS:
                                    if tag not in chart_types:
                                        chart_types.append(tag)
                                    for ser in child.findall(f"{{{NS_C}}}ser"):
                                        series_count += 1
                                        tx = ser.find(f"{{{NS_C}}}tx")
                                        if tx is not None:
                                            vs = [v.text.strip() for v in tx.iter(f"{{{NS_C}}}v") if v.text and v.text.strip()]
                                            if vs:
                                                series_names.append(compact_text(vs[0], 60))
                    except Exception:
                        pass

                chart_rels_part = rels_path_for(chart_part) if chart_part else ""
                embedded_wbs, style_parts, color_parts, other_parts = [], [], [], []
                if chart_part:
                    for cr in read_rels_map(zf, chart_part).values():
                        if cr.get("target_mode", "").lower() == "external":
                            continue
                        rp, rtype = cr.get("resolved", ""), cr.get("type", "").lower()
                        if not rp:
                            continue
                        low_rp = rp.lower()
                        if low_rp.endswith((".xlsx", ".xlsm", ".xls")) or "package" in rtype or "oleobject" in rtype:
                            if rp in names:
                                blob = zf.read(rp)
                                chk = check_embedded_xlsx(blob) if low_rp.endswith((".xlsx", ".xlsm")) else {"xlsx_readable": True, "sheet_count": 0}
                                embedded_wbs.append({"part": rp, "size_bytes": len(blob), **chk})
                            else:
                                embedded_wbs.append({"part": rp, "size_bytes": 0, "xlsx_readable": False, "error": "missing_in_zip"})
                        elif "chartstyle" in rtype or re.search(r"/style\d*\.xml$", low_rp):
                            style_parts.append(rp)
                        elif "chartcolorstyle" in rtype or re.search(r"/colors\d*\.xml$", low_rp):
                            color_parts.append(rp)
                        else:
                            other_parts.append(rp)

                charts.append({
                    "source_slide_index": s_idx, "chart_index_on_slide": chart_on_slide, "slide_part": sp,
                    "shape_id": shape_id, "shape_name": shape_name, "r_id": rid, "chart_part": chart_part,
                    "chart_rels_part": chart_rels_part if (chart_rels_part and chart_rels_part in names) else None,
                    "chart_title": chart_title, "chart_types": chart_types, "series_count": series_count,
                    "series_names": series_names[:10], "bbox": box_in, "box_in": box_in, "aspect_ratio": ar,
                    "embedded_workbooks": embedded_wbs, "style_parts": style_parts, "color_parts": color_parts,
                    "other_related_parts": other_parts,
                })
                chart_on_slide += 1
    return charts


def verify_pptx_zip_xml(pptx_path: Path) -> dict[str, Any]:
    xml_errors, broken_rels, bad_zip = [], [], None
    try:
        with zipfile.ZipFile(pptx_path, "r") as zf:
            bad_zip = zf.testzip()
            names = set(zf.namelist())
            for req in ("[Content_Types].xml", "ppt/presentation.xml"):
                if req not in names:
                    xml_errors.append(f"Missing required OOXML part: {req}")
            for name in sorted(names):
                if name.endswith((".xml", ".rels")):
                    try:
                        root = ET.fromstring(zf.read(name))
                    except Exception as exc:
                        xml_errors.append(f"{name}: {exc}")
                        continue
                    if name.endswith(".rels"):
                        bd = posixpath.dirname(name)
                        pd = posixpath.dirname(bd) if bd.endswith("_rels") else bd
                        for rel in root:
                            if local_tag(rel.tag) != "Relationship" or rel.attrib.get("TargetMode", "").lower() == "external":
                                continue
                            tgt = rel.attrib.get("Target", "")
                            if not tgt:
                                continue
                            resolved = posixpath.normpath(tgt).lstrip("/") if tgt.startswith("/") else posixpath.normpath(posixpath.join(pd, tgt)).lstrip("/")
                            if resolved not in names:
                                broken_rels.append(f"{name} -> {tgt} ({resolved})")
    except Exception as exc:
        return {"ok": False, "bad_zip_member": None, "xml_errors": [str(exc)], "broken_rels": []}
    return {"ok": (bad_zip is None) and not xml_errors and not broken_rels, "bad_zip_member": bad_zip, "xml_errors": xml_errors[:20], "broken_rels": broken_rels[:20]}


# ---------------- Color, Theme, WCAG Contrast & Decorative Zone Helpers ----------------

def hex_to_rgb_tuple(hex_str: str | None) -> tuple[int, int, int] | None:
    if not hex_str or not isinstance(hex_str, str):
        return None
    s = hex_str.strip().lstrip("#")
    if len(s) != 6:
        return None
    try:
        return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
    except ValueError:
        return None


def rgb_to_hex(rgb: tuple[int, int, int]) -> str:
    return f"#{rgb[0]:02X}{rgb[1]:02X}{rgb[2]:02X}"


def relative_luminance(rgb: tuple[int, int, int]) -> float:
    def _lin(ch: int) -> float:
        c = max(0.0, min(1.0, ch / 255.0))
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    return 0.2126 * _lin(rgb[0]) + 0.7152 * _lin(rgb[1]) + 0.0722 * _lin(rgb[2])


def wcag_contrast_ratio(rgb1: tuple[int, int, int], rgb2: tuple[int, int, int]) -> float:
    l1, l2 = relative_luminance(rgb1), relative_luminance(rgb2)
    return round((max(l1, l2) + 0.05) / (min(l1, l2) + 0.05), 2)


def classify_bg_polarity(rgb: tuple[int, int, int]) -> str:
    return "dark" if relative_luminance(rgb) < 0.30 else "light"


def _apply_color_mods(rgb: tuple[int, int, int], clr_el: Any) -> tuple[int, int, int]:
    r, g, b = float(rgb[0]), float(rgb[1]), float(rgb[2])
    for child in clr_el:
        tag, raw = local_tag(child.tag), child.attrib.get("val")
        if raw is None:
            continue
        try:
            frac = float(raw) / 100000.0
        except ValueError:
            continue
        if tag == "tint":
            r, g, b = r + (255.0 - r) * (1.0 - frac), g + (255.0 - g) * (1.0 - frac), b + (255.0 - b) * (1.0 - frac)
        elif tag in ("shade", "lumMod"):
            r, g, b = r * frac, g * frac, b * frac
        elif tag == "lumOff":
            off = 255.0 * frac
            r, g, b = r + off, g + off, b + off
    return (max(0, min(255, int(round(r)))), max(0, min(255, int(round(g)))), max(0, min(255, int(round(b)))))


def extract_theme_color_map(prs: Any) -> dict[str, tuple[int, int, int]]:
    colors: dict[str, tuple[int, int, int]] = {"lt1": (255, 255, 255), "dk1": (0, 0, 0), "lt2": (238, 236, 225), "dk2": (31, 73, 125), "accent1": (31, 78, 121)}
    try:
        master = prs.slide_masters[0]
        for rel in master.part.rels.values():
            if "theme" in rel.reltype:
                scheme = ET.fromstring(rel.target_part.blob).find(f".//{{{NS_A}}}clrScheme")
                if scheme is not None:
                    for ch in scheme:
                        srgb, sysc = ch.find(f"{{{NS_A}}}srgbClr"), ch.find(f"{{{NS_A}}}sysClr")
                        rgb = hex_to_rgb_tuple(srgb.attrib.get("val") if srgb is not None else (sysc.attrib.get("lastClr") if sysc is not None else None))
                        if rgb:
                            colors[local_tag(ch.tag)] = rgb
                break
        cm = master._element.find(f"{{{NS_P}}}clrMap")
        cmap = dict(DEFAULT_CLRMAP)
        if cm is not None:
            cmap.update(cm.attrib)
        for alias, target in cmap.items():
            if target in colors:
                colors[alias] = colors[target]
    except Exception:
        pass
    return colors


def _resolve_color_child(parent_el: Any, theme_colors: dict[str, tuple[int, int, int]], clr_map: dict[str, str]) -> tuple[int, int, int] | None:
    if parent_el is None:
        return None
    for ch in parent_el:
        tag = local_tag(ch.tag)
        if tag == "srgbClr":
            rgb = hex_to_rgb_tuple(ch.attrib.get("val"))
            if rgb:
                return _apply_color_mods(rgb, ch)
        elif tag == "sysClr":
            rgb = hex_to_rgb_tuple(ch.attrib.get("lastClr"))
            if rgb:
                return _apply_color_mods(rgb, ch)
        elif tag == "schemeClr":
            val = ch.attrib.get("val", "")
            rgb = theme_colors.get(clr_map.get(val, val)) or theme_colors.get(val)
            if rgb:
                return _apply_color_mods(rgb, ch)
    return None


def resolve_ooxml_fill_rgb(fill_parent_el: Any, theme_colors: dict[str, tuple[int, int, int]], clr_map: dict[str, str] | None = None) -> tuple[int, int, int] | None:
    if fill_parent_el is None:
        return None
    cm = clr_map or DEFAULT_CLRMAP
    sf = fill_parent_el.find(f"{{{NS_A}}}solidFill")
    if sf is not None:
        return _resolve_color_child(sf, theme_colors, cm)
    gf = fill_parent_el.find(f"{{{NS_A}}}gradFill")
    if gf is not None:
        stops = [rgb for gs in gf.findall(f".//{{{NS_A}}}gs") if (rgb := _resolve_color_child(gs, theme_colors, cm))]
        if stops:
            return tuple(int(round(sum(s[i] for s in stops) / len(stops))) for i in range(3))  # type: ignore[return-value]
    return None


def _read_element_clrmap(el: Any, base_map: dict[str, str]) -> dict[str, str]:
    cm = dict(base_map)
    if el is None:
        return cm
    for node in (el.find(f"{{{NS_P}}}clrMapOvr/{{{NS_A}}}overrideClrMapping"), el.find(f"{{{NS_P}}}clrMap")):
        if node is not None:
            cm.update(node.attrib)
    return cm


def _bg_from_csld(root_el: Any, theme_colors: dict[str, tuple[int, int, int]], clr_map: dict[str, str]) -> tuple[int, int, int] | None:
    bg = root_el.find(f"{{{NS_P}}}cSld/{{{NS_P}}}bg") if root_el is not None else None
    if bg is None:
        return None
    rgb = resolve_ooxml_fill_rgb(bg.find(f"{{{NS_P}}}bgPr"), theme_colors, clr_map)
    return rgb or _resolve_color_child(bg.find(f"{{{NS_P}}}bgRef"), theme_colors, clr_map)


def resolve_slide_or_layout_bg_rgb(obj: Any, theme_colors: dict[str, tuple[int, int, int]]) -> tuple[int, int, int]:
    if hasattr(obj, "slide_layout"):
        chain = [obj._element, obj.slide_layout._element, obj.slide_layout.slide_master._element]
    elif hasattr(obj, "slide_master"):
        chain = [obj._element, obj.slide_master._element]
    else:
        chain = [getattr(obj, "_element", None)]
    clr_map = dict(DEFAULT_CLRMAP)
    for el in reversed(chain):
        clr_map = _read_element_clrmap(el, clr_map)
    for el in chain:
        rgb = _bg_from_csld(el, theme_colors, clr_map)
        if rgb:
            return rgb
    return theme_colors.get(clr_map.get("bg1", "lt1"), (255, 255, 255))


def resolve_default_text_rgb(obj: Any, theme_colors: dict[str, tuple[int, int, int]]) -> tuple[int, int, int]:
    clr_map = dict(DEFAULT_CLRMAP)
    chain = (
        [obj.slide_layout.slide_master._element, obj.slide_layout._element, obj._element]
        if hasattr(obj, "slide_layout")
        else ([obj.slide_master._element, obj._element] if hasattr(obj, "slide_master") else [])
    )
    for el in chain:
        clr_map = _read_element_clrmap(el, clr_map)
    return theme_colors.get(clr_map.get("tx1", "dk1"), (0, 0, 0))


def detect_decorative_zones(layout: Any, slide_w_in: float, slide_h_in: float) -> tuple[list[dict[str, Any]], list[float]]:
    slide_area = max(0.1, slide_w_in * slide_h_in)
    zones, seen = [], set()
    for src_name, cont in (("master", layout.slide_master), ("layout", layout)):
        for sh in cont.shapes:
            if sh.is_placeholder:
                continue
            l, t, w, h = emu_to_in(sh.left), emu_to_in(sh.top), emu_to_in(sh.width), emu_to_in(sh.height)
            if w < 0.08 or h < 0.08 or (w * h) >= slide_area * 0.70:
                continue
            sp_pr = sh._element.find(f"{{{NS_P}}}spPr")
            if sp_pr is not None and sp_pr.find(f"{{{NS_A}}}noFill") is not None:
                if sp_pr.find(f"{{{NS_A}}}ln/{{{NS_A}}}solidFill") is None and not (sh.has_text_frame and sh.text_frame.text.strip()):
                    continue
            if (l, t, w, h) not in seen:
                seen.add((l, t, w, h))
                zones.append({"source": src_name, "name": sh.name, "box_in": [l, t, w, h]})
    sl, st, sr, sb = 0.55, 1.35, slide_w_in - 0.55, slide_h_in - 0.50
    for z in zones:
        zl, zt, zw, zh = z["box_in"]
        zr, zb = zl + zw, zt + zh
        if zl <= 0.25 and zw < slide_w_in * 0.22 and zh >= slide_h_in * 0.35:
            sl = max(sl, zr + 0.20)
        elif zr >= slide_w_in - 0.25 and zw < slide_w_in * 0.22 and zh >= slide_h_in * 0.35:
            sr = min(sr, zl - 0.20)
        elif zt <= 0.25 and zh < slide_h_in * 0.22 and zw >= slide_w_in * 0.45:
            st = max(st, zb + 0.16)
        elif zb >= slide_h_in - 0.25 and zh < slide_h_in * 0.18 and zw >= slide_w_in * 0.45:
            sb = min(sb, zt - 0.16)
    return zones, [round(sl, 3), round(st, 3), round(max(2.0, sr - sl), 3), round(max(1.5, sb - st), 3)]


def tokenize_mixed_text(text: str) -> list[str]:
    if not text:
        return []
    low = text.lower()
    latin = re.findall(r"[a-z0-9]+(?:[._-][a-z0-9]+)*", low)
    cjk = re.findall(r"[\u4e00-\u9fff]", low)
    return latin + ([cjk[i] + cjk[i + 1] for i in range(len(cjk) - 1)] if len(cjk) >= 2 else cjk)


def compute_text_overlap(notes_text: str, body_text: str) -> dict[str, float]:
    n_set, b_set = set(tokenize_mixed_text(notes_text)), set(tokenize_mixed_text(body_text))
    if not n_set or not b_set:
        return {"jaccard": 0.0, "notes_in_body": 0.0, "body_in_notes": 0.0, "notes_tokens": len(n_set), "body_tokens": len(b_set)}
    inter, union = len(n_set & b_set), len(n_set | b_set)
    return {
        "jaccard": round(inter / union, 3) if union else 0.0,
        "notes_in_body": round(inter / len(n_set), 3),
        "body_in_notes": round(inter / len(b_set), 3),
        "notes_tokens": len(n_set),
        "body_tokens": len(b_set),
    }
