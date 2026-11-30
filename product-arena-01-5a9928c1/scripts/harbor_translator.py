#!/usr/bin/env python3
"""Fused structural parser, notation locker, and parity auditor for Harbor."""

import argparse
import json
import re
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Tuple

FORMULA_RE = re.compile(r"\$\$.*?\$\$|\$[^$\n]+?\$", re.DOTALL)
CITATION_RE = re.compile(r"\[(?:\d+(?:[-,]\s*\d+)*)\]|Eq\.\s*\(\d+\)|Table\s+[A-Za-z0-9]+|Fig\.\s*[A-Za-z0-9]+")
NUMERIC_RE = re.compile(r"(?<![A-Za-z0-9_\\])[-+]?\d+(?:\.\d+)?%?")
ACRONYM_RE = re.compile(r"\b[A-Z][A-Za-z0-9]{1,7}\b")
CORRUPT_RE = re.compile(r"\[OCR_CORRUPT:[^\]]+\]|\[UNREADABLE\]|\[TRUNCATED[^\]]*\]")
PAGE_RE = re.compile(r"^\[Page\s+([^\]]+)\]", re.IGNORECASE)
SEG_RE = re.compile(r"^\[(P\d+|F\d+|T\d+)\]\s*(.*)$")
SECTION_NUM_RE = re.compile(r"^\d+(?:\.\d+)*\.?\s+[A-Za-z].*$")

POLARITY_CUES: List[Tuple[str, Tuple[str, ...]]] = [
    ("must not exceed", ("不得超过", "不应超过", "不超过")),
    ("does not hold", ("不成立", "不适用")),
    ("in contrast", ("相比之下", "相反")),
    ("unless", ("除非",)),
    ("however", ("然而", "但", "但是")),
    ("although", ("尽管", "虽然")),
    ("not", ("不", "未", "非", "勿", "不得", "不能")),
]


def _extract_pdf_text(pdf_path: Path) -> Tuple[str, List[str]]:
    """Try extracting text from PDF using available libraries; never crash on missing libs."""
    notes: List[str] = []
    for mod_name in ("fitz", "pypdf"):
        try:
            if mod_name == "fitz":
                import fitz  # type: ignore
                doc = fitz.open(str(pdf_path))
                pages = [f"[Page {i + 1}]\n" + p.get_text("text") for i, p in enumerate(doc)]
                return "\n".join(pages), notes
            else:
                import pypdf  # type: ignore
                reader = pypdf.PdfReader(str(pdf_path))
                pages = [f"[Page {i + 1}]\n" + (p.extract_text() or "") for i, p in enumerate(reader.pages)]
                return "\n".join(pages), notes
        except ImportError:
            continue
        except Exception as exc:
            notes.append(f"PDF read error ({mod_name}) on {pdf_path.name}: {exc}")
            return "", notes
    notes.append(f"No PDF parser (fitz/pypdf) installed for {pdf_path.name}")
    return "", notes


def _parse_table_block(lines: List[str]) -> Dict[str, Any]:
    """Parse Markdown table lines into header, separator, and data rows."""
    caption = ""
    table_rows: List[List[str]] = []
    for ln in lines:
        s = ln.strip()
        if s.startswith("Table ") and not s.startswith("|"):
            caption = s
        elif s.startswith("|"):
            cells = [c.strip() for c in s.strip("|").split("|")]
            if all(re.fullmatch(r"[-:\s]+", c) or c == "" for c in cells):
                continue
            table_rows.append(cells)
    headers = table_rows[0] if table_rows else []
    data_rows = table_rows[1:] if len(table_rows) > 1 else []
    return {
        "caption": caption,
        "headers": headers,
        "row_count": len(data_rows),
        "col_count": len(headers),
        "rows": data_rows,
    }


def _detect_polarity_cues(text: str) -> List[str]:
    lower = text.lower()
    return [cue for cue, _ in POLARITY_CUES if re.search(rf"\b{re.escape(cue)}\b", lower)]


