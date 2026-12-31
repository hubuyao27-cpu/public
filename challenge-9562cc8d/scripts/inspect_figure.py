#!/usr/bin/env python3
"""Non-blocking advisory visual, physical-size/pHYs, SVG/PDF bounds, spurious-significance, leakage, and accessibility auditor."""

from __future__ import annotations

import sys
sys.dont_write_bytecode = True

import argparse, json, math, re, struct, unicodedata, xml.etree.ElementTree as ET, zlib
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image

SCRIPT_DIR = Path(__file__).resolve().parent
RULES_PATH = SCRIPT_DIR.parent / "resources" / "viz_rules.json"

DEUT_M = np.array([[0.625, 0.375, 0.0], [0.700, 0.300, 0.0], [0.0, 0.300, 0.700]])
PROT_M = np.array([[0.567, 0.433, 0.0], [0.558, 0.442, 0.0], [0.0, 0.242, 0.758]])
STAR_EXACT_RE = re.compile(r"^\*{1,4}$")
STAR_EMBED_RE = re.compile(r"(?:^|[\s(\[,])(\*{2,4})(?:$|[\s)\],;:])|(?:\s|^)(\*)(?=\s*[pP]\s*[<≤=])")
PVAL_CLAIM_RE = re.compile(r"\b[pP]\s*(?:<=|[<≤=])\s*(?:0?\.\d+|\d+(?:\.\d+)?e-?\d+|10\^?-?\d+)")
INFERENTIAL_P_KEYS = {"p_value", "pvalue", "pearson_p", "spearman_p", "cmh_p", "p_adj", "adjusted_p", "posthoc_p"}
TRANSLATE_RE = re.compile(r"translate\(\s*([-\d.]+)(?:[\s,]+([-\d.]+))?\s*\)")


def load_rules() -> Dict[str, Any]:
    return json.loads(RULES_PATH.read_text(encoding="utf-8")) if RULES_PATH.exists() else {"journal_presets": {}, "palettes": {"forbidden_cmaps": ["jet", "rainbow", "hsv"]}}


def visual_width(text: str) -> float:
    return sum(1.85 if unicodedata.east_asian_width(ch) in ("W", "F") else 1.0 for ch in str(text))


def hex_to_rgb01(hx: str) -> Optional[np.ndarray]:
    s = hx.strip().lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    if len(s) != 6 or not re.fullmatch(r"[0-9a-fA-F]{6}", s):
        return None
    return np.array([int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)], dtype=float) / 255.0


def read_png_phys_chunk(image_path: Path) -> Dict[str, Any]:
    info: Dict[str, Any] = {"phys_chunk_present": False, "phys_unit_specifier": None, "phys_dpi_x": None, "phys_dpi_y": None}
    try:
        raw = image_path.read_bytes()
        if len(raw) < 24 or raw[:8] != b"\x89PNG\r\n\x1a\n":
            return info
        pos = 8
        while pos + 12 <= len(raw):
            length = struct.unpack(">I", raw[pos : pos + 4])[0]
            ctype, cdata = raw[pos + 4 : pos + 8], raw[pos + 8 : pos + 8 + length]
            pos += 12 + length
            if ctype == b"pHYs" and len(cdata) == 9:
                px, py, unit = struct.unpack(">IIB", cdata)
                info.update({"phys_chunk_present": True, "phys_unit_specifier": int(unit)})
                if unit == 1 and px > 0 and py > 0:
                    info.update({"phys_dpi_x": round(px * 0.0254, 2), "phys_dpi_y": round(py * 0.0254, 2)})
                break
            if ctype == b"IEND":
                break
    except Exception:
        pass
    return info


