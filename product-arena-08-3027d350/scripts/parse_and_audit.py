#!/usr/bin/env python3
"""Fused multi-backend scientific parser, block-indexer, and structural auditor."""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

try:
    import pymupdf as fitz
except ImportError:
    fitz = None  # type: ignore

try:
    from bs4 import BeautifulSoup
except ImportError:
    BeautifulSoup = None  # type: ignore


HEADER_Y_FRAC = 0.055
FOOTER_Y_FRAC = 0.945


def normalize_span_text(spans: list[dict[str, Any]], base_size: float) -> str:
    """Reconstruct line text preserving sub/superscripts via font size & y-offset."""
    if not spans:
        return ""
    out: list[str] = []
    base_y = spans[0]["bbox"][1]
    for sp in spans:
        txt = sp.get("text", "")
        if not txt:
            continue
        sz = sp.get("size", base_size)
        y0 = sp["bbox"][1]
        if sz < base_size * 0.82 and txt.strip():
            if y0 < base_y - 1.5:
                out.append(f"^{{{txt.strip()}}}")
            elif y0 > base_y + 1.5:
                out.append(f"_{{{txt.strip()}}}")
            else:
                out.append(txt)
        else:
            out.append(txt)
    return "".join(out)


def check_garble(text: str) -> tuple[bool, float]:
    """Detect replacement characters and control-character corruption."""
    if not text:
        return False, 0.0
    bad = sum(1 for c in text if c == "\ufffd" or (ord(c) < 32 and c not in "\n\r\t"))
    ratio = bad / max(len(text), 1)
    return (ratio >= 0.05 or "\ufffd" in text), round(ratio, 4)


def extract_printed_page(text: str) -> str | None:
    """Extract printed page label from header/footer text."""
    m = re.search(r"(?:Printed\s+Page|Page|p\.)\s*(\d+)", text, re.IGNORECASE)
    if m:
        return m.group(1)
    m2 = re.fullmatch(r"\s*(\d{1,4})\s*", text)
    return m2.group(1) if m2 else None


def grid_to_markdown(rows: list[list[str]]) -> str:
    """Render a 2D table grid to GitHub-flavored Markdown."""
    if not rows:
        return ""
    ncols = max(len(r) for r in rows)
    norm = [r + [""] * (ncols - len(r)) for r in rows]
    lines = [
        "| " + " | ".join(norm[0]) + " |",
        "| " + " | ".join(["---"] * ncols) + " |",
    ]
    for r in norm[1:]:
        lines.append("| " + " | ".join(r) + " |")
    return "\n".join(lines)


def parse_xml_doc(path: Path, doc_id: str) -> dict[str, Any]:
    """Parse JATS/TEI XML scientific article."""
    tree = ET.parse(str(path))
    root = tree.getroot()
    blocks: list[dict[str, Any]] = []
    equations: list[dict[str, Any]] = []
    sections: list[dict[str, Any]] = []
    idx = 0
    for elem in root.iter():
        tag = elem.tag.split("}")[-1].lower()
        txt = "".join(elem.itertext()).strip()
        if not txt:
            continue
        if tag in {"article-title", "title", "p", "abstract"}:
            idx += 1
            bid = f"{doc_id}:xml_b{idx:03d}"
            blocks.append({"block_id": bid, "page": 1, "printed_page": None, "bbox": [0, 0, 0, 0], "text": txt})
            if tag == "title":
                sections.append({"heading": txt[:100], "page": 1, "block_id": bid})
        elif tag == "disp-formula":
            idx += 1
            equations.append({"equation": txt, "page": 1, "block_id": f"{doc_id}:xml_b{idx:03d}"})
    return {
        "backend": "xml",
        "file": str(path),
        "pages": [{"page": 1, "printed_page": None, "blocks": blocks}],
        "sections": sections,
        "tables": [],
        "merged_tables": [],
        "equations": equations,
        "figures": [],
        "references": [],
        "uncertainty": [],
        "change_records": [f"Parsed XML document {path.name} via ElementTree"],
    }


