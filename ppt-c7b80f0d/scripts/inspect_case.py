#!/usr/bin/env python3
"""Inspect Harbor /input case contract, workorders, PPTX/POTX template polarity & decor safe boxes, and runtime tools."""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

from pathlib import Path

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

import argparse
import importlib.util
import json
import os
import re
import shutil
import subprocess
from typing import Any

from _pptx_utils import (
    EMU_PER_INCH,
    compute_safe_boxes,
    extract_decor_shapes,
    extract_theme_info,
    hex_luminance,
    hex_to_rgb,
    load_presentation_safe,
    resolve_layout_bg_hex,
)


def safe_read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except Exception:
        return None


def extract_contract_fields(contract: Any) -> list[str]:
    if isinstance(contract, list):
        return [str(x) for x in contract if isinstance(x, (str, int))]
    if isinstance(contract, dict):
        for key in ("required", "required_fields", "fields", "properties"):
            val = contract.get(key)
            if isinstance(val, list):
                return [str(x) for x in val if isinstance(x, (str, int))]
            if isinstance(val, dict) and val:
                return [str(k) for k in val.keys()]
        if isinstance(contract.get("schema"), dict):
            return extract_contract_fields(contract["schema"])
        meta = {"type", "description", "format", "schema_version", "version", "title", "$schema", "additionalProperties"}
        return [str(k) for k in contract.keys() if k not in meta]
    return []


def collect_paths_from_obj(obj: Any, base_dir: Path, out: list[Path]) -> None:
    if isinstance(obj, str) and len(obj) < 300 and any(obj.lower().endswith(e) for e in (".pdf", ".pptx", ".potx", ".md", ".txt", ".json", ".yaml", ".yml", ".png", ".jpg", ".jpeg", ".svg", ".csv", ".tsv")):
        p = Path(obj)
        out.append(p if p.is_absolute() else (base_dir / p))
    elif isinstance(obj, list):
        for item in obj:
            collect_paths_from_obj(item, base_dir, out)
    elif isinstance(obj, dict):
        for v in obj.values():
            collect_paths_from_obj(v, base_dir, out)