def audit_palette_accessibility(hex_colors: List[str], redundant_encoding: str = "none", colormap: Optional[str] = None, rules: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    findings: List[Dict[str, str]] = []
    forbidden = set((rules or {}).get("palettes", {}).get("forbidden_cmaps", ["jet", "rainbow", "hsv"]))
    if colormap and colormap.lower() in forbidden:
        findings.append({"severity": "error", "code": "forbidden_rainbow_colormap", "message": f"Colormap '{colormap}' fails grayscale and colorblind accessibility.", "fix": "Switch to 'cividis'/'viridis' or 'PuOr'/'RdBu_r'."})

    valid = [(hx, c) for hx, c in ((hx, hex_to_rgb01(hx)) for hx in hex_colors) if c is not None]
    min_deut = min_prot = min_gray = None
    if len(valid) >= 2:
        deut, prot, gray = [], [], []
        lum = lambda c: float(0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2])
        for i in range(len(valid)):
            for j in range(i + 1, len(valid)):
                c1, c2 = valid[i][1], valid[j][1]
                deut.append((float(np.linalg.norm(DEUT_M @ c1 - DEUT_M @ c2)), valid[i][0], valid[j][0]))
                prot.append((float(np.linalg.norm(PROT_M @ c1 - PROT_M @ c2)), valid[i][0], valid[j][0]))
                gray.append((abs(lum(c1) - lum(c2)), valid[i][0], valid[j][0]))
        min_deut, min_prot, min_gray = min(deut), min(prot), min(gray)
        has_red = str(redundant_encoding).lower() not in {"", "none", "color_only"}
        if min_deut[0] < 0.11 or min_prot[0] < 0.11:
            findings.append({"severity": "warning" if has_red else "error", "code": "colorblind_pair_too_close", "message": f"Close CVD pair: deut={min_deut[0]:.3f} ({min_deut[1]} vs {min_deut[2]}), prot={min_prot[0]:.3f}.", "fix": "Use Okabe-Ito + filled/hollow markers and distinct linestyles."})
        if min_gray[0] < 0.06 and not has_red:
            findings.append({"severity": "warning", "code": "grayscale_luminance_overlap", "message": f"Close grayscale luminance ({min_gray[1]} vs {min_gray[2]}, dY={min_gray[0]:.3f}) without redundant encoding.", "fix": "Add distinct markers/linestyles or direct labels."})

    return {
        "colors_checked": [hx for hx, _ in valid], "redundant_encoding": redundant_encoding,
        "min_deuteranopia_distance": round(min_deut[0], 4) if min_deut else None,
        "min_protanopia_distance": round(min_prot[0], 4) if min_prot else None,
        "min_grayscale_luminance_delta": round(min_gray[0], 4) if min_gray else None,
        "findings": findings,
    }


