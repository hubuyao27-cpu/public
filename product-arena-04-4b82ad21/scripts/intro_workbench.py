#!/usr/bin/env python3
"""Unified CARS + Taxonomy + Provenance Workbench for Harbor Intro & Related Work."""

import argparse
import json
import re
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


CLICHE_PATTERNS = [
    r"近年来.{0,12}(受到|引起|获得).{0,8}(广泛关注|高度重视|越来越多)",
    r"随着.{0,15}(快速发展|不断进步|日新月异)",
    r"\bin recent years\b",
    r"\bhas attracted (?:widespread|increasing|significant) attention\b",
    r"\bwith the rapid development of\b",
]
NUM_PATTERN = re.compile(r"(?<!\w)(\d+(?:\.\d+)?\s*%|\b\d+(?:\.\d+)?(?:\s*(?:ms|s|GB|MB|x|fps|BLEU|ROUGE|F1|AUC))?)\b")
BIB_ENTRY_PATTERN = re.compile(r"@(\w+)\s*\{\s*([^,\s]+)\s*,([^@]*)\}", re.DOTALL)
EVIDENCE_ANCHOR_RE = re.compile(r"\b(Fig\.?|Figure|Table|Sec\.?|Section|Eq\.?|图|表|节)\s*\d+", re.IGNORECASE)
PERCENT_RE = re.compile(r"\b(\d+(?:\.\d+)?%)\b")


def safe_read_any(path: Path) -> Tuple[Optional[str], Optional[str]]:
    """Read UTF-8 text or PDF text safely; never raise on missing or corrupt files."""
    if not path.exists():
        return None, f"missing_file:{path}"
    if path.stat().st_size == 0:
        return None, f"empty_file:{path}"
    if path.suffix.lower() == ".pdf":
        for mod_name in ("pypdf", "PyPDF2"):
            try:
                mod = __import__(mod_name)
                reader = mod.PdfReader(str(path))
                txt = "\n".join((p.extract_text() or "") for p in reader.pages).strip()
                return (txt, None) if txt else (None, f"pdf_empty_text:{path}")
            except ImportError:
                continue
            except Exception as exc:
                return None, f"pdf_error:{path}:{exc}"
        return None, f"pdf_parser_missing:{path}"
    try:
        raw = path.read_bytes()
        if b"\x00" in raw[:1024]:
            return None, f"corrupt_binary:{path}"
        return raw.decode("utf-8", errors="replace"), None
    except Exception as exc:
        return None, f"read_error:{path}:{exc}"


def parse_inline_bibtex(text: str) -> List[Dict[str, Any]]:
    """Extract reference records from inline BibTeX blocks."""
    entries: List[Dict[str, Any]] = []
    for etype, key, body in BIB_ENTRY_PATTERN.findall(text or ""):
        fields: Dict[str, str] = {}
        for fm in re.finditer(r"(\w+)\s*=\s*[\{\"]([^\}\"]+)[\}\"]", body):
            fields[fm.group(1).lower()] = fm.group(2).strip()
        entries.append({
            "id": key,
            "entry_type": etype.lower(),
            "title": fields.get("title", ""),
            "authors": fields.get("author", ""),
            "year": fields.get("year", ""),
            "venue": fields.get("booktitle") or fields.get("journal") or "",
            "method_route": fields.get("keywords", "unspecified"),
            "problem_setting": "",
            "dataset_eval": "",
            "applicability": "",
            "summary": fields.get("abstract", ""),
            "limitations": "",
            "metrics": {},
        })
    return entries


def extract_numbers(text: str) -> List[str]:
    return sorted(set(m.strip() for m in NUM_PATTERN.findall(text or "") if m.strip()))


