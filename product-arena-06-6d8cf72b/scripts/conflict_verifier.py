#!/usr/bin/env python3
"""Internal & cross-document conflict detector and anchor-integrity verifier."""

from __future__ import annotations

import json
import pathlib
from typing import Any


def _detect_conflicts(claims: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Detect internal (same-doc across sections) and cross-document conflicts."""
    conflicts: list[dict[str, Any]] = []
    seen_pairs: set[tuple[str, str, str]] = set()

    # Group by metric
    by_metric: dict[str, list[dict[str, Any]]] = {}
    for c in claims:
        if c.get("kind") in ("prose_metric", "table_cell"):
            by_metric.setdefault(c["metric"], []).append(c)

    for metric, items in by_metric.items():
        for i in range(len(items)):
            for j in range(i + 1, len(items)):
                a, b = items[i], items[j]
                if a["value"] == b["value"]:
                    continue

                # Skip comparing different entities in a comparison table (e.g., NiFe-LDH vs RuO2)
                ent_a = a.get("entity", "")
                ent_b = b.get("entity", "")
                if ent_a and ent_b and ent_a != ent_b:
                    continue

                # Skip comparing different rows within the exact same table (e.g., temperature sweep)
                if a["source"] == b["source"] and a["kind"] == "table_cell" and b["kind"] == "table_cell":
                    tbl_a = a["locator"].split(":row=")[0]
                    tbl_b = b["locator"].split(":row=")[0]
                    if tbl_a == tbl_b:
                        continue

                # For internal conflict: only flag when one side is Abstract/Summary/Conclusions
                # and the other is Results/Table, avoiding false positives on multi-condition sweeps
                # within Results prose vs Table 1.
                if a["source"] == b["source"]:
                    sec_a = a["section"].lower()
                    sec_b = b["section"].lower()
                    if sec_a == sec_b:
                        continue
                    is_sum_a = any(k in sec_a for k in ("abstract", "summary", "conclusion"))
                    is_sum_b = any(k in sec_b for k in ("abstract", "summary", "conclusion"))
                    if not (is_sum_a ^ is_sum_b):
                        continue
                    scope = "internal"
                else:
                    scope = "cross_document"

                key = tuple(sorted([a["locator"], b["locator"]])) + (metric,)
                if key in seen_pairs:
                    continue
                seen_pairs.add(key)

                conflicts.append(
                    {
                        "scope": scope,
                        "metric": metric,
                        "source_a": a["source"],
                        "value_a": f"{a['value']} {a['unit']}".strip(),
                        "locator_a": a["locator"],
                        "source_b": b["source"],
                        "value_b": f"{b['value']} {b['unit']}".strip(),
                        "locator_b": b["locator"],
                        "detail": (
                            f"{scope} discrepancy on {metric}: "
                            f"{a['value']} {a['unit']} ({a['locator']}) vs "
                            f"{b['value']} {b['unit']} ({b['locator']})"
                        ),
                    }
                )
    return conflicts


def _verify_anchors(claims: list[dict[str, Any]], corpus: dict[str, Any]) -> tuple[int, int]:
    """Verify that every claim's evidence_quote exists in the ingested source text."""
    text_by_source: dict[str, str] = {}
    for sec in corpus.get("sections", []):
        text_by_source.setdefault(sec["source"], "")
        text_by_source[sec["source"]] += "\n" + sec["text"]

    verified = 0
    total = 0
    for c in claims:
        if c.get("kind") not in ("prose_metric", "table_cell"):
            continue
        total += 1
        src_txt = text_by_source.get(c["source"], "")
        quote = c.get("evidence_quote", "")
        if c["kind"] == "table_cell":
            # Check that all non-empty cells appear in the source text
            parts = [p.strip() for p in quote.split("|") if p.strip()]
            if parts and all(p in src_txt for p in parts):
                verified += 1
        else:
            if quote and quote in src_txt:
                verified += 1
    return verified, total


def compare_and_verify(
    case_path: pathlib.Path,
    corpus_path: pathlib.Path,
    claims_path: pathlib.Path,
    out_json_path: pathlib.Path,
) -> dict[str, Any]:
    case_data = json.loads(case_path.read_text(encoding="utf-8"))
    corpus = json.loads(corpus_path.read_text(encoding="utf-8"))

    all_records: list[dict[str, Any]] = []
    if claims_path.exists():
        for ln in claims_path.read_text(encoding="utf-8").splitlines():
            if ln.strip():
                all_records.append(json.loads(ln))

    claims = [r for r in all_records if r.get("kind") in ("prose_metric", "table_cell")]
    unreported_recs = [
        {"item": r["statement"], "locator": r["locator"]}
        for r in all_records
        if r.get("kind") == "unreported"
    ]

    sources = corpus.get("sources", [])
    for s in sources:
        if s["health"] != "ok":
            unreported_recs.append(
                {
                    "item": f"Unavailable source ({s['health']}): {s['path']} - {s['note']}",
                    "locator": s["path"],
                }
            )

    ok_cnt = sum(1 for s in sources if s["health"] == "ok")
    status = "blocked" if ok_cnt == 0 else ("partial" if ok_cnt < len(sources) else "ok")

    conflicts = _detect_conflicts(claims)
    verified_cnt, total_cnt = _verify_anchors(claims, corpus)

    uncertainty: list[str] = []
    if status != "ok":
        uncertainty.append(f"Corpus incomplete ({ok_cnt}/{len(sources)} sources readable); findings are {status}.")
    if total_cnt > 0 and verified_cnt < total_cnt:
        uncertainty.append(f"Anchor check: {verified_cnt}/{total_cnt} claims matched verbatim.")
    if conflicts:
        uncertainty.append(f"Detected {len(conflicts)} internal/cross-document numerical conflict(s) requiring review.")

    result: dict[str, Any] = {
        "case_id": case_data.get("case_id", "unknown"),
        "status": status,
        "sources": sources,
        "sections": [
            {
                "source": s["source"],
                "section": s["section"],
                "locator": s["locator"],
                "summary": s["text"][:400],
            }
            for s in corpus.get("sections", [])
        ],
        "parameters": [c for c in claims if c["kind"] == "prose_metric"],
        "claims": claims,
        "conflicts": conflicts,
        "unreported": unreported_recs,
        "uncertainty": uncertainty,
        "anchor_verification": {"verified": verified_cnt, "total": total_cnt},
    }

    # Ensure all output_contract required_fields exist
    req_fields = case_data.get("output_contract", {}).get("required_fields", [])
    for rf in req_fields:
        if rf not in result:
            result[rf] = []

    out_json_path.parent.mkdir(parents=True, exist_ok=True)
    out_json_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result
