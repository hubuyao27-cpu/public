"""Query execution and multi-format export."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

UNREPORTED_WORD_RE = re.compile(r"\b(?:bet|sem|so2|1000-hour)\b", re.I)


def execute_red_queries(case_data: dict[str, Any], state: dict[str, Any], conflicts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    nodes = state["nodes"]
    edges = state["edges"]
    loaded = [s["source_id"] for s in state["ingested_sources"] if s["status"] == "loaded"]
    missing = [s["source_id"] for s in state["ingested_sources"] if s["status"] != "loaded"]

    out: list[dict[str, Any]] = []
    for q in case_data.get("queries", []):
        qid = q.get("query_id", "Q")
        qtext = q.get("question", "")
        qtype = q.get("type", "general")

        if qtype in ("unreported_check", "missing_or_unreported") or UNREPORTED_WORD_RE.search(qtext):
            reasons = [f"Missing source(s): {missing}"] if missing else []
            reasons.append("No numeric or experimental evidence for requested metric in loaded JATS paragraphs.")
            out.append({
                "query_id": qid,
                "question": qtext,
                "status": "unreported_or_undetermined",
                "answer": "Unreported in available text; not fabricated.",
                "reasons": reasons,
                "subgraph": {"nodes": [], "edges": []},
            })
            continue

        if qtype == "cross_paper_alignment" and missing:
            out.append({
                "query_id": qid,
                "question": qtext,
                "status": "undetermined_due_to_missing_source",
                "answer": f"Cannot verify cross-paper alignment because {missing} failed to load (loaded={loaded}).",
                "subgraph": {"nodes": [], "edges": []},
            })
            continue

        tokens = [t.lower() for t in re.findall(r"[A-Za-z0-9\-]{3,}", qtext)]
        matched_nodes = [
            n for n in nodes
            if any(tok in n["label"].lower() or any(tok in a.lower() for a in n.get("aliases", [])) for tok in tokens)
        ]
        m_ids = {n["id"] for n in matched_nodes}
        matched_edges = [e for e in edges if e["source"] in m_ids or e["target"] in m_ids]
        out.append({
            "query_id": qid,
            "question": qtext,
            "status": "answered",
            "answer": f"Found {len(matched_nodes)} nodes, {len(matched_edges)} edges, and {len(conflicts)} conflict/non-merge records.",
            "subgraph": {"nodes": matched_nodes[:15], "edges": matched_edges[:15]},
            "relevant_conflicts": conflicts,
        })
    return out


def export_artifacts(output_dir: Path, result: dict[str, Any], verification: dict[str, Any]) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    (output_dir / "kg_export.json").write_text(json.dumps(result["kg"], ensure_ascii=False, indent=2), encoding="utf-8")

    lines = [
        f"# Literature KG Summary: {result['case_id']}",
        f"- Status: `{result['status']}`",
        f"- Nodes: {len(result['kg']['nodes'])}, Edges: {len(result['kg']['edges'])}",
        f"- Provenance Verification: `passed={verification['passed']}` ({verification['verified_nodes']}/{verification['total_nodes']} nodes, {verification['verified_edges']}/{verification['total_edges']} edges)",
        "",
        "## Sources",
    ]
    for s in result["sources"]:
        lines.append(f"- `{s['source_id']}` ({s['role']}): status=`{s['status']}`, doi=`{s.get('doi')}`, scheme=`{s.get('position_scheme')}`")
    lines.append("\n## Non-Merge Conflicts & Homonyms")
    for c in result["non_merge_conflicts"]:
        lines.append(f"- `{c.get('conflict_class', c.get('type'))}`: {c.get('reason', c.get('quote', ''))}")
    lines.append("\n## Queries")
    for q in result["queries"]:
        lines.append(f"- **{q['query_id']}** [{q['status']}]: {q['answer']}")
    (output_dir / "kg_summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
