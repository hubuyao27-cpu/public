#!/usr/bin/env python3
"""Advisory output contract & completeness auditor for G04 deliverables.

Checks:
1. /app/output/result.json matches case_id and every field in /input/case.json output_contract.
2. Every contract path artifact (e.g. figure.png, labels_check.json) exists and is valid.
3. labels_check.json has structured checked items, no leftover template placeholders,
   and covers all entries from /input/terms.json when present.

Advisory by default (exits 0 with clear errors/warnings list so DeepSeek can fix cleanly);
pass --strict only for CI/local automated test assertions.
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
import re
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from unicode_typography import find_codepoint_diffs, fold_confusables


PLACEHOLDER_RE = re.compile(r"\b(?:TODO|TBD|FIXME|PLACEHOLDER)\b|<INSERT[^>]*>|verify_from_figure", re.IGNORECASE)


def load_json(path: Path) -> tuple[Any, str | None]:
    if not path.exists():
        return None, f"missing: {path}"
    try:
        return json.loads(path.read_text(encoding="utf-8", errors="replace")), None
    except Exception as exc:
        return None, f"invalid_json ({path}): {exc}"


def resolve_output_artifact(output_root: Path, val: str) -> Path:
    p = Path(val)
    if p.is_absolute():
        return p
    return output_root / p


def extract_terms_targets(terms_data: Any) -> list[str]:
    targets: list[str] = []
    if isinstance(terms_data, list):
        for item in terms_data:
            if isinstance(item, dict):
                t = item.get("target") or item.get("zh") or item.get("chinese") or item.get("translation") or item.get("to")
                if t:
                    targets.append(str(t))
    elif isinstance(terms_data, dict):
        for wrap in ("terms", "glossary", "mappings", "items", "entries", "translations"):
            if wrap in terms_data:
                return extract_terms_targets(terms_data[wrap])
        meta = {"version", "schema", "language", "source_language", "target_language", "description", "notes"}
        for k, v in terms_data.items():
            if k in meta:
                continue
            if isinstance(v, str) and v.strip():
                targets.append(v.strip())
            elif isinstance(v, dict):
                t = v.get("target") or v.get("zh") or v.get("chinese") or v.get("translation")
                if t:
                    targets.append(str(t))
    return targets


def main() -> int:
    parser = argparse.ArgumentParser(description="Audit G04 /app/output artifacts against case.json contract.")
    parser.add_argument("--result", default="/app/output/result.json", help="Path to result.json")
    parser.add_argument("--case", default="/input/case.json", help="Path to case.json")
    parser.add_argument("--terms", default="", help="Optional path to terms.json")
    parser.add_argument("--out", default="/app/work/audit_report.json", help="Output path for audit report JSON")
    parser.add_argument("--strict", action="store_true", help="Exit with code 1 if any error is found")
    args = parser.parse_args()

    result_path = Path(args.result)
    case_path = Path(args.case)
    output_root = result_path.parent

    errors: list[str] = []
    warnings: list[str] = []

    case_data, case_err = load_json(case_path)
    if case_err:
        errors.append(f"case.json error: {case_err}")
        case_data = {}

    result_data, res_err = load_json(result_path)
    if res_err:
        errors.append(f"result.json error: {res_err}")
        result_data = {}

    expected_case_id = case_data.get("case_id")
    actual_case_id = result_data.get("case_id") if isinstance(result_data, dict) else None
    if expected_case_id and actual_case_id != expected_case_id:
        errors.append(f"case_id mismatch: expected '{expected_case_id}', got '{actual_case_id}'")

    contract = case_data.get("output_contract")
    artifacts_checked: dict[str, Any] = {}
    terms_path = Path(args.terms) if args.terms else (case_path.parent / "terms.json")

    def _inspect_artifact(field_label: str, art_path: Path) -> None:
        exists = art_path.exists() and art_path.is_file()
        size = art_path.stat().st_size if exists else 0
        artifacts_checked[field_label] = {"path": str(art_path), "exists": exists, "bytes": size}
        if not exists:
            errors.append(f"Contract file for '{field_label}' does not exist: {art_path}")
            return
        if size == 0:
            errors.append(f"Contract file for '{field_label}' is empty (0 bytes): {art_path}")
            return

        suf = art_path.suffix.lower()
        if suf in (".png", ".jpg", ".jpeg", ".webp"):
            try:
                from PIL import Image  # type: ignore

                with Image.open(art_path) as im:
                    im.verify()
                with Image.open(art_path) as im2:
                    artifacts_checked[field_label]["dimensions"] = list(im2.size)
                    artifacts_checked[field_label]["mode"] = im2.mode
            except Exception as exc:
                errors.append(f"Image artifact '{art_path}' failed integrity check: {exc}")
        elif suf == ".svg":
            try:
                from lxml import etree as ET  # type: ignore

                svg_root = ET.fromstring(
                    art_path.read_bytes(),
                    ET.XMLParser(resolve_entities=False, no_network=True, load_dtd=False),
                )
                if not str(svg_root.tag).endswith("svg"):
                    errors.append(f"SVG artifact '{art_path}' root is not <svg>: {svg_root.tag}")
            except ImportError:
                pass
            except Exception as exc:
                errors.append(f"SVG artifact '{art_path}' failed XML check: {exc}")
        elif suf == ".json":
            jdata, jerr = load_json(art_path)
            if jerr:
                errors.append(f"JSON artifact '{art_path}' invalid: {jerr}")
                return
            raw_text = art_path.read_text(encoding="utf-8", errors="replace")
            if PLACEHOLDER_RE.search(raw_text):
                warnings.append(f"Placeholder text detected in '{art_path.name}'; replace with real verified values.")
            if isinstance(jdata, dict):
                items = jdata.get("items") or jdata.get("labels") or jdata.get("checks") or []
                artifacts_checked[field_label]["item_count"] = len(items) if isinstance(items, list) else 0
                if isinstance(items, list) and len(items) == 0:
                    warnings.append(f"'{art_path.name}' has 0 checked label items.")
                elif isinstance(items, list):
                    unverified = [
                        it.get("label_id", idx)
                        for idx, it in enumerate(items)
                        if isinstance(it, dict) and str(it.get("status", "")).lower() in ("unverified", "")
                    ]
                    failed = [
                        it.get("label_id", idx)
                        for idx, it in enumerate(items)
                        if isinstance(it, dict) and str(it.get("status", "")).lower() == "fail"
                    ]
                    if unverified:
                        warnings.append(f"Unverified items in '{art_path.name}': {unverified[:10]}")
                    if failed:
                        warnings.append(f"Failed items in '{art_path.name}': {failed[:10]}")

                    expected_by_id: dict[str, str] = {}
                    loc_seen: dict[str, str] = {}
                    for idx, it in enumerate(items):
                        if not isinstance(it, dict):
                            continue
                        lid = str(it.get("label_id") or it.get("id") or f"item_{idx}")
                        op = str(it.get("operation") or "").lower()
                        src = str(it.get("source_text") or "")
                        exp = str(it.get("expected_text") or "")
                        obs = str(it.get("observed_text") or "")
                        st = str(it.get("status") or "").lower()
                        if exp:
                            expected_by_id[lid] = exp
                        if op == "preserve" and src and obs and src != obs and st == "pass":
                            errors.append(
                                f"Preserved label '{lid}' changed while marked 'pass': source {src!r} vs observed {obs!r}"
                            )
                        loc = str(it.get("location") or "").strip()
                        if loc and loc not in ("verify_from_figure", "target_region"):
                            if loc in loc_seen:
                                warnings.append(
                                    f"Duplicate location '{loc}' on '{loc_seen[loc]}' and '{lid}'; verify boxes were not confused."
                                )
                            else:
                                loc_seen[loc] = lid
                        if exp and obs and exp != obs and st == "pass":
                            if fold_confusables(exp) == fold_confusables(obs):
                                diffs = find_codepoint_diffs(exp, obs)
                                errors.append(
                                    f"Confusable Unicode mismatch in '{lid}' marked 'pass': expected {exp!r}, "
                                    f"observed {obs!r}, codepoint diffs={diffs[:3]}"
                                )
                            else:
                                warnings.append(
                                    f"Item '{lid}' marked 'pass' yet expected_text != observed_text ({exp!r} vs {obs!r})."
                                )
                    for idx, it in enumerate(items):
                        if not isinstance(it, dict):
                            continue
                        lid = str(it.get("label_id") or it.get("id") or f"item_{idx}")
                        exp = str(it.get("expected_text") or "")
                        obs = str(it.get("observed_text") or "")
                        if obs and exp and obs != exp:
                            for other_id, other_exp in expected_by_id.items():
                                if other_id != lid and obs == other_exp:
                                    errors.append(
                                        f"Swapped label detected in '{lid}': observed_text matches '{other_id}' ({other_exp!r})!"
                                    )
                                    break

                if terms_path.exists():
                    tdata, terr = load_json(terms_path)
                    if not terr and tdata is not None:
                        expected_targets = extract_terms_targets(tdata)
                        missing_terms = [t for t in expected_targets if t not in raw_text]
                        artifacts_checked[field_label]["terms_total"] = len(expected_targets)
                        artifacts_checked[field_label]["terms_missing_in_labels_check"] = missing_terms[:15]
                        if missing_terms:
                            warnings.append(
                                f"{len(missing_terms)}/{len(expected_targets)} terms from terms.json "
                                f"not mentioned in {art_path.name}: {missing_terms[:5]}"
                            )

    def _audit_contract_node(spec_node: Any, data_node: Any, prefix: str = "") -> None:
        if isinstance(spec_node, list):
            for field_name in spec_node:
                if isinstance(field_name, str):
                    dotted = f"{prefix}.{field_name}" if prefix else field_name
                    if not isinstance(data_node, dict) or field_name not in data_node:
                        errors.append(f"Missing output_contract field '{dotted}' in result.json")
            return
        if not isinstance(spec_node, dict):
            return

        # JSON-Schema-like properties + required object
        if isinstance(spec_node.get("properties"), dict):
            req_set = set(str(x) for x in (spec_node.get("required") or []) if isinstance(x, str))
            if not isinstance(data_node, dict):
                errors.append(f"Expected object for '{prefix or 'result.json'}' in result.json")
                return
            for rkey in sorted(req_set):
                if rkey not in data_node:
                    dotted = f"{prefix}.{rkey}" if prefix else rkey
                    errors.append(f"Missing output_contract field '{dotted}' in result.json")
            for pkey, pspec in spec_node["properties"].items():
                if pkey not in data_node:
                    continue
                dotted = f"{prefix}.{pkey}" if prefix else str(pkey)
                if isinstance(pspec, dict) and isinstance(pspec.get("properties"), dict):
                    _audit_contract_node(pspec, data_node[pkey], dotted)
                elif isinstance(pspec, dict):
                    expected_val = pspec.get("value")
                    actual_val = data_node[pkey]
                    if expected_val is not None and str(actual_val) != str(expected_val):
                        warnings.append(
                            f"Field '{dotted}' value '{actual_val}' differs from contract expected '{expected_val}'."
                        )
                    if pspec.get("type") == "path" and isinstance(actual_val, str):
                        _inspect_artifact(dotted, resolve_output_artifact(output_root, actual_val))
            return

        if isinstance(spec_node.get("required"), list) and len(spec_node) == 1:
            _audit_contract_node(spec_node["required"], data_node, prefix)
            return

        for field_name, spec in spec_node.items():
            if not isinstance(spec, dict):
                continue
            dotted = f"{prefix}.{field_name}" if prefix else str(field_name)
            is_leaf_spec = ("type" in spec or "value" in spec or "required" in spec) and not any(
                isinstance(sv, dict) and any(subk in sv for subk in ("type", "value", "properties", "required"))
                for sv in spec.values()
            )
            if not is_leaf_spec:
                if not isinstance(data_node, dict) or field_name not in data_node:
                    errors.append(f"Missing output_contract nested section '{dotted}' in result.json")
                else:
                    _audit_contract_node(spec, data_node[field_name], dotted)
                continue

            required = bool(spec.get("required", True))
            expected_val = spec.get("value")
            ftype = spec.get("type", "string")
            if not isinstance(data_node, dict) or field_name not in data_node:
                msg = f"Missing output_contract field '{dotted}' in result.json"
                (errors if required else warnings).append(msg)
                continue

            actual_val = data_node[field_name]
            if expected_val is not None and str(actual_val) != str(expected_val):
                warnings.append(
                    f"Field '{dotted}' value '{actual_val}' differs from contract expected '{expected_val}'. "
                    "Prefer matching exact contract value."
                )
            if ftype == "path" and isinstance(actual_val, str):
                _inspect_artifact(dotted, resolve_output_artifact(output_root, actual_val))

    _audit_contract_node(contract, result_data or {})

    # Check result.json placeholders
    if result_path.exists():
        raw_res = result_path.read_text(encoding="utf-8", errors="replace")
        if PLACEHOLDER_RE.search(raw_res):
            warnings.append("Placeholder text detected in result.json.")

    report = {
        "passed": len(errors) == 0,
        "case_id": expected_case_id,
        "errors": errors,
        "warnings": warnings,
        "artifacts_checked": artifacts_checked,
    }

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.strict and not report["passed"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