def parse_html_doc(path: Path, doc_id: str) -> dict[str, Any]:
    """Parse HTML scientific document via BeautifulSoup."""
    html_text = path.read_text(encoding="utf-8", errors="replace")
    if BeautifulSoup is None:
        return {"error": "bs4_not_installed", "path": str(path)}
    soup = BeautifulSoup(html_text, "lxml") if "lxml" in sys.modules else BeautifulSoup(html_text, "html.parser")
    blocks: list[dict[str, Any]] = []
    tables: list[dict[str, Any]] = []
    sections: list[dict[str, Any]] = []
    for i, el in enumerate(soup.find_all(["h1", "h2", "h3", "p"]), 1):
        txt = el.get_text(" ", strip=True)
        if not txt:
            continue
        bid = f"{doc_id}:html_b{i:03d}"
        blocks.append({"block_id": bid, "page": 1, "printed_page": None, "bbox": [0, 0, 0, 0], "text": txt})
        if el.name in {"h1", "h2", "h3"}:
            sections.append({"heading": txt[:100], "page": 1, "block_id": bid})
    for t_i, tbl in enumerate(soup.find_all("table"), 1):
        rows = [
            [td.get_text(" ", strip=True) for td in tr.find_all(["th", "td"])]
            for tr in tbl.find_all("tr")
        ]
        rows = [r for r in rows if r]
        if rows:
            tables.append({"table_id": f"html_t{t_i:02d}", "page": 1, "rows": rows, "markdown": grid_to_markdown(rows)})
    return {
        "backend": "html",
        "file": str(path),
        "pages": [{"page": 1, "printed_page": None, "blocks": blocks}],
        "sections": sections,
        "tables": tables,
        "merged_tables": [
            {"merged_id": f"merged_{t['table_id']}", "pages": [1], "rows": t["rows"], "markdown": t["markdown"]}
            for t in tables
        ],
        "equations": [],
        "figures": [],
        "references": [],
        "uncertainty": [],
        "change_records": [f"Parsed HTML document {path.name} via BeautifulSoup"],
    }


def parse_tex_doc(path: Path, doc_id: str) -> dict[str, Any]:
    """Parse LaTeX (.tex) source for sections, equations, and bibitems."""
    raw = path.read_text(encoding="utf-8", errors="replace")
    blocks: list[dict[str, Any]] = []
    sections: list[dict[str, Any]] = []
    equations: list[dict[str, Any]] = []
    references: list[dict[str, Any]] = []
    for i, m in enumerate(re.finditer(r"\\(?:sub)*section\*?\{([^}]+)\}", raw), 1):
        bid = f"{doc_id}:tex_s{i:03d}"
        heading = m.group(1).strip()
        sections.append({"heading": heading, "page": 1, "block_id": bid})
        blocks.append({"block_id": bid, "page": 1, "printed_page": None, "bbox": [0, 0, 0, 0], "text": heading})
    for i, m in enumerate(re.finditer(r"\\begin\{equation\*?\}(.*?)\\end\{equation\*?\}", raw, re.S), 1):
        equations.append({"equation": m.group(1).strip(), "page": 1, "block_id": f"{doc_id}:tex_eq{i:03d}"})
    for i, m in enumerate(re.finditer(r"\\bibitem\{[^}]+\}([^\n]+)", raw), 1):
        references.append({"ref": m.group(1).strip(), "page": 1, "block_id": f"{doc_id}:tex_ref{i:03d}"})
    return {
        "backend": "tex",
        "file": str(path),
        "pages": [{"page": 1, "printed_page": None, "blocks": blocks}],
        "sections": sections,
        "tables": [],
        "merged_tables": [],
        "equations": equations,
        "figures": [],
        "references": references,
        "uncertainty": [],
        "change_records": [f"Parsed LaTeX source {path.name}"],
    }