def run_ingest(case_path: Path, work_dir: Path) -> Dict[str, Any]:
    work_dir.mkdir(parents=True, exist_ok=True)
    issues: List[str] = []
    case_data: Dict[str, Any] = {}

    raw, err = safe_read_any(case_path)
    if err:
        issues.append(err)
    else:
        try:
            case_data = json.loads(raw or "{}")
        except json.JSONDecodeError as exc:
            issues.append(f"invalid_case_json:{exc}")

    refs: List[Dict[str, Any]] = []
    seen_ids = set()
    for key in ("references", "literature", "papers", "citations", "sources"):
        items = case_data.get(key)
        if isinstance(items, list):
            for i, it in enumerate(items):
                if isinstance(it, dict):
                    rid = str(it.get("id") or it.get("key") or it.get("cite_key") or f"ref_{i+1}")
                    if rid in seen_ids:
                        issues.append(f"duplicate_ref_id:{rid}")
                    seen_ids.add(rid)
                    refs.append({
                        "id": rid,
                        "title": it.get("title", ""),
                        "authors": it.get("authors") or it.get("author") or "",
                        "year": str(it.get("year", "")),
                        "venue": it.get("venue") or it.get("journal") or it.get("source") or "",
                        "method_route": it.get("method_route") or it.get("category") or it.get("route") or "unspecified",
                        "problem_setting": it.get("problem_setting") or it.get("setting") or "",
                        "dataset_eval": it.get("dataset_eval") or it.get("dataset") or "",
                        "applicability": it.get("applicability") or "",
                        "summary": it.get("summary") or it.get("abstract") or it.get("findings") or "",
                        "limitations": it.get("limitations") or it.get("limitation") or "",
                        "metrics": it.get("metrics") if isinstance(it.get("metrics"), dict) else {},
                    })
                elif isinstance(it, str):
                    rid = f"ref_{i+1}"
                    seen_ids.add(rid)
                    refs.append({
                        "id": rid, "title": it, "authors": "", "year": "", "venue": "",
                        "method_route": "unspecified", "problem_setting": "", "dataset_eval": "",
                        "applicability": "", "summary": it, "limitations": "", "metrics": {},
                    })

    base_dir = case_path.parent
    paths_to_read: List[str] = []
    for field in ("materials", "files", "documents", "artifacts", "paper_draft", "manuscript"):
        val = case_data.get(field)
        if isinstance(val, str):
            paths_to_read.append(val)
        elif isinstance(val, list):
            for x in val:
                if isinstance(x, str):
                    paths_to_read.append(x)
                elif isinstance(x, dict) and isinstance(x.get("path"), str):
                    paths_to_read.append(x["path"])

    all_numbers = set()
    for r in refs:
        for mv in r["metrics"].values():
            all_numbers.add(str(mv))
        all_numbers.update(extract_numbers(r["summary"]))

    attached_docs: List[Dict[str, Any]] = []
    for rel in paths_to_read:
        p = Path(rel) if Path(rel).is_absolute() else base_dir / rel
        txt, rerr = safe_read_any(p)
        if rerr:
            issues.append(rerr)
            continue
        for br in parse_inline_bibtex(txt or ""):
            if br["id"] not in seen_ids:
                seen_ids.add(br["id"])
                refs.append(br)
        nums = extract_numbers(txt or "")
        all_numbers.update(nums)
        attached_docs.append({"path": str(p), "chars": len(txt or ""), "extracted_numbers": nums[:40]})

    # Same-route metric conflict detection (avoids false positives across distinct method routes)
    route_metric_map: Dict[Tuple[str, str], List[Tuple[str, Any]]] = {}
    for r in refs:
        route = r.get("method_route") or "unspecified"
        if route == "unspecified":
            continue
        for mk, mv in r["metrics"].items():
            route_metric_map.setdefault((route, str(mk)), []).append((r["id"], mv))

    conflicts = []
    for (route, mk), vals in route_metric_map.items():
        if len({str(v) for _, v in vals}) > 1:
            conflicts.append({
                "method_route": route,
                "metric": mk,
                "entries": [{"source": s, "value": v} for s, v in vals],
            })

    corpus = {
        "case_id": case_data.get("case_id", "unknown_case"),
        "paper_claims": case_data.get("paper_claims") or case_data.get("contributions") or [],
        "paper_metrics": case_data.get("paper_metrics") or case_data.get("results") or {},
        "references": refs,
        "attached_docs": attached_docs,
        "known_numbers": sorted(all_numbers),
        "conflicts": conflicts,
        "ingest_issues": issues,
    }
    (work_dir / "corpus.json").write_text(json.dumps(corpus, ensure_ascii=False, indent=2), encoding="utf-8")
    return corpus


