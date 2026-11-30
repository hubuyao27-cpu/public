"""Incremental stateful KG ingestion engine with two-tier CONCEPT + INSTANCE_OF linking."""
from __future__ import annotations

import re
from typing import Any

from conflict_resolver import extract_structured_conditions

ACRONYM_RE = re.compile(r"\b([A-Z][A-Za-z0-9\-]+(?:\s+[A-Z0-9][A-Za-z0-9\-]+){1,4})\s*\(([A-Z][A-Z0-9\-]{1,10})\)")
MATERIAL_RE = re.compile(r"\b(?:UiO-66(?:-NH2)?|ZIF-8|HKUST-1|Pebax-1657|TEOA)\b")
METRIC_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*(umol\s*g-1\s*h-1|Barrer|cm3\(STP\)\s*cm-3)\b"
    r"|selectivity(?:\s+of)?\s+(\d+(?:\.\d+)?)"
    r"|(\d+(?:\.\d+)?)\s*%\s*selectivity"
)


def init_state(case_id: str) -> dict[str, Any]:
    return {
        "case_id": case_id,
        "next_seq": 1,
        "ingested_sources": [],
        "nodes": [],
        "edges": [],
        "acronym_defs": {},
        "merge_decisions": [],
        "change_records": [],
        "errors": [],
    }


def _alloc_id(state: dict[str, Any]) -> str:
    eid = f"E{state['next_seq']:04d}"
    state["next_seq"] += 1
    return eid


def _ensure_concept_node(state: dict[str, Any], concept_key: str, source_id: str, pid: str, quote: str, attr: str) -> str:
    cid = f"CONCEPT:{concept_key}"
    for node in state["nodes"]:
        if node["id"] == cid:
            ev = {"source_id": source_id, "paragraph_id": pid, "quote": quote}
            if ev not in node["sources"]:
                node["sources"].append(ev)
            return cid
    state["nodes"].append({
        "id": cid,
        "label": concept_key,
        "concept_key": concept_key,
        "type": "Material",
        "aliases": [concept_key],
        "primary_source_id": source_id,
        "sources": [{"source_id": source_id, "paragraph_id": pid, "quote": quote}],
        "attribution": attr,
        "structured_conditions": {},
    })
    state["change_records"].append({"action": "added_concept_node", "id": cid, "label": concept_key, "source_id": source_id})
    return cid


def _attribution(text: str) -> str:
    low = text.lower()
    if any(k in low for k in ("prior work", "earlier work", "prior literature", "et al.")):
        return "cited_work"
    if any(k in low for k in ("speculate", "hypothesize", "may also")):
        return "speculation"
    return "author_claim"


