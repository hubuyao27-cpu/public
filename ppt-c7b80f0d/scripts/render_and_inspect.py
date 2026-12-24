#!/usr/bin/env python3
"""Export PPTX to PDF/PNG previews and run advisory visual, WCAG contrast, master-decor, stretch, placeholder & notes-repetition checks."""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

from pathlib import Path

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

import argparse
import io
import json
import math
import os
import shutil
import subprocess
import tempfile
from typing import Any

from PIL import Image, ImageDraw, ImageFont
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import PP_PLACEHOLDER

from _pptx_utils import (
    EMU_PER_INCH,
    FOOTER_PH_TYPES,
    PLACEHOLDER_TOKEN_RE,
    TITLE_PH_TYPES,
    box_contained_ratio,
    box_overlap_ratio,
    contrast_ratio,
    emu_to_in,
    extract_decor_shapes,
    extract_theme_info,
    hex_to_rgb,
    load_presentation_safe,
    notes_repetition_metrics,
    resolve_shape_fill_rgb,
    resolve_slide_bg_hex,
    visual_char_units,
)

NON_BULLET_PH_TYPES = TITLE_PH_TYPES | FOOTER_PH_TYPES | {PP_PLACEHOLDER.HEADER, PP_PLACEHOLDER.SUBTITLE}


def find_soffice() -> str | None:
    for cmd in ("soffice", "libreoffice"):
        if (p := shutil.which(cmd)):
            return p
    if os.name == "nt":
        for cand in (r"C:\Program Files\LibreOffice\program\soffice.exe", r"C:\Program Files (x86)\LibreOffice\program\soffice.exe"):
            if Path(cand).exists():
                return cand
    return None


def export_pdf_libreoffice(pptx_path: Path, out_pdf: Path) -> tuple[bool, str]:
    soffice = find_soffice()
    if not soffice:
        return False, "office_renderer_unavailable: soffice/libreoffice not found in PATH"
    out_pdf.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="lo_prof_") as pdir, tempfile.TemporaryDirectory(prefix="lo_out_") as odir:
        cmd = [soffice, f"-env:UserInstallation={Path(pdir).resolve().as_uri()}", "--headless", "--norestore", "--convert-to", "pdf", "--outdir", odir, str(pptx_path.resolve())]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120, check=False)
        except Exception as exc:
            return False, f"libreoffice_exception: {exc}"
        prod = Path(odir) / (pptx_path.stem + ".pdf")
        if proc.returncode != 0 or not prod.exists():
            return False, f"libreoffice_failed (rc={proc.returncode}): {(proc.stderr or proc.stdout).strip()[:240]}"
        shutil.copy2(prod, out_pdf)
        return True, f"exported via {soffice}"


def render_pdf_to_pngs(pdf_path: Path, preview_dir: Path, dpi: int = 150) -> tuple[list[str], list[str]]:
    preview_dir.mkdir(parents=True, exist_ok=True)
    pngs, pdf_fonts = [], set()
    try:
        import pymupdf
        doc = pymupdf.open(str(pdf_path))
        mat = pymupdf.Matrix(dpi / 72.0, dpi / 72.0)
        for i, page in enumerate(doc, start=1):
            out_png = preview_dir / f"slide_{i:02d}.png"
            page.get_pixmap(matrix=mat, alpha=False).save(str(out_png))
            pngs.append(str(out_png))
            for f in page.get_fonts(full=True):
                if len(f) >= 4 and f[3]:
                    pdf_fonts.add(str(f[3]).split("+")[-1])
        doc.close()
        return pngs, sorted(pdf_fonts)
    except Exception:
        pass
    if (pdftoppm := shutil.which("pdftoppm")):
        subprocess.run([pdftoppm, "-png", "-r", str(dpi), str(pdf_path), str(preview_dir / "slide")], check=False, timeout=90)
        pngs = [str(p) for p in sorted(preview_dir.glob("slide-*.png"))]
    return pngs, sorted(pdf_fonts)


