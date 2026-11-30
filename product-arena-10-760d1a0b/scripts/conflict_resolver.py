"""Conflict, homonym, and condition-diff resolution engine."""
from __future__ import annotations

import re
from typing import Any

TEMP_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*(C|K)\b")
PRESS_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*bar\b", re.I)
WAVE_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*nm\b", re.I)


def extract_structured_conditions(text: str) -> dict[str, str]:
    conds: dict[str, str] = {}
    if m := TEMP_RE.search(text):
        conds["temperature"] = f"{m.group(1)} {m.group(2)}"
    if m := PRESS_RE.search(text):
        conds["pressure"] = f"{m.group(1)} bar"
    if m := WAVE_RE.search(text):
        conds["wavelength"] = f"{m.group(1)} nm"
    low = text.lower()
    if "solvothermal" in low:
        conds["synthesis"] = "solvothermal"
    elif "methanol" in low:
        conds["solvent"] = "methanol"
    if "acetonitrile" in low:
        conds["solvent"] = "acetonitrile"
    return conds


def resolve_cross_paper_conflicts(state: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Analyze accumulated nodes & metrics to produce merge_decisions and non_merge_conflicts."""
    merge_decisions: list[dict[str, Any]] = list(state.get("merge_decisions", []))
    conflicts: list[dict[str, Any]] = []

    acr_defs: dict[str, dict[str, list[str]]] = state.get("acronym_defs", {})
    for acr, exp_map in sorted(acr_defs.items()):
        if len(exp_map) > 1:
            conflicts.append({
                "conflict_class": "homonym_acronym_collision",
                "term": acr,
                "expansions": exp_map,
                "resolution": "keep_separate_nodes",
                "reason": f"Acronym '{acr}' maps to {len(exp_map)} distinct expansions across sources.",
            })

    concept_instances: dict[str, list[dict[str, Any]]] = {}
    for node in state["nodes"]:
        if node.get("concept_key") and not str(node["id"]).startswith("CONCEPT:"):
            concept_instances.setdefault(node["concept_key"], []).append(node)

    for ckey, insts in sorted(concept_instances.items()):
        sources = sorted({n["primary_source_id"] for n in insts})
        if len(sources) > 1:
            cond_sigs = {n["primary_source_id"]: n.get("structured_conditions", {}) for n in insts}
            merge_decisions.append({
                "type": "cross_paper_concept_alignment",
                "concept": ckey,
                "shared_across": sources,
                "rationale": "Same material/chemical term appears across papers; linked via INSTANCE_OF to shared CONCEPT node.",
            })
            conflicts.append({
                "conflict_class": "condition_mismatch_non_merge",
                "concept": ckey,
                "sources": sources,
                "condition_diff": cond_sigs,
                "resolution": "align_concept_only_keep_instances_separate",
                "reason": "Shared material/method term across papers has distinct experimental/synthesis conditions.",
            })

    selectivity_nodes = [n for n in state["nodes"] if n["type"] == "Metric" and "selectivity" in n["label"].lower()]
    if len(selectivity_nodes) > 1:
        by_source: dict[str, list[str]] = {}
        for sn in selectivity_nodes:
            by_source.setdefault(sn["primary_source_id"], []).append(sn["label"])
        if len(by_source) > 1:
            conflicts.append({
                "conflict_class": "numeric_metric_conflict",
                "metric_type": "selectivity",
                "values_by_source": by_source,
                "resolution": "preserve_both_with_conditions",
                "reason": "Selectivity values differ across sources/conditions; must not be averaged or merged.",
            })

    for edge in state["edges"]:
        if edge["relation"] == "CONTRADICTS":
            conflicts.append({
                "conflict_class": "explicit_text_contradiction",
                "source_id": edge["source_id"],
                "paragraph_id": edge["paragraph_id"],
                "quote": edge["quote"],
                "resolution": "recorded_in_kg",
            })

    return merge_decisions, conflicts