def ingest_paper(state: dict[str, Any], paper_meta: dict[str, Any], raw_paper: dict[str, Any] | None, err: str | None) -> None:
    src_id = paper_meta["source_id"]
    if err or not isinstance(raw_paper, dict):
        state["errors"].append(err or f"unreadable_paper:{src_id}")
        state["change_records"].append({"action": "ingest_failed", "source_id": src_id, "reason": err})
        state["ingested_sources"].append({
            "source_id": src_id,
            "role": paper_meta.get("role", "unknown"),
            "doi": paper_meta.get("doi"),
            "title": paper_meta.get("title"),
            "authors": paper_meta.get("authors", []),
            "status": "missing_or_corrupt",
            "position_scheme": "jats_paragraph_id",
        })
        return

    doi = raw_paper.get("doi") or paper_meta.get("doi")
    title = raw_paper.get("title") or paper_meta.get("title")
    authors = raw_paper.get("authors") if raw_paper.get("authors") is not None else paper_meta.get("authors", [])
    pos_scheme = raw_paper.get("position_scheme", "jats_paragraph_id")

    state["ingested_sources"].append({
        "source_id": src_id,
        "role": paper_meta.get("role", "unknown"),
        "doi": doi,
        "title": title,
        "authors": authors,
        "status": "loaded",
        "position_scheme": pos_scheme,
    })

    paragraphs = raw_paper.get("paragraphs", [])
    first_para = paragraphs[0] if paragraphs else {"paragraph_id": "meta", "text": title or src_id}

    for author in authors:
        nid = _alloc_id(state)
        state["nodes"].append({
            "id": nid,
            "label": author,
            "type": "Researcher",
            "aliases": [author],
            "primary_source_id": src_id,
            "sources": [{"source_id": src_id, "paragraph_id": first_para.get("paragraph_id", "meta"), "quote": first_para.get("text", "")[:160]}],
            "attribution": "author_claim",
            "structured_conditions": {},
        })
        state["change_records"].append({"action": "added_node", "id": nid, "label": author, "source_id": src_id})

    for para in paragraphs:
        pid = str(para.get("paragraph_id", ""))
        text = str(para.get("text", "")).strip()
        if not text:
            continue
        quote = text if len(text) <= 180 else text[:177].rstrip() + "..."
        attr = _attribution(text)
        sconds = extract_structured_conditions(text)

        for m in ACRONYM_RE.finditer(text):
            full_name, acr = m.group(1).strip(), m.group(2).strip()
            exp_map = state["acronym_defs"].setdefault(acr, {})
            exp_map.setdefault(full_name, [])
            if src_id not in exp_map[full_name]:
                exp_map[full_name].append(src_id)

            existing_same_acr = [n for n in state["nodes"] if acr in n.get("aliases", []) and full_name not in n.get("aliases", [])]
            if len(exp_map) > 1 and existing_same_acr:
                nid = _alloc_id(state)
                state["nodes"].append({
                    "id": nid,
                    "label": f"{full_name} ({acr})",
                    "type": "Method" if "control" in full_name.lower() else "Material",
                    "aliases": [acr, full_name],
                    "primary_source_id": src_id,
                    "sources": [{"source_id": src_id, "paragraph_id": pid, "quote": quote}],
                    "attribution": attr,
                    "structured_conditions": sconds,
                })
                state["change_records"].append({"action": "blocked_homonym_merge", "id": nid, "term": acr, "source_id": src_id})
            else:
                state["merge_decisions"].append({
                    "type": "alias_normalized",
                    "term": acr,
                    "full_name": full_name,
                    "source_id": src_id,
                    "paragraph_id": pid,
                })

        para_mat_ids: list[str] = []
        for m in MATERIAL_RE.finditer(text):
            mat = m.group(0)
            cid = _ensure_concept_node(state, mat, src_id, pid, quote, attr)
            nid = _alloc_id(state)
            state["nodes"].append({
                "id": nid,
                "label": f"{mat} [{src_id}:{pid}]",
                "concept_key": mat,
                "type": "Material",
                "aliases": [mat],
                "primary_source_id": src_id,
                "sources": [{"source_id": src_id, "paragraph_id": pid, "quote": quote}],
                "attribution": attr,
                "structured_conditions": sconds,
            })
            para_mat_ids.append(nid)
            state["edges"].append({
                "source": nid,
                "target": cid,
                "relation": "INSTANCE_OF",
                "source_id": src_id,
                "paragraph_id": pid,
                "quote": quote,
                "conditions": sconds,
                "attribution": attr,
                "evidence_strength": "direct" if attr == "author_claim" else "indirect",
            })
            state["change_records"].append({"action": "added_node", "id": nid, "label": mat, "source_id": src_id})

        for m in METRIC_RE.finditer(text):
            if m.group(1) and m.group(2):
                mlabel = f"{m.group(1)} {m.group(2)}"
            elif m.group(3):
                mlabel = f"{m.group(3)} selectivity"
            else:
                mlabel = f"{m.group(4)}% selectivity"
            mid = _alloc_id(state)
            state["nodes"].append({
                "id": mid,
                "label": mlabel,
                "type": "Metric",
                "aliases": [mlabel],
                "primary_source_id": src_id,
                "sources": [{"source_id": src_id, "paragraph_id": pid, "quote": quote}],
                "attribution": attr,
                "structured_conditions": sconds,
            })
            for mat_id in para_mat_ids:
                state["edges"].append({
                    "source": mat_id,
                    "target": mid,
                    "relation": "MEASURES",
                    "source_id": src_id,
                    "paragraph_id": pid,
                    "quote": quote,
                    "conditions": sconds,
                    "attribution": attr,
                    "evidence_strength": "direct" if attr == "author_claim" else "indirect",
                })

        low = text.lower()
        if "contradicts" in low and para_mat_ids:
            state["edges"].append({
                "source": para_mat_ids[0],
                "target": "PRIOR_LITERATURE",
                "relation": "CONTRADICTS",
                "source_id": src_id,
                "paragraph_id": pid,
                "quote": quote,
                "conditions": sconds,
                "attribution": attr,
                "evidence_strength": "direct",
            })
        if "outperforms" in low and para_mat_ids:
            state["edges"].append({
                "source": para_mat_ids[0],
                "target": "BASELINE_MATERIAL",
                "relation": "OUTPERFORMS",
                "source_id": src_id,
                "paragraph_id": pid,
                "quote": quote,
                "conditions": sconds,
                "attribution": attr,
                "evidence_strength": "indirect" if attr == "cited_work" else "direct",
            })
        if attr == "speculation" and para_mat_ids:
            state["edges"].append({
                "source": para_mat_ids[0],
                "target": f"HYPOTHESIS:{src_id}:{pid}",
                "relation": "HYPOTHESIZES",
                "source_id": src_id,
                "paragraph_id": pid,
                "quote": quote,
                "conditions": sconds,
                "attribution": "speculation",
                "evidence_strength": "uncertain",
            })
