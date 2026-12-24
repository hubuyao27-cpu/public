#!/usr/bin/env python3
"""Deterministic paper extractor: sections, [pXX_bYYY] anchors, visual_kind badges, tables, equations, OCR alerts, and Proposed vs. Baseline attribution."""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import contextlib
import io
import json
import re
import shutil
import statistics
import subprocess
from collections import Counter
from pathlib import Path
from typing import Any

FIG_CAPTION_RE = re.compile(r"^\s*(?:Fig(?:ure)?\.?|图)\s*([S]?\d+[A-Za-z]?)\s*[:.：\-–—]?\s*(.+)$", re.I)
TBL_CAPTION_RE = re.compile(r"^\s*(?:Table|Tab\.?|表)\s*([S]?\d+[A-Za-z]?)\s*[:.：\-–—]?\s*(.+)$", re.I)
SECTION_RE = re.compile(
    r"^(?:(\d+(?:\.\d+)*|[IVX]+)\.?\s+[A-Z\u4e00-\u9fff].{1,90}|"
    r"(?:Abstract|Introduction|Background|Related Work|Methods?|Methodology|Materials and Methods|"
    r"Experimental(?: Setup)?|Results?(?: and Discussion)?|Discussion|Limitations?|Conclusion(?:s)?|References|"
    r"摘要|引言|相关工作|方法|实验(?:设置)?|结果(?:与讨论)?|讨论|局限性?|结论|参考文献))\s*$",
    re.I,
)
NUMERIC_FACT_RE = re.compile(
    r"(?:\b\d+(?:\.\d+)?\s*(?:%|(?:±|\+/-|ms|s|min|h|Hz|kHz|MHz|GHz|nm|μm|um|mm|cm|m|K|°C|eV|meV|"
    r"kJ/mol|kcal/mol|MPa|GPa|Pa|bar|atm|mg|g|kg|mL|L|mol|M|mM|μM|dB|W|mW|V|mV|A|mA|GPU|×|x|fold)\b)|"
    r"\bp\s*[<≤=]\s*0?\.\d+\b|\b(?:R2|R\^2|AUC|F1|BLEU|RMSE|MAE|MSE|FID|PSNR|SSIM|Top-?1|mAP)\s*[=:]\s*\d+(?:\.\d+)?)",
    re.I,
)
EQ_NUM_RE = re.compile(r"\((\d+(?:\.\d+)?)\)\s*$")
SCHEMATIC_HINTS = (
    "schematic", "overview", "architecture", "framework", "pipeline", "workflow", "illustration", "diagram",
    "concept", "mechanism", "setup", "apparatus", "flowchart", "block diagram", "cartoon", "graphical abstract",
    "topology", "示意图", "架构", "框架", "流程", "原理图", "装置", "结构图", "框图", "概念图",
)
DATA_PLOT_HINTS = (
    "accuracy", "performance", "comparison", "ablation", "curve", "plot", "distribution", "measured",
    "experimental", "error bar", "vs.", "versus", "spectrum", "spectra", "yield", "efficiency", "loss",
    "latency", "throughput", "correlation", "regression", "sem", "tem", "xrd", "ftir", "nmr", "raman",
    "xps", "tga", "dsc", "uv-vis", "roc", "confusion matrix", "scatter", "bar chart", "box plot", "heatmap",
    "micrograph", "permeance", "selectivity", "conversion", "stability", "benchmark",
    "实验", "曲线", "对比", "分布", "消融", "光谱", "准确率", "误差", "实测", "电镜", "表征", "热图",
)
PROPOSED_RE = re.compile(
    r"\b(?:our(?:s|\s+(?:method|model|framework|approach|system|catalyst|membrane|design|algorithm))|"
    r"we\s+(?:propose|introduce|present|develop|achieve|obtain|demonstrate)|proposed|this\s+(?:work|paper|study))\b|"
    r"(?:本文|所提|我们提出|本研究|本方法|本模型)",
    re.I,
)
BASELINE_RE = re.compile(
    r"\b(?:baselines?|prior\s+work|previous(?:ly)?|existing|conventional|state-of-the-art|sota|"
    r"et\s+al\.|compared\s+(?:with|to|against)|outperforms?|surpasses?|vs\.|versus|"
    r"commercial|benchmark|reference\s+method|control\s+group)\b|\[\d+(?:\s*[-,]\s*\d+)*\]|"
    r"(?:基线|现有方法|传统方法|对比方法|对照组|已有工作|文献)",
    re.I,
)
ABLATION_RE = re.compile(r"\b(?:w/o|without|ablation|variant|no\s+[a-z]+)\b|(?:消融|去除|无.+模块)", re.I)