def inspect_png_visual(image_path: Path, preset_spec: Optional[Dict[str, Any]], target_width_mm: Optional[float] = None, target_height_mm: Optional[float] = None) -> Tuple[Dict[str, Any], List[Dict[str, str]]]:
    findings: List[Dict[str, str]] = []
    phys = read_png_phys_chunk(image_path)
    with Image.open(image_path) as im:
        rgb = im.convert("RGB")
        w_px, h_px = rgb.size
        di = im.info.get("dpi")
        dpi_x = phys["phys_dpi_x"] or (float(di[0]) if di and len(di) >= 1 else None)
        dpi_y = phys["phys_dpi_y"] or (float(di[1]) if di and len(di) >= 2 else dpi_x)
        arr = np.asarray(rgb, dtype=np.float32)

    bg = np.median(np.array([arr[0, 0], arr[0, -1], arr[-1, 0], arr[-1, -1]]), axis=0)
    ink_mask = np.max(np.abs(arr - bg[None, None, :]), axis=2) > 18.0
    ink_ratio, ws_ratio = float(np.mean(ink_mask)), 1.0 - float(np.mean(ink_mask))
    edge_hits = {"top": float(np.mean(ink_mask[:2, :])), "bottom": float(np.mean(ink_mask[-2:, :])), "left": float(np.mean(ink_mask[:, :2])), "right": float(np.mean(ink_mask[:, -2:]))}
    clipped = [e for e, r in edge_hits.items() if r > 0.002]
    if clipped:
        findings.append({"severity": "warning", "code": "possible_edge_clipping", "message": f"Non-background pixels touch outer 2px border on edges: {clipped}.", "fix": "Enable constrained_layout=True, wrap titles/labels, or increase pad_inches."})
    if ink_ratio < 0.01:
        findings.append({"severity": "error", "code": "nearly_blank_canvas", "message": f"Ink ratio is {ink_ratio:.4f}; plot may be empty.", "fix": "Verify cleaned rows and plotting calls."})
    elif ws_ratio < 0.30:
        findings.append({"severity": "warning", "code": "overcrowded_canvas", "message": f"Low whitespace ratio ({ws_ratio:.2f}).", "fix": "Use horizontal layout, wrap labels, or enlarge canvas."})
    if not phys["phys_chunk_present"]:
        findings.append({"severity": "warning", "code": "missing_png_phys_dpi_chunk", "message": "PNG lacks a pHYs physical-resolution chunk.", "fix": "Export with savefig(..., dpi=300)."})

    dx = dpi_x if (dpi_x and dpi_x > 10) else None
    dy = dpi_y if (dpi_y and dpi_y > 10) else dx
    if dx is not None and dx < 295.0:
        findings.append({"severity": "warning", "code": "low_dpi_metadata", "message": f"PNG pHYs/DPI is {dx:.1f} (< 300 DPI).", "fix": "Export at dpi=300 via viz_kit.save_publication_figure."})

    w_mm = round((w_px / dx) * 25.4, 2) if dx else None
    h_mm = round((h_px / dy) * 25.4, 2) if dy else None
    if target_width_mm is not None and w_mm is not None and abs(w_mm - float(target_width_mm)) > max(5.0, 0.12 * float(target_width_mm)):
        findings.append({"severity": "warning", "code": "physical_width_mismatch", "message": f"PNG width {w_mm:.1f} mm differs from target {float(target_width_mm):.1f} mm.", "fix": "Use viz_kit.figsize_from_mm(..., ...) with exact_canvas=True."})
    if target_height_mm is not None and h_mm is not None and abs(h_mm - float(target_height_mm)) > max(5.0, 0.15 * float(target_height_mm)):
        findings.append({"severity": "warning", "code": "physical_height_mismatch", "message": f"PNG height {h_mm:.1f} mm differs from target {float(target_height_mm):.1f} mm.", "fix": "Use viz_kit.figsize_from_mm(..., ...) with exact_canvas=True."})
    if preset_spec and w_px < preset_spec["width_in"] * preset_spec.get("dpi", 300) * 0.72:
        findings.append({"severity": "warning", "code": "pixel_width_below_journal_target", "message": f"Width {w_px}px is below preset '{preset_spec.get('label','')}' target.", "fix": f"Set width ~{preset_spec['width_in']} in at 300 DPI."})

    return {
        "width_px": w_px, "height_px": h_px, "aspect_ratio": round(w_px / max(1, h_px), 3),
        "phys_chunk_present": phys["phys_chunk_present"], "dpi_metadata": round(dx, 1) if dx else None,
        "width_mm": w_mm, "height_mm": h_mm, "ink_ratio": round(ink_ratio, 4), "whitespace_ratio": round(ws_ratio, 4),
        "edge_ink_ratios": {k: round(v, 5) for k, v in edge_hits.items()},
    }, findings


def _parse_style(style_str: str) -> Dict[str, str]:
    return {k.strip().lower(): v.strip() for part in style_str.split(";") if ":" in part for k, v in [part.split(":", 1)]}


def _accum_translate(el: ET.Element, parent_map: Dict[ET.Element, ET.Element]) -> Tuple[float, float]:
    tx, ty = 0.0, 0.0
    cur: Optional[ET.Element] = el
    while cur is not None:
        tr = cur.attrib.get("transform", "")
        for m in TRANSLATE_RE.finditer(tr):
            tx += float(m.group(1))
            ty += float(m.group(2) or 0.0)
        cur = parent_map.get(cur)
    return tx, ty


