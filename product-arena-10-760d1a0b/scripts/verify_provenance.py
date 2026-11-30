"""Provenance-anchored verifier with material.json index cross-check."""
from __future__ import annotations

from typing import Any


def verify_kg_provenance(
    state: dict[str, Any],
    raw_paragraphs_by_source: dict[str, dict[str, str]],
    root_doi: str | None,
    material_index: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Verify every node/edge quote against raw JATS paragraphs, metadata isolation, and material.json index."""
    violations: list[str] = []
    verified_nodes = 0
    verified_edges = 0

    for node in state["nodes"]:
        node_ok = True
        for src in node.get("sources", []):
            sid = src.get("source_id")
            pid = src.get("paragraph_id")
            quote = src.get("quote", "").rstrip(".")
            raw_text = raw_paragraphs_by_source.get(sid, {}).get(pid, "")
            if pid != "meta" and quote and quote[:40] not in raw_text:
                violations.append(f"Node {node['id']} quote mismatch at {sid}:{pid}")
                node_ok = False
        if node_ok:
            verified_nodes += 1

    for idx, edge in enumerate(state["edges"]):
        sid = edge.get("source_id")
        pid = edge.get("paragraph_id")
        quote = edge.get("quote", "").rstrip(".")
        raw_text = raw_paragraphs_by_source.get(sid, {}).get(pid, "")
        if quote and quote[:40] not in raw_text:
            violations.append(f"Edge #{idx} quote mismatch at {sid}:{pid}")
        else:
            verified_edges += 1

    if root_doi:
        for src in state.get("ingested_sources", []):
            if src.get("role") == "secondary" and src.get("doi") == root_doi:
                violations.append(f"Secondary source {src['source_id']} contaminated with root_doi {root_doi}")

    index_checked = 0
    if isinstance(material_index, dict) and isinstance(material_index.get("index"), list):
        for entry in material_index["index"]:
            sid = entry.get("source_id")
            pid = entry.get("paragraph_id")
            if sid in raw_paragraphs_by_source and pid not in raw_paragraphs_by_source[sid]:
                violations.append(f"material.json index entry {sid}:{pid} missing from loaded paper")
            index_checked += 1

    return {
        "passed": len(violations) == 0,
        "verified_nodes": verified_nodes,
        "total_nodes": len(state["nodes"]),
        "verified_edges": verified_edges,
        "total_edges": len(state["edges"]),
        "material_index_entries_checked": index_checked,
        "violations": violations,
    }