def classify_visual_kind(caption: str) -> tuple[str, str]:
    low = caption.lower()
    s_sc = sum(1 for k in SCHEMATIC_HINTS if k in low)
    d_sc = sum(1 for k in DATA_PLOT_HINTS if k in low)
    if d_sc > s_sc and d_sc > 0:
        return "experimental_data_plot", "[Experimental Data]"
    if s_sc > d_sc and s_sc > 0:
        return "schematic_or_diagram", "[Schematic]"
    if s_sc > 0 and d_sc > 0:
        return "mixed_schematic_and_data", "[Mixed Schematic + Data]"
    return "unclassified_figure", "[Unclassified — Verify Visual]"


def detect_proposed_methods(blocks: list[dict[str, Any]]) -> list[str]:
    cands, seen = [], set()
    stop = {"the", "our", "this", "new", "novel", "method", "model", "approach", "framework", "system", "paper", "study", "table", "figure", "fig"}

    def add(name: str) -> None:
        c = name.strip(" .,;:()[]{}\"'")
        if 2 <= len(c) <= 32 and c.lower() not in stop and c.lower() not in seen:
            seen.add(c.lower())
            cands.append(c)

    sample = "\n".join(b["text"] for b in blocks[:12])
    if blocks:
        m = re.match(r"^([A-Za-z][A-Za-z0-9\-_]{2,24})\s*[:：—–-]\s+", blocks[0]["text"].splitlines()[0].strip())
        if m:
            add(m.group(1))
    for pat in (
        r"(?:we\s+(?:propose|introduce|present|develop|design)|proposed|our)\s+(?:a\s+|an\s+|the\s+)?(?:novel\s+)?(?:method|model|framework|architecture|catalyst|membrane|algorithm|system)?\s*(?:named|called)?\s*([A-Z][A-Za-z0-9\-_+]{2,24})\b",
        r"\b([A-Z][A-Za-z0-9\-_+]{2,24})\s*\((?:ours|proposed)\)",
        r"(?:本文提出|我们提出)(?:了)?(?:一种)?[^，。；\n]{0,16}?([A-Za-z][A-Za-z0-9\-_+]{2,24})",
    ):
        for m in re.finditer(pat, sample):
            add(m.group(1))
    return cands[:5]


def classify_fact_attribution(sentence: str, section: str, proposed_names: list[str]) -> str:
    sec_l = section.lower()
    has_p = bool(PROPOSED_RE.search(sentence)) or any(re.search(rf"\b{re.escape(n)}\b", sentence) for n in proposed_names)
    has_b = bool(BASELINE_RE.search(sentence))
    if any(k in sec_l for k in ("related work", "background", "相关工作")):
        return "comparison_proposed_vs_baseline" if has_p else "baseline_or_prior_work"
    if has_p and has_b:
        return "comparison_proposed_vs_baseline"
    return "proposed_method" if has_p else ("baseline_or_prior_work" if has_b else "context_dependent")


def tag_table_rows_attribution(rows: list[list[str]], proposed_names: list[str]) -> list[dict[str, Any]]:
    tagged = []
    for idx, row in enumerate(rows):
        if idx == 0:
            tagged.append({"row_index": 0, "attribution": "header", "cells": row})
            continue
        lead, joined = (row[0] if row else "").strip(), " ".join(row)
        if ABLATION_RE.search(lead):
            attr = "ablation_variant"
        elif PROPOSED_RE.search(lead) or any(re.search(rf"\b{re.escape(n)}\b", lead) for n in proposed_names) or "(ours)" in lead.lower():
            attr = "proposed_method"
        elif BASELINE_RE.search(joined) or (lead and not any(k in lead.lower() for k in ("ours", "proposed", "本文"))):
            attr = "baseline_or_prior_work"
        else:
            attr = "unclassified"
        tagged.append({"row_index": idx, "attribution": attr, "cells": row})
    if not any(r["attribution"] == "proposed_method" for r in tagged) and not any(BASELINE_RE.search(" ".join(r["cells"])) for r in tagged):
        for r in tagged:
            if r["attribution"] == "baseline_or_prior_work":
                r["attribution"] = "unclassified"
    return tagged


def clean_hyphenation(text: str) -> str:
    return re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]+\n", "\n", re.sub(r"(\w)-\n(\w)", r"\1\2", text))).strip()