def inspect_vector_file(vector_path: Path) -> Tuple[Dict[str, Any], List[Dict[str, str]], List[str]]:
    findings, texts = [], []
    ext = vector_path.suffix.lower()
    info: Dict[str, Any] = {"path": str(vector_path), "format": ext.lstrip("."), "size_bytes": vector_path.stat().st_size}

    if ext == ".pdf":
        raw = vector_path.read_bytes()
        has_t3 = b"/Subtype /Type3" in raw or b"/Subtype/Type3" in raw
        has_tt = b"/Subtype /TrueType" in raw or b"/Subtype/TrueType" in raw or b"/FontFile2" in raw
        info.update({"has_type3_bitmap_font": has_t3, "has_embedded_truetype": has_tt})
        if has_t3:
            findings.append({"severity": "warning", "code": "pdf_type3_font_detected", "message": "PDF contains Type 3 bitmap fonts.", "fix": "Set plt.rcParams['pdf.fonttype'] = 42."})
        mb = re.search(rb"/MediaBox\s*\[\s*([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s*\]", raw)
        oob_pdf = 0
        if mb:
            x0, y0, x1, y1 = [float(g) for g in mb.groups()]
            info.update({"width_mm": round((x1 - x0) * 25.4 / 72.0, 2), "height_mm": round((y1 - y0) * 25.4 / 72.0, 2)})
            for s in re.findall(rb"stream\r?\n(.*?)\r?\nendstream", raw, re.S):
                try:
                    dec = zlib.decompress(s).decode("latin1", errors="ignore")
                except Exception:
                    continue
                if "BT" not in dec:
                    continue
                for m_cm in re.finditer(r"([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s+cm\s+BT", dec):
                    tx, ty = float(m_cm.group(5)), float(m_cm.group(6))
                    if tx < x0 - 4.0 or tx > x1 + 4.0 or ty < y0 - 4.0 or ty > y1 + 4.0:
                        oob_pdf += 1
                for m_tj in re.finditer(r"\[([^\]]{1,600})\]\s*TJ|\(([^)]{1,200})\)\s*Tj", dec):
                    seg = m_tj.group(1) if m_tj.group(1) is not None else f"({m_tj.group(2)})"
                    ch = "".join(re.findall(r"\(([^)]*)\)", seg)).replace("\x00", "").strip()
                    if ch:
                        texts.append(ch)
        info["pdf_text_out_of_bounds_count"] = oob_pdf
        if oob_pdf > 0:
            findings.append({"severity": "warning", "code": "pdf_text_out_of_bounds", "message": f"{oob_pdf} PDF text block(s) outside MediaBox.", "fix": "Use constrained_layout=True or wrap long labels."})

    elif ext == ".svg":
        txt = vector_path.read_text(encoding="utf-8", errors="replace")
        has_tofu = "\ufffd" in txt
        info.update({"has_replacement_char": has_tofu, "has_viewBox": "viewBox" in txt})
        if has_tofu:
            findings.append({"severity": "error", "code": "svg_missing_glyph_replacement", "message": "SVG contains U+FFFD missing glyph.", "fix": "Use installed CJK/Unicode font or ASCII fallback."})
        try:
            root = ET.fromstring(txt)
            parent_map = {c: p for p in root.iter() for c in p}
            vb = [float(p) for p in root.attrib.get("viewBox", "").replace(",", " ").split()]
            vbx, vby, vbw, vbh = (vb[0], vb[1], vb[2], vb[3]) if len(vb) == 4 else (0.0, 0.0, 0.0, 0.0)
            if vbw > 0 and vbh > 0:
                info.update({"width_mm": round(vbw * 25.4 / 72.0, 2), "height_mm": round(vbh * 25.4 / 72.0, 2)})
            oob, tcount = [], 0
            for el in root.iter():
                if not el.tag.endswith("text"):
                    continue
                tspans = [c for c in el if c.tag.endswith("tspan")]
                if tspans:
                    t_val = "".join((c.text or "").replace("\xa0", " ").strip("\r\n ") or (" " if "\xa0" in (c.text or "") else "") for c in tspans).strip()
                else:
                    t_val = "".join(el.itertext()).replace("\xa0", " ").strip()
                if not t_val:
                    continue
                tcount += 1
                texts.append(t_val)
                if vbw <= 0 or vbh <= 0:
                    continue
                tx, ty = _accum_translate(el, parent_map)
                x = tx + (float(el.attrib["x"]) if "x" in el.attrib else 0.0)
                y = ty + (float(el.attrib["y"]) if "y" in el.attrib else 0.0)
                st = _parse_style(el.attrib.get("style", ""))
                if not st and tspans:
                    st = _parse_style(tspans[0].attrib.get("style", ""))
                fm = re.search(r"([\d.]+)", st.get("font-size", "8"))
                fsize = float(fm.group(1)) if fm else 8.0
                anchor = st.get("text-anchor", "start")
                rm = re.search(r"rotate\(\s*([-\d.]+)", el.attrib.get("transform", ""))
                rot = abs(float(rm.group(1))) % 180.0 if rm else 0.0

                if tspans:
                    xs_ts = [float(c.attrib["x"]) for c in tspans if "x" in c.attrib]
                    est_span = (max(xs_ts) - min(xs_ts) + fsize * 0.6) if xs_ts else fsize * 0.50 * visual_width(t_val)
                else:
                    est_span = fsize * 0.50 * visual_width(t_val)

                if 60.0 <= rot <= 120.0:
                    x0, x1 = x - fsize * 0.9, x + fsize * 0.4
                    y0, y1 = (y - est_span / 2.0, y + est_span / 2.0) if anchor == "middle" else (y - est_span, y + est_span)
                else:
                    if anchor == "middle":
                        x0, x1 = x - est_span / 2.0, x + est_span / 2.0
                    elif anchor == "end":
                        x0, x1 = x - est_span, x
                    else:
                        x0, x1 = x, x + est_span
                    y0, y1 = y - fsize * 0.95, y + fsize * 0.35

                if x0 < vbx - 3.0 or x1 > vbx + vbw + 3.0 or y0 < vby - 3.0 or y1 > vby + vbh + 3.0:
                    if len(oob) < 8:
                        oob.append({"text": t_val[:40], "x": round(x, 1), "y": round(y, 1)})
            info.update({"svg_text_count": tcount, "svg_text_out_of_bounds_count": len(oob)})
            if oob:
                info["svg_text_out_of_bounds_samples"] = oob
                findings.append({"severity": "warning", "code": "svg_text_out_of_bounds", "message": f"{len(oob)} SVG <text> element(s) extend beyond viewBox: {[i['text'] for i in oob[:3]]}.", "fix": "Wrap long titles/labels, use horizontal layout, or adjust margins."})
        except Exception as exc:
            info["svg_parse_warning"] = str(exc)

    return info, findings, texts