def extract_pdf_tables(page: Any, page_num: int) -> list[dict[str, Any]]:
    """Extract booktabs/grid tables using horizontal drawing rules + word clustering."""
    h_ys: list[float] = []
    for d in page.get_drawings():
        for item in d.get("items", []):
            if item[0] == "l":
                p1, p2 = item[1], item[2]
                if abs(p1.y - p2.y) < 1.5 and abs(p1.x - p2.x) > 80:
                    h_ys.append(round(p1.y, 1))
    h_ys = sorted(set(h_ys))
    if len(h_ys) < 2:
        return []
    regions: list[list[float]] = []
    cur = [h_ys[0]]
    for y in h_ys[1:]:
        if y - cur[-1] < 45:
            cur.append(y)
        else:
            if len(cur) >= 2:
                regions.append(cur)
            cur = [y]
    if len(cur) >= 2:
        regions.append(cur)

    words = page.get_text("words")
    tables: list[dict[str, Any]] = []
    for idx, ys in enumerate(regions, 1):
        y_min, y_max = ys[0] - 2, ys[-1] + 2
        t_words = [w for w in words if w[1] >= y_min and w[3] <= y_max]
        if not t_words:
            continue
        rows_raw: list[list[tuple]] = []
        for w in sorted(t_words, key=lambda x: (x[1], x[0])):
            if not rows_raw or abs(w[1] - rows_raw[-1][0][1]) > 6:
                rows_raw.append([w])
            else:
                rows_raw[-1].append(w)
        grid: list[list[str]] = []
        for r in rows_raw:
            rs = sorted(r, key=lambda x: x[0])
            cells: list[str] = []
            cur_c = [rs[0][4]]
            px1 = rs[0][2]
            for w in rs[1:]:
                if w[0] - px1 > 14:
                    cells.append(" ".join(cur_c))
                    cur_c = [w[4]]
                else:
                    cur_c.append(w[4])
                px1 = w[2]
            cells.append(" ".join(cur_c))
            grid.append(cells)
        if grid:
            ncols = max(len(r) for r in grid)
            norm = [r + [""] * (ncols - len(r)) for r in grid]
            tables.append(
                {
                    "table_id": f"p{page_num:02d}_t{idx:02d}",
                    "page": page_num,
                    "bbox": [0.0, y_min, page.rect.width, y_max],
                    "rows": norm,
                    "markdown": grid_to_markdown(norm),
                }
            )
    return tables


