#!/usr/bin/env python3
"""Step 4: Advisory OOXML integrity, native-chart guard, dark/light WCAG contrast,
master decorative occlusion, speaker-notes redundancy audit + real PDF/PNG rendering.
Strictly non-blocking (exits 0 on advisory findings).
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse, platform, shutil, subprocess, tempfile
from pathlib import Path
from typing import Any

from pptx import Presentation
from pptx.enum.shapes import PP_PLACEHOLDER

from common import (
    DEFAULT_CLRMAP, NS_A, NS_P, atomic_write_json, atomic_write_text, classify_bg_polarity,
    compact_text, compute_text_overlap, detect_decorative_zones, emu_to_in, ensure_dir,
    estimate_text_height_pt, extract_theme_color_map, find_executable, has_placeholder_tokens,
    has_python_pkg, probe_environment, read_json, resolve_default_text_rgb, resolve_ooxml_fill_rgb,
    resolve_slide_or_layout_bg_rgb, rgb_to_hex, scan_pptx_native_charts, verify_pptx_zip_xml,
    wcag_contrast_ratio,
)

CHROME_PH = {PP_PLACEHOLDER.DATE, PP_PLACEHOLDER.FOOTER, PP_PLACEHOLDER.SLIDE_NUMBER, PP_PLACEHOLDER.HEADER}


def _issue(issues: list[dict[str, Any]], slide_num: int, kind: str, msg: str, suggestion: str = "", severity: str = "warning", shape: str | None = None) -> None:
    d: dict[str, Any] = {"slide_number": slide_num, "type": kind, "severity": severity, "message": msg}
    if shape:
        d["shape"] = shape
    if suggestion:
        d["suggestion"] = suggestion
    issues.append(d)


def bbox_intersection_area(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
    return max(0.0, min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])) * max(0.0, min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1]))


def export_pdf_via_libreoffice(pptx_path: Path, pdf_out: Path) -> tuple[bool, str]:
    soffice = find_executable(["soffice", "libreoffice"])
    if not soffice:
        return False, "soffice/libreoffice not found in PATH"
    ensure_dir(pdf_out.parent)
    with tempfile.TemporaryDirectory(prefix="lo_export_") as tmpdir:
        tp = Path(tmpdir)
        prof, out_dir = ensure_dir(tp / "profile"), ensure_dir(tp / "out")
        cmd = [soffice, f"-env:UserInstallation={prof.resolve().as_uri()}", "--headless", "--norestore", "--convert-to", "pdf", "--outdir", str(out_dir), str(pptx_path.resolve())]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180, check=False)
            produced = out_dir / f"{pptx_path.stem}.pdf"
            if proc.returncode == 0 and produced.exists() and produced.stat().st_size > 0:
                shutil.copy2(produced, pdf_out)
                return True, "libreoffice"
            return False, f"soffice exit={proc.returncode}: {(proc.stderr or proc.stdout).strip()[:240]}"
        except Exception as exc:
            return False, f"soffice exception: {exc}"


def export_pdf_via_powerpoint_com(pptx_path: Path, pdf_out: Path) -> tuple[bool, str]:
    if platform.system() != "Windows":
        return False, "not Windows"
    ensure_dir(pdf_out.parent)
    src, dst = str(pptx_path.resolve()).replace("'", "''"), str(pdf_out.resolve()).replace("'", "''")
    ps = (
        "$ErrorActionPreference='Stop'; $pp=New-Object -ComObject PowerPoint.Application; "
        f"try {{ $p=$pp.Presentations.Open('{src}',$true,$false,$false); $p.SaveAs('{dst}',32); $p.Close(); }} finally {{ $pp.Quit(); }}"
    )
    try:
        proc = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, timeout=120, check=False)
        if proc.returncode == 0 and pdf_out.exists() and pdf_out.stat().st_size > 0:
            return True, "powerpoint_com"
        return False, f"powerpoint_com failed: {(proc.stderr or proc.stdout).strip()[:240]}"
    except Exception as exc:
        return False, f"powerpoint_com exception: {exc}"


def render_pdf_to_pngs(pdf_path: Path, previews_dir: Path, dpi: int = 150) -> tuple[list[str], int, str]:
    ensure_dir(previews_dir)
    for old in previews_dir.glob("slide-*.png"):
        old.unlink(missing_ok=True)
    pdftoppm = find_executable(["pdftoppm"])
    if pdftoppm:
        prefix = previews_dir / "raw_slide"
        try:
            if subprocess.run([pdftoppm, "-png", "-r", str(dpi), str(pdf_path), str(prefix)], capture_output=True, text=True, timeout=120, check=False).returncode == 0:
                renamed = []
                for idx, rf in enumerate(sorted(previews_dir.glob("raw_slide-*.png")), start=1):
                    target = previews_dir / f"slide-{idx:02d}.png"
                    rf.replace(target)
                    renamed.append(target.as_posix())
                if renamed:
                    return renamed, len(renamed), "pdftoppm"
        except Exception:
            pass
    if has_python_pkg("pymupdf") or has_python_pkg("fitz"):
        try:
            import pymupdf as fitz
        except ImportError:
            import fitz
        doc = fitz.open(str(pdf_path))
        mat, out_paths = fitz.Matrix(dpi / 72.0, dpi / 72.0), []
        for idx in range(len(doc)):
            target = previews_dir / f"slide-{idx + 1:02d}.png"
            doc[idx].get_pixmap(matrix=mat, alpha=False).save(str(target))
            out_paths.append(target.as_posix())
        n = len(doc)
        doc.close()
        return out_paths, n, "pymupdf"
    return [], 0, "unavailable"


def inspect_png_blankness(png_paths: list[str]) -> list[dict[str, Any]]:
    alerts: list[dict[str, Any]] = []
    if not has_python_pkg("PIL"):
        return alerts
    from PIL import Image, ImageStat
    for idx, pstr in enumerate(png_paths, start=1):
        try:
            with Image.open(pstr).convert("L") as im:
                sd = ImageStat.Stat(im).stddev[0]
                if sd < 2.0:
                    _issue(alerts, idx, "nearly_blank_render", f"Rendered PNG {Path(pstr).name} has low contrast (stddev={sd:.2f}).")
        except Exception as exc:
            _issue(alerts, idx, "corrupt_preview_png", f"Failed to inspect {pstr}: {exc}")
    return alerts


def _resolve_shape_fg_rgb(sh: Any, slide: Any, theme_rgb_map: dict[str, tuple[int, int, int]]) -> tuple[tuple[int, int, int], float, bool]:
    default_fg, default_pt = resolve_default_text_rgb(slide, theme_rgb_map), (24.0 if sh == slide.shapes.title else 15.0)
    found_rgb, min_pt, any_bold, layout_fg = None, None, False, None
    if sh.is_placeholder:
        try:
            pidx = sh.placeholder_format.idx
            for lph in slide.slide_layout.placeholders:
                if lph.placeholder_format.idx == pidx:
                    dr = lph._element.find(f".//{{{NS_A}}}lstStyle//{{{NS_A}}}defRPr")
                    layout_fg = resolve_ooxml_fill_rgb(dr, theme_rgb_map, DEFAULT_CLRMAP)
                    break
        except Exception:
            pass
    for para in sh.text_frame.paragraphs:
        if not para.text.strip():
            continue
        p_rgb = resolve_ooxml_fill_rgb(para._p.find(f"{{{NS_A}}}pPr/{{{NS_A}}}defRPr"), theme_rgb_map, DEFAULT_CLRMAP)
        if para.font and para.font.size:
            min_pt = para.font.size.pt if min_pt is None else min(min_pt, para.font.size.pt)
        any_bold = any_bold or bool(para.font and para.font.bold)
        for run in para.runs:
            if not run.text.strip():
                continue
            r_rgb = resolve_ooxml_fill_rgb(run._r.find(f"{{{NS_A}}}rPr"), theme_rgb_map, DEFAULT_CLRMAP)
            if r_rgb and found_rgb is None:
                found_rgb = r_rgb
            if run.font and run.font.size:
                min_pt = run.font.size.pt if min_pt is None else min(min_pt, run.font.size.pt)
            any_bold = any_bold or bool(run.font and run.font.bold)
        if found_rgb is None and p_rgb:
            found_rgb = p_rgb
    return (found_rgb or layout_fg or default_fg), (min_pt if min_pt is not None else default_pt), any_bold


def run_ooxml_audit(pptx_path: Path, profile: dict[str, Any], spec: dict[str, Any], diff_log: dict[str, Any]) -> dict[str, Any]:
    zip_check = verify_pptx_zip_xml(pptx_path)
    issues: list[dict[str, Any]] = []
    if not zip_check["ok"]:
        _issue(issues, 0, "zip_xml_integrity_error", f"ZIP/XML issues: bad_zip={zip_check['bad_zip_member']} xml={zip_check['xml_errors']} rels={zip_check['broken_rels']}", "Rebuild PPTX and verify OOXML relationship targets.")

    prs = Presentation(str(pptx_path))
    sw, sh_in, actual_slides = emu_to_in(prs.slide_width), emu_to_in(prs.slide_height), len(prs.slides)
    theme_rgb_map, used_fonts = extract_theme_color_map(prs), set()

    target_slides = (profile.get("constraints") or {}).get("target_slide_count") or spec.get("target_slide_count")
    slide_count_match = (actual_slides == target_slides) if isinstance(target_slides, int) else None
    if slide_count_match is False:
        _issue(issues, 0, "slide_count_mismatch", f"Expected {target_slides} slides, got {actual_slides}.", "Adjust deck_spec.json slides array.")

    tmpl_info = profile.get("template_info") or {}
    dims_match = True
    if tmpl_info.get("slide_width_in") and tmpl_info.get("slide_height_in"):
        if abs(sw - float(tmpl_info["slide_width_in"])) > 0.05 or abs(sh_in - float(tmpl_info["slide_height_in"])) > 0.05:
            dims_match = False
            _issue(issues, 0, "template_dimension_mismatch", f"Dims ({sw}x{sh_in}in) differ from template ({tmpl_info['slide_width_in']}x{tmpl_info['slide_height_in']}in).", "Open target-template.pptx directly.")
    master_chain_ok = len(prs.slide_masters) >= 1 and bool(diff_log.get("master_preserved", True)) and dims_match

    # Native OOXML chart & embedded .xlsx guard
    out_charts = scan_pptx_native_charts(pptx_path)
    out_by_sl: dict[int, list[dict[str, Any]]] = {}
    out_xlsx_total = out_xlsx_ok = 0
    for ch in out_charts:
        out_by_sl.setdefault(int(ch["source_slide_index"]), []).append(ch)
        for wb in ch.get("embedded_workbooks") or []:
            out_xlsx_total += 1
            if wb.get("xlsx_readable"):
                out_xlsx_ok += 1
            else:
                _issue(issues, ch["source_slide_index"], "CORRUPT_CHART_WORKBOOK", f"Chart {ch['chart_part']} workbook {wb.get('part')} unreadable.", "Re-migrate via build_or_edit_deck.py.")

    start_p = profile.get("starting_deck_path") or diff_log.get("starting_deck_used")
    src_charts, expected_n, unmigrated = [], 0, []
    if start_p and Path(start_p).exists():
        src_charts = scan_pptx_native_charts(Path(start_p))
        excl = {
            int(x["source_slide_index"]) for x in (spec.get("slides") or [])
            if isinstance(x.get("source_slide_index"), int) and (str(x.get("action") or "").lower() == "delete" or x.get("preserve_source_charts") is False)
        } | {
            int(d["source_slide_index"]) for d in (diff_log.get("slide_diffs") or [])
            if d.get("action") == "delete" and isinstance(d.get("source_slide_index"), int)
        }
        exp_charts = [c for c in src_charts if c["source_slide_index"] not in excl]
        expected_n = len(exp_charts)
        mig_set = {(m.get("source_slide_index"), m.get("source_chart_part")) for m in (diff_log.get("migrated_charts") or [])}
        kept_map = {
            int(d["source_slide_index"]): int(d["output_slide_number"]) for d in (diff_log.get("slide_diffs") or [])
            if d.get("action") in ("keep", "edit") and isinstance(d.get("source_slide_index"), int) and isinstance(d.get("output_slide_number"), int)
        }
        out_sigs = [(tuple(c.get("chart_types") or []), int(c.get("series_count") or 0)) for c in out_charts]
        used_sigs: set[int] = set()
        for sc in exp_charts:
            sidx = int(sc["source_slide_index"])
            matched = (sidx in kept_map and bool(out_by_sl.get(kept_map[sidx]))) or ((sidx, sc["chart_part"]) in mig_set and len(out_charts) > 0)
            if not matched:
                sig = (tuple(sc.get("chart_types") or []), int(sc.get("series_count") or 0))
                for i_s, osig in enumerate(out_sigs):
                    if i_s not in used_sigs and osig == sig:
                        used_sigs.add(i_s)
                        matched = True
                        break
            if not matched:
                unmigrated.append(sc)
                _issue(issues, sidx, "UNMIGRATED_NATIVE_CHART", f"Native OOXML chart from Slide {sidx} (`{sc['chart_part']}`, types={sc.get('chart_types')}, series={sc.get('series_count')}) lost.", f"Declare native_chart: {{\"source_slide_index\": {sidx}}} in deck_spec.json.")

    counters = {
        "out_of_bounds": 0, "overlaps": 0, "estimated_overflows": 0, "tiny_fonts": 0, "empty_placeholders": 0,
        "unresolved_tokens": 0, "image_distortions": 0, "missing_speaker_notes": 0, "missing_evidence_refs": 0,
        "wcag_low_contrast": 0, "master_decoration_occlusion": 0, "notes_body_redundancy": 0,
        "unmigrated_native_charts": len(unmigrated),
    }
    active_specs = [s for s in (spec.get("slides") or []) if str(s.get("action") or "").lower() != "delete"]

    for s_idx, slide in enumerate(prs.slides, start=1):
        cboxes: list[tuple[str, tuple[float, float, float, float]]] = []
        slide_bg = resolve_slide_or_layout_bg_rgb(slide, theme_rgb_map)
        bg_pol = classify_bg_polarity(slide_bg)
        deco_zones, _ = detect_decorative_zones(slide.slide_layout, sw, sh_in)
        lay_ph_boxes = {}
        for lph in slide.slide_layout.placeholders:
            try:
                lay_ph_boxes[int(lph.placeholder_format.idx)] = (emu_to_in(lph.left), emu_to_in(lph.top), emu_to_in(lph.width), emu_to_in(lph.height))
            except Exception:
                pass
        body_parts: list[str] = []

        for sh in slide.shapes:
            l, t, w, h = emu_to_in(sh.left), emu_to_in(sh.top), emu_to_in(sh.width), emu_to_in(sh.height)
            if sh.has_table:
                h = max(h, round(sum(emu_to_in(r.height) for r in sh.table.rows), 3))
            is_chrome, ph_idx = False, None
            if sh.is_placeholder:
                try:
                    ph_idx = int(sh.placeholder_format.idx)
                    is_chrome = sh.placeholder_format.type in CHROME_PH
                except Exception:
                    pass
            is_bg = w >= sw * 0.96 and h >= sh_in * 0.96
            if not is_bg and (l < -0.08 or t < -0.08 or l + w > sw + 0.08 or t + h > sh_in + 0.08):
                counters["out_of_bounds"] += 1
                _issue(issues, s_idx, "out_of_bounds", f"Shape '{sh.name}' [{l},{t},{w},{h}] exceeds slide ({sw}x{sh_in}in).", "Shift inside safe margins.", shape=sh.name)
            if not is_bg and not is_chrome and sh.has_text_frame and sh.text_frame.text.strip() and (w <= 0.15 or h <= 0.15):
                counters["out_of_bounds"] += 1
                _issue(issues, s_idx, "collapsed_shape_geometry", f"Shape '{sh.name}' collapsed ({w}x{h}in).", "Set explicit 4D box coordinates.", shape=sh.name)

            if not is_bg and not is_chrome and w > 0.15 and h > 0.15 and (sh.has_table or sh.shape_type == 13 or sh.has_chart or (sh.has_text_frame and sh.text_frame.text.strip())):
                cboxes.append((sh.name, (l, t, w, h)))
                is_nat_ph = ph_idx in lay_ph_boxes and all(abs(a - b) <= 0.08 for a, b in zip((l, t, w, h), lay_ph_boxes[ph_idx]))
                if not is_nat_ph:
                    for dz in deco_zones:
                        zb = tuple(dz["box_in"])
                        inter = bbox_intersection_area((l, t, w, h), zb)
                        if inter > 0.08 and min(w * h, zb[2] * zb[3]) > 0 and (inter / min(w * h, zb[2] * zb[3])) > 0.15:
                            counters["master_decoration_occlusion"] += 1
                            _issue(issues, s_idx, "master_decoration_occlusion", f"Shape '{sh.name}' occludes {dz['source']} decoration '{dz['name']}' ({inter:.2f} sq.in).", "Keep shapes inside safe_content_box_in.", shape=sh.name)

            if sh.is_placeholder and not is_chrome and sh.has_text_frame and not sh.text_frame.text.strip() and not sh.has_table and sh.shape_type != 13 and not sh.has_chart:
                counters["empty_placeholders"] += 1
                _issue(issues, s_idx, "empty_placeholder", f"Empty placeholder '{sh.name}' on slide {s_idx}.", "Populate or prune placeholder.", shape=sh.name)

            if sh.has_text_frame and sh.text_frame.text.strip():
                txt = sh.text_frame.text.strip()
                if not is_chrome:
                    body_parts.append(txt)
                toks = has_placeholder_tokens(txt)
                if toks:
                    counters["unresolved_tokens"] += 1
                    _issue(issues, s_idx, "unresolved_placeholder_token", f"Unresolved token(s) {toks} in '{sh.name}'.", "Replace with grounded content.", shape=sh.name)
                pspecs, min_pt, def_pt = [], None, (24.0 if sh == slide.shapes.title else 15.0)
                for para in sh.text_frame.paragraphs:
                    pts = []
                    for obj in [para, *para.runs]:
                        if obj.font and obj.font.name:
                            used_fonts.add(obj.font.name)
                        if obj.font and obj.font.size:
                            pts.append(obj.font.size.pt)
                    ept = min(pts) if pts else def_pt
                    min_pt = ept if min_pt is None else min(min_pt, ept)
                    pspecs.append((para.text, ept, para.space_after.pt if para.space_after else 4.0))
                if not is_chrome and min_pt is not None and min_pt < 9.5:
                    counters["tiny_fonts"] += 1
                    _issue(issues, s_idx, "tiny_font", f"Small font ({min_pt:.1f}pt) in '{sh.name}'.", "Keep body >= 12pt.", "info", sh.name)
                if not is_chrome and h > 0.25 and w > 0.5:
                    est_h, est_l = estimate_text_height_pt(pspecs, w)
                    if est_h > h * 72.0 * 1.15:
                        counters["estimated_overflows"] += 1
                        _issue(issues, s_idx, "estimated_text_overflow", f"Text in '{sh.name}' (~{est_h:.0f}pt / {est_l} lines) exceeds box ({h * 72:.0f}pt).", "Condense bullets or split slide.", shape=sh.name)
                if not is_chrome:
                    eff_bg = resolve_ooxml_fill_rgb(sh._element.find(f"{{{NS_P}}}spPr"), theme_rgb_map, DEFAULT_CLRMAP) or slide_bg
                    fg_rgb, ept, is_b = _resolve_shape_fg_rgb(sh, slide, theme_rgb_map)
                    req_r = 3.0 if (ept >= 18.0 or (is_b and ept >= 14.0)) else 4.5
                    cr = wcag_contrast_ratio(fg_rgb, eff_bg)
                    if cr < req_r:
                        counters["wcag_low_contrast"] += 1
                        _issue(issues, s_idx, "wcag_low_contrast", f"Low WCAG contrast in '{sh.name}': fg={rgb_to_hex(fg_rgb)} on {bg_pol} bg={rgb_to_hex(eff_bg)} (CR={cr}:1 < {req_r}:1).", "Adjust foreground/background contrast.", shape=sh.name)

            if sh.shape_type == 13 and w > 0 and h > 0:
                try:
                    pw, ph_px = sh.image.size
                    if pw > 0 and ph_px > 0:
                        iar, rar = pw / ph_px, w / h
                        if abs(rar - iar) / iar > 0.06:
                            counters["image_distortions"] += 1
                            _issue(issues, s_idx, "image_aspect_distortion", f"Image '{sh.name}' aspect distorted {abs(rar - iar) / iar * 100:.1f}%.", "Re-insert with locked aspect ratio.", shape=sh.name)
                except Exception:
                    pass

        for i in range(len(cboxes)):
            n1, b1 = cboxes[i]
            for j in range(i + 1, len(cboxes)):
                n2, b2 = cboxes[j]
                inter = bbox_intersection_area(b1, b2)
                ma = min(b1[2] * b1[3], b2[2] * b2[3])
                if ma > 0 and (inter / ma) > 0.12 and inter > 0.08:
                    counters["overlaps"] += 1
                    _issue(issues, s_idx, "shape_overlap", f"Shapes '{n1}' and '{n2}' overlap by {inter:.2f} sq.in.", "Use two-column layout or adjust box_in.")

        notes_txt = slide.notes_slide.notes_text_frame.text.strip() if (slide.has_notes_slide and slide.notes_slide.notes_text_frame) else ""
        if not notes_txt:
            counters["missing_speaker_notes"] += 1
            _issue(issues, s_idx, "missing_speaker_notes", f"Slide {s_idx} has no speaker notes.", "Add spoken cues.", "info")
        elif body_parts:
            ov = compute_text_overlap(notes_txt, " ".join(body_parts))
            if ov["notes_tokens"] >= 10 and (ov["jaccard"] >= 0.70 or (ov["notes_in_body"] >= 0.82 and ov["notes_tokens"] <= ov["body_tokens"] * 1.25)):
                counters["notes_body_redundancy"] += 1
                _issue(issues, s_idx, "speaker_notes_verbatim_overlap", f"Slide {s_idx} speaker notes repeat on-slide text (Jaccard={ov['jaccard']}, notes_in_body={ov['notes_in_body']}).", "Write spoken transitions rather than verbatim bullets.")

        if s_idx <= len(active_specs):
            ss = active_specs[s_idx - 1]
            if str(ss.get("narrative_role") or "").lower() not in ("title", "cover", "section", "divider", "closing", "ending", "qa") and not ss.get("evidence_refs"):
                counters["missing_evidence_refs"] += 1
                _issue(issues, s_idx, "missing_evidence_ref", f"Content slide {s_idx} ('{ss.get('slide_id')}') lacks evidence_refs.", "Bind source_id from evidence_index.json.")

    non_destructive_ok = True if diff_log.get("mode") == "edit" else None
    if diff_log.get("mode") == "edit":
        for entry in diff_log.get("slide_diffs") or []:
            if entry.get("action") == "keep":
                on, bef = entry.get("output_slide_number"), entry.get("before") or {}
                if isinstance(on, int) and 1 <= on <= actual_slides:
                    sl = prs.slides[on - 1]
                    cur_t = compact_text(" | ".join(s.text_frame.text.strip() for s in sl.shapes if s.has_text_frame and s.text_frame.text.strip()), 300)
                    cur_c = sum(1 for s in sl.shapes if s.has_chart)
                    if cur_t != bef.get("text_preview") or cur_c != int(bef.get("chart_count", 0)):
                        non_destructive_ok = False
                        _issue(issues, on, "kept_slide_mutated", f"Slide {on} marked 'keep' differs from pre-edit baseline.", "Restore snapshot and re-apply edits.")

    inst = {f.lower() for f in probe_environment().get("installed_fonts_all", [])}
    missing_fonts = [fn for fn in sorted(used_fonts) if inst and fn and fn.lower() not in inst and not fn.startswith("+")]
    return {
        "zip_xml_integrity": zip_check, "slide_count": actual_slides, "target_slide_count": target_slides,
        "slide_count_match": slide_count_match, "slide_width_in": sw, "slide_height_in": sh_in,
        "template_dimensions_match": dims_match, "master_preserved": master_chain_ok,
        "non_destructive_edit_ok": non_destructive_ok,
        "native_charts_audit": {
            "source_chart_count": len(src_charts), "expected_chart_count": expected_n,
            "output_chart_count": len(out_charts), "unmigrated_count": len(unmigrated),
            "embedded_xlsx_count": out_xlsx_total, "embedded_xlsx_readable_count": out_xlsx_ok,
            "charts": [{"slide_number": c["source_slide_index"], "chart_part": c["chart_part"], "chart_types": c["chart_types"], "series_count": c["series_count"], "embedded_workbooks": c["embedded_workbooks"]} for c in out_charts],
        },
        "counters": counters, "used_fonts": sorted(used_fonts), "missing_system_fonts": missing_fonts, "issues": issues,
    }


def render_audit_summary_md(report: dict[str, Any]) -> str:
    oa, ex = report["ooxml_audit"], report["export"]
    nca = oa.get("native_charts_audit") or {}
    lines = [
        "# Presentation Render & Advisory Audit Summary", "",
        f"- **Slides**: {oa['slide_count']} (target: {oa['target_slide_count']}, match={oa['slide_count_match']})",
        f"- **ZIP/XML integrity**: {oa.get('zip_xml_integrity', {}).get('ok')} | **Master preserved**: {oa['master_preserved']}",
        f"- **Native charts**: out={nca.get('output_chart_count', 0)} / expected={nca.get('expected_chart_count', 0)} (unmigrated={nca.get('unmigrated_count', 0)}, xlsx_readable={nca.get('embedded_xlsx_readable_count', 0)}/{nca.get('embedded_xlsx_count', 0)})",
        f"- **PDF exported**: {ex['pdf_exists']} (`{ex['renderer_backend']}`, pages={ex['pdf_pages']}) | **PNGs**: {len(ex['preview_pngs'])} (`{ex['png_backend']}`)",
        f"- **Counters**: `{oa['counters']}`", "", "## Advisory Issues & Fix Suggestions",
    ]
    all_iss = list(oa["issues"]) + list(ex.get("render_alerts") or [])
    if not all_iss:
        lines.append("- Zero advisory issues detected.")
    else:
        for iss in all_iss[:40]:
            lbl = f"Slide {iss['slide_number']}" if iss.get("slide_number") else "Deck"
            lines.append(f"- [{iss.get('severity', 'info').upper()}] {lbl} `{iss.get('type')}`: {iss.get('message')} -> {iss.get('suggestion', '')}")
    if oa["missing_system_fonts"]:
        lines.extend(["", "## Font Substitution Risk", f"- Absent from fc-list: {', '.join(oa['missing_system_fonts'])}"])
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description="Advisory OOXML audit and real PDF/PNG preview rendering.")
    ap.add_argument("--pptx", default="/app/output/presentation.pptx")
    ap.add_argument("--pdf-out", default="/app/output/presentation.pdf")
    ap.add_argument("--previews-dir", default="/app/output/previews")
    ap.add_argument("--profile", default="/app/work/case_profile.json")
    ap.add_argument("--spec", default="/app/work/deck_spec.json")
    ap.add_argument("--diff-log", default="/app/work/diff_log.json")
    ap.add_argument("--out", default="/app/work/audit_report.json")
    ap.add_argument("--dpi", type=int, default=150)
    ap.add_argument("--skip-render", action="store_true")
    ap.add_argument("--allow-powerpoint-com", action="store_true")
    args = ap.parse_args()

    pptx_path, out_path = Path(args.pptx), Path(args.out)
    profile = read_json(Path(args.profile)) if Path(args.profile).exists() else {}
    spec = read_json(Path(args.spec)) if Path(args.spec).exists() else {}
    diff_log = read_json(Path(args.diff_log)) if Path(args.diff_log).exists() else {}

    def _empty_audit(err_type: str, err_msg: str) -> dict[str, Any]:
        return {
            "zip_xml_integrity": {"ok": False, "xml_errors": [err_msg]}, "slide_count": 0,
            "target_slide_count": (profile.get("constraints") or {}).get("target_slide_count"),
            "slide_count_match": False, "master_preserved": False, "template_dimensions_match": False,
            "native_charts_audit": {}, "counters": {}, "used_fonts": [], "missing_system_fonts": [],
            "issues": [{"slide_number": 0, "type": err_type, "severity": "warning", "message": err_msg}],
        }

    if not pptx_path.exists():
        ooxml_audit = _empty_audit("missing_pptx", f"PPTX not found: {pptx_path}")
    else:
        try:
            ooxml_audit = run_ooxml_audit(pptx_path, profile, spec, diff_log)
        except Exception as exc:
            ooxml_audit = _empty_audit("pptx_parse_error", f"Failed to parse PPTX: {exc}")

    ex: dict[str, Any] = {
        "pdf_path": None, "pdf_exists": False, "pdf_pages": 0, "preview_pngs": [],
        "renderer_backend": "skipped" if args.skip_render else "unavailable",
        "png_backend": "skipped" if args.skip_render else "unavailable", "render_error": None, "render_alerts": [],
    }
    if not args.skip_render and ooxml_audit.get("slide_count", 0) > 0:
        pdf_out = Path(args.pdf_out)
        ok, info = export_pdf_via_libreoffice(pptx_path, pdf_out)
        if not ok and args.allow_powerpoint_com:
            ok_w, w_info = export_pdf_via_powerpoint_com(pptx_path, pdf_out)
            ok, info = (True, w_info) if ok_w else (False, f"{info}; {w_info}")
        if ok:
            pngs, pcnt, pback = render_pdf_to_pngs(pdf_out, Path(args.previews_dir), args.dpi)
            ex.update({"pdf_path": pdf_out.as_posix(), "pdf_exists": True, "renderer_backend": info, "preview_pngs": pngs, "pdf_pages": pcnt, "png_backend": pback, "render_alerts": inspect_png_blankness(pngs)})
            if pcnt and pcnt != ooxml_audit["slide_count"]:
                _issue(ex["render_alerts"], 0, "pdf_page_count_mismatch", f"PDF pages ({pcnt}) != PPTX slides ({ooxml_audit['slide_count']}).")
        else:
            ex["render_error"] = info

    warn_n = sum(1 for i in ooxml_audit["issues"] if i.get("severity") in ("warning", "error"))
    report = {
        "pptx_path": pptx_path.as_posix(), "ooxml_audit": ooxml_audit, "export": ex,
        "advisory_summary": {"total_issues": len(ooxml_audit["issues"]) + len(ex["render_alerts"]), "warning_count": warn_n, "export_ready": bool(ex["pdf_exists"] and len(ex["preview_pngs"]) == ooxml_audit["slide_count"])},
    }
    atomic_write_json(out_path, report)
    atomic_write_text(out_path.parent / "audit_summary.md", render_audit_summary_md(report))
    nca = ooxml_audit.get("native_charts_audit") or {}
    print(f"[render_and_audit] slides={ooxml_audit['slide_count']} warnings={warn_n} charts={nca.get('output_chart_count', 0)}(unmigrated={nca.get('unmigrated_count', 0)}) pdf={ex['pdf_exists']}({ex['renderer_backend']}) pngs={len(ex['preview_pngs'])} out={out_path.as_posix()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
