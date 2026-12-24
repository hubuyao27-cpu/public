#!/usr/bin/env python3
"""Strictly non-blocking (Advisory exit 0) compliance auditor for paper-to-academic-PPT deliverables."""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

from pathlib import Path

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

import argparse
import json
import re
from typing import Any

from _pptx_utils import FOOTER_PH_TYPES, PLACEHOLDER_TOKEN_RE, load_presentation_safe, notes_repetition_metrics

FIG_REF_RE = re.compile(r"\b(?:Fig(?:ure)?\.?|图)\s*([S]?\d+[A-Za-z]?)\b", re.I)
TBL_REF_RE = re.compile(r"\b(?:Table|Tab\.?|表)\s*([S]?\d+[A-Za-z]?)\b", re.I)
DATA_CLAIM_RE = re.compile(r"\b(?:measured|experimental data|empirical curve|error bars?|p\s*<|outperforms?|achieves?\s+\d|实验数据|实测结果)\b", re.I)
PROPOSED_CLAIM_RE = re.compile(r"\b(?:our(?:s|\s+method|\s+model)|proposed|we\s+achieve|this\s+work)\b|本文|所提方法", re.I)
BASELINE_MENTION_RE = re.compile(r"\b(?:baseline|prior\s+work|previous|compared\s+(?:with|to)|vs\.|versus|et\s+al\.|benchmark)\b|基线|对比|传统方法", re.I)
NUM_TOKEN_RE = re.compile(r"\b\d+(?:\.\d+)?\s*(?:%|(?:GPU|ms|s|min|h|MPa|GPa|K|°C|nm|μm|mm|eV|dB|W|V|mA|fold)\b)")


def extract_contract_fields(contract: Any) -> list[str]:
    if isinstance(contract, list):
        return [str(x) for x in contract if isinstance(x, (str, int))]
    if isinstance(contract, dict):
        for key in ("required", "required_fields", "fields", "properties"):
            val = contract.get(key)
            if isinstance(val, list):
                return [str(x) for x in val if isinstance(x, (str, int))]
            if isinstance(val, dict) and val:
                return [str(k) for k in val.keys()]
        if isinstance(contract.get("schema"), dict):
            return extract_contract_fields(contract["schema"])
        meta = {"type", "description", "format", "schema_version", "version", "title", "$schema", "additionalProperties"}
        return [str(k) for k in contract.keys() if k not in meta]
    return []