def parse_pdf_doc(path: Path, doc_id: str, ocr_dir: Path, dpi: int) -> dict[str, Any]:
    """Deep span-aware PDF parser with two-column XY-Cut, table merge, and OCR fallback."""
    if fitz is None:
        return {"error": "pymupdf_not_installed", "path": str(path)}
    try:
        doc = fitz.open(str(path))
    except Exception as exc:
        return {"error": f"corrupt_or_unreadable: {exc}", "path": str(path)}
    if doc.needs_pass:
        doc.close()
        return {"error": "encrypted_requires_password", "path": str(path)}

    pages_out: list[dict[str, Any]] = []
    all_tables: list[dict[str, Any]] = []
    sections: list[dict[str, Any]] = []
    equations: list[dict[str, Any]] = []
    figures: list[dict[str, Any]] = []
    references: list[dict[str, Any]] = []
    uncertainty: list[dict[str, Any]] = []
    change_records: list[str] = []
    tesseract_bin = shutil.which("tesseract")

    for p_idx in range(len(doc)):
        pnum = p_idx + 1
        page = doc[p_idx]
        pw, ph = page.rect.width, page.rect.height
        raw_text = page.get_text("text") or ""
        imgs = page.get_images(full=True)
        garbled, gratio = check_garble(raw_text)
        is_scanned = len(raw_text.strip()) < 15 and len(imgs) > 0

        if is_scanned or garbled:
            ocr_dir.mkdir(parents=True, exist_ok=True)
            png_p = ocr_dir / f"{path.stem}_p{pnum:02d}.png"
            page.get_pixmap(dpi=dpi).save(str(png_p))
            reason = "scanned_or_image_page" if is_scanned else "garbled_font_layer"
            if not tesseract_bin:
                reason = "rendered_png_no_tesseract"
            uncertainty.append(
                {
                    "target": f"{path.name}:page_{pnum}",
                    "reason": reason,
                    "details": f"garble_ratio={gratio}, images={len(imgs)}",
                    "human_handoff": str(png_p),
                }
            )
            change_records.append(f"Rendered {path.name} p{pnum} -> {png_p.name} ({reason})")

        pdict = page.get_text("dict")
        sizes = [
            sp["size"]
            for blk in pdict.get("blocks", [])
            if blk.get("type") == 0
            for ln in blk.get("lines", [])
            for sp in ln.get("spans", [])
            if sp.get("text", "").strip()
        ]
        base_size = sorted(sizes)[len(sizes) // 2] if sizes else 10.0

        body_blocks: list[dict[str, Any]] = []
        printed_page: str | None = None
        for blk in pdict.get("blocks", []):
            if blk.get("type") != 0:
                continue
            x0, y0, x1, y1 = blk["bbox"]
            lines_txt = [normalize_span_text(ln.get("spans", []), base_size) for ln in blk.get("lines", [])]
            txt = re.sub(r"([A-Za-z])-\s*\n\s*([a-z])", r"\1\2", "\n".join(lines_txt).strip())
            if not txt:
                continue
            if y0 < ph * HEADER_Y_FRAC or y1 > ph * FOOTER_Y_FRAC:
                pp = extract_printed_page(txt)
                if pp:
                    printed_page = pp
                change_records.append(f"Stripped header/footer on p{pnum}")
                continue
            body_blocks.append({"bbox": [round(x0, 1), round(y0, 1), round(x1, 1), round(y1, 1)], "text": txt})

        mid = pw / 2.0
        left = [b for b in body_blocks if b["bbox"][2] <= mid + 20]
        right = [b for b in body_blocks if b["bbox"][0] >= mid - 20 and b not in left]
        span_b = [b for b in body_blocks if b not in left and b not in right]
        if left and right:
            col_top = min(b["bbox"][1] for b in left + right)
            top_s = sorted([b for b in span_b if b["bbox"][3] <= col_top + 10], key=lambda b: b["bbox"][1])
            bot_s = sorted([b for b in span_b if b not in top_s], key=lambda b: b["bbox"][1])
            ordered = top_s + sorted(left, key=lambda b: b["bbox"][1]) + sorted(right, key=lambda b: b["bbox"][1]) + bot_s
            change_records.append(f"Applied two-column ordering on p{pnum}")
        else:
            ordered = sorted(body_blocks, key=lambda b: (b["bbox"][1], b["bbox"][0]))

        numbered: list[dict[str, Any]] = []
        cur_sec = "Front Matter"
        for bi, blk in enumerate(ordered, 1):
            bid = f"{doc_id}:p{pnum:02d}_b{bi:03d}"
            txt = blk["text"]
            first_l = txt.splitlines()[0].strip()
            if re.match(r"^(\d+\.?\s+[A-Z]|Abstract$|References$)", first_l) and len(first_l) < 90:
                cur_sec = first_l
                sections.append({"heading": cur_sec, "page": pnum, "block_id": bid})
            numbered.append(
                {
                    "block_id": bid,
                    "page": pnum,
                    "printed_page": printed_page,
                    "section": cur_sec,
                    "bbox": blk["bbox"],
                    "text": txt,
                }
            )
            for ln in txt.splitlines():
                s_ln = ln.strip()
                if re.search(r"\(\d+\)\s*$", s_ln) and ("=" in s_ln or "^" in s_ln or "_" in s_ln):
                    equations.append({"equation": s_ln, "page": pnum, "block_id": bid})
                if re.match(r"^(Figure|Fig\.)\s+\d+", s_ln):
                    figures.append({"caption": s_ln, "page": pnum, "block_id": bid})
                if re.match(r"^\[\d+\]\s+", s_ln):
                    references.append({"ref": s_ln, "page": pnum, "block_id": bid})

        all_tables.extend(extract_pdf_tables(page, pnum))
        pages_out.append({"page": pnum, "printed_page": printed_page, "blocks": numbered})

    doc.close()

    merged_tables: list[dict[str, Any]] = []
    for t in all_tables:
        if (
            merged_tables
            and t["page"] == merged_tables[-1]["pages"][-1] + 1
            and len(t["rows"][0]) == len(merged_tables[-1]["rows"][0])
        ):
            extra = t["rows"][1:] if t["rows"][0] == merged_tables[-1]["rows"][0] else t["rows"]
            merged_tables[-1]["rows"].extend(extra)
            merged_tables[-1]["pages"].append(t["page"])
            merged_tables[-1]["markdown"] = grid_to_markdown(merged_tables[-1]["rows"])
            change_records.append(f"Merged continuation table {t['table_id']}")
        else:
            merged_tables.append(
                {
                    "merged_id": f"merged_{t['table_id']}",
                    "pages": [t["page"]],
                    "rows": list(t["rows"]),
                    "markdown": t["markdown"],
                }
            )

    return {
        "backend": "pymupdf_span",
        "file": str(path),
        "pages": pages_out,
        "sections": sections,
        "tables": all_tables,
        "merged_tables": merged_tables,
        "equations": equations,
        "figures": figures,
        "references": references,
        "uncertainty": uncertainty,
        "change_records": list(dict.fromkeys(change_records)),
    }


def audit_structures(
    blocks: list[dict[str, Any]],
    merged_tables: list[dict[str, Any]],
    equations: list[dict[str, Any]],
) -> dict[str, Any]:
    """Audit table rectangularity, formula balance, and token-matched text-vs-table discrepancies."""
    table_issues: list[str] = []
    for mt in merged_tables:
        widths = {len(r) for r in mt["rows"]}
        if len(widths) > 1:
            table_issues.append(f"{mt['merged_id']}: non-rectangular rows {widths}")

    eq_issues: list[str] = []
    for eq in equations:
        s = eq["equation"]
        if s.count("(") != s.count(")"):
            eq_issues.append(f"{eq['block_id']}: unbalanced parentheses")

    discrepancies: list[dict[str, Any]] = []
    text_claims: dict[str, tuple[str, dict[str, Any]]] = {}
    for b in blocks:
        for m in re.finditer(r"\b([A-Za-z]+/[A-Za-z]+|[A-Za-z_]{2,12})\s*=\s*(\d+(?:\.\d+)?)", b["text"]):
            key, val = m.group(1).lower(), m.group(2)
            text_claims[key] = (val, b)

    for mt in merged_tables:
        if len(mt["rows"]) < 2:
            continue
        headers = [h.lower() for h in mt["rows"][0]]
        for key, (tval, blk) in text_claims.items():
            for col_i, h in enumerate(headers):
                h_tokens = set(re.findall(r"[a-z]+/[a-z]+|[a-z0-9_]+", h))
                if key in h_tokens:
                    col_vals = [r[col_i] for r in mt["rows"][1:] if col_i < len(r)]
                    if col_vals and tval not in col_vals:
                        discrepancies.append(
                            {
                                "parameter": key,
                                "text_value": tval,
                                "text_block_id": blk["block_id"],
                                "table_id": mt["merged_id"],
                                "table_values": col_vals,
                            }
                        )

    return {
        "table_issues": table_issues,
        "equation_issues": eq_issues,
        "discrepancies": discrepancies,
        "passed": not table_issues and not eq_issues,
    }


def run_case(case_path: Path, input_dir: Path, work_dir: Path, out_dir: Path, dpi: int) -> dict[str, Any]:
    """Execute multi-backend parsing and structural auditing for a Harbor case."""
    work_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    case_data = json.loads(case_path.read_text(encoding="utf-8"))
    case_id = case_data.get("case_id", "unknown_case")
    required_fields = case_data.get("output_contract", {}).get("required_fields", [])

    parsed_docs: list[dict[str, Any]] = []
    uncertainty: list[dict[str, Any]] = []
    change_records: list[str] = []
    sources: list[dict[str, Any]] = []

    for idx, d in enumerate(case_data.get("documents", []), 1):
        raw_p = d.get("path", "")
        rel = raw_p.lstrip("/")
        if rel.startswith("input/"):
            rel = rel[len("input/") :]
        resolved = input_dir / rel
        if not resolved.exists():
            uncertainty.append(
                {
                    "target": raw_p,
                    "reason": "missing_input_file",
                    "details": f"File not found at {resolved}",
                    "human_handoff": str(resolved),
                }
            )
            continue
        ext = resolved.suffix.lower()
        doc_id = f"doc{idx:02d}"
        if ext == ".pdf":
            res = parse_pdf_doc(resolved, doc_id, work_dir / "ocr", dpi)
        elif ext == ".xml":
            res = parse_xml_doc(resolved, doc_id)
        elif ext in {".html", ".htm"}:
            res = parse_html_doc(resolved, doc_id)
        elif ext == ".tex":
            res = parse_tex_doc(resolved, doc_id)
        else:
            res = {"error": f"unsupported_extension: {ext}", "path": str(resolved)}

        if "error" in res:
            uncertainty.append(
                {"target": raw_p, "reason": res["error"], "details": str(resolved), "human_handoff": str(resolved)}
            )
            continue
        parsed_docs.append(res)
        uncertainty.extend(res["uncertainty"])
        change_records.extend(res["change_records"])
        for p in res["pages"]:
            for b in p["blocks"][:3]:
                sources.append(
                    {
                        "claim_or_field": "extracted_block",
                        "page": b["page"],
                        "printed_page": b["printed_page"],
                        "block_id": b["block_id"],
                        "quote": b["text"][:100],
                    }
                )

    all_blocks = [b for d in parsed_docs for p in d["pages"] for b in p["blocks"]]
    all_tables = [t for d in parsed_docs for t in d["tables"]]
    all_merged = [t for d in parsed_docs for t in d["merged_tables"]]
    all_eqs = [e for d in parsed_docs for e in d["equations"]]
    all_figs = [f for d in parsed_docs for f in d["figures"]]
    all_refs = [r for d in parsed_docs for r in d["references"]]
    all_secs = [s for d in parsed_docs for s in d["sections"]]

    audit = audit_structures(all_blocks, all_merged, all_eqs)
    for disc in audit["discrepancies"]:
        uncertainty.append(
            {
                "target": f"{disc['parameter']} ({disc['text_block_id']} vs {disc['table_id']})",
                "reason": "conflict_in_source",
                "details": f"Text reports {disc['text_value']}, table has {disc['table_values']}",
                "human_handoff": "Verify intended parameter value with original authors",
            }
        )

    (work_dir / "block_index.json").write_text(json.dumps(all_blocks, indent=2, ensure_ascii=False), encoding="utf-8")
    (work_dir / "audit_report.json").write_text(json.dumps(audit, indent=2, ensure_ascii=False), encoding="utf-8")

    md_parts: list[str] = []
    for d in parsed_docs:
        for p in d["pages"]:
            pp_tag = f" (Printed Page {p['printed_page']})" if p.get("printed_page") else ""
            md_parts.append(f"## Page {p['page']}{pp_tag}")
            for b in p["blocks"]:
                md_parts.append(f"[{b['block_id']}] {b['text']}")
        for mt in d["merged_tables"]:
            md_parts.append(f"### Table {mt['merged_id']}\n{mt.get('markdown', '')}")
    (work_dir / "parsed_document.md").write_text("\n\n".join(md_parts), encoding="utf-8")

    status = "completed"
    if not parsed_docs:
        status = "failed"
    elif uncertainty:
        status = "partial"

    result: dict[str, Any] = {
        "case_id": case_id,
        "status": status,
        "title": all_blocks[0]["text"].splitlines()[0] if all_blocks else None,
        "sections": all_secs,
        "reading_order_blocks": all_blocks,
        "tables": all_tables,
        "merged_tables": all_merged,
        "equations": all_eqs,
        "figures": all_figs,
        "references": all_refs,
        "extracted_content": md_parts,
        "discrepancies": audit["discrepancies"],
        "sources": sources,
        "uncertainty": uncertainty,
        "change_records": list(dict.fromkeys(change_records)),
    }
    for req in required_fields:
        result.setdefault(req, None)

    (out_dir / "result.json").write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    return result


def self_test() -> int:
    """Run deterministic multi-backend and structural audit self-test."""
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        in_d = t / "input"
        in_d.mkdir()
        (in_d / "sample.tex").write_text(
            "\\section{Intro}\n\\begin{equation}E=mc^2\\end{equation}\n\\bibitem{k1} Ref 1.\n",
            encoding="utf-8",
        )
        (in_d / "sample.html").write_text(
            "<html><body><h1>Title</h1><p>E/F = 0.80</p>"
            "<table><tr><th>E/F</th></tr><tr><td>0.85</td></tr></table></body></html>",
            encoding="utf-8",
        )
        case_p = in_d / "case.json"
        case_p.write_text(
            json.dumps(
                {
                    "case_id": "fused_self_test",
                    "documents": [
                        {"path": "/input/sample.tex", "type": "tex"},
                        {"path": "/input/sample.html", "type": "html"},
                    ],
                }
            ),
            encoding="utf-8",
        )
        res = run_case(case_p, in_d, t / "work", t / "output", dpi=150)
        assert res["case_id"] == "fused_self_test"
        assert res["status"] == "partial"  # conflict_in_source triggers partial
        assert len(res["equations"]) == 1
        assert len(res["tables"]) == 1
        assert len(res["discrepancies"]) == 1
        assert res["discrepancies"][0]["parameter"] == "e/f"
    print("parse_and_audit self-test PASSED")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Fused multi-backend scientific parser & structural auditor")
    parser.add_argument("--case", default="/input/case.json", help="Path to case.json")
    parser.add_argument("--input-dir", default="/input", help="Input directory")
    parser.add_argument("--work-dir", default="/app/work", help="Working directory")
    parser.add_argument("--out-dir", default="/app/output", help="Output directory")
    parser.add_argument("--dpi", type=int, default=300, help="OCR render DPI")
    parser.add_argument("--self-test", action="store_true", help="Run built-in self-test")
    args = parser.parse_args()

    if args.self_test:
        return self_test()

    res = run_case(Path(args.case), Path(args.input_dir), Path(args.work_dir), Path(args.out_dir), args.dpi)
    print(json.dumps({"case_id": res["case_id"], "status": res["status"], "discrepancies": len(res["discrepancies"])}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
