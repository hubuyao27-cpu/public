#!/usr/bin/env python3
"""Evidence-anchored JSONL claim extractor and Markdown Knowledge Card builder."""

from __future__ import annotations

import json
import pathlib
import re
from typing import Any

# Match common scientific metric-value-unit patterns
METRIC_PATTERNS = [
    (
        "overpotential",
        re.compile(r"overpotential\s+(?:of|required)?\s*(\d+(?:\.\d+)?)\s*(mV|V)\b", re.IGNORECASE),
    ),
    (
        "tafel_slope",
        re.compile(r"tafel\s+slope\s*(?:of|:)?\s*(\d+(?:\.\d+)?)\s*(mV/dec)\b", re.IGNORECASE),
    ),
    (
        "co2_conversion",
        re.compile(r"co2\s+conversion\s+(?:of|to)?\s*(\d+(?:\.\d+)?)\s*(%)", re.IGNORECASE),
    ),
    (
        "methanol_selectivity",
        re.compile(r"methanol\s+selectivity\s+(?:of|to)?\s*(\d+(?:\.\d+)?)\s*(%)", re.IGNORECASE),
    ),
    (
        "sty",
        re.compile(r"space-time\s+yield\s*\(STY\)[^\d]*(\d+(?:\.\d+)?)\s*([a-zA-Z0-9_/*()]+)", re.IGNORECASE),
    ),
    (
        "bet_surface_area",
        re.compile(r"BET\s+surface\s+area\s+(?:was|of)?\s*(\d+(?:\.\d+)?)\s*(m2/g)\b", re.IGNORECASE),
    ),
    (
        "water_uptake",
        re.compile(r"water\s+uptake\s+(?:of|was)?\s*(\d+(?:\.\d+)?)\s*(g/g)\b", re.IGNORECASE),
    ),
]

UNREPORTED_RE = re.compile(
    r"\b(not reported|not evaluated|unreported|were not evaluated|missing supplement)\b",
    re.IGNORECASE,
)


def build_cards(corpus: dict[str, Any], out_jsonl: pathlib.Path, out_md: pathlib.Path) -> list[dict[str, Any]]:
    claims: list[dict[str, Any]] = []
    unreported_items: list[dict[str, Any]] = []

    # 1. Extract quantitative claims from section prose
    for sec in corpus.get("sections", []):
        for line in sec["text"].splitlines():
            for metric_name, pat in METRIC_PATTERNS:
                for m in pat.finditer(line):
                    claims.append(
                        {
                            "kind": "prose_metric",
                            "source": sec["source"],
                            "section": sec["section"],
                            "metric": metric_name,
                            "value": float(m.group(1)),
                            "unit": m.group(2),
                            "locator": sec["locator"],
                            "evidence_quote": line.strip(),
                        }
                    )
            if UNREPORTED_RE.search(line):
                unreported_items.append(
                    {
                        "source": sec["source"],
                        "locator": sec["locator"],
                        "statement": line.strip(),
                    }
                )

    # 2. Extract table row claims
    for tbl in corpus.get("tables", []):
        headers = [h.lower() for h in tbl.get("headers", [])]
        for row in tbl.get("rows", []):
            cells = row["cells"]
            entity = cells[0] if cells else "unknown"
            for idx, h in enumerate(headers):
                if idx == 0 or idx >= len(cells):
                    continue
                val_str = cells[idx].strip()
                num_m = re.match(r"^(\d+(?:\.\d+)?)$", val_str)
                if num_m:
                    metric_key = "unknown"
                    unit = ""
                    if "overpotential" in h:
                        metric_key, unit = "overpotential", "mV"
                    elif "tafel" in h:
                        metric_key, unit = "tafel_slope", "mV/dec"
                    elif "conv" in h:
                        metric_key, unit = "co2_conversion", "%"
                    elif "sel" in h:
                        metric_key, unit = "methanol_selectivity", "%"
                    elif "sty" in h:
                        metric_key, unit = "sty", "g/(g*h)"
                    else:
                        metric_key = re.sub(r"[^a-z0-9]+", "_", h).strip("_")

                    claims.append(
                        {
                            "kind": "table_cell",
                            "source": tbl["locator"].split("#")[0],
                            "section": f"Table {tbl['table_idx']} ({entity})",
                            "entity": entity,
                            "metric": metric_key,
                            "value": float(num_m.group(1)),
                            "unit": unit,
                            "locator": row["locator"],
                            "evidence_quote": " | ".join(cells),
                        }
                    )

    out_jsonl.parent.mkdir(parents=True, exist_ok=True)
    with out_jsonl.open("w", encoding="utf-8") as f:
        for c in claims:
            f.write(json.dumps(c, ensure_ascii=False) + "\n")
        for u in unreported_items:
            f.write(json.dumps({"kind": "unreported", **u}, ensure_ascii=False) + "\n")

    # Build Markdown Knowledge Card
    sources = corpus.get("sources", [])
    ok_cnt = sum(1 for s in sources if s["health"] == "ok")
    status = "blocked" if ok_cnt == 0 else ("partial" if ok_cnt < len(sources) else "ok")

    md = [
        f"# Knowledge Card: {corpus.get('title') or corpus.get('case_id')}",
        f"- **Case ID**: `{corpus.get('case_id')}`",
        f"- **Status**: `{status}`",
        "",
        "## 1. Source Inventory & Integrity",
        "| Source | Health | Pages | Parser | SHA-256 |",
        "|---|---|---|---|---|",
    ]
    for s in sources:
        md.append(f"| `{s['path']}` | {s['health']} | {s['pages']} | {s['parser']} | `{s['sha256']}` |")

    md.append("\n## 2. Section-Aligned Structure")
    for sec in corpus.get("sections", []):
        preview = sec["text"].replace("\n", " ")[:320]
        md.append(f"### {sec['section']} (`{sec['locator']}`)\n{preview}\n")

    md.append("## 3. Quantitative Parameters & Evidence Index")
    md.append("| Metric | Value | Unit | Locator | Verbatim Quote |")
    md.append("|---|---|---|---|---|")
    for c in claims[:40]:
        q = c["evidence_quote"].replace("|", "/")[:100]
        md.append(f"| `{c['metric']}` | {c['value']} | {c['unit']} | `{c['locator']}` | {q} |")

    md.append("\n## 4. Unreported / Unavailable Disclosures")
    for u in unreported_items:
        md.append(f"- {u['statement']} (`{u['locator']}`)")
    for s in sources:
        if s["health"] != "ok":
            md.append(f"- Source unavailable ({s['health']}): `{s['path']}` — {s['note']}")

    out_md.parent.mkdir(parents=True, exist_ok=True)
    out_md.write_text("\n".join(md), encoding="utf-8")
    return claims