def _preview_font(px_size: int, bold: bool = False) -> Any:
    px = max(10, min(60, px_size))
    cands = (
        (r"C:\Windows\Fonts\arialbd.ttf", r"C:\Windows\Fonts\msyhbd.ttc", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf")
        if bold else
        (r"C:\Windows\Fonts\arial.ttf", r"C:\Windows\Fonts\msyh.ttc", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf")
    )
    for fp in cands:
        if Path(fp).exists():
            try:
                return ImageFont.truetype(fp, px)
            except Exception:
                pass
    return ImageFont.load_default()


def _rgb_t(rgb: RGBColor) -> tuple[int, int, int]:
    return (int(rgb[0]), int(rgb[1]), int(rgb[2]))


def _draw_decor(img: Image.Image, draw: ImageDraw.ImageDraw, container: Any, sx: float, sy: float, sw: int, sh: int) -> None:
    for shp in container.shapes:
        if getattr(shp, "is_placeholder", False) or ((shp.width or 0) >= sw * 0.90 and (shp.height or 0) >= sh * 0.90):
            continue
        x0, y0, x1, y1 = int(shp.left * sx), int(shp.top * sy), int((shp.left + shp.width) * sx), int((shp.top + shp.height) * sy)
        if x1 <= x0 + 1 or y1 <= y0 + 1:
            continue
        if shp.shape_type == 13:
            try:
                with Image.open(io.BytesIO(shp.image.blob)) as pic:
                    img.paste(pic.convert("RGB").resize((max(1, x1 - x0), max(1, y1 - y0))), (max(0, x0), max(0, y0)))
            except Exception:
                draw.rectangle([x0, y0, x1, y1], fill=(220, 228, 238), outline=(120, 140, 165), width=1)
        else:
            frgb = resolve_shape_fill_rgb(shp, RGBColor(215, 224, 236))
            draw.rectangle([x0, y0, x1, y1], fill=_rgb_t(frgb), outline=(155, 168, 184), width=1)
            if shp.has_text_frame and shp.text_frame.text.strip():
                tc = (255, 255, 255) if contrast_ratio(RGBColor(255, 255, 255), frgb) >= 4.5 else (20, 30, 45)
                draw.text((x0 + 10, y0 + max(2, (y1 - y0 - 14) // 2)), shp.text_frame.text.strip().splitlines()[0][:85], fill=tc, font=_preview_font(12, bold=True))


def _draw_wrapped(draw: ImageDraw.ImageDraw, text: str, x0: int, y0: int, x1: int, y1: int, font: Any, fill: tuple[int, int, int], lh: int) -> int:
    max_w, cur, ty = max(30, x1 - x0), "", y0
    for w in text.split(" "):
        cand = f"{cur} {w}".strip() if cur else w
        try:
            cw = draw.textlength(cand, font=font)
        except Exception:
            cw = len(cand) * (lh * 0.55)
        if cw <= max_w or not cur:
            cur = cand
        else:
            if ty + lh > y1:
                return ty
            draw.text((x0, ty), cur, fill=fill, font=font)
            ty += lh
            cur = w
    if cur and ty + lh <= y1 + 4:
        draw.text((x0, ty), cur, fill=fill, font=font)
        ty += lh
    return ty


def _run_style(runs: Any, def_pt: float, def_bold: bool, bg: RGBColor) -> tuple[float, bool, RGBColor]:
    fg = RGBColor(245, 248, 252) if contrast_ratio(RGBColor(245, 248, 252), bg) >= 4.5 else RGBColor(28, 35, 45)
    non_empty = [r for r in runs if r.text.strip()]
    # Prefer body run (last run) over bold lead prefix for preview readability
    pick = non_empty[-1] if len(non_empty) >= 2 else (non_empty[0] if non_empty else None)
    if pick is not None:
        pt = pick.font.size.pt if pick.font.size else def_pt
        bd = bool(pick.font.bold) if pick.font.bold is not None else def_bold
        try:
            if pick.font.color and pick.font.color.type is not None and pick.font.color.rgb is not None:
                fg = pick.font.color.rgb
        except Exception:
            pass
        return pt, bd, fg
    return def_pt, def_bold, fg


def render_geometry_fallback_pngs(prs: Presentation, theme_info: dict[str, Any], preview_dir: Path, px_w: int = 1280) -> list[str]:
    """Honest Pillow layout/contrast/decor preview when LibreOffice is unavailable."""
    preview_dir.mkdir(parents=True, exist_ok=True)
    w_in, h_in = prs.slide_width / EMU_PER_INCH, prs.slide_height / EMU_PER_INCH
    px_h = max(360, int(round(px_w * (h_in / max(w_in, 0.1)))))
    sx, sy, pt_px = px_w / max(prs.slide_width, 1), px_h / max(prs.slide_height, 1), (px_w / max(w_in, 1.0)) / 72.0

    out_files = []
    for idx, slide in enumerate(prs.slides, start=1):
        bg_hex = resolve_slide_bg_hex(slide, theme_info, prs.slide_width, prs.slide_height)
        bg_rgb = hex_to_rgb(bg_hex, (255, 255, 255))
        img = Image.new("RGB", (px_w, px_h), _rgb_t(bg_rgb))
        draw = ImageDraw.Draw(img)
        _draw_decor(img, draw, slide.slide_layout.slide_master, sx, sy, prs.slide_width, prs.slide_height)
        _draw_decor(img, draw, slide.slide_layout, sx, sy, prs.slide_width, prs.slide_height)

        for shp in slide.shapes:
            if (shp.width or 0) >= prs.slide_width * 0.90 and (shp.height or 0) >= prs.slide_height * 0.90:
                continue
            x0, y0, x1, y1 = int(shp.left * sx), int(shp.top * sy), int((shp.left + shp.width) * sx), int((shp.top + shp.height) * sy)
            if shp.shape_type == 13:
                try:
                    with Image.open(io.BytesIO(shp.image.blob)) as pic:
                        img.paste(pic.convert("RGB").resize((max(1, x1 - x0), max(1, y1 - y0))), (max(0, x0), max(0, y0)))
                    draw.rectangle([x0, y0, x1, y1], outline=(110, 130, 155), width=1)
                except Exception:
                    draw.rectangle([x0, y0, x1, y1], outline=(40, 110, 180), width=2)
            elif shp.has_table:
                tbl = shp.table
                nr, nc = len(tbl.rows), len(tbl.columns)
                if nr > 0 and nc > 0:
                    cws = [c.width * sx for c in tbl.columns]
                    tcw = sum(cws) or max(1, x1 - x0)
                    cws, rh = [cw * (x1 - x0) / tcw for cw in cws], (y1 - y0) / nr
                    for r_i in range(nr):
                        cx, ry0, ry1 = float(x0), int(y0 + r_i * rh), int(y0 + (r_i + 1) * rh)
                        for c_i in range(nc):
                            cell = tbl.cell(r_i, c_i)
                            cx0, cx1 = int(cx), int(cx + cws[c_i])
                            cbg = resolve_shape_fill_rgb(cell, bg_rgb)
                            draw.rectangle([cx0, ry0, cx1, ry1], fill=_rgb_t(cbg), outline=(170, 182, 198), width=1)
                            ctxt = cell.text.replace("\n", " ").strip()
                            if ctxt:
                                r_pt, r_bd, fg = _run_style(cell.text_frame.paragraphs[0].runs, 11.0, r_i == 0, cbg)
                                _draw_wrapped(draw, ctxt[:48], cx0 + 6, ry0 + 6, cx1 - 4, ry1 - 2, _preview_font(int(round(r_pt * pt_px)), r_bd), _rgb_t(fg), max(14, int(r_pt * pt_px * 1.25)))
                            cx += cws[c_i]
            elif shp.has_text_frame and shp.text_frame.text.strip():
                s_fill = resolve_shape_fill_rgb(shp, bg_rgb)
                if s_fill != bg_rgb:
                    draw.rectangle([x0, y0, x1, y1], fill=_rgb_t(s_fill), outline=(150, 165, 185), width=1)
                is_t = shp.is_placeholder and shp.placeholder_format.type in TITLE_PH_TYPES
                ty = y0 + 6
                for para in shp.text_frame.paragraphs:
                    ptxt = para.text.strip()
                    if not ptxt:
                        continue
                    r_pt, r_bd, fg = _run_style(para.runs, 24.0 if is_t else 15.0, is_t, s_fill)
                    px_sz = int(round(r_pt * pt_px))
                    is_bul = (not is_t) and shp.is_placeholder and shp.placeholder_format.type not in NON_BULLET_PH_TYPES
                    ty = _draw_wrapped(draw, ("• " if is_bul else "") + ptxt, x0 + (16 if is_bul else 8), ty, x1 - 8, y1 - 4, _preview_font(px_sz, r_bd), _rgb_t(fg), max(15, int(px_sz * 1.30))) + 5

        bfg = (190, 204, 222) if contrast_ratio(RGBColor(190, 204, 222), bg_rgb) >= 3.5 else (95, 108, 124)
        badge_txt = f"Geometry Preview S{idx}/{len(prs.slides)} (bg={bg_hex} | LibreOffice absent)"
        bfnt = _preview_font(10)
        bw_px = int(draw.textlength(badge_txt, font=bfnt)) if hasattr(draw, "textlength") else len(badge_txt) * 6
        draw.text((max(16, px_w - bw_px - 16), px_h - 20), badge_txt, fill=bfg, font=bfnt)
        out_p = preview_dir / f"slide_{idx:02d}.png"
        img.save(str(out_p))
        out_files.append(str(out_p))
    return out_files


def make_contact_sheet(png_paths: list[str], out_sheet: Path, cols: int = 3) -> str | None:
    if not png_paths:
        return None
    tw, thumbs = 420, []
    th = 236
    for p in png_paths:
        with Image.open(p) as im:
            th = int(tw / (im.width / max(im.height, 1)))
            thumbs.append(im.convert("RGB").resize((tw, th)))
    rows, pad = math.ceil(len(thumbs) / cols), 16
    sheet = Image.new("RGB", (cols * tw + (cols + 1) * pad, rows * th + (rows + 1) * pad), (235, 238, 244))
    for i, im in enumerate(thumbs):
        r, c = divmod(i, cols)
        sheet.paste(im, (pad + c * (tw + pad), pad + r * (th + pad)))
    out_sheet.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(str(out_sheet))
    return str(out_sheet)


def _check_run_contrast(run: Any, bg_rgb: RGBColor, def_pt: float) -> tuple[bool, float]:
    try:
        if run.font.color and run.font.color.type is not None and run.font.color.rgb is not None:
            pt = run.font.size.pt if run.font.size else def_pt
            req = 3.0 if (pt >= 18.0 or (pt >= 14.0 and bool(run.font.bold))) else 4.5
            cr = contrast_ratio(run.font.color.rgb, bg_rgb)
            return (cr < req), cr
    except Exception:
        pass
    return False, 21.0


def inspect_slide_geometry(prs: Presentation, theme_info: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
    sw, sh = prs.slide_width, prs.slide_height
    w_in, h_in = emu_to_in(sw), emu_to_in(sh)
    master_bg_rgb = hex_to_rgb(theme_info.get("master_bg_hex"), (255, 255, 255))
    master_decor = extract_decor_shapes(prs.slide_masters[0], w_in, h_in, master_bg_rgb) if prs.slide_masters else []
    declared_fonts: set[str] = set()
    per_slide: list[dict[str, Any]] = []

    for s_idx, slide in enumerate(prs.slides, start=1):
        issues, boxes, slide_texts = [], [], []
        total_chars, bullet_count, min_font_pt, low_cr_logged = 0, 0, None, False
        eff_bg_hex = resolve_slide_bg_hex(slide, theme_info, sw, sh)
        bg_rgb = hex_to_rgb(eff_bg_hex, (255, 255, 255))
        all_decor = master_decor + extract_decor_shapes(slide.slide_layout, w_in, h_in, bg_rgb)

        for shp in slide.shapes:
            x0, y0, w, h = shp.left, shp.top, shp.width, shp.height
            if w >= sw * 0.90 and h >= sh * 0.90:
                continue
            label = shp.name or f"shape_{shp.shape_id}"
            is_ph = bool(getattr(shp, "is_placeholder", False))
            ph_type = shp.placeholder_format.type if is_ph else None

            if is_ph and ph_type not in FOOTER_PH_TYPES:
                if not (shp.shape_type == 13 or shp.has_table or (shp.has_text_frame and shp.text_frame.text.strip())):
                    issues.append(f"[empty_placeholder] Empty placeholder '{label}'.")
                    continue

            if not (shp.has_table or shp.shape_type == 13 or (shp.has_text_frame and shp.text_frame.text.strip())):
                continue

            box_in = (emu_to_in(x0), emu_to_in(y0), emu_to_in(x0 + w), emu_to_in(y0 + h))
            boxes.append((label, box_in))

            if box_in[0] < -0.05 or box_in[1] < -0.05 or box_in[2] > w_in + 0.05 or box_in[3] > h_in + 0.05:
                issues.append(f"[out_of_bounds] '{label}' extends outside canvas.")

            # Effective backdrop behind title if enclosed in a full-width master header banner
            shape_backdrop = bg_rgb
            if not (is_ph and ph_type in FOOTER_PH_TYPES):
                for dec in all_decor:
                    dl, dt, dw, dh = dec["box_in"]
                    db = (dl, dt, dl + dw, dt + dh)
                    if is_ph and ph_type in TITLE_PH_TYPES and dec["zone"] == "header" and dw > w_in * 0.70 and box_contained_ratio(box_in, db) >= 0.70:
                        if dec.get("fill_hex"):
                            shape_backdrop = hex_to_rgb(dec["fill_hex"], bg_rgb)
                        continue
                    ov = box_overlap_ratio(box_in, db)
                    if ov > 0.04:
                        issues.append(f"[master_decor_overlap] '{label}' overlaps '{dec['name']}' ({dec['zone']}, {ov*100:.0f}%).")
                        break

            if shp.shape_type == 13:
                try:
                    with Image.open(io.BytesIO(shp.image.blob)) as im:
                        nat_ar = im.width / max(im.height, 1)
                    dist = abs((w / max(h, 1)) - nat_ar) / max(nat_ar, 1e-4) * 100.0
                    if dist > 1.5:
                        issues.append(f"[image_distortion] '{label}' stretched by {dist:.1f}% (native AR={nat_ar:.2f}).")
                except Exception:
                    pass

            if shp.has_table:
                tbl_cr_bad = False
                for r_obj in shp.table.rows:
                    rtxts = []
                    for cell in r_obj.cells:
                        ct = cell.text.strip()
                        if not ct:
                            continue
                        rtxts.append(ct)
                        if (mt := PLACEHOLDER_TOKEN_RE.search(ct)):
                            issues.append(f"[placeholder_token] Table '{label}' contains '{mt.group(0)}'.")
                        cbg = resolve_shape_fill_rgb(cell, bg_rgb)
                        for p in cell.text_frame.paragraphs:
                            for r in p.runs:
                                if not r.text.strip():
                                    continue
                                if r.font.size:
                                    pt = round(r.font.size.pt, 1)
                                    min_font_pt = pt if min_font_pt is None else min(min_font_pt, pt)
                                    if pt < 10.0:
                                        issues.append(f"[small_font] Table '{label}' has {pt}pt (<10pt).")
                                if r.font.name:
                                    declared_fonts.add(r.font.name)
                                bad_c, cr_v = _check_run_contrast(r, cbg, 11.0)
                                if bad_c and not tbl_cr_bad:
                                    issues.append(f"[low_contrast] Table '{label}' cell contrast {cr_v}:1 < 4.5:1.")
                                    tbl_cr_bad = True
                    if rtxts:
                        slide_texts.append(" ".join(rtxts))

            if shp.has_text_frame:
                txt = shp.text_frame.text.strip()
                slide_texts.append(txt)
                total_chars += len(txt)
                if (mt := PLACEHOLDER_TOKEN_RE.search(txt)):
                    issues.append(f"[placeholder_token] '{label}' contains '{mt.group(0)}'.")
                paras = [p for p in shp.text_frame.paragraphs if p.text.strip()]
                if not (is_ph and ph_type in NON_BULLET_PH_TYPES):
                    bullet_count += len(paras)
                s_bg = resolve_shape_fill_rgb(shp, shape_backdrop)
                est_pt = 14.0
                for p in paras:
                    if p.font.size:
                        pt = round(p.font.size.pt, 1)
                        min_font_pt = pt if min_font_pt is None else min(min_font_pt, pt)
                        est_pt = min(est_pt, pt)
                    if p.font.name:
                        declared_fonts.add(p.font.name)
                    for r in p.runs:
                        if not r.text.strip():
                            continue
                        if r.font.size:
                            pt = round(r.font.size.pt, 1)
                            min_font_pt = pt if min_font_pt is None else min(min_font_pt, pt)
                            est_pt = min(est_pt, pt)
                        if r.font.name:
                            declared_fonts.add(r.font.name)
                        bad_c, cr_v = _check_run_contrast(r, s_bg, 22.0 if (is_ph and ph_type in TITLE_PH_TYPES) else 14.0)
                        if bad_c and not low_cr_logged:
                            issues.append(f"[low_contrast] '{label}' contrast {cr_v}:1 < 4.5:1 on {eff_bg_hex}.")
                            low_cr_logged = True
                uw = max(36.0, (max(0.5, w / EMU_PER_INCH) - 0.14) * 72.0)
                tl = sum(max(1, math.ceil((visual_char_units(p.text) * max(est_pt, 10.0)) / uw)) for p in paras)
                if tl * (max(est_pt, 10.0) * 1.26) > max(0.3, h / EMU_PER_INCH) * 72.0 * 1.12:
                    issues.append(f"[text_overflow] '{label}' likely overflows vertically.")

        for i in range(len(boxes)):
            for j in range(i + 1, len(boxes)):
                ov = box_overlap_ratio(boxes[i][1], boxes[j][1])
                if ov > 0.06:
                    issues.append(f"[shape_overlap] '{boxes[i][0]}' and '{boxes[j][0]}' overlap ({ov*100:.0f}%).")

        if min_font_pt is not None and min_font_pt < 9.5:
            issues.append(f"[small_font] Very small font ({min_font_pt}pt < 9.5pt).")
        if bullet_count > 8:
            issues.append(f"[high_density] High bullet count ({bullet_count}).")
        if total_chars > 950:
            issues.append(f"[high_density] High text density ({total_chars} chars).")

        notes_txt = slide.notes_slide.notes_text_frame.text.strip() if (slide.has_notes_slide and slide.notes_slide.notes_text_frame) else ""
        nrep = notes_repetition_metrics("\n".join(slide_texts), notes_txt)
        if s_idx > 1 and not notes_txt:
            issues.append("[missing_notes] Content slide lacks speaker notes.")
        elif notes_txt:
            if (mnt := PLACEHOLDER_TOKEN_RE.search(notes_txt)):
                issues.append(f"[placeholder_token] Notes contain '{mnt.group(0)}'.")
            if nrep["is_repetitive"]:
                issues.append(f"[notes_repetition] Notes duplicate slide text (jaccard={nrep['jaccard']}, coverage={nrep['slide_coverage']}).")

        per_slide.append({
            "slide_number": s_idx, "effective_bg_hex": eff_bg_hex, "content_shapes": len(boxes),
            "total_chars": total_chars, "bullet_paragraphs": bullet_count, "min_font_pt": min_font_pt,
            "has_speaker_notes": bool(notes_txt), "notes_repetition": nrep, "geometry_issues": issues,
        })
    return per_slide, sorted(declared_fonts)


def inspect_rendered_pngs(png_paths: list[str], per_slide: list[dict[str, Any]], check_edge_bleed: bool = True) -> None:
    import numpy as np

    for i, p_str in enumerate(png_paths):
        if i >= len(per_slide):
            break
        with Image.open(p_str) as im:
            arr = np.asarray(im.convert("RGB"), dtype=np.int16)
        bg = np.median(np.vstack([arr[0:5, 0:5].reshape(-1, 3), arr[0:5, -5:].reshape(-1, 3)]), axis=0)
        diff = np.abs(arr - bg).max(axis=2)
        non_bg = float((diff > 18).mean())
        h, w = diff.shape
        m = max(2, int(min(h, w) * 0.008))
        mask = np.zeros_like(diff, dtype=bool)
        mask[:m, :] = mask[-m:, :] = mask[:, :m] = mask[:, -m:] = True
        edge_ink = float((diff[mask] > 40).mean())
        vis = []
        if non_bg < 0.006:
            vis.append("[blank_slide] Rendered slide nearly blank (<0.6% ink).")
        if check_edge_bleed and edge_ink > 0.25:
            vis.append(f"[edge_clipping] Heavy content at outer 1% edge ({edge_ink*100:.1f}%).")
        per_slide[i].update({"preview_png": p_str, "non_bg_pixel_ratio": round(non_bg, 4), "visual_issues": vis})


def main() -> None:
    parser = argparse.ArgumentParser(description="Export PPTX to PDF/PNG and run concise advisory visual/content inspection.")
    parser.add_argument("--pptx", required=True)
    parser.add_argument("--out-pdf", default="/app/output/presentation.pdf")
    parser.add_argument("--preview-dir", default="/app/output/previews")
    parser.add_argument("--contact-sheet", default="/app/work/previews_contact_sheet.png")
    parser.add_argument("--dpi", type=int, default=150)
    parser.add_argument("--out-report", default="/app/work/render_report.json")
    args = parser.parse_args()

    pptx_path = Path(args.pptx)
    if not pptx_path.exists():
        print(json.dumps({"status": "failed", "error": f"missing_pptx: {pptx_path}"}))
        return

    prs = load_presentation_safe(pptx_path)
    theme_info = extract_theme_info(prs)
    per_slide, declared_fonts = inspect_slide_geometry(prs, theme_info)

    out_pdf, preview_dir = Path(args.out_pdf), Path(args.preview_dir)
    pdf_ok, pdf_msg = export_pdf_libreoffice(pptx_path, out_pdf)
    pdf_fonts: list[str] = []
    if pdf_ok:
        pngs, pdf_fonts = render_pdf_to_pngs(out_pdf, preview_dir, dpi=args.dpi)
        preview_mode = "libreoffice_pdf_render"
    else:
        pngs = render_geometry_fallback_pngs(prs, theme_info, preview_dir)
        preview_mode = "python_pptx_geometry_fallback"

    inspect_rendered_pngs(pngs, per_slide, check_edge_bleed=pdf_ok)
    sheet_path = make_contact_sheet(pngs, Path(args.contact_sheet)) if pngs else None
    font_warnings = [f"Font '{df}' not verbatim in PDF fonts ({pdf_fonts[:6]})." for df in declared_fonts if pdf_ok and pdf_fonts and df.lower() not in " ".join(pdf_fonts).lower()]
    flagged = [{"slide": s["slide_number"], "issues": s["geometry_issues"] + s.get("visual_issues", [])} for s in per_slide if s["geometry_issues"] or s.get("visual_issues")]

    rep_p = Path(args.out_report)
    rep_p.parent.mkdir(parents=True, exist_ok=True)
    rep_p.write_text(json.dumps({
        "status": "completed", "pptx_path": str(pptx_path), "slide_count": len(prs.slides),
        "pdf_exported": pdf_ok, "pdf_path": str(out_pdf) if pdf_ok else None, "pdf_status_message": pdf_msg,
        "preview_mode": preview_mode, "preview_pngs": pngs, "contact_sheet_png": sheet_path,
        "declared_fonts": declared_fonts, "rendered_pdf_fonts": pdf_fonts, "font_warnings": font_warnings,
        "total_geometry_issues": sum(len(s["geometry_issues"]) for s in per_slide),
        "total_visual_issues": sum(len(s.get("visual_issues", [])) for s in per_slide),
        "flagged_slides": flagged, "slides": per_slide,
    }, indent=2, ensure_ascii=False), encoding="utf-8")

    print(json.dumps({
        "status": "completed", "slide_count": len(prs.slides), "pdf_exported": pdf_ok,
        "preview_mode": preview_mode, "preview_count": len(pngs), "contact_sheet_png": sheet_path,
        "font_warnings": font_warnings, "flagged_slides": flagged, "report_path": str(rep_p),
    }, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
