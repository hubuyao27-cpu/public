#!/usr/bin/env python3
"""Mechanically audit translated segments for completeness, terminology consistency, numbers, refs, and negations."""

import argparse
import json
import re
from pathlib import Path
from typing import Any, Dict, List


NUMBER_RE = re.compile(r"(?<![A-Za-z])\d+(?:[.,]\d+)?")
CITE_NUM_RE = re.compile(r"\[(\d+(?:\s*[-–,]\s*\d+)*)\]")
FIG_NUM_RE = re.compile(r"\b(?:Fig(?:ure)?s?|Table|Tables|Eq(?:uation)?s?|Scheme)\s*\.?\s*\(?(\d+[a-zA-Z]?)\)?", re.IGNORECASE)
NEGATION_EN_RE = re.compile(r"\b(?:not|never|no\s+significant|neither|nor|without|unless|except|cannot|fail(?:ed|s)?\s+to)\b", re.IGNORECASE)
NEGATION_ZH_RE = re.compile(r"(?:不|未|无|非|没|除非|除|不能|未能|并不|绝不)")


def normalize_number(token: str) -> str:
    return token.replace(",", "")


def audit_translations(
    segments: List[Dict[str, Any]],
    translated: List[Dict[str, Any]],
    glossary_terms: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Run deterministic checks across all aligned segments."""
    src_by_id = {seg["id"]: seg for seg in segments}
    tgt_by_id: Dict[str, Dict[str, Any]] = {}
    duplicate_ids: List[str] = []

    for item in translated:
        sid = item.get("id", "")
        if sid in tgt_by_id:
            duplicate_ids.append(sid)
        tgt_by_id[sid] = item

    missing_ids = [seg["id"] for seg in segments if seg["id"] not in tgt_by_id]
    extra_ids = [item["id"] for item in translated if item.get("id") not in src_by_id]

    issues: List[Dict[str, Any]] = []
    glossary_checks = 0
    glossary_hits = 0
    number_checks = 0
    number_hits = 0
    ref_checks = 0
    ref_hits = 0
    uncertain_ids: List[str] = []

    for seg in segments:
        sid = seg["id"]
        if seg.get("kind") == "unreadable_page":
            continue
        item = tgt_by_id.get(sid)
        if not item:
            issues.append({"severity": "ERROR", "type": "missing_segment", "id": sid, "detail": "Segment missing in translation."})
            continue

        src_text = seg.get("text", "")
        tgt_text = item.get("target_text", "")

        if item.get("uncertain") or "[UNCERTAIN" in tgt_text:
            uncertain_ids.append(sid)

        if src_text.strip() and not tgt_text.strip():
            issues.append({"severity": "ERROR", "type": "empty_translation", "id": sid, "detail": "Target translation is empty."})
            continue

        # 1. Glossary consistency check
        for term in glossary_terms:
            src_term = term.get("source", "").strip()
            tgt_term = term.get("target", "").strip()
            if not src_term or not tgt_term:
                continue
            pattern = re.compile(r"\b" + re.escape(src_term) + r"\b", re.IGNORECASE)
            if pattern.search(src_text):
                glossary_checks += 1
                allowed = [tgt_term] + [a.strip() for a in term.get("allowed_variants", []) if a.strip()]
                if any(cand in tgt_text for cand in allowed):
                    glossary_hits += 1
                else:
                    issues.append(
                        {
                            "severity": "WARNING",
                            "type": "glossary_mismatch",
                            "id": sid,
                            "detail": f"Source has '{src_term}' -> expected locked translation '{tgt_term}'.",
                        }
                    )

        # 2. Numeric preservation check
        src_nums = [normalize_number(n) for n in NUMBER_RE.findall(src_text)]
        tgt_nums = set(normalize_number(n) for n in NUMBER_RE.findall(tgt_text))
        for num in src_nums:
            number_checks += 1
            if num in tgt_nums:
                number_hits += 1
            else:
                issues.append(
                    {
                        "severity": "WARNING",
                        "type": "number_missing",
                        "id": sid,
                        "detail": f"Number '{num}' in source not found verbatim in target.",
                    }
                )

        # 3. Citation & Figure/Table/Equation reference preservation check
        src_cites = CITE_NUM_RE.findall(src_text)
        for cite in src_cites:
            ref_checks += 1
            if cite in tgt_text:
                ref_hits += 1
            else:
                issues.append(
                    {
                        "severity": "ERROR",
                        "type": "citation_missing",
                        "id": sid,
                        "detail": f"Citation '[{cite}]' missing in target.",
                    }
                )

        src_fig_nums = FIG_NUM_RE.findall(src_text)
        for fnum in src_fig_nums:
            ref_checks += 1
            if fnum in tgt_text:
                ref_hits += 1
            else:
                issues.append(
                    {
                        "severity": "WARNING",
                        "type": "figure_ref_missing",
                        "id": sid,
                        "detail": f"Figure/Table/Eq reference number '{fnum}' missing in target.",
                    }
                )

        # 4. Negation cue check
        if NEGATION_EN_RE.search(src_text) and not NEGATION_ZH_RE.search(tgt_text):
            issues.append(
                {
                    "severity": "WARNING",
                    "type": "negation_review",
                    "id": sid,
                    "detail": "Source contains negation/restriction cue; verify Chinese negation fidelity.",
                }
            )

    translatable_count = sum(1 for s in segments if s.get("kind") != "unreadable_page")
    covered_count = sum(1 for s in segments if s.get("kind") != "unreadable_page" and s["id"] in tgt_by_id)

    error_count = sum(1 for i in issues if i["severity"] == "ERROR")
    warning_count = sum(1 for i in issues if i["severity"] == "WARNING")

    metrics = {
        "total_segments": len(segments),
        "translatable_segments": translatable_count,
        "covered_segments": covered_count,
        "coverage_rate": round(covered_count / translatable_count, 4) if translatable_count else 1.0,
        "glossary_checks": glossary_checks,
        "glossary_adherence_rate": round(glossary_hits / glossary_checks, 4) if glossary_checks else 1.0,
        "number_checks": number_checks,
        "numeric_fidelity_rate": round(number_hits / number_checks, 4) if number_checks else 1.0,
        "reference_checks": ref_checks,
        "reference_fidelity_rate": round(ref_hits / ref_checks, 4) if ref_checks else 1.0,
        "uncertain_segments": len(uncertain_ids),
        "error_count": error_count,
        "warning_count": warning_count,
    }

    return {
        "metrics": metrics,
        "missing_ids": missing_ids,
        "extra_ids": extra_ids,
        "duplicate_ids": duplicate_ids,
        "uncertain_ids": uncertain_ids,
        "issues": issues,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Verify translated segments against source segments and glossary.")
    parser.add_argument("--segments", required=True, help="Path to extracted segments.json")
    parser.add_argument("--translated", required=True, help="Path to translated_segments.json")
    parser.add_argument("--glossary", required=False, help="Path to glossary.json")
    parser.add_argument("--out", required=True, help="Path to write audit_report.json")
    args = parser.parse_args()

    segments = json.loads(Path(args.segments).read_text(encoding="utf-8"))
    translated = json.loads(Path(args.translated).read_text(encoding="utf-8"))
    glossary_terms: List[Dict[str, Any]] = []
    if args.glossary and Path(args.glossary).exists():
        glossary_data = json.loads(Path(args.glossary).read_text(encoding="utf-8"))
        glossary_terms = glossary_data.get("terms", [])

    report = audit_translations(segments, translated, glossary_terms)
    Path(args.out).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    m = report["metrics"]
    print(
        f"Audit complete: coverage={m['coverage_rate']:.1%}, "
        f"glossary={m['glossary_adherence_rate']:.1%}, "
        f"numbers={m['numeric_fidelity_rate']:.1%}, "
        f"errors={m['error_count']}, warnings={m['warning_count']}"
    )


if __name__ == "__main__":
    main()
