#!/usr/bin/env python3
"""Multi-format corpus ingestion with page, section, and table locators."""

from __future__ import annotations

import csv
import hashlib
import json
import pathlib
import re
import shutil
import subprocess
from typing import Any

SECTION_RE = re.compile(
    r"^(#{1,4}\s+.+|\d+(?:\.\d+)?\.\s+[A-Z][^\n]{2,90}|"
    r"(?:Abstract|Introduction|Experimental(?:\s+Methods|\s+Setup)?|Methods?|"
    r"Results(?:\s+and\s+Discussion)?|Key\s+Findings|Conclusions?(?:\s+and\s+Limitations)?|"
    r"Limitations?)\b[^\n]*)$"
)


def _slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")
    return slug[:40] or "section"


def _sha256_file(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _parse_pdf(path: pathlib.Path) -> tuple[str, list[dict[str, Any]], str]:
    with path.open("rb") as f:
        hdr = f.read(8)
    if not hdr.startswith(b"%PDF-"):
        return "corrupt", [], f"Invalid PDF header {hdr!r}"

    for backend in ("pymupdf", "pypdf", "pdfplumber", "pdftotext"):
        if backend == "pymupdf":
            try:
                import pymupdf  # type: ignore

                doc = pymupdf.open(str(path))
                pages = [{"page": i, "text": p.get_text("text") or ""} for i, p in enumerate(doc, 1)]
                doc.close()
                return "ok", pages, "pymupdf"
            except ImportError:
                continue
            except Exception as exc:
                return "corrupt", [], f"pymupdf error: {exc}"

        if backend == "pypdf":
            try:
                import pypdf  # type: ignore

                reader = pypdf.PdfReader(str(path))
                pages = [{"page": i, "text": p.extract_text() or ""} for i, p in enumerate(reader.pages, 1)]
                return "ok", pages, "pypdf"
            except ImportError:
                continue
            except Exception as exc:
                return "corrupt", [], f"pypdf error: {exc}"

        if backend == "pdfplumber":
            try:
                import pdfplumber  # type: ignore

                with pdfplumber.open(str(path)) as pdf:
                    pages = [{"page": i, "text": p.extract_text() or ""} for i, p in enumerate(pdf.pages, 1)]
                return "ok", pages, "pdfplumber"
            except ImportError:
                continue
            except Exception as exc:
                return "corrupt", [], f"pdfplumber error: {exc}"

        if backend == "pdftotext" and shutil.which("pdftotext"):
            try:
                res = subprocess.run(["pdftotext", str(path), "-"], capture_output=True, text=True, timeout=30, check=True)
                pages = [{"page": i, "text": t} for i, t in enumerate(res.stdout.split("\f"), 1) if t.strip()]
                return "ok", pages, "pdftotext"
            except Exception as exc:
                return "corrupt", [], f"pdftotext error: {exc}"

    return "corrupt", [], "No PDF backend available"


def _parse_docx(path: pathlib.Path) -> tuple[str, list[dict[str, Any]], str]:
    try:
        import docx  # type: ignore

        d = docx.Document(str(path))
        lines = [p.text for p in d.paragraphs if p.text.strip()]
        for tbl in d.tables:
            for row in tbl.rows:
                lines.append(" | ".join(c.text.strip() for c in row.cells))
        return "ok", [{"page": 1, "text": "\n".join(lines)}], "python-docx"
    except ImportError:
        return "corrupt", [], "python-docx not installed"
    except Exception as exc:
        return "corrupt", [], f"docx error: {exc}"


def _parse_xlsx(path: pathlib.Path) -> tuple[str, list[dict[str, Any]], str]:
    try:
        import openpyxl  # type: ignore

        wb = openpyxl.load_workbook(str(path), data_only=True, read_only=True)
        pages = []
        for idx, name in enumerate(wb.sheetnames, 1):
            ws = wb[name]
            rows = [f"## Sheet: {name}"]
            for r in ws.iter_rows(values_only=True):
                vals = [str(v) if v is not None else "" for v in r]
                if any(vals):
                    rows.append(" | ".join(vals))
            pages.append({"page": idx, "text": "\n".join(rows)})
        wb.close()
        return "ok", pages, "openpyxl"
    except ImportError:
        return "corrupt", [], "openpyxl not installed"
    except Exception as exc:
        return "corrupt", [], f"xlsx error: {exc}"


def _parse_csv(path: pathlib.Path) -> tuple[str, list[dict[str, Any]], str]:
    try:
        with path.open("r", encoding="utf-8", newline="") as f:
            reader = csv.reader(f)
            lines = [" | ".join(row) for row in reader if any(row)]
        return "ok", [{"page": 1, "text": "\n".join(lines)}], "csv"
    except Exception as exc:
        return "corrupt", [], f"csv error: {exc}"


def _parse_text(path: pathlib.Path) -> tuple[str, list[dict[str, Any]], str]:
    try:
        txt = path.read_text(encoding="utf-8")
        return "ok", [{"page": 1, "text": txt}], "utf-8"
    except UnicodeDecodeError:
        try:
            txt = path.read_text(encoding="latin-1")
            return "ok", [{"page": 1, "text": txt}], "latin-1"
        except Exception as exc:
            return "corrupt", [], f"decode error: {exc}"
    except OSError as exc:
        return "corrupt", [], f"read error: {exc}"


def _extract_tables_from_lines(lines: list[str], source_name: str, page: int, sec_slug: str) -> list[dict[str, Any]]:
    tables: list[dict[str, Any]] = []
    cur_rows: list[list[str]] = []
    t_idx = 0

    def flush_table() -> None:
        nonlocal t_idx, cur_rows
        if len(cur_rows) >= 2:
            t_idx += 1
            headers = cur_rows[0]
            data_rows = []
            for r_i, row in enumerate(cur_rows[1:], 1):
                if all(re.fullmatch(r"[-:]+", c.strip()) for c in row if c.strip()):
                    continue
                data_rows.append(
                    {
                        "row_idx": r_i,
                        "cells": row,
                        "locator": f"{source_name}#p{page}:sec={sec_slug}:table={t_idx}:row={r_i}",
                    }
                )
            if data_rows:
                tables.append(
                    {
                        "table_idx": t_idx,
                        "headers": headers,
                        "rows": data_rows,
                        "locator": f"{source_name}#p{page}:sec={sec_slug}:table={t_idx}",
                    }
                )
        cur_rows = []

    for ln in lines:
        if "|" in ln and ln.count("|") >= 2:
            cells = [c.strip() for c in ln.strip().strip("|").split("|")]
            cur_rows.append(cells)
        else:
            flush_table()
    flush_table()
    return tables


def _segment_document(pages: list[dict[str, Any]], source_name: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    sections: list[dict[str, Any]] = []
    tables: list[dict[str, Any]] = []
    cur_title = "Preamble"
    cur_page = 1
    cur_lines: list[str] = []

    def flush() -> None:
        if not cur_lines:
            return
        slug = _slugify(cur_title)
        loc = f"{source_name}#p{cur_page}:sec={slug}"
        sections.append(
            {
                "source": source_name,
                "section": cur_title,
                "slug": slug,
                "page": cur_page,
                "locator": loc,
                "text": "\n".join(cur_lines),
            }
        )
        tables.extend(_extract_tables_from_lines(cur_lines, source_name, cur_page, slug))

    for p in pages:
        pno = p["page"]
        for raw_ln in p["text"].splitlines():
            ln = raw_ln.strip()
            if not ln:
                continue
            if SECTION_RE.match(ln):
                flush()
                cur_title = ln.lstrip("#").strip()
                cur_page = pno
                cur_lines = []
            else:
                cur_lines.append(ln)
    flush()
    return sections, tables


def ingest_case(case_path: pathlib.Path, out_path: pathlib.Path) -> dict[str, Any]:
    case_dir = case_path.parent
    case_data = json.loads(case_path.read_text(encoding="utf-8"))
    task_path = case_dir / "task.md"
    task_text = task_path.read_text(encoding="utf-8") if task_path.exists() else ""

    sources: list[dict[str, Any]] = []
    all_sections: list[dict[str, Any]] = []
    all_tables: list[dict[str, Any]] = []

    for rel in case_data.get("materials", []):
        mpath = (case_dir / rel).resolve()
        fname = pathlib.Path(rel).name
        if not mpath.exists():
            sources.append({"path": rel, "name": fname, "health": "missing", "pages": 0, "parser": "none", "sha256": "", "note": "File not found"})
            continue
        if mpath.stat().st_size == 0:
            sources.append({"path": rel, "name": fname, "health": "empty", "pages": 0, "parser": "none", "sha256": _sha256_file(mpath), "note": "0-byte file"})
            continue

        sha = _sha256_file(mpath)
        ext = mpath.suffix.lower()
        if ext == ".pdf":
            health, pages, parser = _parse_pdf(mpath)
        elif ext == ".docx":
            health, pages, parser = _parse_docx(mpath)
        elif ext == ".xlsx":
            health, pages, parser = _parse_xlsx(mpath)
        elif ext == ".csv":
            health, pages, parser = _parse_csv(mpath)
        else:
            health, pages, parser = _parse_text(mpath)

        sources.append(
            {
                "path": rel,
                "name": fname,
                "health": health,
                "pages": len(pages),
                "parser": parser if health == "ok" else "failed",
                "sha256": sha[:16],
                "note": "OK" if health == "ok" else parser,
            }
        )
        if health == "ok":
            secs, tbls = _segment_document(pages, fname)
            all_sections.extend(secs)
            all_tables.extend(tbls)

    corpus = {
        "case_id": case_data.get("case_id", "unknown"),
        "title": case_data.get("title", ""),
        "task": task_text,
        "output_contract": case_data.get("output_contract", {}),
        "sources": sources,
        "sections": all_sections,
        "tables": all_tables,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(corpus, ensure_ascii=False, indent=2), encoding="utf-8")
    return corpus