def sort_blocks_reading_order(blocks: list[dict[str, Any]], page_width: float) -> list[dict[str, Any]]:
    if not blocks:
        return []
    mid, full_t = page_width * 0.5, page_width * 0.58
    ann = []
    for b in blocks:
        x0, y0, x1, y1 = b["bbox"]
        col = 0 if ((x1 - x0) >= full_t or (x0 < mid * 0.85 and x1 > mid * 1.15)) else (1 if (x0 + x1) / 2.0 < mid else 2)
        ann.append((b, col, y0, y1, x0))
    if not (any(c == 1 for _, c, *_ in ann) and any(c == 2 for _, c, *_ in ann)):
        return [b for b, *_ in sorted(ann, key=lambda t: (round(t[2] / 6.0), t[4]))]
    full_b = sorted([t for t in ann if t[1] == 0], key=lambda t: t[2])
    col_b = [t for t in ann if t[1] != 0]
    ordered, y_cur = [], -1e9
    for fb in full_b:
        band = [cb for cb in col_b if y_cur <= cb[2] < fb[2]]
        ordered.extend([t[0] for t in sorted([cb for cb in band if cb[1] == 1], key=lambda t: (t[2], t[4]))])
        ordered.extend([t[0] for t in sorted([cb for cb in band if cb[1] == 2], key=lambda t: (t[2], t[4]))])
        ordered.append(fb[0])
        y_cur = fb[2]
    tail = [cb for cb in col_b if cb[2] >= y_cur]
    ordered.extend([t[0] for t in sorted([cb for cb in tail if cb[1] == 1], key=lambda t: (t[2], t[4]))])
    ordered.extend([t[0] for t in sorted([cb for cb in tail if cb[1] == 2], key=lambda t: (t[2], t[4]))])
    return ordered


def extract_figure_crops_pymupdf(doc: Any, figures: list[dict[str, Any]], fig_dir: Path, dpi: int = 200) -> list[dict[str, Any]]:
    import pymupdf

    fig_dir.mkdir(parents=True, exist_ok=True)
    extracted = []
    for fig in figures:
        page = doc[fig["page"] - 1]
        rect, cap_r = page.rect, pymupdf.Rect(*fig["bbox"])
        out_png = fig_dir / f"fig_{re.sub(r'[^A-Za-z0-9_-]', '', str(fig['figure_id']))}_p{fig['page']:02d}.png"
        img_rects = [pymupdf.Rect(i["bbox"]) for i in page.get_image_info(xrefs=True) if i.get("bbox") and pymupdf.Rect(i["bbox"]).width >= 50 and pymupdf.Rect(i["bbox"]).height >= 40]
        draw_rects = [d["rect"] for d in (page.get_drawings() or []) if d.get("rect") and d["rect"].width > 5 and d["rect"].height > 5]

        def near_imgs(above: bool) -> list[Any]:
            return [
                r for r in img_rects
                if (min(r.x1, cap_r.x1) - max(r.x0, cap_r.x0) > 20 or r.width > rect.width * 0.45)
                and ((r.y1 <= cap_r.y0 + 18 and cap_r.y0 - r.y1 < rect.height * 0.55) if above else (r.y0 >= cap_r.y1 - 18 and r.y0 - cap_r.y1 < rect.height * 0.45))
            ]

        cands = near_imgs(True) or near_imgs(False)
        clip, method = None, "unextracted_no_clear_visual_region"
        if cands:
            u = cands[0]
            for r in cands[1:]:
                u = u | r
            clip = pymupdf.Rect(max(rect.x0 + 6, u.x0 - 6), max(rect.y0 + 6, u.y0 - 6), min(rect.x1 - 6, u.x1 + 6), min(rect.y1 - 6, u.y1 + 6))
            method = "embedded_image_cluster_crop"
        else:
            vc = [r for r in draw_rects if r.y1 <= cap_r.y0 + 12 and r.y0 >= max(rect.y0 + 20, cap_r.y0 - rect.height * 0.48) and (min(r.x1, cap_r.x1 + 40) - max(r.x0, cap_r.x0 - 40) > 15)]
            if len(vc) >= 3:
                u = vc[0]
                for r in vc[1:]:
                    u = u | r
                if u.width >= 80 and u.height >= 50:
                    clip = pymupdf.Rect(max(rect.x0 + 8, u.x0 - 10), max(rect.y0 + 8, u.y0 - 10), min(rect.x1 - 8, u.x1 + 10), min(cap_r.y0 - 2, u.y1 + 8))
                    method = "vector_drawing_cluster_crop"

        if clip and clip.width >= 60 and clip.height >= 45:
            pix = page.get_pixmap(matrix=pymupdf.Matrix(dpi / 72.0, dpi / 72.0), clip=clip, alpha=False)
            pix.save(str(out_png))
            fig.update({"image_path": str(out_png), "image_width_px": pix.width, "image_height_px": pix.height, "aspect_ratio": round(pix.width / max(pix.height, 1), 3), "extraction_method": method})
            extracted.append({"figure_id": fig["figure_id"], "page": fig["page"], "image_path": str(out_png), "width_px": pix.width, "height_px": pix.height, "aspect_ratio": fig["aspect_ratio"], "method": method})
        else:
            fig["image_path"], fig["extraction_method"] = None, method
    return extracted


