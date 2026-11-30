#!/usr/bin/env python3
"""Academic Prose Polishing & Provenance Auditor (Promoted Submission)."""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any


SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_ROOT = SCRIPT_DIR.parent
DEFAULT_VENUE_PROFILES = SKILL_ROOT / "resources" / "venue_profiles.json"
DEFAULT_HEDGE_MATRIX = SKILL_ROOT / "resources" / "hedge_causality_matrix.json"

# Avoid splitting on common academic abbreviations ('vs.', 'Fig.', 'Eq.', 'et al.', 'e.g.', 'i.e.') or '??'.
SENTENCE_SPLIT_RE = re.compile(
    r"(?<!vs\.)(?<!Fig\.)(?<!Eq\.)(?<!e\.g\.)(?<!i\.e\.)(?<!al\.)(?<!\?\?)(?<=[.!?])\s+(?=[A-Z\\\[])"
)
NUMBER_TOKEN_RE = re.compile(r"\b\d+(?:\.\d+)?(?:\s*(?:±|\+/-)\s*\d+(?:\.\d+)?)?")
CITATION_RE = re.compile(
    r"(?:\[\d+(?:[,\-–]\s*\d+)*\]|\\cite\{[^}]+\}|\([A-Z][A-Za-z]+(?:\s+et\s+al\.)?,\s*\d{4}[a-z]?\))"
)
POINTER_RE = re.compile(r"\b(?:Fig\.|Table|Eq\.)\s*\(?\d+[a-zA-Z]?\)?")
CJK_NOTE_RE = re.compile(r"\([^)]*[\u4e00-\u9fff]+[^)]*\)")
LATEX_ENV_RE = re.compile(r"^\\(?:section|subsection|begin|end)\b")


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def split_sentences_with_lines(text: str) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    in_math_env = False
    for line_no, raw_line in enumerate(text.splitlines(), start=1):
        stripped = raw_line.strip()
        if not stripped:
            continue
        if stripped.startswith("\\begin{equation") or stripped.startswith("\\begin{align"):
            in_math_env = True
            records.append({"line": line_no, "text": stripped, "kind": "latex_env"})
            continue
        if stripped.startswith("\\end{equation") or stripped.startswith("\\end{align"):
            in_math_env = False
            records.append({"line": line_no, "text": stripped, "kind": "latex_env"})
            continue
        if in_math_env:
            records.append({"line": line_no, "text": stripped, "kind": "math_body"})
            continue
        if stripped.startswith("#") or LATEX_ENV_RE.match(stripped):
            records.append({"line": line_no, "text": stripped, "kind": "heading"})
            continue
        if stripped.startswith("[TODO"):
            records.append({"line": line_no, "text": stripped, "kind": "placeholder"})
            continue
        parts = SENTENCE_SPLIT_RE.split(stripped)
        for p in parts:
            p_clean = p.strip()
            if p_clean:
                records.append({"line": line_no, "text": p_clean, "kind": "prose"})
    return records


def extract_locks(text: str) -> dict[str, list[str]]:
    return {
        "numbers": [m.group(0).strip() for m in NUMBER_TOKEN_RE.finditer(text)],
        "citations": [m.group(0).strip() for m in CITATION_RE.finditer(text)],
        "pointers": [m.group(0).strip() for m in POINTER_RE.finditer(text)],
    }


def classify_hedge_tier(text: str, matrix: dict[str, Any]) -> dict[str, Any]:
    lower = text.lower()
    tiers = matrix.get("hedge_tiers", {})
    found: dict[str, list[str]] = {}
    for tier_name in ("tentative", "moderate", "strong"):
        hits = [w for w in tiers.get(tier_name, []) if re.search(rf"\b{re.escape(w)}\b", lower)]
        if hits:
            found[tier_name] = hits
    if "strong" in found and "tentative" not in found:
        primary = "strong"
    elif "tentative" in found:
        primary = "tentative"
    elif "moderate" in found:
        primary = "moderate"
    else:
        primary = "neutral"
    return {"primary_tier": primary, "markers": found}