def parse_material_text(text: str, source_file: str) -> Tuple[List[Dict[str, Any]], List[str], List[str]]:
    """Parse text/markdown into structured segments with table, math, polarity, and corruption locks."""
    segments: List[Dict[str, Any]] = []
    issues: List[str] = []
    candidate_terms: List[str] = []
    current_page = "1"
    current_section = "Header"
    continuation_note = ""
    lines = text.splitlines()
    idx = 0
    auto_id = 1

    while idx < len(lines):
        stripped = lines[idx].strip()
        idx += 1
        if not stripped:
            continue

        page_m = PAGE_RE.match(stripped)
        if page_m:
            raw_page = page_m.group(1).strip()
            if "continuation" in raw_page.lower():
                continuation_note = raw_page
                current_page = raw_page.split("-")[0].strip()
            else:
                continuation_note = ""
                current_page = raw_page
            continue

        if stripped.startswith("$$"):
            block_lines = [stripped]
            if not (stripped.endswith("$$") and len(stripped) > 4):
                while idx < len(lines):
                    nxt = lines[idx].strip()
                    idx += 1
                    block_lines.append(nxt)
                    if nxt.endswith("$$"):
                        break
            block = "\n".join(block_lines)
            if segments:
                segments[-1]["source_text"] += "\n" + block
                segments[-1]["locks"]["formulas"].extend(FORMULA_RE.findall(block))
                segments[-1]["locks"]["numbers"] = NUMERIC_RE.findall(
                    FORMULA_RE.sub(" ", segments[-1]["source_text"])
                )
            continue

        if stripped.lower().startswith("title:"):
            body = stripped[6:].strip()
            segments.append(_make_segment("TITLE", current_page, "Title", body, source_file, "title", continuation_note))
            candidate_terms.extend(ACRONYM_RE.findall(body))
            continue

        if stripped.startswith("#") or (stripped.endswith(":") and not stripped.startswith("[")) or (
            SECTION_NUM_RE.match(stripped) and len(stripped) < 80 and not stripped.endswith(".")
        ):
            current_section = stripped.lstrip("#").strip().rstrip(":")
            continue

        if stripped.startswith("Table ") or stripped.startswith("|"):
            tbl_lines = [stripped]
            while idx < len(lines) and lines[idx].strip().startswith("|"):
                tbl_lines.append(lines[idx].strip())
                idx += 1
            tbl_text = "\n".join(tbl_lines)
            tbl_meta = _parse_table_block(tbl_lines)
            seg = _make_segment(f"TBL{auto_id}", current_page, current_section, tbl_text, source_file, "table", continuation_note)
            seg["table_meta"] = tbl_meta
            segments.append(seg)
            auto_id += 1
            continue

        seg_m = SEG_RE.match(stripped)
        if seg_m:
            sid, body = seg_m.group(1), seg_m.group(2)
        else:
            sid, body = f"S{auto_id}", stripped
            auto_id += 1

        seg = _make_segment(sid, current_page, current_section, body, source_file, "text", continuation_note)
        continuation_note = ""
        if seg["locks"]["corrupt_markers"]:
            issues.append(f"{source_file} {sid} (Page {current_page}): degraded/truncated {seg['locks']['corrupt_markers']}")
        candidate_terms.extend(ACRONYM_RE.findall(body))
        segments.append(seg)

    return segments, issues, sorted(set(candidate_terms))


def _make_segment(
    seg_id: str,
    page: str,
    section: str,
    text: str,
    source_file: str,
    kind: str,
    continuation: str = "",
) -> Dict[str, Any]:
    text_no_math = FORMULA_RE.sub(" ", text)
    return {
        "segment_id": seg_id,
        "page": page,
        "section": section,
        "kind": kind,
        "continuation": continuation,
        "source_file": source_file,
        "source_text": text,
        "locks": {
            "formulas": FORMULA_RE.findall(text),
            "citations": CITATION_RE.findall(text),
            "numbers": NUMERIC_RE.findall(text_no_math),
            "polarity_cues": _detect_polarity_cues(text),
            "corrupt_markers": CORRUPT_RE.findall(text),
        },
    }