def extract_pdf_pymupdf(pdf_path: Path, out_dir: Path, dpi: int = 200) -> dict[str, Any]:
    import pymupdf

    try:
        doc = pymupdf.open(str(pdf_path))
    except Exception as exc:
        return {"status": "failed", "error": f"corrupt_or_unreadable: {exc}", "pages": []}
    if doc.is_encrypted:
        return {"status": "failed", "error": "encrypted_requires_password", "pages": []}
    if len(doc) == 0:
        return {"status": "failed", "error": "empty_file", "pages": []}

    raw_pages, edge_ctr, all_fonts = [], Counter(), []
    for p_idx, page in enumerate(doc, start=1):
        pw, ph = page.rect.width, page.rect.height
        max_cov = max((((pymupdf.Rect(im["bbox"]).width * pymupdf.Rect(im["bbox"]).height) / max(1.0, pw * ph)) for im in page.get_image_info(xrefs=True) if im.get("bbox")), default=0.0)
        blocks = []
        for blk in page.get_text("dict").get("blocks", []):
            if blk.get("type") != 0:
                continue
            lines_t, max_f = [], 0.0
            for ln in blk.get("lines", []):
                sp_t = []
                for sp in ln.get("spans", []):
                    t = sp.get("text", "")
                    if t:
                        sp_t.append(t)
                        sz = float(sp.get("size", 0.0))
                        max_f = max(max_f, sz)
                        if len(t.strip()) > 3:
                            all_fonts.append(sz)
                if "".join(sp_t).strip():
                    lines_t.append("".join(sp_t).strip())
            txt = clean_hyphenation("\n".join(lines_t))
            if not txt:
                continue
            bbox = [round(float(x), 1) for x in blk["bbox"]]
            if bbox[1] < ph * 0.08 or bbox[3] > ph * 0.92:
                edge_ctr[re.sub(r"\d+", "#", txt.splitlines()[0].strip())] += 1
            blocks.append({"text": txt, "bbox": bbox, "max_font_pt": round(max_f, 1)})
        raw_pages.append({"page": p_idx, "width": pw, "height": ph, "blocks": blocks, "image_count": len(page.get_images()), "max_img_coverage": round(max_cov, 3)})

    body_med = statistics.median(all_fonts) if all_fonts else 10.0
    rep_edges = {k for k, v in edge_ctr.items() if len(doc) >= 3 and v >= max(2, int(len(doc) * 0.5))}

    pages_out, all_blks, sections, figures, tables, equations, raw_facts, ocr_rec, ocr_reasons, uncertainty = [], [], [], [], [], [], [], [], {}, []
    cur_sec = "Front Matter"

    for rp in raw_pages:
        pno, pw, ph = rp["page"], rp["width"], rp["height"]
        filtered = [b for b in rp["blocks"] if not ((b["bbox"][1] < ph * 0.08 or b["bbox"][3] > ph * 0.92) and (re.sub(r"\d+", "#", b["text"].splitlines()[0].strip()) in rep_edges or re.fullmatch(r"\d{1,4}", b["text"].splitlines()[0].strip())))]
        ordered = sort_blocks_reading_order(filtered, pw)
        plen = sum(len(b["text"]) for b in ordered)
        joined_p = " ".join(b["text"] for b in ordered)
        garble = round((joined_p.count("\ufffd") + len(re.findall(r"\(cid:\d+\)", joined_p))) / max(len(joined_p), 1), 4) if joined_p else 0.0

        pstatus = "text"
        if garble >= 0.05:
            pstatus, ocr_reasons[str(pno)] = "garbled_font_layer", f"garble_ratio={garble}"
            ocr_rec.append(pno)
        elif (plen < 40 and rp["image_count"] > 0) or (plen < 120 and rp["max_img_coverage"] >= 0.35):
            pstatus, ocr_reasons[str(pno)] = "low_text_density_or_scanned", f"chars={plen}, max_img_coverage={rp['max_img_coverage']}"
            ocr_rec.append(pno)
        elif plen == 0:
            pstatus = "empty"

        pblks = []
        for b_idx, b in enumerate(ordered, start=1):
            bid, txt = f"p{pno:02d}_b{b_idx:03d}", b["text"]
            fl = txt.splitlines()[0].strip()
            typo_h = b_idx > 1 and len(txt) <= 80 and "\n" not in txt and b["max_font_pt"] >= body_med * 1.15 and not fl.endswith(".") and not FIG_CAPTION_RE.match(fl) and not TBL_CAPTION_RE.match(fl)
            if (len(fl) <= 100 and SECTION_RE.match(fl)) or typo_h:
                cur_sec = fl
                sections.append({"section": cur_sec, "page": pno, "block_id": bid})
            flat = txt.replace("\n", " ")
            if (mf := FIG_CAPTION_RE.match(flat)):
                vk, vb = classify_visual_kind(mf.group(0).strip())
                figures.append({"figure_id": f"Fig. {mf.group(1)}", "figure_num": mf.group(1), "page": pno, "block_id": bid, "bbox": b["bbox"], "caption": mf.group(0).strip()[:500], "visual_kind": vk, "visual_badge": vb})
            if (mt := TBL_CAPTION_RE.match(flat)):
                tables.append({"table_id": f"Table {mt.group(1)}", "table_num": mt.group(1), "page": pno, "block_id": bid, "bbox": b["bbox"], "caption": mt.group(0).strip()[:500], "rows": []})
            if EQ_NUM_RE.search(txt) and len(txt) < 240 and any(ch in txt for ch in ("=", "∑", "∫", "+", "−", "/", "α", "β", "λ", "Δ")):
                em = EQ_NUM_RE.search(txt)
                equations.append({"eq_id": f"Eq. ({em.group(1)})" if em else f"Eq_{bid}", "page": pno, "block_id": bid, "text": txt[:240]})
            for sent in re.split(r"(?<=[.!?。！？])\s+", flat):
                sent = sent.strip()
                if 20 <= len(sent) <= 300 and NUMERIC_FACT_RE.search(sent):
                    raw_facts.append({"page": pno, "block_id": bid, "section": cur_sec, "quote": sent})
            rec = {"block_id": bid, "section": cur_sec, "bbox": b["bbox"], "max_font_pt": b["max_font_pt"], "text": txt}
            pblks.append(rec)
            all_blks.append(rec)

        try:
            page_obj = doc[pno - 1]
            if hasattr(page_obj, "find_tables"):
                with contextlib.redirect_stdout(io.StringIO()):
                    ftbls = page_obj.find_tables()
                for t_idx, ft in enumerate(ftbls.tables, start=1):
                    rows = ft.extract()
                    if not rows or len(rows) < 2:
                        continue
                    crows = [[(c or "").replace("\n", " ").strip() for c in r] for r in rows][:25]
                    tgt = next((t for t in tables if t["page"] == pno and not t["rows"]), None)
                    if tgt is not None:
                        tgt["rows"] = crows
                    else:
                        tables.append({"table_id": f"Table_p{pno:02d}_{t_idx}", "table_num": f"p{pno}_{t_idx}", "page": pno, "block_id": f"p{pno:02d}_t{t_idx:02d}", "bbox": [round(float(x), 1) for x in ft.bbox], "caption": "", "rows": crows})
        except Exception:
            pass
        pages_out.append({"page": pno, "status": pstatus, "garble_ratio": garble, "char_count": plen, "image_count": rp["image_count"], "max_img_coverage": rp["max_img_coverage"], "blocks": pblks})

    proposed = detect_proposed_methods(all_blks)
    facts = [{**nf, "attribution": classify_fact_attribution(nf["quote"], nf["section"], proposed)} for nf in raw_facts[:120]]
    for t in tables:
        if t.get("rows"):
            t["row_attributions"] = tag_table_rows_attribution(t["rows"], proposed)
    ext_figs = extract_figure_crops_pymupdf(doc, figures, out_dir / "figures", dpi=dpi)

    if ocr_rec:
        uncertainty.append({"target": f"pages {ocr_rec}", "reason": "low_text_density_scanned_or_garbled", "details": f"Pages {ocr_rec} have low selectable text or garbled fonts ({ocr_reasons}); do NOT guess illegible values—inspect OCR text or log gap honestly."})
    ocr_pages: dict[int, str] = {}
    if ocr_rec and shutil.which("tesseract"):
        ocr_dir = out_dir / "ocr_pages"
        ocr_dir.mkdir(parents=True, exist_ok=True)
        for pno in ocr_rec[:10]:
            png_p = ocr_dir / f"page_{pno:02d}.png"
            doc[pno - 1].get_pixmap(matrix=pymupdf.Matrix(250 / 72.0, 250 / 72.0), alpha=False).save(str(png_p))
            proc = subprocess.run(["tesseract", str(png_p), "stdout", "--psm", "6"], capture_output=True, text=True, timeout=30, check=False)
            if proc.returncode == 0 and proc.stdout.strip():
                ocr_pages[pno] = proc.stdout.strip()
    doc.close()
    return _finalize("pymupdf", pdf_path, pages_out, sections, figures, ext_figs, tables, equations, facts, proposed, ocr_rec, ocr_reasons, ocr_pages, uncertainty)