def audit_glossary_and_conflicts(glossary: dict[str, Any]) -> tuple[list[str], list[dict[str, Any]]]:
    alias_to_canons: dict[str, set[str]] = {}
    conflicts: list[str] = []
    entries = glossary.get("terms", [])
    for entry in entries:
        canon = entry.get("canonical", "").strip()
        for var in entry.get("aliases", []) + entry.get("forbidden_variants", []):
            key = var.lower().strip()
            if key:
                alias_to_canons.setdefault(key, set()).add(canon)
    for alias, canons in sorted(alias_to_canons.items()):
        if len(canons) > 1:
            conflicts.append(
                f"Glossary conflict: variant '{alias}' maps to multiple canonical terms {sorted(canons)}; auto-replacement disabled for safety."
            )
    return conflicts, entries


def apply_rewrites(
    sentence: str,
    venue_profiles: dict[str, Any],
    glossary_entries: list[dict[str, Any]],
    has_conflicts: bool,
    seen_canonical: set[str],
) -> tuple[str, list[dict[str, str]], list[str]]:
    revised = sentence
    edits: list[dict[str, str]] = []
    warnings: list[str] = []

    for cjk_match in CJK_NOTE_RE.finditer(revised):
        warnings.append(f"Inline bilingual/CJK note preserved for author resolution: {cjk_match.group(0)}")

    for rule in venue_profiles.get("chinglish_rewrites", []) + venue_profiles.get("grammar_rewrites", []):
        pat = re.compile(rule["pattern"])
        if pat.search(revised):
            new_text = pat.sub(rule["replacement"], revised)
            if new_text != revised:
                edits.append({
                    "edit_type": rule["edit_type"],
                    "reason": rule["reason"],
                })
                revised = new_text

    if not has_conflicts:
        for entry in glossary_entries:
            canon = entry.get("canonical", "").strip()
            abbr = entry.get("first_use_abbreviation", "").strip()
            if canon and canon in revised:
                seen_canonical.add(canon)
            for bad in entry.get("forbidden_variants", []):
                if not bad:
                    continue
                # Prevent duplicate '(ABBR) (ABBR)' if the abbreviation already follows 'bad'.
                if abbr and re.search(rf"\b{re.escape(bad)}\s*\({re.escape(abbr)}\)", revised):
                    pat_with_abbr = re.compile(rf"\b{re.escape(bad)}\s*\({re.escape(abbr)}\)")
                    new_text = pat_with_abbr.sub(canon, revised, count=1)
                else:
                    pat = re.compile(rf"\b{re.escape(bad)}\b")
                    if pat.search(revised) and canon not in revised:
                        target_form = abbr if (canon in seen_canonical and abbr) else canon
                        new_text = pat.sub(target_form, revised, count=1)
                    else:
                        new_text = revised

                if new_text != revised:
                    seen_canonical.add(canon)
                    edits.append({
                        "edit_type": "terminology_glossary",
                        "reason": f"Normalize '{bad}' to '{canon}' per glossary.",
                    })
                    revised = new_text

    return revised, edits, warnings


def verify_sentence_fidelity(
    orig: str,
    rev: str,
    hedge_matrix: dict[str, Any],
) -> tuple[bool, list[str], dict[str, Any]]:
    orig_locks = extract_locks(orig)
    rev_locks = extract_locks(rev)
    violations: list[str] = []

    for key in ("numbers", "citations", "pointers"):
        if Counter(orig_locks[key]) != Counter(rev_locks[key]):
            violations.append(f"Lock violation on {key}: {orig_locks[key]} -> {rev_locks[key]}")

    orig_hedge = classify_hedge_tier(orig, hedge_matrix)
    rev_hedge = classify_hedge_tier(rev, hedge_matrix)
    if orig_hedge["primary_tier"] == "tentative" and rev_hedge["primary_tier"] == "strong":
        violations.append(
            f"Hedge inflation detected: {orig_hedge['primary_tier']} -> {rev_hedge['primary_tier']}"
        )

    return (len(violations) == 0), violations, {
        "locks": rev_locks,
        "hedge_before": orig_hedge,
        "hedge_after": rev_hedge,
    }


