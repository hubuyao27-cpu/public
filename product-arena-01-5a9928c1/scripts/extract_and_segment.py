#!/usr/bin/env python3
"""Extract and segment scientific literature (PDF, Markdown, or plain text) into numbered paragraphs."""

import argparse
import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Tuple


HEADING_RE = re.compile(
    r"^(?:#{1,6}\s+.+|(?:\d+(?:\.\d+)*\.?\s+[A-Z][^\n]{2,80})|(?:Abstract|Introduction|Methods?|Results?|Discussion|Conclusion|References|Acknowledgements?)\b.*)$",
    re.IGNORECASE,
)
CAPTION_RE = re.compile(r"^(?:Fig(?:ure)?|Table|Scheme|Algorithm|Box)\s*\.?\s*\d+", re.IGNORECASE)
EQUATION_RE = re.compile(r"(?:\$\$.+?\$\$|\\begin\{equation\}|\(\d+(?:\.\d+)?\)\s*$)", re.DOTALL)
NUMBER_RE = re.compile(r"(?<![A-Za-z])\d+(?:[.,]\d+)?(?:\s*%|[eE][+-]?\d+)?")
CITE_RE = re.compile(r"\[\d+(?:\s*[-–,]\s*\d+)*\]|\([A-Z][A-Za-z\-]+(?:\s+et\s+al\.)?,?\s*\d{4}[a-z]?\)")
FIG_REF_RE = re.compile(r"\b(?:Fig(?:ure)?s?|Table|Tables|Eq(?:uation)?s?|Scheme)\s*\.?\s*\(?\d+[a-zA-Z]?\)?", re.IGNORECASE)