def _parse_md_table(para: str) -> list[list[str]]:
    lns = [ln.strip() for ln in para.splitlines() if ln.strip()]
    if len(lns) < 2 or "|" not in lns[0] or not re.match(r"^\|?[\s:\-|]+\|?$", lns[1]):
        return []
    rows = [[c.strip() for c in ln.strip("|").split("|")] for i, ln in enumerate(lns) if i != 1]
    return [r for r in rows if any(r)] if len(rows) >= 2 else []


def extract_text_or_json(source_path: Path) -> dict[str, Any]:
    raw = source_path.read_text(encoding="utf-8", errors="replace")
    paras, pre_tables = [], []
    if source_path.suffix.lower() == ".json":
        try:
            obj = json.loads(raw)
            if isinstance(obj, dict):
                if obj.get("title"):
                    paras.append(str(obj["title"]))
                if obj.get("abstract"):
                    paras += ["## Abstract", str(obj["abstract"])]
                for sec in obj.get("sections", []) if isinstance(obj.get("sections"), list) else []:
                    if isinstance(sec, dict):
                        if sec.get("heading") or sec.get("title"):
                            paras.append(f"## {sec.get('heading') or sec.get('title')}")
                        if sec.get("text") or sec.get("content"):
                            paras.append(str(sec.get("text") or sec.get("content")))
                for fig in obj.get("figures", []) if isinstance(obj.get("figures"), list) else []:
                    if isinstance(fig, dict) and fig.get("caption"):
                        paras.append(f"{fig.get('id') or fig.get('figure_id') or 'Fig. 1'}: {fig['caption']}")
                for it, tbl in enumerate(obj.get("tables", []) if isinstance(obj.get("tables"), list) else [], start=1):
                    if isinstance(tbl, dict):
                        tid = str(tbl.get("id") or tbl.get("table_id") or f"Table {it}")
                        hdr = [str(c) for c in (tbl.get("headers") or [])]
                        rws = [[str(c) for c in r] for r in (tbl.get("rows") or [])]
                        pre_tables.append({"table_id": tid, "table_num": re.sub(r"[^0-9A-Za-z]", "", tid.replace("Table", "")) or str(it), "page": int(tbl.get("page", 1)), "block_id": f"p01_t{it:02d}", "bbox": [0, 0, 0, 0], "caption": str(tbl.get("caption") or tid), "rows": ([hdr] if hdr else []) + rws})
            if not paras:
                paras = [p.strip() for p in re.split(r"\n\s*\n", json.dumps(obj, indent=2, ensure_ascii=False)) if p.strip()]
        except Exception:
            paras = [p.strip() for p in re.split(r"\n\s*\n", raw) if p.strip()]
    else:
        paras = [p.strip() for p in re.split(r"\n\s*\n", raw) if p.strip()]

    blocks, sections, figures, tables, equations, raw_facts, cur_sec = [], [], [], list(pre_tables), [], [], "Document"
    for idx, para in enumerate(paras, start=1):
        bid, fl = f"p01_b{idx:03d}", para.splitlines()[0].lstrip("# ").strip()
        if para.startswith("#") or (len(fl) <= 100 and SECTION_RE.match(fl)):
            cur_sec = fl
            sections.append({"section": cur_sec, "page": 1, "block_id": bid})
        md_rows = _parse_md_table(para)
        if md_rows:
            tgt = next((t for t in reversed(tables) if not t.get("rows")), None)
            if tgt is not None:
                tgt["rows"] = md_rows[:25]
            else:
                tn = str(len(tables) + 1)
                tables.append({"table_id": f"Table {tn}", "table_num": tn, "page": 1, "block_id": bid, "bbox": [0, 0, 0, 0], "caption": f"Table {tn} ({cur_sec})", "rows": md_rows[:25]})
        else:
            flat = para.replace("\n", " ")
            if (mf := FIG_CAPTION_RE.match(flat)):
                vk, vb = classify_visual_kind(mf.group(0).strip())
                figures.append({"figure_id": f"Fig. {mf.group(1)}", "figure_num": mf.group(1), "page": 1, "block_id": bid, "bbox": [0, 0, 0, 0], "caption": mf.group(0).strip()[:500], "visual_kind": vk, "visual_badge": vb, "image_path": None})
            if (mt := TBL_CAPTION_RE.match(flat)):
                tables.append({"table_id": f"Table {mt.group(1)}", "table_num": mt.group(1), "page": 1, "block_id": bid, "bbox": [0, 0, 0, 0], "caption": mt.group(0).strip()[:500], "rows": []})
            if ("$$" in para or EQ_NUM_RE.search(para)) and len(para) < 280:
                em = EQ_NUM_RE.search(para)
                equations.append({"eq_id": f"Eq. ({em.group(1)})" if em else f"Eq. ({len(equations) + 1})", "page": 1, "block_id": bid, "text": flat[:240]})
            for sent in re.split(r"(?<=[.!?。！？])\s+", flat):
                sent = sent.strip()
                if 20 <= len(sent) <= 300 and NUMERIC_FACT_RE.search(sent):
                    raw_facts.append({"page": 1, "block_id": bid, "section": cur_sec, "quote": sent})
        blocks.append({"block_id": bid, "section": cur_sec, "bbox": [0, 0, 0, 0], "max_font_pt": 11.0, "text": para})

    proposed = detect_proposed_methods(blocks)
    facts = [{**nf, "attribution": classify_fact_attribution(nf["quote"], nf["section"], proposed)} for nf in raw_facts[:120]]
    for t in tables:
        if t.get("rows"):
            t["row_attributions"] = tag_table_rows_attribution(t["rows"], proposed)
    return _finalize("text_json_parser", source_path, [{"page": 1, "status": "text", "garble_ratio": 0.0, "char_count": len(raw), "image_count": 0, "blocks": blocks}], sections, figures, [], tables, equations, facts, proposed, [], {}, {}, [])