def run_taxonomy(corpus: Dict[str, Any], work_dir: Path) -> Dict[str, Any]:
    work_dir.mkdir(parents=True, exist_ok=True)
    groups: Dict[str, List[Dict[str, Any]]] = {}
    for ref in corpus.get("references", []):
        groups.setdefault(ref.get("method_route") or "unspecified", []).append(ref)

    derived_gaps: List[Dict[str, Any]] = []
    for route, items in groups.items():
        lims = [f"{r['id']}: {r['limitations']}" for r in items if r.get("limitations")]
        if lims:
            derived_gaps.append({
                "gap_id": f"gap_{len(derived_gaps)+1}",
                "route": route,
                "supporting_sources": [r["id"] for r in items if r.get("limitations")],
                "evidence": lims,
            })
    for c in corpus.get("conflicts", []):
        derived_gaps.append({
            "gap_id": f"gap_{len(derived_gaps)+1}",
            "route": c.get("method_route", "conflict"),
            "supporting_sources": [e["source"] for e in c.get("entries", [])],
            "evidence": [f"Conflicting {c['metric']} in {c.get('method_route')}: {c['entries']}"],
        })

    matrix = {
        "case_id": corpus.get("case_id", "unknown_case"),
        "group_count": len(groups),
        "groups": groups,
        "derived_gaps": derived_gaps,
    }
    (work_dir / "taxonomy_matrix.json").write_text(json.dumps(matrix, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = [f"# Thematic Taxonomy Matrix ({matrix['case_id']})", ""]
    for route, items in groups.items():
        lines.append(f"## Route: {route}")
        lines.append("| Source | Year | Setting | Dataset/Eval | Key Metrics | Limitations |")
        lines.append("|---|---|---|---|---|---|")
        for r in items:
            m_str = ", ".join(f"{k}={v}" for k, v in (r.get("metrics") or {}).items()) or "-"
            lines.append(
                f"| {r['id']} | {r.get('year') or '-'} | {r.get('problem_setting') or '-'} | "
                f"{r.get('dataset_eval') or '-'} | {m_str} | {r.get('limitations') or '[MISSING]'} |"
            )
        lines.append("")

    lines.append("## Derived Research Gaps")
    if derived_gaps:
        for g in derived_gaps:
            lines.append(f"- **{g['gap_id']}** ({g['route']}): {'; '.join(g['evidence'])}")
    else:
        lines.append("- [MISSING_MATERIAL] No explicit limitations or same-route conflicts found; gap requires manual evidence.")

    (work_dir / "taxonomy_matrix.md").write_text("\n".join(lines), encoding="utf-8")
    return matrix


def run_audit(corpus: Dict[str, Any], taxonomy: Dict[str, Any], draft_path: Path, out_path: Path) -> Dict[str, Any]:
    draft_text, err = safe_read_any(draft_path)
    if err or draft_text is None:
        audit = {"status": "failed", "error": err or "empty_draft", "orphan_citations": [], "uncited_references": [], "ungrounded_percentages": [], "cliches_detected": [], "evidence_anchors_found": 0, "derived_gaps_count": len(taxonomy.get("derived_gaps", []))}
        out_path.write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
        return audit

    known_ids = {str(r["id"]) for r in corpus.get("references", [])}
    cited = set(re.findall(r"\[CITE:([^\]]+)\]", draft_text)) | set(re.findall(r"\[(ref_\d+|[A-Za-z0-9_-]+_\d{4}[a-z]?)\]", draft_text))
    orphan_citations = sorted(c for c in cited if c not in known_ids)
    uncited_refs = sorted(k for k in known_ids if k not in cited)

    known_num_blob = " ".join(str(x) for x in corpus.get("known_numbers", [])) + " " + json.dumps(corpus.get("paper_metrics", {}))
    draft_percents = sorted(set(PERCENT_RE.findall(draft_text)))
    ungrounded_numbers = [p for p in draft_percents if p not in known_num_blob]

    cliches = []
    for pat in CLICHE_PATTERNS:
        cliches.extend(m.group(0) for m in re.finditer(pat, draft_text, flags=re.IGNORECASE))

    evidence_anchors = EVIDENCE_ANCHOR_RE.findall(draft_text)
    has_uncertainty_tags = any(t in draft_text for t in ("[AUTHOR_JUDGMENT]", "[NEEDS_CONFIRMATION]", "[MISSING_MATERIAL]", "[CONFLICT]"))

    audit = {
        "status": "ok" if not (orphan_citations or ungrounded_numbers) else "partial",
        "cited_count": len(cited),
        "known_ref_count": len(known_ids),
        "orphan_citations": orphan_citations,
        "uncited_references": uncited_refs,
        "ungrounded_percentages": ungrounded_numbers,
        "cliches_detected": cliches,
        "evidence_anchors_found": len(evidence_anchors),
        "derived_gaps_count": len(taxonomy.get("derived_gaps", [])),
        "has_explicit_uncertainty_tags": has_uncertainty_tags,
    }
    out_path.write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    return audit


def run_export(case_path: Path, corpus: Dict[str, Any], taxonomy_path: Path, draft_path: Path, audit: Dict[str, Any], out_dir: Path) -> Dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    case_data = json.loads(case_path.read_text(encoding="utf-8")) if case_path.exists() else {}
    draft_text, _ = safe_read_any(draft_path)
    draft_text = draft_text or ""

    (out_dir / "manuscript.md").write_text(draft_text, encoding="utf-8")
    (out_dir / "provenance_audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    tax_md = taxonomy_path.with_suffix(".md")
    if tax_md.exists():
        (out_dir / "taxonomy_matrix.md").write_text(tax_md.read_text(encoding="utf-8"), encoding="utf-8")

    uncertainty: List[str] = []
    for iss in corpus.get("ingest_issues", []):
        uncertainty.append(f"ingest_issue: {iss}")
    for c in corpus.get("conflicts", []):
        uncertainty.append(f"conflict({c.get('method_route')}/{c.get('metric')}): {c.get('entries')}")
    for o in audit.get("orphan_citations", []):
        uncertainty.append(f"orphan_citation: {o}")
    for u in audit.get("ungrounded_percentages", []):
        uncertainty.append(f"ungrounded_percentage: {u}")

    status = "success"
    if not draft_text.strip():
        status = "failed"
    elif uncertainty:
        status = "partial"

    result: Dict[str, Any] = {
        "case_id": case_data.get("case_id", corpus.get("case_id", "unknown_case")),
        "status": status,
        "manuscript_path": str(out_dir / "manuscript.md"),
        "manuscript": draft_text,
        "sources": len(corpus.get("references", [])),
        "audit": audit,
        "uncertainty": uncertainty,
        "change_records": [
            "Ingested multi-format case materials and inline BibTeX references.",
            "Generated thematic taxonomy matrix and derived research gaps.",
            "Audited citations, numeric percentages, cliches, and Fig/Table evidence anchors.",
        ],
    }
    contract = case_data.get("output_contract")
    if isinstance(contract, dict):
        for k, v in contract.items():
            if k not in result:
                result[k] = v

    (out_dir / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result


def cmd_selftest(_args: argparse.Namespace) -> int:
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        case_file = t / "case.json"
        case_file.write_text(json.dumps({
            "case_id": "fused_selftest",
            "references": [
                {"id": "chen_2023", "title": "Dense Retrieval", "method_route": "dense", "year": 2023, "metrics": {"recall": "82.5%"}, "limitations": "High index RAM"},
                {"id": "wang_2024", "title": "Sparse Retrieval", "method_route": "sparse", "year": 2024, "metrics": {"recall": "79.0%"}, "limitations": "Vocabulary mismatch"},
            ],
            "paper_metrics": {"recall": "86.1%"},
        }), encoding="utf-8")
        draft_file = t / "draft.md"
        draft_file.write_text(
            "# Introduction\nDense retrieval reaches 82.5% recall [CITE:chen_2023] while sparse methods hit 79.0% [CITE:wang_2024]. "
            "Our hybrid index achieves 86.1% recall (Table 1).\n",
            encoding="utf-8",
        )
        work = t / "work"
        out = t / "output"
        corpus = run_ingest(case_file, work)
        tax = run_taxonomy(corpus, work)
        audit = run_audit(corpus, tax, draft_file, work / "provenance_audit.json")
        res = run_export(case_file, corpus, work / "taxonomy_matrix.json", draft_file, audit, out)
        assert res["status"] == "success", res
        assert res["audit"]["orphan_citations"] == []
        assert res["audit"]["ungrounded_percentages"] == []
        print("FUSED_SELFTEST_PASSED")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Unified CARS + Taxonomy + Provenance Workbench")
    sub = parser.add_subparsers(dest="command", required=True)

    p_ing = sub.add_parser("ingest", help="Ingest case.json, attached files, and inline BibTeX")
    p_ing.add_argument("--case", required=True, help="Path to /input/case.json")
    p_ing.add_argument("--work", required=True, help="Path to /app/work")

    p_tax = sub.add_parser("taxonomy", help="Build thematic taxonomy matrix and derived gaps")
    p_tax.add_argument("--corpus", required=True, help="Path to /app/work/corpus.json")
    p_tax.add_argument("--work", required=True, help="Path to /app/work")

    p_aud = sub.add_parser("audit", help="Audit draft citations, numeric claims, cliches, and anchors")
    p_aud.add_argument("--corpus", required=True, help="Path to /app/work/corpus.json")
    p_aud.add_argument("--taxonomy", required=True, help="Path to /app/work/taxonomy_matrix.json")
    p_aud.add_argument("--draft", required=True, help="Path to draft markdown")
    p_aud.add_argument("--out", required=True, help="Path to provenance_audit.json")

    p_exp = sub.add_parser("export", help="Export /app/output/result.json and manuscript artifacts")
    p_exp.add_argument("--case", required=True, help="Path to /input/case.json")
    p_exp.add_argument("--corpus", required=True, help="Path to /app/work/corpus.json")
    p_exp.add_argument("--taxonomy", required=True, help="Path to /app/work/taxonomy_matrix.json")
    p_exp.add_argument("--draft", required=True, help="Path to draft markdown")
    p_exp.add_argument("--audit", required=True, help="Path to provenance_audit.json")
    p_exp.add_argument("--out-dir", required=True, help="Path to /app/output")

    sub.add_parser("selftest", help="Run built-in 4-stage self-test")
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    if args.command == "ingest":
        corpus = run_ingest(Path(args.case), Path(args.work))
        print(json.dumps({"status": "ok" if not corpus["ingest_issues"] else "partial", "refs": len(corpus["references"]), "conflicts": len(corpus["conflicts"])}, ensure_ascii=False))
        return 0
    if args.command == "taxonomy":
        corpus = json.loads(Path(args.corpus).read_text(encoding="utf-8"))
        matrix = run_taxonomy(corpus, Path(args.work))
        print(json.dumps({"status": "ok", "groups": matrix["group_count"], "derived_gaps": len(matrix["derived_gaps"])}, ensure_ascii=False))
        return 0
    if args.command == "audit":
        corpus = json.loads(Path(args.corpus).read_text(encoding="utf-8"))
        tax = json.loads(Path(args.taxonomy).read_text(encoding="utf-8"))
        audit = run_audit(corpus, tax, Path(args.draft), Path(args.out))
        print(json.dumps(audit, ensure_ascii=False))
        return 0
    if args.command == "export":
        corpus = json.loads(Path(args.corpus).read_text(encoding="utf-8"))
        audit = json.loads(Path(args.audit).read_text(encoding="utf-8"))
        res = run_export(Path(args.case), corpus, Path(args.taxonomy), Path(args.draft), audit, Path(args.out_dir))
        print(json.dumps({"status": res["status"], "result_path": str(Path(args.out_dir) / "result.json")}, ensure_ascii=False))
        return 0
    if args.command == "selftest":
        return cmd_selftest(args)
    return 1


if __name__ == "__main__":
    sys.exit(main())