def extract_pdf_pages(pdf_path: Path) -> Tuple[List[Dict[str, Any]], str, List[str]]:
    """Extract per-page text using available PDF backends with graceful fallback."""
    warnings: List[str] = []

    # 1. PyMuPDF (fitz) — preserves reading order across columns via blocks
    try:
        import fitz  # type: ignore

        doc = fitz.open(str(pdf_path))
        pages = []
        for idx, page in enumerate(doc, start=1):
            text = page.get_text("text", sort=True) or ""
            pages.append({"page": idx, "text": text})
        return pages, "pymupdf", warnings
    except ImportError:
        pass
    except Exception as exc:
        warnings.append(f"pymupdf failed: {exc}")

    # 2. pdfplumber
    try:
        import pdfplumber  # type: ignore

        pages = []
        with pdfplumber.open(str(pdf_path)) as pdf:
            for idx, page in enumerate(pdf.pages, start=1):
                text = page.extract_text() or ""
                pages.append({"page": idx, "text": text})
        return pages, "pdfplumber", warnings
    except ImportError:
        pass
    except Exception as exc:
        warnings.append(f"pdfplumber failed: {exc}")

    # 3. pypdf
    try:
        from pypdf import PdfReader  # type: ignore

        reader = PdfReader(str(pdf_path))
        pages = []
        for idx, page in enumerate(reader.pages, start=1):
            text = page.extract_text() or ""
            pages.append({"page": idx, "text": text})
        return pages, "pypdf", warnings
    except ImportError:
        pass
    except Exception as exc:
        warnings.append(f"pypdf failed: {exc}")

    # 4. pdftotext CLI
    pdftotext = shutil.which("pdftotext")
    if pdftotext:
        proc = subprocess.run(
            [pdftotext, "-layout", str(pdf_path), "-"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if proc.returncode == 0:
            raw_pages = proc.stdout.split("\f")
            if raw_pages and not raw_pages[-1].strip():
                raw_pages.pop()
            pages = [{"page": i, "text": txt} for i, txt in enumerate(raw_pages, start=1)]
            return pages, "pdftotext", warnings
        warnings.append(f"pdftotext failed: {proc.stderr.strip()}")

    raise RuntimeError("No PDF extraction backend available (tried pymupdf, pdfplumber, pypdf, pdftotext).")


def clean_hyphenation_and_lines(text: str) -> str:
    """Normalize line endings and rejoin hyphenated line breaks."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"([A-Za-z])-\n([a-z])", r"\1\2", text)
    return text


def classify_block(block: str, in_references: bool) -> str:
    """Classify a text block into heading, caption, equation, reference, or paragraph."""
    stripped = block.strip()
    if CAPTION_RE.match(stripped):
        return "caption"
    if len(stripped) < 120 and HEADING_RE.match(stripped) and not stripped.endswith("."):
        return "heading"
    if in_references:
        return "reference"
    if EQUATION_RE.search(stripped) and len(stripped) < 300:
        return "equation"
    return "paragraph"


def split_into_blocks(page_text: str) -> List[str]:
    """Split page text into logical paragraph blocks."""
    cleaned = clean_hyphenation_and_lines(page_text)
    raw_blocks = re.split(r"\n\s*\n+", cleaned)
    blocks: List[str] = []
    for raw in raw_blocks:
        lines = [line.strip() for line in raw.splitlines() if line.strip()]
        if not lines:
            continue
        joined = " ".join(lines)
        joined = re.sub(r"\s{2,}", " ", joined).strip()
        if joined:
            blocks.append(joined)
    return blocks


def extract_cues(text: str) -> Dict[str, List[str]]:
    """Extract verifiable numeric, citation, and figure/table cues."""
    return {
        "numbers": NUMBER_RE.findall(text),
        "citations": CITE_RE.findall(text),
        "refs": FIG_REF_RE.findall(text),
    }


def segment_document(input_path: Path) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Extract and segment a PDF, Markdown, or plain text file."""
    suffix = input_path.suffix.lower()
    if suffix == ".pdf":
        pages, backend, warnings = extract_pdf_pages(input_path)
    else:
        raw = input_path.read_text(encoding="utf-8", errors="replace")
        pages = [{"page": 1, "text": raw}]
        backend = "plaintext"
        warnings = []

    segments: List[Dict[str, Any]] = []
    page_statuses: List[Dict[str, Any]] = []
    current_section = "Front Matter"
    in_references = False
    seq = 0

    for page_info in pages:
        page_num = page_info["page"]
        text = page_info["text"]
        char_count = len(text.strip())
        if char_count == 0:
            status = "empty_or_scanned"
            warnings.append(f"Page {page_num} has no extractable text layer (likely scanned image).")
        elif char_count < 40:
            status = "low_text"
            warnings.append(f"Page {page_num} has very little text ({char_count} chars).")
        else:
            status = "ok"

        page_statuses.append({"page": page_num, "char_count": char_count, "status": status})
        if status == "empty_or_scanned":
            seq += 1
            segments.append(
                {
                    "id": f"P{seq:03d}",
                    "page": page_num,
                    "section_hint": current_section,
                    "kind": "unreadable_page",
                    "text": "",
                    "extracted_cues": {"numbers": [], "citations": [], "refs": []},
                }
            )
            continue

        for block in split_into_blocks(text):
            kind = classify_block(block, in_references)
            if kind == "heading":
                current_section = block[:120]
                if re.match(r"^(?:#*\s*)?(?:\d+\.?\s*)?references\b", block, re.IGNORECASE):
                    in_references = True
            seq += 1
            segments.append(
                {
                    "id": f"P{seq:03d}",
                    "page": page_num,
                    "section_hint": current_section,
                    "kind": kind,
                    "text": block,
                    "extracted_cues": extract_cues(block),
                }
            )

    report = {
        "input_file": str(input_path),
        "backend": backend,
        "total_pages": len(pages),
        "total_segments": len(segments),
        "pages": page_statuses,
        "warnings": warnings,
    }
    return segments, report


def main() -> None:
    parser = argparse.ArgumentParser(description="Extract and segment scientific paper into numbered blocks.")
    parser.add_argument("--input", required=True, help="Path to PDF, Markdown, or text file")
    parser.add_argument("--out-dir", required=True, help="Output directory for segments.json and extraction_report.json")
    args = parser.parse_args()

    in_path = Path(args.input)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    segments, report = segment_document(in_path)
    (out_dir / "segments.json").write_text(json.dumps(segments, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "extraction_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Extracted {len(segments)} segments across {report['total_pages']} page(s) using {report['backend']}.")


if __name__ == "__main__":
    main()