def _collect_pvals(obj: Any, out: List[float]) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            kl = str(k).lower()
            if kl == "shapiro_p":
                continue
            if kl in INFERENTIAL_P_KEYS and isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v)) and 0.0 <= float(v) <= 1.0:
                out.append(float(v))
            else:
                _collect_pvals(v, out)
    elif isinstance(obj, list):
        for item in obj:
            _collect_pvals(item, out)


def audit_significance_claims(rendered_texts: List[str], manifest: Optional[Dict[str, Any]]) -> Tuple[Dict[str, Any], List[Dict[str, str]]]:
    findings, stars, pclaims = [], [], []
    for raw_t in rendered_texts:
        t = str(raw_t).strip()
        if not t:
            continue
        if STAR_EXACT_RE.match(t):
            stars.append(t)
        elif STAR_EMBED_RE.search(t):
            stars.append(t[:50])
        if PVAL_CLAIM_RE.search(t):
            pclaims.append(t[:60])

    cap = str((manifest or {}).get("caption") or "")
    if cap and PVAL_CLAIM_RE.search(cap):
        pclaims.append(f"caption:{PVAL_CLAIM_RE.search(cap).group(0)}")

    pvals: List[float] = []
    if manifest:
        _collect_pvals(manifest.get("plotted_statistics", {}), pvals)

    if (stars or pclaims) and not pvals:
        findings.append({"severity": "error", "code": "fabricated_or_unbacked_significance", "message": f"Significance markers/claims found (stars={stars[:4]}, p_claims={pclaims[:4]}) with NO computed inferential p-value in manifest.plotted_statistics!", "fix": "Remove unbacked stars/p-values or record the computed test p_value in manifest.plotted_statistics."})
    elif stars and pvals:
        min_p = min(pvals)
        max_s = max((len(re.search(r"\*+", s).group(0)) for s in stars if re.search(r"\*+", s)), default=0)
        if min_p >= 0.05:
            findings.append({"severity": "error", "code": "significance_star_contradicts_pvalue", "message": f"Stars ({stars[:3]}) rendered while min computed p={min_p:.4g} (>=0.05).", "fix": "Remove stars when p >= 0.05."})
        elif (max_s >= 3 and min_p >= 0.001) or (max_s == 2 and min_p >= 0.01):
            findings.append({"severity": "warning", "code": "significance_star_threshold_mismatch", "message": f"{max_s}-star annotation exceeds threshold for min p={min_p:.4g}.", "fix": "Match star tier to computed p-value."})

    return {"rendered_star_annotations": stars[:10], "rendered_pvalue_claims": pclaims[:10], "manifest_inferential_pvalues_count": len(pvals), "manifest_min_pvalue": min(pvals) if pvals else None}, findings


