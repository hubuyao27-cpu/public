#!/usr/bin/env python3
"""Fused Nanopublication Engine: Atomic Decomposition + PROV-O Graph + Locator Auto-Correction."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

CONTROLLED_RELATIONS = (
    "increases",
    "decreases",
    "stabilizes",
    "achieves",
    "yields",
    "retains",
    "causes",
    "correlates_with",
    "inhibits",
    "catalyzes",
    "outperforms",
    "contradicts",
    "not_reported",
    "states",
)

RELATION_PATTERNS: list[tuple[str, str]] = [
    (r"\bnot\s+(?:evaluated|measured|tested|reported|studied)\b", "not_reported"),
    (r"\b(?:misprinted|corrected value|erratum|contradict|conflict)\b", "contradicts"),
    (r"\b(?:decrease|decreases|decreased|reduce|reduces|reduced|suppress|suppresses|suppressing|lower)\b", "decreases"),
    (r"\b(?:increase|increases|increased|boost|boosts|double|doubles|higher)\b", "increases"),
    (r"\b(?:stabilize|stabilizes|stabilized|stabilizing)\b", "stabilizes"),
    (r"\b(?:achieve|achieves|achieved|exhibit|exhibits|exhibited|show|shows)\b", "achieves"),
    (r"\b(?:yield|yields|yielded)\b", "yields"),
    (r"\b(?:retain|retains|retained)\b", "retains"),
    (r"\b(?:because|cause|causes|caused|due to)\b", "causes"),
    (r"\b(?:correlate|correlates|correlated)\b", "correlates_with"),
    (r"\b(?:inhibit|inhibits|inhibited)\b", "inhibits"),
    (r"\b(?:catalyze|catalyzes|catalyzed)\b", "catalyzes"),
    (r"\b(?:outperform|outperforms|outperformed|compared with)\b", "outperforms"),
]

VERB_BOUNDARY = re.compile(
    r"\b(?:increases?|decreases?|reduces?|stabilizes?|achieves?|yields?|retains?|causes?|inhibits?|catalyzes?|outperforms?|exhibits?|shows?|boosts?|doubles?|suppresses?)\b",
    re.IGNORECASE,
)

SPLIT_CONNECTORS = re.compile(
    r"\s*(?:,\s*(?:whereas|while|and simultaneously|because)\s+|;\s*|\s+and\s+(?=(?:simultaneously\s+)?(?:reduces?|increases?|stabilizes?|accelerates?|yields?|retains?|shows?|achieves?)))\s*",
    re.IGNORECASE,
)

CONDITION_PATTERN = re.compile(
    r"(?:at\s+\d+(?:\.\d+)?\s*(?:K|°C|MPa|bar|h|hours?)|"
    r"\d+(?:\.\d+)?\s*(?:K|MPa|mS\s*cm\^-1|Ohm\s*cm\^2|g_MeOH[^,\s]*|%)|"
    r"H2/CO2\s*=\s*\d+:\d+|x\s*=\s*\d+(?:\.\d+)?)",
    re.IGNORECASE,
)

TRIG_PREFIXES = (
    "@prefix np: <http://www.nanopub.org/nschema#> .\n"
    "@prefix prov: <http://www.w3.org/ns/prov#> .\n"
    "@prefix dcterms: <http://purl.org/dc/terms/> .\n"
    "@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .\n"
    "@prefix ex: <urn:nanopub:fused:> .\n"
)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def infer_relation(clause: str) -> str:
    for pattern, relation in RELATION_PATTERNS:
        if re.search(pattern, clause, re.IGNORECASE):
            return relation
    return "states"


def extract_conditions(text: str) -> list[str]:
    seen: list[str] = []
    for m in CONDITION_PATTERN.finditer(text):
        val = m.group(0).strip()
        if val not in seen:
            seen.append(val)
    return seen


def extract_subject_before_verb(clause: str) -> str:
    """Return noun-phrase prefix strictly before the first finite verb."""
    m = VERB_BOUNDARY.search(clause)
    if m and m.start() > 0:
        return clause[: m.start()].strip(" ,;:")
    return ""


def decompose_sentence(sentence: str) -> list[str]:
    """Split a compound sentence into minimal atomic claim clauses without leaking verbs."""
    clean = re.sub(r"\s+", " ", sentence).strip()
    if not clean:
        return []
    parts = [p.strip(" ,.;") for p in SPLIT_CONNECTORS.split(clean) if p.strip(" ,.;")]
    if len(parts) <= 1:
        return [clean]
    subject_prefix = extract_subject_before_verb(parts[0])
    atomic: list[str] = []
    for idx, part in enumerate(parts):
        if idx > 0 and subject_prefix and re.match(
            r"^(?:simultaneously\s+)?(?:reduces?|increases?|stabilizes?|accelerates?|yields?|retains?|shows?|achieves?|suppresses?)\b",
            part,
            re.IGNORECASE,
        ):
            atomic.append(f"{subject_prefix} {part}")
        else:
            atomic.append(part)
    return atomic


def is_unreadable_pdf(path: Path, raw: bytes) -> bool:
    if path.suffix.lower() != ".pdf":
        return False
    decoded = raw.decode("utf-8", errors="ignore")
    if "BINARY_CORRUPT" in decoded or "NO_TEXT_LAYER" in decoded:
        return True
    words = [w for w in re.findall(r"[A-Za-z]{4,}", decoded) if w not in {"Catalog", "Type", "endobj", "stream", "endstream"}]
    return len(words) < 10


def parse_markdown_tables(text: str, source_path: str) -> list[dict[str, Any]]:
    lines = text.splitlines()
    tables: list[dict[str, Any]] = []
    i = 0
    while i < len(lines):
        if lines[i].strip().startswith("|") and i + 1 < len(lines) and re.match(r"^\|\s*[-:]+", lines[i + 1].strip()):
            headers = [h.strip() for h in lines[i].strip().strip("|").split("|")]
            start_line = i + 1
            i += 2
            rows: list[dict[str, Any]] = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                row_dict = {headers[idx]: cells[idx] if idx < len(cells) else "" for idx in range(len(headers))}
                row_dict["_line"] = i + 1
                rows.append(row_dict)
                i += 1
            tables.append({"source_path": source_path, "line_start": start_line, "headers": headers, "rows": rows})
        else:
            i += 1
    return tables


def split_prose_sections(text: str, source_path: str) -> list[dict[str, Any]]:
    lines = text.splitlines()
    section = "Preamble"
    entries: list[dict[str, Any]] = []
    for idx, line in enumerate(lines, start=1):
        s = line.strip()
        if s.startswith("#"):
            section = s.lstrip("#").strip() or section
            continue
        if not s or s.startswith("|") or s.startswith("**") or re.match(r"^ERRATUM\s*\([^)]+\)\s*:$", s, re.IGNORECASE):
            continue
        for sent in re.split(r"(?<=[.!?])\s+", s):
            sent = sent.strip()
            if len(sent) >= 20:
                entries.append({"source_path": source_path, "section": section, "line": idx, "text": sent})
    return entries


def locate_and_autocorrect(
    quote: str,
    full_text: str,
    claimed_start: int | None = None,
) -> tuple[int, int, int, bool, str]:
    exact_idx = full_text.find(quote)
    if exact_idx >= 0:
        line_no = full_text[:exact_idx].count("\n") + 1
        drifted = claimed_start is not None and claimed_start != exact_idx
        return exact_idx, exact_idx + len(quote), line_no, drifted, "exact_match"
    norm_quote = re.sub(r"\s+", " ", quote).strip()
    for m in re.finditer(r"[^\n]+", full_text):
        norm_line = re.sub(r"\s+", " ", m.group(0)).strip()
        if norm_quote in norm_line:
            line_no = full_text[: m.start()].count("\n") + 1
            return m.start(), m.end(), line_no, True, "whitespace_normalized_reanchor"
    return -1, -1, -1, False, "unverifiable_locator"


def detect_table_prose_conflicts(
    prose_entries: list[dict[str, Any]],
    tables: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], set[str]]:
    conflicts: list[dict[str, Any]] = []
    contested_numbers: set[str] = set()
    prose_nums = {num for p in prose_entries for num in re.findall(r"\b\d+\.\d+\b", p["text"])}

    for tbl in tables:
        for row in tbl["rows"]:
            row_str = " ".join(str(v) for k, v in row.items() if k != "_line")
            for num in re.findall(r"\b\d+\.\d+\b", row_str):
                if num not in prose_nums:
                    contested_numbers.add(num)
                    conflicts.append(
                        {
                            "type": "table_prose_numeric_mismatch",
                            "table_value": num,
                            "table_row": row,
                            "source_path": tbl["source_path"],
                            "line": row["_line"],
                            "detail": f"Table value {num} at line {row['_line']} does not match main prose numbers {sorted(prose_nums)}.",
                        }
                    )

    for p in prose_entries:
        if re.search(r"\b(?:erratum|misprinted|corrected value)\b", p["text"], re.IGNORECASE):
            nums = re.findall(r"\b\d+\.\d+\b", p["text"])
            contested_numbers.update(nums)
            conflicts.append(
                {
                    "type": "erratum_correction_notice",
                    "values_mentioned": nums,
                    "source_path": p["source_path"],
                    "line": p["line"],
                    "detail": p["text"],
                }
            )
    return conflicts, contested_numbers


def build_trig_string(nanopubs: list[dict[str, Any]]) -> str:
    chunks = [TRIG_PREFIXES]
    for np_item in nanopubs:
        nid = np_item["claim_id"].replace("-", "_")
        stmt = np_item["assertion"]["statement"].replace('"', '\\"')
        quote = np_item["provenance"]["verbatim_quote"].replace('"', '\\"')
        src = np_item["provenance"]["locator"]["source_path"]
        chunks.append(
            f"ex:{nid}_head {{\n"
            f"  ex:{nid} a np:Nanopublication ;\n"
            f"    np:hasAssertion ex:{nid}_assertion ;\n"
            f"    np:hasProvenance ex:{nid}_provenance ;\n"
            f"    np:hasPublicationInfo ex:{nid}_pubinfo .\n"
            f"}}\n"
            f"ex:{nid}_assertion {{\n"
            f"  ex:{nid}_assertion dcterms:description \"{stmt}\" .\n"
            f"}}\n"
            f"ex:{nid}_provenance {{\n"
            f"  ex:{nid}_assertion prov:wasQuotedFrom \"{quote}\" ;\n"
            f"    prov:hadPrimarySource \"{src}\" .\n"
            f"}}\n"
            f"ex:{nid}_pubinfo {{\n"
            f"  ex:{nid} dcterms:created \"{np_item['pubinfo']['generated_at']}\"^^xsd:dateTime .\n"
            f"}}\n"
        )
    return "\n".join(chunks)


def validate_trig_syntax(trig_text: str) -> tuple[bool, str]:
    if "@prefix np:" not in trig_text:
        return False, "Missing @prefix np: declaration"
    if trig_text.count("{") != trig_text.count("}"):
        return False, "Unbalanced braces in TriG serialization"
    return True, "ok"


def build_jsonld_graph(nanopubs: list[dict[str, Any]], source_nodes: list[dict[str, Any]]) -> dict[str, Any]:
    graph_nodes: list[dict[str, Any]] = [
        {"@id": f"urn:source:{s['sha256'][:12]}", "@type": "prov:Entity", "path": s["path"], "sha256": s["sha256"]}
        for s in source_nodes
    ]
    for np_item in nanopubs:
        graph_nodes.append(
            {
                "@id": np_item["nanopub_uri"],
                "@type": "np:Nanopublication",
                "np:hasAssertion": {
                    "@id": f"{np_item['nanopub_uri']}#assertion",
                    "relation": np_item["assertion"]["relation"],
                    "statement": np_item["assertion"]["statement"],
                    "conditions": np_item["assertion"]["conditions"],
                    "status": np_item["status"],
                },
                "np:hasProvenance": {
                    "@id": f"{np_item['nanopub_uri']}#provenance",
                    "prov:wasDerivedFrom": np_item["provenance"]["locator"]["source_path"],
                    "verbatim_quote": np_item["provenance"]["verbatim_quote"],
                    "locator": np_item["provenance"]["locator"],
                },
            }
        )
    return {
        "@context": {
            "np": "http://www.nanopub.org/nschema#",
            "prov": "http://www.w3.org/ns/prov#",
            "dcterms": "http://purl.org/dc/terms/",
        },
        "@graph": graph_nodes,
    }


def check_graph_integrity(result_data: dict[str, Any]) -> tuple[bool, list[str]]:
    errors: list[str] = []
    for np_item in result_data.get("nanopublications", []):
        cid = np_item.get("claim_id", "unknown")
        rel = np_item.get("assertion", {}).get("relation")
        if rel not in CONTROLLED_RELATIONS:
            errors.append(f"Invalid controlled relation '{rel}' in {cid}")
        prov = np_item.get("provenance", {})
        loc = prov.get("locator") or {}
        if not prov.get("verbatim_quote"):
            errors.append(f"Orphan assertion without verbatim_quote: {cid}")
        if not loc.get("source_path") or loc.get("char_start", -1) < 0:
            errors.append(f"Dangling locator in: {cid}")
    trig_str = result_data.get("formats", {}).get("trig_serialization", "")
    if result_data.get("nanopublications") and trig_str:
        ok, msg = validate_trig_syntax(trig_str)
        if not ok:
            errors.append(f"TriG-in-JSON syntax error: {msg}")
    return len(errors) == 0, errors


def render_markdown_report(result_data: dict[str, Any]) -> str:
    lines = [
        f"# Nanopublication Provenance Report: {result_data['case_id']}",
        "",
        f"- **Status**: `{result_data['status']}`",
        f"- **Total Atomic Nanopublications**: {len(result_data['nanopublications'])}",
        "",
        "| Claim ID | Status | Relation | Atomic Assertion | Locator | Evidence Quote |",
        "|---|---|---|---|---|---|",
    ]
    for np_item in result_data["nanopublications"]:
        loc = np_item["provenance"]["locator"]
        loc_str = f"{loc['source_path']}:{loc['line_start']} (chars {loc['char_start']}-{loc['char_end']})"
        stmt = np_item["assertion"]["statement"].replace("|", "\\|")
        quote = np_item["provenance"]["verbatim_quote"].replace("|", "\\|")
        rel = np_item["assertion"]["relation"]
        lines.append(f"| {np_item['claim_id']} | {np_item['status']} | `{rel}` | {stmt} | {loc_str} | {quote} |")
    if result_data["uncertainty_and_gaps"]:
        lines.extend(["", "## Uncertainty & Gaps", ""])
        for g in result_data["uncertainty_and_gaps"]:
            lines.append(f"- **{g['type']}**: {g.get('detail', '')}")
    return "\n".join(lines) + "\n"


def run_pipeline(case_json_path: Path, output_dir: Path, work_dir: Path) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    work_dir.mkdir(parents=True, exist_ok=True)

    case_data = json.loads(case_json_path.read_text(encoding="utf-8"))
    case_id = case_data.get("case_id", "unknown_case")
    case_dir = case_json_path.parent
    source_meta = case_data.get("source_metadata", {})

    source_nodes: list[dict[str, Any]] = []
    full_texts: dict[str, str] = {}
    prose_entries: list[dict[str, Any]] = []
    tables: list[dict[str, Any]] = []
    uncertainty_and_gaps: list[dict[str, Any]] = []
    change_records: list[dict[str, Any]] = []

    for mat in case_data.get("materials", []):
        rel_path = mat["path"] if isinstance(mat, dict) else str(mat)
        mat_path = (case_dir / rel_path).resolve()
        if not mat_path.exists():
            uncertainty_and_gaps.append({"type": "missing_material", "path": rel_path, "detail": f"Missing file: {rel_path}"})
            continue
        raw = mat_path.read_bytes()
        if is_unreadable_pdf(mat_path, raw):
            uncertainty_and_gaps.append(
                {
                    "type": "corrupt_or_unreadable_pdf",
                    "path": rel_path,
                    "detail": "PDF has no extractable text layer; OCR or human takeover required.",
                }
            )
            continue
        text = raw.decode("utf-8", errors="replace")
        full_texts[rel_path] = text
        source_nodes.append({"path": rel_path, "sha256": sha256_bytes(raw)})
        prose_entries.extend(split_prose_sections(text, rel_path))
        tables.extend(parse_markdown_tables(text, rel_path))

    conflicts, contested_numbers = detect_table_prose_conflicts(prose_entries, tables)
    uncertainty_and_gaps.extend(conflicts)

    nanopublications: list[dict[str, Any]] = []
    claim_counter = 0
    for entry in prose_entries:
        quote = entry["text"]
        c_start, c_end, line_no, corrected, loc_status = locate_and_autocorrect(quote, full_texts[entry["source_path"]])
        for atomic_clause in decompose_sentence(quote):
            claim_counter += 1
            claim_id = f"{case_id}-np-{claim_counter:03d}"
            if corrected:
                change_records.append(
                    {
                        "type": "locator_auto_corrected",
                        "claim_id": claim_id,
                        "method": loc_status,
                        "new_char_range": [c_start, c_end],
                    }
                )
            relation = infer_relation(atomic_clause)
            conditions = extract_conditions(atomic_clause) or extract_conditions(quote)
            is_contested = any(num in atomic_clause for num in contested_numbers)
            is_unreported = relation == "not_reported"
            if is_unreported:
                uncertainty_and_gaps.append({"type": "unreported_parameter", "claim_id": claim_id, "detail": atomic_clause})

            np_status = "contested" if is_contested else ("unreported" if is_unreported else "verified")
            subject_guess = extract_subject_before_verb(atomic_clause) or (atomic_clause.split()[0] if atomic_clause.split() else "Unknown")
            nanopublications.append(
                {
                    "nanopub_uri": f"urn:nanopub:fused:{sha256_bytes((claim_id + ':' + atomic_clause).encode())[:12]}",
                    "claim_id": claim_id,
                    "status": np_status,
                    "assertion": {
                        "subject": subject_guess,
                        "relation": relation,
                        "statement": atomic_clause,
                        "conditions": conditions,
                        "is_atomic": True,
                    },
                    "provenance": {
                        "verbatim_quote": quote,
                        "locator_verification": loc_status,
                        "locator": {
                            "source_path": entry["source_path"],
                            "section": entry["section"],
                            "line_start": line_no,
                            "line_end": line_no,
                            "char_start": c_start,
                            "char_end": c_end,
                        },
                        "source_metadata": source_meta,
                    },
                    "pubinfo": {
                        "generated_at": datetime.now(timezone.utc).isoformat(),
                        "generator": "submission/scripts/np_graph_engine.py",
                    },
                }
            )

    if not source_nodes:
        status = "unverifiable"
    elif any(g["type"] in {"missing_material", "corrupt_or_unreadable_pdf"} for g in uncertainty_and_gaps):
        status = "partial" if nanopublications else "unverifiable"
    else:
        status = "success"

    trig_str = build_trig_string(nanopublications)
    jsonld_obj = build_jsonld_graph(nanopublications, source_nodes)

    result: dict[str, Any] = {
        "case_id": case_id,
        "status": status,
        "nanopublications": nanopublications,
        "provenance_summary": {
            "total_nanopublications": len(nanopublications),
            "source_nodes": source_nodes,
            "source_metadata": source_meta,
            "tables_parsed": len(tables),
            "controlled_vocabulary": list(CONTROLLED_RELATIONS),
        },
        "uncertainty_and_gaps": uncertainty_and_gaps,
        "change_records": change_records,
        "formats": {
            "jsonld_graph": jsonld_obj,
            "trig_serialization": trig_str,
        },
    }
    for req in case_data.get("output_contract", {}).get("required_fields", []):
        result.setdefault(req, None)

    (output_dir / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    (output_dir / "traceability_report.md").write_text(render_markdown_report(result), encoding="utf-8")
    return result


def self_test() -> int:
    clauses = decompose_sentence(
        "Ta-doping increases ionic conductivity to 1.15 mS cm^-1 and simultaneously reduces interfacial resistance to 24 Ohm cm^2."
    )
    assert len(clauses) == 2, f"Expected 2 atomic clauses, got {clauses}"
    assert infer_relation(clauses[0]) == "increases"
    assert infer_relation(clauses[1]) == "decreases", f"Got {infer_relation(clauses[1])} for {clauses[1]}"

    with tempfile.TemporaryDirectory() as tmp:
        tp = Path(tmp)
        mat = tp / "materials"
        mat.mkdir()
        (mat / "p.md").write_text(
            "# Sec\n\n## Data\n\nSample X achieves 1.15 mS cm^-1 at 298 K and retains 94% selectivity.\n\n| Sample | Cond |\n|---|---|\n| X | 0.92 |\n",
            encoding="utf-8",
        )
        cj = tp / "case.json"
        cj.write_text(
            json.dumps(
                {
                    "case_id": "fused_self_test",
                    "materials": [{"path": "materials/p.md"}],
                    "source_metadata": {"title": "Fused Test"},
                    "output_contract": {"required_fields": ["case_id", "status", "nanopublications", "provenance_summary", "uncertainty_and_gaps", "change_records"]},
                }
            ),
            encoding="utf-8",
        )
        res = run_pipeline(cj, tp / "out", tp / "work")
        assert res["status"] == "success"
        assert len(res["nanopublications"]) >= 2
        assert any(g["type"] == "table_prose_numeric_mismatch" for g in res["uncertainty_and_gaps"])
        ok, errs = check_graph_integrity(res)
        assert ok, f"Graph check failed: {errs}"
    print("FUSED_SELF_TEST_PASS")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="np_graph_engine.py",
        description="Fused Nanopublication Engine: Atomic Claims + PROV-O Graph + Locator Auto-Correction.",
    )
    parser.add_argument("--self-test", action="store_true", help="Run built-in self-test suite.")
    sub = parser.add_subparsers(dest="command")

    p_run = sub.add_parser("run", help="Run full Harbor pipeline on case.json")
    p_run.add_argument("--case-json", required=True, type=Path)
    p_run.add_argument("--output-dir", required=True, type=Path)
    p_run.add_argument("--work-dir", default=Path("/app/work"), type=Path)

    p_dec = sub.add_parser("decompose", help="Decompose a compound sentence into atomic claims")
    p_dec.add_argument("--text", required=True)

    p_loc = sub.add_parser("verify-locators", help="Verify and auto-correct locators in result.json")
    p_loc.add_argument("--result", required=True, type=Path)
    p_loc.add_argument("--materials-dir", required=True, type=Path)

    p_gc = sub.add_parser("graph-check", help="Check PROV-O graph reachability and TriG-in-JSON syntax")
    p_gc.add_argument("--result", required=True, type=Path)

    p_exp = sub.add_parser("export-formats", help="Export Markdown traceability report from result.json")
    p_exp.add_argument("--result", required=True, type=Path)
    p_exp.add_argument("--out-dir", required=True, type=Path)

    args = parser.parse_args()
    if args.self_test:
        return self_test()
    if args.command == "run":
        res = run_pipeline(args.case_json, args.output_dir, args.work_dir)
        print(json.dumps({"case_id": res["case_id"], "status": res["status"], "count": len(res["nanopublications"])}))
        return 0
    if args.command == "decompose":
        print(json.dumps(decompose_sentence(args.text), ensure_ascii=False, indent=2))
        return 0
    if args.command == "verify-locators":
        data = json.loads(args.result.read_text(encoding="utf-8"))
        fixed = 0
        for np_item in data.get("nanopublications", []):
            loc = np_item["provenance"]["locator"]
            src_file = args.materials_dir / loc["source_path"]
            if src_file.exists():
                txt = src_file.read_text(encoding="utf-8", errors="replace")
                cs, ce, ln, drifted, _ = locate_and_autocorrect(
                    np_item["provenance"]["verbatim_quote"], txt, loc.get("char_start")
                )
                if drifted and cs >= 0:
                    loc["char_start"], loc["char_end"], loc["line_start"], loc["line_end"] = cs, ce, ln, ln
                    fixed += 1
        print(json.dumps({"fixed_locators": fixed}))
        return 0
    if args.command == "graph-check":
        data = json.loads(args.result.read_text(encoding="utf-8"))
        ok, errs = check_graph_integrity(data)
        print(json.dumps({"valid": ok, "errors": errs}, indent=2))
        return 0 if ok else 1
    if args.command == "export-formats":
        args.out_dir.mkdir(parents=True, exist_ok=True)
        data = json.loads(args.result.read_text(encoding="utf-8"))
        (args.out_dir / "traceability_report.md").write_text(render_markdown_report(data), encoding="utf-8")
        print(json.dumps({"exported": str(args.out_dir / "traceability_report.md")}))
        return 0

    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