def discover_input_files(input_dir: Path, case_data: dict[str, Any], case_dir: Path) -> dict[str, list[str]]:
    seen: set[str] = set()
    all_files: list[Path] = []

    def add_file(p: Path) -> None:
        if p.exists() and p.is_file():
            rp = str(p.resolve())
            if rp not in seen:
                seen.add(rp)
                all_files.append(p)

    for root in (input_dir, case_dir):
        if root.exists() and root.is_dir():
            for fp in sorted(root.rglob("*")):
                add_file(fp)
    hinted: list[Path] = []
    collect_paths_from_obj(case_data, case_dir, hinted)
    for hp in hinted:
        add_file(hp)

    cats: dict[str, list[str]] = {k: [] for k in ("paper_pdfs", "paper_texts", "template_pptx", "starting_deck_pptx", "other_pptx", "workorder_jsons", "material_jsons", "figure_images", "data_tables", "other_files")}
    for fp in all_files:
        s, nl, ext = str(fp), fp.name.lower(), fp.suffix.lower()
        if ext == ".pdf":
            cats["paper_pdfs"].append(s)
        elif ext in (".pptx", ".potx"):
            if ext == ".potx" or any(k in nl for k in ("template", "master", "theme", "blank", "模板", "母版")):
                cats["template_pptx"].append(s)
            elif any(k in nl for k in ("start", "draft", "deck", "existing", "initial", "base", "source", "初稿", "原稿")):
                cats["starting_deck_pptx"].append(s)
            else:
                cats["other_pptx"].append(s)
        elif ext == ".json":
            if nl == "case.json":
                continue
            elif any(k in nl for k in ("workorder", "spec", "constraint")):
                cats["workorder_jsons"].append(s)
            elif any(k in nl for k in ("material", "paper", "source")):
                cats["material_jsons"].append(s)
            else:
                cats["other_files"].append(s)
        elif ext in (".md", ".txt", ".rst") and nl != "task.md":
            cats["paper_texts"].append(s)
        elif ext in (".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".svg"):
            cats["figure_images"].append(s)
        elif ext in (".csv", ".tsv", ".xlsx"):
            cats["data_tables"].append(s)
        elif nl != "task.md":
            cats["other_files"].append(s)
    return cats


def inspect_pptx(pptx_path: Path) -> dict[str, Any]:
    report: dict[str, Any] = {"path": str(pptx_path), "readable": False}
    try:
        prs = load_presentation_safe(pptx_path)
    except Exception as exc:
        report["error"] = f"Failed to open PPTX: {exc}"
        return report

    w_in, h_in = round(prs.slide_width / EMU_PER_INCH, 3), round(prs.slide_height / EMU_PER_INCH, 3)
    ratio = round(w_in / h_in, 3) if h_in else None
    aspect = "16:9" if ratio and abs(ratio - 16 / 9) < 0.08 else ("4:3" if ratio and abs(ratio - 4 / 3) < 0.08 else str(ratio))
    theme = extract_theme_info(prs)
    master_bg_rgb = hex_to_rgb(theme.get("master_bg_hex"), (255, 255, 255))
    master_decor = extract_decor_shapes(prs.slide_masters[0], w_in, h_in, master_bg_rgb) if prs.slide_masters else []

    fonts_used = {f for f in (theme.get("major_font"), theme.get("minor_font"), theme.get("major_ea"), theme.get("minor_ea")) if f and not f.startswith("+")}
    layouts_info: list[dict[str, Any]] = []
    default_safe: dict[str, float] | None = None

    for idx, layout in enumerate(prs.slide_layouts):
        phs = []
        for ph in layout.placeholders:
            fn, fs = None, None
            if ph.has_text_frame and ph.text_frame.paragraphs:
                p0 = ph.text_frame.paragraphs[0]
                if p0.font.name and not p0.font.name.startswith("+"):
                    fn = p0.font.name
                    fonts_used.add(fn)
                if p0.font.size:
                    fs = round(p0.font.size.pt, 1)
            phs.append({
                "idx": ph.placeholder_format.idx, "name": ph.name,
                "type": getattr(ph.placeholder_format.type, "name", str(ph.placeholder_format.type)),
                "left_in": round(ph.left / EMU_PER_INCH, 3), "top_in": round(ph.top / EMU_PER_INCH, 3),
                "width_in": round(ph.width / EMU_PER_INCH, 3), "height_in": round(ph.height / EMU_PER_INCH, 3),
                "font_name": fn, "font_size_pt": fs,
            })
        eff_bg = resolve_layout_bg_hex(layout, theme, prs.slide_width, prs.slide_height)
        is_dark = hex_luminance(eff_bg) < 0.32
        lay_decor = extract_decor_shapes(layout, w_in, h_in, hex_to_rgb(eff_bg))
        st_box, sc_box = compute_safe_boxes(w_in, h_in, layout, master_decor + lay_decor)
        if default_safe is None and ("content" in (layout.name or "").lower() or idx == 1):
            default_safe = sc_box
        layouts_info.append({
            "layout_index": idx, "name": layout.name,
            "effective_bg_hex": eff_bg, "theme_polarity": "dark" if is_dark else "light", "is_dark_bg": is_dark,
            "decor_shapes": lay_decor, "safe_title_box": st_box, "safe_content_box": sc_box,
            "placeholder_count": len(phs), "placeholders": phs,
        })

    if default_safe is None and layouts_info:
        default_safe = layouts_info[min(1, len(layouts_info) - 1)]["safe_content_box"]

    slides_info = []
    for s_idx, slide in enumerate(prs.slides, start=1):
        title_txt, snippets, imgs, tbls = "", [], 0, 0
        for sh in slide.shapes:
            tbls += int(sh.has_table)
            imgs += int(sh.shape_type == 13)
            if sh.has_text_frame:
                raw = sh.text_frame.text.strip()
                if raw:
                    if sh.is_placeholder and sh.placeholder_format.idx == 0 and not title_txt:
                        title_txt = raw.splitlines()[0][:120]
                    else:
                        snippets.append(raw.replace("\n", " ")[:100])
                for para in sh.text_frame.paragraphs:
                    for obj in [para] + list(para.runs):
                        if obj.font.name and not obj.font.name.startswith("+"):
                            fonts_used.add(obj.font.name)
        notes_txt = slide.notes_slide.notes_text_frame.text.strip() if (slide.has_notes_slide and slide.notes_slide.notes_text_frame) else ""
        slides_info.append({
            "slide_number": s_idx, "layout_name": slide.slide_layout.name if slide.slide_layout else None,
            "title": title_txt, "shape_count": len(slide.shapes), "image_count": imgs, "table_count": tbls,
            "has_notes": bool(notes_txt), "text_preview": " | ".join(snippets[:3])[:180],
        })

    report.update({
        "readable": True, "slide_width_in": w_in, "slide_height_in": h_in, "aspect_ratio": aspect,
        "theme": theme, "master_bg_hex": theme.get("master_bg_hex"),
        "master_polarity": "dark" if hex_luminance(theme.get("master_bg_hex")) < 0.32 else "light",
        "master_decor_shapes": master_decor, "safe_content_box": default_safe,
        "layout_count": len(layouts_info), "layouts": layouts_info,
        "existing_slide_count": len(slides_info), "existing_slides": slides_info,
        "fonts_used": sorted(fonts_used),
    })
    return report


def probe_environment(template_fonts: set[str]) -> dict[str, Any]:
    tools = {cmd: shutil.which(cmd) for cmd in ("soffice", "libreoffice", "pdftoppm", "pdftotext", "tesseract", "fc-list")}
    if not tools["soffice"] and os.name == "nt":
        for cand in (r"C:\Program Files\LibreOffice\program\soffice.exe", r"C:\Program Files (x86)\LibreOffice\program\soffice.exe"):
            if Path(cand).exists():
                tools["soffice"] = cand
                break
    py_mods = {m: bool(importlib.util.find_spec(m)) for m in ("pptx", "pymupdf", "PIL", "matplotlib", "numpy", "lxml")}
    installed_fonts: list[str] = []
    if tools.get("fc-list"):
        try:
            proc = subprocess.run([tools["fc-list"], ":", "family"], capture_output=True, text=True, timeout=10, check=False)
            installed_fonts = sorted({p.strip() for ln in proc.stdout.splitlines() for p in ln.split(",") if p.strip()})
        except Exception:
            pass
    inst_l = {f.lower(): f for f in installed_fonts}
    missing, fallbacks = [], {}
    def_fb = next((inst_l[p.lower()] for p in ("Carlito", "Liberation Sans", "DejaVu Sans", "Noto Sans", "Noto Sans CJK SC", "Arial", "Calibri") if p.lower() in inst_l), None)
    if installed_fonts:
        for tf in sorted(template_fonts):
            if tf.lower() not in inst_l:
                missing.append(tf)
                if tf.lower() == "calibri" and "carlito" in inst_l:
                    fallbacks[tf] = inst_l["carlito"]
                elif tf.lower() == "arial" and "liberation sans" in inst_l:
                    fallbacks[tf] = inst_l["liberation sans"]
                elif tf.lower() in ("times new roman", "cambria") and "liberation serif" in inst_l:
                    fallbacks[tf] = inst_l["liberation serif"]
                elif def_fb:
                    fallbacks[tf] = def_fb
    return {
        "python_version": sys.version.split()[0], "tools": tools, "python_modules": py_mods,
        "installed_font_count": len(installed_fonts), "missing_template_fonts": missing,
        "suggested_font_fallbacks": fallbacks,
    }


def extract_constraints(case_data: dict[str, Any], workorders: list[dict[str, Any]], task_text: str) -> dict[str, Any]:
    merged: dict[str, Any] = {}
    keys = (
        "mode", "task_mode", "action", "audience", "target_audience", "duration_minutes", "time_limit_minutes",
        "talk_duration", "slide_count", "target_slide_count", "min_slides", "max_slides", "slide_budget",
        "language", "template_policy", "source_policy", "required_outputs", "editable_output_path", "pdf_output_path",
        "constraints", "requirements", "deck_requirements",
    )
    for src in [case_data] + workorders:
        if isinstance(src, dict):
            for k in keys:
                if src.get(k) is not None:
                    merged[k] = src[k]
    if "slide_count" not in merged and "max_slides" not in merged and task_text:
        m = re.search(r"(\d+)\s*(?:[-~–—至到]\s*(\d+)\s*)?(?:slides?|页|张幻灯片)", task_text, re.I)
        if m:
            if m.group(2):
                merged["inferred_min_slides_from_task"], merged["inferred_max_slides_from_task"] = int(m.group(1)), int(m.group(2))
            else:
                merged["inferred_slide_count_from_task"] = int(m.group(1))
    if "duration_minutes" not in merged and task_text:
        m = re.search(r"(\d+)\s*(?:min(?:ute)?s?|分钟)", task_text, re.I)
        if m:
            merged["inferred_duration_minutes_from_task"] = int(m.group(1))
    return merged


def inspect_case(case_path: Path, task_path: Path, input_dir: Path) -> dict[str, Any]:
    case_data = safe_read_json(case_path) if case_path.exists() else {}
    if not isinstance(case_data, dict):
        case_data = {}
    task_text = task_path.read_text(encoding="utf-8", errors="replace") if task_path.exists() else ""
    files = discover_input_files(input_dir, case_data, case_path.parent)
    workorders = [{"_file": wp, **obj} for wp in files["workorder_jsons"] if isinstance((obj := safe_read_json(Path(wp))), dict)]
    materials_meta = [{"_file": mp, "keys": list(obj.keys())} for mp in files["material_jsons"] if isinstance((obj := safe_read_json(Path(mp))), dict)]

    pptx_inspections: dict[str, Any] = {}
    all_fonts: set[str] = set()
    for cat in ("template_pptx", "starting_deck_pptx", "other_pptx"):
        for pp in files[cat]:
            info = inspect_pptx(Path(pp))
            pptx_inspections[pp] = info
            all_fonts.update(info.get("fonts_used") or [])
    if not files["template_pptx"] and not files["starting_deck_pptx"] and files["other_pptx"]:
        for pp in list(files["other_pptx"]):
            target = "template_pptx" if pptx_inspections.get(pp, {}).get("existing_slide_count", 0) <= 1 else "starting_deck_pptx"
            files[target].append(pp)

    contract = case_data.get("output_contract")
    return {
        "case_id": case_data.get("case_id") or case_data.get("id") or (case_path.stem if case_path.exists() else "UNKNOWN_CASE"),
        "case_json_found": case_path.exists(), "task_md_found": bool(task_text),
        "output_contract_raw": contract, "output_contract_fields": extract_contract_fields(contract),
        "mandatory_envelope_fields": ["case_id", "status", "sources", "uncertainty", "change_records"],
        "constraints": extract_constraints(case_data, workorders, task_text),
        "discovered_files": files, "workorders": workorders, "materials_overview": materials_meta,
        "pptx_inspections": pptx_inspections, "environment": probe_environment(all_fonts),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Inspect Harbor PPTX case contract, template polarity, safe boxes, and fonts.")
    parser.add_argument("--case", default="/input/case.json")
    parser.add_argument("--task", default="/input/task.md")
    parser.add_argument("--input-dir", default="/input")
    parser.add_argument("--out", default="/app/work/case_brief.json")
    args = parser.parse_args()

    brief = inspect_case(Path(args.case), Path(args.task), Path(args.input_dir))
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(brief, indent=2, ensure_ascii=False), encoding="utf-8")

    summary = {
        "case_id": brief["case_id"], "brief_path": str(out_path),
        "output_contract_fields": brief["output_contract_fields"], "constraints": brief["constraints"],
        "paper_pdfs": brief["discovered_files"]["paper_pdfs"], "paper_texts": brief["discovered_files"]["paper_texts"],
        "template_pptx": brief["discovered_files"]["template_pptx"], "starting_deck_pptx": brief["discovered_files"]["starting_deck_pptx"],
        "pptx_summary": {
            k: {
                "aspect": v.get("aspect_ratio"), "master_bg": f"{v.get('master_bg_hex')} ({v.get('master_polarity')})",
                "master_decor_count": len(v.get("master_decor_shapes", [])), "safe_content_box": v.get("safe_content_box"),
                "layouts": [(l["layout_index"], l["name"], l["theme_polarity"], l["effective_bg_hex"], l["placeholder_count"]) for l in v.get("layouts", [])],
                "existing_slides": v.get("existing_slide_count"), "fonts_used": v.get("fonts_used"),
            }
            for k, v in brief["pptx_inspections"].items()
        },
        "missing_template_fonts": brief["environment"]["missing_template_fonts"],
        "suggested_font_fallbacks": brief["environment"]["suggested_font_fallbacks"],
        "office_renderer": brief["environment"]["tools"].get("soffice") or brief["environment"]["tools"].get("libreoffice"),
    }
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