def audit_element_provenance(rendered_texts: List[str], manifest: Optional[Dict[str, Any]]) -> Tuple[Dict[str, Any], List[Dict[str, str]]]:
    findings: List[Dict[str, str]] = []
    if not rendered_texts or not manifest:
        return {"checked": False}, findings
    corpus = " ".join(rendered_texts).lower()
    expected = [str(ax.get(k) or "").strip() for ax in manifest.get("axes", []) for k in ("x_label", "y_label") if str(ax.get(k) or "").strip().lower() not in {"", "categorical", "stratum", "group", "category"}]
    matched, missing = [], []
    for lbl in expected:
        core = re.split(r"[\(（]", lbl)[0].strip().lower()
        if lbl.lower() in corpus or (len(core) >= 3 and core in corpus):
            matched.append(lbl)
        else:
            missing.append(lbl)
    if expected and not matched:
        findings.append({"severity": "warning", "code": "vector_label_provenance_gap", "message": f"None of manifest axis labels ({missing[:4]}) matched rendered vector text.", "fix": "Align plotted axis titles with manifest.axes."})
    return {"checked": True, "expected_labels": expected, "matched_labels": matched, "missing_labels": missing}, findings


def _collect_group_mins(obj: Any, mins: List[float]) -> None:
    if isinstance(obj, dict):
        if "min" in obj and "n" in obj and isinstance(obj["min"], (int, float)):
            mins.append(float(obj["min"]))
        for v in obj.values():
            _collect_group_mins(v, mins)
    elif isinstance(obj, list):
        for item in obj:
            _collect_group_mins(item, mins)


def _find_stratified(obj: Any) -> Optional[Dict[str, Any]]:
    if isinstance(obj, dict):
        if "true_n_total" in obj and "source_rows_valid" in obj and "pooled_by_group" in obj:
            return obj
        for v in obj.values():
            r = _find_stratified(v)
            if r is not None:
                return r
    elif isinstance(obj, list):
        for item in obj:
            r = _find_stratified(item)
            if r is not None:
                return r
    return None