def _finalize(backend: str, src: Path, pages: list, sections: list, figures: list, ext_figs: list, tables: list, eqs: list, facts: list, proposed: list, ocr_rec: list, ocr_reasons: dict, ocr_pages: dict, unc: list) -> dict[str, Any]:
    return {
        "status": "completed", "backend": backend, "source_file": str(src), "page_count": len(pages),
        "proposed_method_candidates": proposed, "pages": pages, "sections": sections, "figures": figures,
        "extracted_figure_files": ext_figs, "tables": tables, "equations": eqs, "numeric_facts": facts,
        "attribution_counts": dict(Counter(nf.get("attribution", "context_dependent") for nf in facts)),
        "ocr_recommended_pages": ocr_rec, "ocr_page_reasons": ocr_reasons, "ocr_text_by_page": ocr_pages, "uncertainty": unc,
    }


def write_digest_markdown(index: dict[str, Any], out_md: Path, max_chars: int = 44000) -> None:
    lines = [
        f"# Paper Digest (`{Path(index.get('source_file', 'unknown')).name}`)",
        f"- Backend: `{index.get('backend')}` | Pages: `{index.get('page_count', 0)}` | Proposed method candidates: `{index.get('proposed_method_candidates', [])}`",
    ]
    if index.get("ocr_recommended_pages"):
        lines.append(f"- **OCR Alert**: Low-text/scanned/garbled pages `{index['ocr_recommended_pages']}` ({index.get('ocr_page_reasons', {})}) — do NOT guess illegible numbers; check `ocr_text_by_page` or log gap in `uncertainty`.")

    lines += ["", "## Section Outline"] + [f"- `[{s['block_id']}]` (p.{s['page']}) {s['section']}" for s in index.get("sections", [])]
    lines += ["", "## Figure Registry (Respect `[Schematic]` vs `[Experimental Data]`)"]
    for f in index.get("figures", []):
        crop = f" | crop: `{f['image_path']}` ({f.get('image_width_px')}x{f.get('image_height_px')}, ar={f.get('aspect_ratio')})" if f.get("image_path") else " | crop: none"
        lines.append(f"- **{f['figure_id']}** {f.get('visual_badge', '')} `[{f['block_id']}]` (p.{f['page']}, kind=`{f['visual_kind']}`){crop}: {f['caption']}")
    if not index.get("figures"):
        lines.append("- (No numbered figure captions detected)")

    lines += ["", "## Table Registry (Row Attribution: `[PROPOSED]` vs `[BASELINE]`)"]
    for t in index.get("tables", []):
        lines.append(f"- **{t['table_id']}** `[{t['block_id']}]` (p.{t['page']}, rows={len(t.get('rows') or [])}): {t['caption']}")
        for tr in (t.get("row_attributions") or [{"attribution": "", "cells": r} for r in (t.get("rows") or [])])[:6]:
            b = {"proposed_method": "[PROPOSED]", "baseline_or_prior_work": "[BASELINE]", "ablation_variant": "[ABLATION]"}.get(tr.get("attribution", ""), "")
            lines.append(f"  {b} | " + " | ".join(str(c)[:36] for c in tr["cells"]) + " |")
    if not index.get("tables"):
        lines.append("- (No numbered tables detected)")

    if index.get("equations"):
        lines += ["", "## Key Equations"] + [f"- **{e['eq_id']}** `[{e['block_id']}]` (p.{e['page']}): {e['text']}" for e in index["equations"][:15]]

    nfs = index.get("numeric_facts", [])
    if nfs:
        lines += ["", "## Attribution Guard: Proposed Method vs. Baselines / Prior Work"]
        for hdr, key in (("### Proposed Method Metrics", "proposed_method"), ("### Direct Comparisons (Proposed vs. Baseline — verify subject)", "comparison_proposed_vs_baseline"), ("### Baselines / Prior Work (DO NOT attribute to proposed method)", "baseline_or_prior_work")):
            grp = [nf for nf in nfs if nf.get("attribution") == key]
            if grp:
                lines.append(hdr)
                lines.extend(f"- `[{nf['block_id']}]` (p.{nf['page']}, {nf['section']}): {nf['quote']}" for nf in grp[:14])

    lines += ["", "## Reading-Order Body Blocks"]
    total = sum(len(x) for x in lines)
    for page in index.get("pages", []):
        lines.append(f"\n### Page {page['page']} (`{page['status']}`)")
        for blk in page.get("blocks", []):
            entry = f"[{blk['block_id']}] {blk['text']}"
            if total + len(entry) > max_chars:
                lines.append("\n... [Digest truncated; read paper_index.json for remaining blocks]")
                out_md.write_text("\n".join(lines) + "\n", encoding="utf-8")
                return
            lines.append(entry)
            total += len(entry)
    out_md.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Extract structured paper digest, figures, tables, equations, and attribution guards.")
    parser.add_argument("source")
    parser.add_argument("--out-dir", default="/app/work/paper")
    parser.add_argument("--dpi", type=int, default=200)
    args = parser.parse_args()

    src, out_dir = Path(args.source), Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    if not src.exists():
        res: dict[str, Any] = {"status": "failed", "error": f"missing_file: {src}"}
    elif src.suffix.lower() == ".pdf":
        try:
            import pymupdf  # noqa: F401
            res = extract_pdf_pymupdf(src, out_dir, dpi=args.dpi)
        except Exception:
            if shutil.which("pdftotext"):
                txt_out = out_dir / "pdftotext_raw.txt"
                subprocess.run(["pdftotext", "-layout", str(src), str(txt_out)], check=False)
                res = extract_text_or_json(txt_out)
                res["backend"], res["source_file"] = "pdftotext_fallback", str(src)
            else:
                res = {"status": "failed", "error": "no_pdf_backend_available"}
    else:
        res = extract_text_or_json(src)

    index_path = out_dir / "paper_index.json"
    index_path.write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
    digest_path = out_dir / "paper_digest.md"
    if res.get("status") == "completed":
        write_digest_markdown(res, digest_path)

    print(json.dumps({
        "status": res.get("status"), "error": res.get("error"), "backend": res.get("backend"),
        "page_count": res.get("page_count", 0), "proposed_method_candidates": res.get("proposed_method_candidates", []),
        "sections_count": len(res.get("sections", [])),
        "figures_detected": [{"id": f["figure_id"], "page": f["page"], "badge": f.get("visual_badge"), "kind": f["visual_kind"], "crop": f.get("image_path")} for f in res.get("figures", [])],
        "tables_detected": [{"id": t["table_id"], "page": t["page"], "rows": len(t.get("rows") or [])} for t in res.get("tables", [])],
        "equations_count": len(res.get("equations", [])), "attribution_counts": res.get("attribution_counts", {}),
        "ocr_recommended_pages": res.get("ocr_recommended_pages", []),
        "index_path": str(index_path), "digest_path": str(digest_path) if digest_path.exists() else None,
    }, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