def extract_case(case_path: Path, out_path: Path) -> Dict[str, Any]:
    case_data = json.loads(case_path.read_text(encoding="utf-8"))
    input_dir = case_path.parent
    glossary: Dict[str, str] = {}
    segments: List[Dict[str, Any]] = []
    sources: List[Dict[str, Any]] = []
    uncertainty: List[str] = []
    candidate_acronyms: List[str] = []

    for mat in case_data.get("materials", []):
        rel_file = mat.get("file", "")
        mat_path = input_dir / rel_file
        if not mat_path.exists():
            uncertainty.append(f"Missing material file: {rel_file} (expected pages {mat.get('pages', 'unknown')})")
            sources.append({"file": rel_file, "status": "missing", "pages": mat.get("pages")})
            continue

        if mat.get("type") == "json" or rel_file.endswith(".json"):
            loaded = json.loads(mat_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                glossary.update({str(k): str(v) for k, v in loaded.items()})
            sources.append({"file": rel_file, "status": "loaded", "entries": len(loaded)})
        elif mat_path.suffix.lower() in {".txt", ".md"}:
            raw = mat_path.read_text(encoding="utf-8", errors="replace")
            segs, issues, acronyms = parse_material_text(raw, rel_file)
            segments.extend(segs)
            uncertainty.extend(issues)
            candidate_acronyms.extend(acronyms)
            sources.append({"file": rel_file, "status": "parsed", "segments": len(segs)})
        elif mat_path.suffix.lower() == ".pdf":
            pdf_text, pdf_notes = _extract_pdf_text(mat_path)
            uncertainty.extend(pdf_notes)
            if pdf_text.strip():
                segs, issues, acronyms = parse_material_text(pdf_text, rel_file)
                segments.extend(segs)
                uncertainty.extend(issues)
                candidate_acronyms.extend(acronyms)
                sources.append({"file": rel_file, "status": "parsed", "segments": len(segs)})
            else:
                uncertainty.append(f"PDF text layer empty or unreadable: {rel_file}")
                sources.append({"file": rel_file, "status": "unreadable_pdf"})
        else:
            uncertainty.append(f"Unsupported material format: {rel_file}")
            sources.append({"file": rel_file, "status": "unsupported"})

    extracted = {
        "case_id": case_data.get("case_id", "unknown"),
        "source_language": case_data.get("source_language", "en"),
        "target_language": case_data.get("target_language", "zh-CN"),
        "glossary": glossary,
        "candidate_acronyms": sorted(set(candidate_acronyms)),
        "segments": segments,
        "sources": sources,
        "uncertainty": uncertainty,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(extracted, ensure_ascii=False, indent=2), encoding="utf-8")
    return extracted


def audit_and_assemble(extracted_path: Path, translations_path: Path, out_path: Path) -> Dict[str, Any]:
    extracted = json.loads(extracted_path.read_text(encoding="utf-8"))
    trans_data = json.loads(translations_path.read_text(encoding="utf-8"))
    trans_map = {item["segment_id"]: item for item in trans_data.get("segments", [])}
    glossary: Dict[str, str] = {}
    glossary.update(extracted.get("glossary", {}))
    glossary.update(trans_data.get("glossary", {}))

    bilingual_segments: List[Dict[str, Any]] = []
    checks: List[Dict[str, Any]] = []
    manual_review: List[Dict[str, str]] = []
    uncertainty = list(extracted.get("uncertainty", []))
    all_clean = True
    cue_map = dict(POLARITY_CUES)

    for seg in extracted.get("segments", []):
        sid = seg["segment_id"]
        tr = trans_map.get(sid, {})
        target_text = tr.get("target_text", "")
        locks = seg.get("locks", {})
        issues: List[str] = []

        if not target_text.strip():
            issues.append("Missing translation")

        for f in locks.get("formulas", []):
            if f not in target_text:
                issues.append(f"Formula mismatch: {f}")

        for c in locks.get("citations", []):
            if c not in target_text:
                issues.append(f"Citation missing: {c}")

        target_no_math = FORMULA_RE.sub(" ", target_text)
        target_nums = NUMERIC_RE.findall(target_no_math)
        for num in locks.get("numbers", []):
            if num not in target_nums and num not in target_text:
                issues.append(f"Numeric/unit token missing: {num}")

        for cue in locks.get("polarity_cues", []):
            zh_cues = cue_map.get(cue, ())
            if zh_cues and not any(z in target_text for z in zh_cues):
                issues.append(f"Polarity cue '{cue}' may be inverted or omitted")

        src_lower = seg["source_text"].lower()
        for src_term, tgt_term in glossary.items():
            if src_term.lower() in src_lower and tgt_term not in target_text:
                issues.append(f"Glossary lock violated: '{src_term}' -> '{tgt_term}'")

        if seg.get("kind") == "table" and "table_meta" in seg:
            tgt_meta = _parse_table_block(target_text.splitlines())
            src_meta = seg["table_meta"]
            if tgt_meta["row_count"] != src_meta["row_count"] or tgt_meta["col_count"] != src_meta["col_count"]:
                issues.append(
                    f"Table shape mismatch: src={src_meta['row_count']}x{src_meta['col_count']} vs tgt={tgt_meta['row_count']}x{tgt_meta['col_count']}"
                )

        if locks.get("corrupt_markers"):
            manual_review.append({
                "segment_id": sid,
                "page": seg["page"],
                "reason": f"Degraded source markers {locks['corrupt_markers']}",
            })

        if issues:
            all_clean = False
            manual_review.append({"segment_id": sid, "page": seg["page"], "reason": "; ".join(issues)})

        bilingual_segments.append({
            "segment_id": sid,
            "page": seg["page"],
            "section": seg["section"],
            "continuation": seg.get("continuation", ""),
            "source_file": seg["source_file"],
            "source_text": seg["source_text"],
            "target_text": target_text,
            "rationale": tr.get("rationale", ""),
            "audit_issues": issues,
        })
        checks.append({"segment_id": sid, "passed": len(issues) == 0, "issues": issues})

    has_missing = any(s.get("status") not in ("parsed", "loaded") for s in extracted.get("sources", []))
    status = "partial" if (has_missing or uncertainty) else ("completed" if all_clean else "completed_with_warnings")

    result = {
        "case_id": extracted["case_id"],
        "status": status,
        "glossary": glossary,
        "bilingual_segments": bilingual_segments,
        "verification_report": {
            "total_segments": len(bilingual_segments),
            "passed_segments": sum(1 for c in checks if c["passed"]),
            "manual_review_checklist": manual_review,
            "checks": checks,
        },
        "sources": extracted["sources"],
        "uncertainty": uncertainty,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result


def run_selftest() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        case_file = tmp_dir / "case.json"
        md_file = tmp_dir / "sample.md"
        md_file.write_text(
            "[Page 4]\nTitle: Sample Paper\n1. Introduction\n[P1] Eq. (4) does NOT hold if $A \\le 0.5$ [12].\n\n"
            "Table 1. Test.\n| Run | $G$ |\n|---|---|\n| R-01 | 0.045 |\n",
            encoding="utf-8",
        )
        case_file.write_text(json.dumps({
            "case_id": "fused_selftest",
            "materials": [{"file": "sample.md", "type": "markdown", "pages": "4"}],
        }), encoding="utf-8")
        ext_out = tmp_dir / "extracted.json"
        ext = extract_case(case_file, ext_out)
        assert len(ext["segments"]) == 3
        assert ext["segments"][0]["segment_id"] == "TITLE"
        assert ext["segments"][1]["section"] == "1. Introduction"
        tr_file = tmp_dir / "trans.json"
        tr_file.write_text(json.dumps({
            "glossary": {},
            "segments": [
                {"segment_id": "TITLE", "target_text": "示例论文", "rationale": "标题翻译。"},
                {"segment_id": "P1", "target_text": "若 $A \\le 0.5$，则 Eq. (4) 不成立 [12]。", "rationale": "Polarity and formula locked."},
                {"segment_id": "TBL1", "target_text": "Table 1. 测试。\n| 编号 | $G$ |\n|---|---|\n| R-01 | 0.045 |", "rationale": "Table shape preserved."},
            ],
        }, ensure_ascii=False), encoding="utf-8")
        res_out = tmp_dir / "result.json"
        res = audit_and_assemble(ext_out, tr_file, res_out)
        assert res["status"] == "completed"
        assert res["verification_report"]["passed_segments"] == 3
    print("FUSED_SELFTEST_OK")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Harbor Structural Scientific Literature Translator")
    sub = parser.add_subparsers(dest="command", required=True)

    p_ext = sub.add_parser("extract", help="Structurally parse case.json and lock formulas/numbers/polarity")
    p_ext.add_argument("--case", required=True, type=Path, help="Path to /input/case.json")
    p_ext.add_argument("--out", required=True, type=Path, help="Output extracted JSON path")

    p_aud = sub.add_parser("audit", help="Audit translations against structural locks and write result.json")
    p_aud.add_argument("--extracted", required=True, type=Path, help="Path to extracted.json")
    p_aud.add_argument("--translations", required=True, type=Path, help="Path to translations.json")
    p_aud.add_argument("--out", required=True, type=Path, help="Output result.json path")

    sub.add_parser("selftest", help="Run built-in self-test")

    args = parser.parse_args()
    if args.command == "extract":
        extract_case(args.case, args.out)
        return 0
    if args.command == "audit":
        audit_and_assemble(args.extracted, args.translations, args.out)
        return 0
    if args.command == "selftest":
        return run_selftest()
    return 1


if __name__ == "__main__":
    sys.exit(main())