def inspect_manifest(manifest: Dict[str, Any]) -> List[Dict[str, str]]:
    findings: List[Dict[str, str]] = []
    if not manifest.get("source_files"):
        findings.append({"severity": "warning", "code": "missing_source_provenance", "message": "Manifest missing source_files.", "fix": "Record source files and SQL queries."})
    if not manifest.get("caption") or len(str(manifest.get("caption", "")).strip()) < 25:
        findings.append({"severity": "warning", "code": "missing_or_short_caption", "message": "Standalone caption missing or too brief.", "fix": "Provide standalone caption with variables, units, n, error bars, and test."})
    axes = manifest.get("axes", [])
    if not axes:
        findings.append({"severity": "warning", "code": "missing_axis_metadata", "message": "Manifest missing axes metadata.", "fix": "Record x/y labels, units, and scales."})
    for ax in axes:
        if not ax.get("x_label") or not ax.get("y_label"):
            findings.append({"severity": "warning", "code": "incomplete_axis_label", "message": f"Panel {ax.get('panel','?')} missing x_label or y_label.", "fix": "Include axis label and unit."})

    ss = manifest.get("sample_sizes", {})
    if ss and ss.get("true_n") is None and all(ss.get(k) is not None for k in ("total_raw", "total_plotted", "excluded")):
        if int(ss["total_plotted"]) + int(ss["excluded"]) != int(ss["total_raw"]):
            findings.append({"severity": "warning", "code": "sample_count_mismatch", "message": f"total_plotted ({ss['total_plotted']}) + excluded ({ss['excluded']}) != total_raw ({ss['total_raw']}).", "fix": "Reconcile raw, excluded, and plotted counts."})
    if not str(manifest.get("error_bar_definition") or "").strip():
        findings.append({"severity": "warning", "code": "unspecified_error_bar_definition", "message": "error_bar_definition unspecified.", "fix": "Specify '95% Wilson CI', '95% CI', 'SD', 'SEM', 'IQR', or 'none'."})
    if re.search(r"\b(NaN|Infinity|-Infinity)\b", json.dumps(manifest.get("plotted_statistics", {}), allow_nan=True)):
        findings.append({"severity": "error", "code": "non_finite_plotted_statistic", "message": "plotted_statistics contains NaN or Infinity.", "fix": "Clean invalid values before summarizing."})

    crs = manifest.get("cleaning_rules", [])
    for cr in (crs if isinstance(crs, list) else [crs]):
        if not isinstance(cr, dict):
            continue
        if cr.get("zero_filled") is True:
            findings.append({"severity": "error", "code": "lod_or_missing_zero_filled", "message": "zero_filled=True; never impute <LOD/missing as 0.", "fix": "Convert sentinels to NaN via audit_and_normalize_dataframe()."})
        if cr.get("negative_clipped_to_zero") is True:
            findings.append({"severity": "error", "code": "negative_clipped_to_zero_detected", "message": "Negative values were clipped to 0.", "fix": "Exclude illegal negatives as NaN; never clip to 0."})
        vcap, etot = cr.get("rows_valid_plottable"), cr.get("rows_excluded_total")
        if vcap is not None and ss and ss.get("true_n") is None and ss.get("total_plotted") is not None and int(ss["total_plotted"]) > int(vcap):
            findings.append({"severity": "error", "code": "excluded_rows_leaked_into_plot", "message": f"total_plotted ({ss['total_plotted']}) exceeds rows_valid_plottable ({vcap}); excluded rows leaked!", "fix": "Plot strictly from df_clean."})
        if etot is not None and ss and ss.get("excluded") is not None and int(ss["excluded"]) < int(etot):
            findings.append({"severity": "error", "code": "excluded_rows_unaccounted", "message": f"sample_sizes.excluded ({ss['excluded']}) < cleaning rows_excluded_total ({etot}).", "fix": "Reconcile all excluded <LOD, bad-unit, and negative rows."})
        if (cr.get("contract_applied") or {}).get("allow_negative") is False:
            gmins: List[float] = []
            _collect_group_mins(manifest.get("plotted_statistics", {}), gmins)
            if any(m < 0.0 for m in gmins):
                findings.append({"severity": "error", "code": "negative_value_leaked_despite_nonnegative_contract", "message": f"Plotted stats contain negative min ({min(gmins)}) despite allow_negative=False!", "fix": "Exclude negative measurements before plotting."})

    strat = _find_stratified(manifest.get("plotted_statistics", {}))
    if strat and ss and strat.get("true_n_total") != strat.get("source_rows_valid"):
        if ss.get("true_n") is None and ss.get("total_plotted") == strat.get("source_rows_valid"):
            findings.append({"severity": "warning", "code": "row_count_used_as_sample_size", "message": f"total_plotted equals row count ({strat['source_rows_valid']}) instead of true n={strat['true_n_total']}.", "fix": "Report true_n = SUM(denominator)."})
    return findings


