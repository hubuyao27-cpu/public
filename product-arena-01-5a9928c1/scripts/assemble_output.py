#!/usr/bin/env python3
"""Assemble final bilingual Markdown, glossary table, and Harbor-compliant result.json."""

import argparse
import json
from pathlib import Path
from typing import Any, Dict, List


def load_json_optional(path_str: str | None, default: Any) -> Any:
    if not path_str:
        return default
    p = Path(path_str)
    if not p.exists():
        return default
    return json.loads(p.read_text(encoding="utf-8"))


def render_bilingual_markdown(translated: List[Dict[str, Any]], audit: Dict[str, Any]) -> str:
    lines: List[str] = [
        "# 双语对照文献译文 (Bilingual Scientific Translation)",
        "",
    ]
    metrics = audit.get("metrics", {})
    if metrics:
        lines.extend(
            [
                "## 质量核验摘要 (Audit Summary)",
                f"- **段落覆盖率 (Coverage)**: {metrics.get('covered_segments', 0)}/{metrics.get('translatable_segments', 0)} ({metrics.get('coverage_rate', 0):.1%})",
                f"- **术语一致率 (Glossary Adherence)**: {metrics.get('glossary_adherence_rate', 1):.1%} ({metrics.get('glossary_checks', 0)} checks)",
                f"- **数值保留率 (Numeric Fidelity)**: {metrics.get('numeric_fidelity_rate', 1):.1%} ({metrics.get('number_checks', 0)} checks)",
                f"- **引用/图表编号保留率 (Reference Fidelity)**: {metrics.get('reference_fidelity_rate', 1):.1%} ({metrics.get('reference_checks', 0)} checks)",
                f"- **待复核不确定段落 (Uncertain Segments)**: {metrics.get('uncertain_segments', 0)}",
                "",
                "---",
                "",
            ]
        )

    current_section = None
    for item in translated:
        section = item.get("section") or "Body"
        if section != current_section:
            current_section = section
            lines.append(f"## {section}")
            lines.append("")

        sid = item.get("id", "P???")
        page = item.get("page", "?")
        src = item.get("source_text", "").strip()
        tgt = item.get("target_text", "").strip()
        rationale = item.get("rationale", "").strip()
        uncertain = item.get("uncertain", False)
        unote = item.get("uncertainty_note", "").strip()

        lines.append(f"### [{sid}] (Page {page})")
        lines.append(f"**原文 (Source)**: {src}")
        lines.append("")
        lines.append(f"**译文 (Translation)**: {tgt}")
        if rationale:
            lines.append(f"- *译法依据*: {rationale}")
        if uncertain or unote:
            lines.append(f"- *不确定性标注*: {unote or '标记为待人工核验'}")
        lines.append("")

    return "\n".join(lines)


def render_glossary_markdown(glossary: Dict[str, Any]) -> str:
    terms = glossary.get("terms", [])
    lines = [
        "# 锁定术语表 (Locked Domain Glossary)",
        "",
        "| 原文术语 (Source) | 锁定译名 (Target) | 缩写/别名 (Aliases) | 备注 (Note) |",
        "|---|---|---|---|",
    ]
    for t in terms:
        src = t.get("source", "").replace("|", "\\|")
        tgt = t.get("target", "").replace("|", "\\|")
        aliases = ", ".join(t.get("aliases", [])).replace("|", "\\|")
        note = t.get("note", "").replace("|", "\\|")
        lines.append(f"| {src} | {tgt} | {aliases} | {note} |")
    lines.append("")
    return "\n".join(lines)


def build_result_json(
    case_data: Dict[str, Any],
    translated: List[Dict[str, Any]],
    glossary: Dict[str, Any],
    audit: Dict[str, Any],
    extraction: Dict[str, Any],
) -> Dict[str, Any]:
    metrics = audit.get("metrics", {})
    warnings = list(extraction.get("warnings", []))
    uncertain_items = [
        {"id": x.get("id"), "page": x.get("page"), "note": x.get("uncertainty_note") or "Marked uncertain"}
        for x in translated
        if x.get("uncertain")
    ]
    unreadable_pages = [p["page"] for p in extraction.get("pages", []) if p.get("status") == "empty_or_scanned"]

    if not translated:
        status = "unable_to_determine"
    elif unreadable_pages or metrics.get("error_count", 0) > 0 or metrics.get("coverage_rate", 0) < 1.0:
        status = "partial"
    else:
        status = "success"

    result: Dict[str, Any] = {}
    # Preserve any declared output_contract keys if present in case.json
    contract = case_data.get("output_contract")
    if isinstance(contract, dict):
        for key in contract:
            result[key] = None

    result.update(
        {
            "case_id": case_data.get("case_id", "local-case"),
            "status": status,
            "translation_summary": (
                f"Translated {metrics.get('covered_segments', len(translated))}/"
                f"{metrics.get('translatable_segments', len(translated))} segments "
                f"with {metrics.get('glossary_adherence_rate', 1):.1%} glossary adherence."
            ),
            "bilingual_segments": translated,
            "glossary": glossary.get("terms", []),
            "audit_metrics": metrics,
            "audit_issues": audit.get("issues", []),
            "sources": {
                "input_file": extraction.get("input_file"),
                "extraction_backend": extraction.get("backend"),
                "total_pages": extraction.get("total_pages"),
                "pages": extraction.get("pages", []),
            },
            "uncertainty": {
                "unreadable_pages": unreadable_pages,
                "uncertain_segments": uncertain_items,
                "extraction_warnings": warnings,
            },
            "limitations": (
                "Unreadable/scanned pages without OCR text layer are flagged rather than fabricated."
                if unreadable_pages
                else "All extractable text segments processed and mechanically audited."
            ),
        }
    )
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Assemble final result.json and Markdown deliverables.")
    parser.add_argument("--case", required=False, help="Path to /input/case.json")
    parser.add_argument("--translated", required=True, help="Path to translated_segments.json")
    parser.add_argument("--glossary", required=False, help="Path to glossary.json")
    parser.add_argument("--audit", required=False, help="Path to audit_report.json")
    parser.add_argument("--extraction", required=False, help="Path to extraction_report.json")
    parser.add_argument("--out-dir", required=True, help="Output directory (e.g., /app/output)")
    args = parser.parse_args()

    case_data = load_json_optional(args.case, {})
    translated = load_json_optional(args.translated, [])
    glossary = load_json_optional(args.glossary, {"terms": []})
    audit = load_json_optional(args.audit, {"metrics": {}, "issues": []})
    extraction = load_json_optional(args.extraction, {"pages": [], "warnings": []})

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    result = build_result_json(case_data, translated, glossary, audit, extraction)
    (out_dir / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "bilingual_translation.md").write_text(
        render_bilingual_markdown(translated, audit), encoding="utf-8"
    )
    (out_dir / "glossary.md").write_text(render_glossary_markdown(glossary), encoding="utf-8")
    print(f"Assembled outputs in {out_dir} (status={result['status']}).")


if __name__ == "__main__":
    main()