def audit(
    result_path: Path, case_path: Path | None, pptx_path: Path | None,
    paper_index_path: Path | None, render_report_path: Path | None,
) -> dict[str, Any]:
    errors, warnings, checks = [], [], {}
    flagged_map: dict[int, list[str]] = {}

    def flag(snum: int, msg: str) -> None:
        if msg not in flagged_map.setdefault(snum, []):
            flagged_map[snum].append(msg)

    # 1. result.json & dynamic output_contract
    result_data: dict[str, Any] = {}
    if not result_path.exists():
        errors.append(f"Missing result.json at {result_path}")
    else:
        try:
            loaded = json.loads(result_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                result_data = loaded
            else:
                errors.append("result.json root must be a JSON object.")
        except Exception as exc:
            errors.append(f"Invalid JSON in result.json: {exc}")

    case_data: dict[str, Any] = {}
    if case_path and case_path.exists():
        try:
            case_data = json.loads(case_path.read_text(encoding="utf-8"))
        except Exception:
            pass

    exp_id = case_data.get("case_id") or case_data.get("id")
    if exp_id and result_data.get("case_id") != exp_id:
        errors.append(f"case_id mismatch: '{result_data.get('case_id')}' != '{exp_id}'.")

    contract_fields = extract_contract_fields(case_data.get("output_contract"))
    missing_contract = [f for f in contract_fields if f not in result_data]
    missing_env = [f for f in ("case_id", "status", "sources", "uncertainty", "change_records") if f not in result_data]
    if missing_contract:
        errors.append(f"Missing output_contract fields in result.json: {missing_contract}")
    if missing_env:
        warnings.append(f"Missing provenance envelope keys: {missing_env}")
    checks.update({"contract_fields_checked": contract_fields, "missing_contract_fields": missing_contract})

    # 2. paper_index registries & baseline-only values
    valid_figs, schem_figs, valid_tbls, base_nums, prop_nums = set(), set(), set(), set(), set()
    if paper_index_path and paper_index_path.exists():
        pidx = json.loads(paper_index_path.read_text(encoding="utf-8"))
        for f in pidx.get("figures", []):
            num = str(f.get("figure_num", "")).lower()
            if num:
                valid_figs.add(num)
                if f.get("visual_kind") == "schematic_or_diagram":
                    schem_figs.add(num)
        for t in pidx.get("tables", []):
            num = str(t.get("table_num", "")).lower()
            if num:
                valid_tbls.add(num)
            for tr in t.get("row_attributions", []):
                nums = {m.group(0).replace(" ", "") for m in NUM_TOKEN_RE.finditer(" ".join(tr.get("cells", [])))}
                (prop_nums if tr.get("attribution") == "proposed_method" else (base_nums if tr.get("attribution") == "baseline_or_prior_work" else set())).update(nums)
        for nf in pidx.get("numeric_facts", []):
            nums = {m.group(0).replace(" ", "") for m in NUM_TOKEN_RE.finditer(nf.get("quote", ""))}
            if nf.get("attribution") == "proposed_method":
                prop_nums.update(nums)
            elif nf.get("attribution") == "baseline_or_prior_work":
                base_nums.update(nums)
        base_nums -= prop_nums

    # 3. PPTX checks
    if pptx_path and pptx_path.exists():
        try:
            prs = load_presentation_safe(pptx_path)
            sc = len(prs.slides)
            checks.update({"pptx_readable": True, "slide_count": sc})
            exact_s = case_data.get("slide_count") or case_data.get("target_slide_count")
            if isinstance(exact_s, int) and sc != exact_s:
                warnings.append(f"Slide count ({sc}) differs from target ({exact_s}).")
            if isinstance(case_data.get("min_slides"), int) and sc < case_data["min_slides"]:
                warnings.append(f"Slide count ({sc}) below min_slides ({case_data['min_slides']}).")
            if isinstance(case_data.get("max_slides"), int) and sc > case_data["max_slides"]:
                warnings.append(f"Slide count ({sc}) exceeds max_slides ({case_data['max_slides']}).")

            miss_n, rep_n, bad_f, bad_t, schem_c, attr_c = [], [], [], [], [], []
            for s_idx, slide in enumerate(prs.slides, start=1):
                stxts = []
                for shp in slide.shapes:
                    if getattr(shp, "is_placeholder", False) and shp.placeholder_format.type not in FOOTER_PH_TYPES:
                        if not (shp.shape_type == 13 or shp.has_table or (shp.has_text_frame and shp.text_frame.text.strip())):
                            flag(s_idx, f"[empty_placeholder] '{shp.name}'")
                    if shp.has_text_frame and shp.text_frame.text.strip():
                        t = shp.text_frame.text.strip()
                        stxts.append(t)
                        if (mt := PLACEHOLDER_TOKEN_RE.search(t)):
                            errors.append(f"Slide {s_idx} contains placeholder token '{mt.group(0)}'.")
                            flag(s_idx, f"[placeholder_token] '{mt.group(0)}'")
                    if shp.has_table:
                        for row in shp.table.rows:
                            rt = " ".join(c.text.strip() for c in row.cells)
                            stxts.append(rt)
                            if (mt := PLACEHOLDER_TOKEN_RE.search(rt)):
                                errors.append(f"Slide {s_idx} table contains placeholder token '{mt.group(0)}'.")
                                flag(s_idx, f"[placeholder_token] table '{mt.group(0)}'")

                full = "\n".join(stxts)
                ntxt = slide.notes_slide.notes_text_frame.text.strip() if (slide.has_notes_slide and slide.notes_slide.notes_text_frame) else ""
                if s_idx > 1 and not ntxt:
                    miss_n.append(s_idx)
                    flag(s_idx, "[missing_notes] Add distinct speaker notes.")
                elif ntxt:
                    if (mnt := PLACEHOLDER_TOKEN_RE.search(ntxt)):
                        errors.append(f"Slide {s_idx} notes contain placeholder token '{mnt.group(0)}'.")
                        flag(s_idx, f"[placeholder_token] notes '{mnt.group(0)}'")
                    rep = notes_repetition_metrics(full, ntxt)
                    if rep["is_repetitive"]:
                        rep_n.append({"slide": s_idx, **rep})
                        flag(s_idx, f"[notes_repetition] jaccard={rep['jaccard']}, coverage={rep['slide_coverage']}")

                if valid_figs:
                    seen_f, has_slbl = set(), bool(re.search(r"\b(?:schematic|conceptual|diagram|overview|not measured)\b|示意图|非实测", full, re.I))
                    for m in FIG_REF_RE.finditer(full):
                        fn = m.group(1).lower()
                        if fn in seen_f:
                            continue
                        seen_f.add(fn)
                        if fn not in valid_figs:
                            bad_f.append({"slide": s_idx, "cited": m.group(0)})
                            flag(s_idx, f"[invalid_fig_ref] '{m.group(0)}'")
                        elif fn in schem_figs and DATA_CLAIM_RE.search(full) and not has_slbl:
                            schem_c.append({"slide": s_idx, "cited": m.group(0)})
                            flag(s_idx, f"[schematic_vs_data] Verify phrasing around {m.group(0)}")

                if valid_tbls:
                    seen_t = set()
                    for m in TBL_REF_RE.finditer(full):
                        tn = m.group(1).lower()
                        if tn not in seen_t:
                            seen_t.add(tn)
                            if tn not in valid_tbls:
                                bad_t.append({"slide": s_idx, "cited": m.group(0)})
                                flag(s_idx, f"[invalid_table_ref] '{m.group(0)}'")

                if base_nums and PROPOSED_CLAIM_RE.search(full) and not BASELINE_MENTION_RE.search(full):
                    leaked = sorted({m.group(0).replace(" ", "") for m in NUM_TOKEN_RE.finditer(full)} & base_nums)
                    if leaked:
                        attr_c.append({"slide": s_idx, "baseline_numbers": leaked})
                        flag(s_idx, f"[attribution_caution] Verify subject of baseline value(s) {leaked}")

            if miss_n:
                warnings.append(f"Content slides without speaker notes: {miss_n}.")
            if rep_n:
                warnings.append(f"Speaker notes repeat slide text (parrot check): {rep_n}.")
            if bad_f:
                errors.append(f"Nonexistent figure citation(s): {bad_f}")
            if bad_t:
                errors.append(f"Nonexistent table citation(s): {bad_t}")
            if schem_c:
                warnings.append(f"Verify schematic vs. experimental data phrasing: {schem_c}")
            if attr_c:
                warnings.append(f"Possible baseline-to-proposed misattribution: {attr_c}")
            checks["repetitive_notes_count"] = len(rep_n)

            src_list = result_data.get("sources") or result_data.get("content_map") or result_data.get("slide_evidence_map") or []
            if isinstance(src_list, list) and len(src_list) < max(1, sc - 1):
                warnings.append(f"Provenance list has {len(src_list)} entries for {sc} slides.")
        except Exception as exc:
            errors.append(f"PPTX failed to open cleanly: {exc}")
            checks["pptx_readable"] = False
    else:
        errors.append(f"Missing editable PPTX deliverable at {pptx_path}")
        checks["pptx_readable"] = False

    # 4. Merge render_report findings
    if render_report_path and render_report_path.exists():
        rrep = json.loads(render_report_path.read_text(encoding="utf-8"))
        checks.update({"pdf_exported": rrep.get("pdf_exported", False), "preview_count": len(rrep.get("preview_pngs", [])), "total_geometry_issues": rrep.get("total_geometry_issues", 0)})
        if not rrep.get("pdf_exported"):
            warnings.append(f"PDF export unavailable ({rrep.get('pdf_status_message')}); document honestly in uncertainty.")
        for fs in rrep.get("flagged_slides", []):
            for iss in fs.get("issues", []):
                flag(int(fs.get("slide", 0)), iss)
        if rrep.get("total_geometry_issues", 0) > 0:
            warnings.append(f"render_report flagged {rrep['total_geometry_issues']} layout/contrast/notes issue(s).")

    return {
        "advisory_only": True, "passed": len(errors) == 0,
        "error_count": len(errors), "warning_count": len(warnings),
        "errors": errors, "warnings": warnings,
        "flagged_slides": [{"slide": k, "issues": v} for k, v in sorted(flagged_map.items())],
        "checks": checks,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Advisory (always exit 0) compliance audit on PPTX and result.json.")
    parser.add_argument("--result", default="/app/output/result.json")
    parser.add_argument("--case", default="/input/case.json")
    parser.add_argument("--pptx", default="/app/output/presentation.pptx")
    parser.add_argument("--paper-index", default="/app/work/paper/paper_index.json")
    parser.add_argument("--render-report", default="/app/work/render_report.json")
    parser.add_argument("--out", default="/app/work/audit_report.json")
    args = parser.parse_args()

    rep = audit(Path(args.result), Path(args.case) if args.case else None, Path(args.pptx) if args.pptx else None, Path(args.paper_index) if args.paper_index else None, Path(args.render_report) if args.render_report else None)
    out_p = Path(args.out)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(json.dumps(rep, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(rep, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