def main() -> int:
    parser = argparse.ArgumentParser(description="Advisory visual, physical-size, vector-bounds, significance, leakage, and accessibility inspector.")
    parser.add_argument("--image", type=Path, required=True)
    parser.add_argument("--vector", type=Path, action="append", default=[])
    parser.add_argument("--manifest", type=Path, default=None)
    parser.add_argument("--preset", type=str, default=None)
    parser.add_argument("--target-width-mm", type=float, default=None)
    parser.add_argument("--target-height-mm", type=float, default=None)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    rules = load_rules()
    findings: List[Dict[str, str]] = []
    m_obj = json.loads(args.manifest.read_text(encoding="utf-8")) if (args.manifest and args.manifest.exists()) else None
    if m_obj:
        findings.extend(inspect_manifest(m_obj))

    preset = args.preset or (m_obj.get("journal_preset") if m_obj else None)
    pspec = rules.get("journal_presets", {}).get(preset) if preset else None
    tsize = m_obj.get("target_size_mm") if (m_obj and isinstance(m_obj.get("target_size_mm"), dict)) else {}
    tw = args.target_width_mm if args.target_width_mm is not None else tsize.get("width_mm")
    th = args.target_height_mm if args.target_height_mm is not None else tsize.get("height_mm")

    png_m: Dict[str, Any] = {}
    if args.image.exists():
        png_m, fp = inspect_png_visual(args.image, pspec, target_width_mm=tw, target_height_mm=th)
        findings.extend(fp)
    else:
        findings.append({"severity": "error", "code": "missing_png", "message": f"PNG not found: {args.image}", "fix": "Run plotting script to export >=300 DPI PNG."})

    vecs, svg_t, pdf_t = [], [], []
    for vp in args.vector:
        if vp.exists():
            vi, fv, vt = inspect_vector_file(vp)
            vecs.append(vi)
            findings.extend(fv)
            (svg_t if vp.suffix.lower() == ".svg" else pdf_t).extend(vt)
        else:
            findings.append({"severity": "warning", "code": "missing_vector_file", "message": f"Vector not found: {vp}", "fix": "Export PDF/SVG alongside PNG."})

    rtexts = svg_t if svg_t else pdf_t
    sig_a, fsig = audit_significance_claims(rtexts, m_obj)
    prov_a, fprov = audit_element_provenance(rtexts, m_obj)
    findings.extend(fsig)
    findings.extend(fprov)

    pal_a = None
    if m_obj:
        pal_a = audit_palette_accessibility(m_obj.get("palette", []), redundant_encoding=m_obj.get("redundant_encoding", "none"), colormap=m_obj.get("colormap"), rules=rules)
        findings.extend(pal_a.pop("findings", []))

    ne = sum(1 for f in findings if f["severity"] == "error")
    nw = sum(1 for f in findings if f["severity"] == "warning")
    status = "needs_attention" if ne > 0 else ("pass_with_warnings" if nw > 0 else "pass")
    report = {"image": str(args.image), "preset": preset, "status": status, "error_count": ne, "warning_count": nw, "png_metrics": png_m, "vector_checks": vecs, "significance_audit": sig_a, "element_provenance": prov_a, "palette_accessibility": pal_a, "findings": findings}
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"[inspect_figure] {args.image.name}: status={status} errors={ne} warnings={nw}")
    if png_m:
        print(f"[inspect_figure] size={png_m['width_px']}x{png_m['height_px']}px phys={png_m['width_mm']}x{png_m['height_mm']}mm dpi={png_m['dpi_metadata']} pHYs={png_m['phys_chunk_present']} ws={png_m['whitespace_ratio']:.2f} edge={png_m['edge_ink_ratios']}")
    if pal_a and pal_a.get("min_deuteranopia_distance") is not None:
        print(f"[inspect_figure] cvd_min_dist: deut={pal_a['min_deuteranopia_distance']:.3f} prot={pal_a['min_protanopia_distance']:.3f} gray_dY={pal_a['min_grayscale_luminance_delta']:.3f}")
    for f in findings[:8]:
        print(f"  - [{f['severity'].upper()}] {f['code']}: {f['message']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