def run_audit_and_polish(
    input_dir: Path,
    output_dir: Path,
    venue_profiles_path: Path = DEFAULT_VENUE_PROFILES,
    hedge_matrix_path: Path = DEFAULT_HEDGE_MATRIX,
) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    case_path = input_dir / "case.json"
    if not case_path.exists():
        raise FileNotFoundError(f"Missing case.json at {case_path}")

    case_data = load_json(case_path)
    venue_profiles = load_json(venue_profiles_path)
    hedge_matrix = load_json(hedge_matrix_path)

    case_id = case_data.get("case_id", "unknown_case")
    target_venue = case_data.get("target_venue", "").strip()
    materials = case_data.get("materials", {})

    uncertainty: list[str] = []
    sources: list[str] = [str(case_path)]

    if not target_venue:
        uncertainty.append("target_venue is unspecified in case.json; venue register audit fell back to journal_article.")
        effective_venue = "journal_article"
    elif target_venue not in venue_profiles.get("venue_profiles", {}):
        uncertainty.append(f"Unknown target_venue '{target_venue}'; using journal_article baseline.")
        effective_venue = "journal_article"
    else:
        effective_venue = target_venue

    glossary: dict[str, Any] = {"terms": []}
    g_rel = materials.get("glossary")
    if g_rel:
        g_path = input_dir / g_rel
        if g_path.exists():
            glossary = load_json(g_path)
            sources.append(str(g_path))
        else:
            uncertainty.append(f"Missing glossary file: {g_rel}")

    conflicts, glossary_entries = audit_glossary_and_conflicts(glossary)
    uncertainty.extend(conflicts)

    for mat_key, mat_rel in materials.items():
        if mat_key in ("manuscript", "glossary"):
            continue
        m_path = input_dir / mat_rel
        if not m_path.exists():
            uncertainty.append(f"Missing referenced material '{mat_key}': {mat_rel}")

    ms_rel = materials.get("manuscript", "")
    ms_path = input_dir / ms_rel
    if not ms_path.exists():
        uncertainty.append(f"Missing primary manuscript: {ms_rel}")
        raw_text = ""
    else:
        sources.append(str(ms_path))
        raw_text = ms_path.read_text(encoding="utf-8", errors="replace")
        if "\ufffd" in raw_text:
            uncertainty.append("Encoding corruption (U+FFFD) detected in manuscript.")
        if raw_text.count("{") != raw_text.count("}"):
            uncertainty.append(
                f"Unclosed/unbalanced LaTeX braces detected (open={raw_text.count('{')}, close={raw_text.count('}')})."
            )

    records = split_sentences_with_lines(raw_text)
    polished_lines: list[str] = []
    change_records: list[dict[str, Any]] = []
    fact_mapping: list[dict[str, Any]] = []
    provenance_rows: list[dict[str, Any]] = []
    seen_canonical: set[str] = set()

    for idx, rec in enumerate(records, start=1):
        orig = rec["text"]
        line_no = rec["line"]
        kind = rec["kind"]

        if kind != "prose":
            if kind == "placeholder":
                uncertainty.append(f"Line {line_no}: Placeholder detected ({orig}); content not fabricated.")
            polished_lines.append(orig)
            provenance_rows.append({
                "sentence_id": idx,
                "line": line_no,
                "kind": kind,
                "status": "PRESERVED_VERBATIM",
            })
            continue

        if "??" in orig:
            uncertainty.append(f"Line {line_no}: Corrupted value marker '??' detected; left intact for author.")

        rev, edits, sent_warnings = apply_rewrites(
            orig, venue_profiles, glossary_entries, bool(conflicts), seen_canonical
        )
        for w in sent_warnings:
            uncertainty.append(f"Line {line_no}: {w}")

        ok, violations, fid_meta = verify_sentence_fidelity(orig, rev, hedge_matrix)
        if not ok:
            uncertainty.extend([f"Line {line_no}: Reverted edit due to {v}" for v in violations])
            rev = orig
            edits = []
            verdict = "REVERTED_FOR_FIDELITY"
        elif rev != orig and edits:
            change_records.append({
                "sentence_id": idx,
                "line": line_no,
                "original": orig,
                "revised": rev,
                "edit_type": ", ".join(e["edit_type"] for e in edits),
                "reason": "; ".join(e["reason"] for e in edits),
                "hedge_before": fid_meta["hedge_before"]["primary_tier"],
                "hedge_after": fid_meta["hedge_after"]["primary_tier"],
            })
            verdict = "POLISHED_VERIFIED"
        else:
            verdict = "NO_CHANGE_NEEDED"

        polished_lines.append(rev)
        if any(fid_meta["locks"].values()):
            fact_mapping.append({
                "sentence_id": idx,
                "line": line_no,
                "source_file": ms_rel,
                "locked_tokens": fid_meta["locks"],
            })
        provenance_rows.append({
            "sentence_id": idx,
            "line": line_no,
            "kind": kind,
            "verdict": verdict,
            "hedge_before": fid_meta["hedge_before"]["primary_tier"],
            "hedge_after": fid_meta["hedge_after"]["primary_tier"],
            "locked_tokens": fid_meta["locks"],
        })

    polished_text = "\n".join(polished_lines)
    status = "needs_human_confirmation" if uncertainty else "completed"

    (output_dir / "polished_manuscript.md").write_text(polished_text + "\n", encoding="utf-8")

    diff_lines = [f"# Sentence Diff & Provenance Report ({case_id})", ""]
    if not change_records:
        diff_lines.append("No sentence-level edits were applied.")
    else:
        for ch in change_records:
            diff_lines.extend([
                f"## Sentence {ch['sentence_id']} (Line {ch['line']}) [{ch['edit_type']}]",
                f"- **Original**: {ch['original']}",
                f"- **Revised**: {ch['revised']}",
                f"- **Hedge Tier**: `{ch['hedge_before']}` -> `{ch['hedge_after']}`",
                f"- **Reason**: {ch['reason']}",
                "",
            ])
    (output_dir / "sentence_diff_report.md").write_text("\n".join(diff_lines), encoding="utf-8")

    audit_ledger = {
        "case_id": case_id,
        "effective_venue": effective_venue,
        "status": status,
        "sentences_total": len(records),
        "sentences_edited": len(change_records),
        "provenance_rows": provenance_rows,
        "uncertainty": uncertainty,
    }
    (output_dir / "provenance_audit.json").write_text(
        json.dumps(audit_ledger, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    result = {
        "case_id": case_id,
        "status": status,
        "target_venue": target_venue or "unspecified",
        "effective_venue": effective_venue,
        "polished_text": polished_text,
        "change_records": change_records,
        "fact_and_source_mapping": fact_mapping,
        "terminology_audit": {
            "glossary_terms_checked": len(glossary_entries),
            "canonical_terms_anchored": sorted(seen_canonical),
            "conflicts": conflicts,
        },
        "uncertainty": uncertainty,
        "sources": sources,
    }
    (output_dir / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result


def self_test() -> int:
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        inp = tmp_path / "input"
        out = tmp_path / "output"
        inp.mkdir()
        (inp / "case.json").write_text(json.dumps({
            "case_id": "submission_self_test",
            "target_venue": "grant_proposal",
            "materials": {"manuscript": "draft.md", "glossary": "glossary.json"}
        }), encoding="utf-8")
        (inp / "glossary.json").write_text(json.dumps({
            "terms": [{
                "canonical": "carbon nanotubes (CNTs)",
                "first_use_abbreviation": "CNTs",
                "forbidden_variants": ["carbon nano-tubes"],
                "scope": "all"
            }]
        }), encoding="utf-8")
        (inp / "draft.md").write_text(
            "With the rapid development of catalysis, carbon nano-tubes (CNTs) may suggest that the catalyst exhibit 95.2% yield at 0.89 V vs. RHE [1].",
            encoding="utf-8",
        )
        res = run_audit_and_polish(inp, out)
        assert res["case_id"] == "submission_self_test"
        assert "carbon nanotubes (CNTs)" in res["polished_text"]
        assert "(CNTs) (CNTs)" not in res["polished_text"]
        assert "exhibits 95.2% yield at 0.89 V vs. RHE [1]" in res["polished_text"]
        assert res["change_records"][0]["hedge_before"] == "tentative"
        assert res["change_records"][0]["hedge_after"] == "tentative"
        assert (out / "provenance_audit.json").exists()
        assert (out / "polished_manuscript.md").exists()
        assert (out / "sentence_diff_report.md").exists()
    print("submission self-test PASSED")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Academic Prose Polishing & Provenance Auditor")
    parser.add_argument("--input-dir", type=Path, default=Path("/input"), help="Input directory containing case.json")
    parser.add_argument("--output-dir", type=Path, default=Path("/app/output"), help="Output directory for deliverables")
    parser.add_argument("--venue-profiles", type=Path, default=DEFAULT_VENUE_PROFILES, help="Path to venue_profiles.json")
    parser.add_argument("--hedge-matrix", type=Path, default=DEFAULT_HEDGE_MATRIX, help="Path to hedge_causality_matrix.json")
    parser.add_argument("--self-test", action="store_true", help="Run built-in self-test")
    args = parser.parse_args()

    if args.self_test:
        return self_test()

    run_audit_and_polish(args.input_dir, args.output_dir, args.venue_profiles, args.hedge_matrix)
    return 0


if __name__ == "__main__":
    sys.exit(main())
