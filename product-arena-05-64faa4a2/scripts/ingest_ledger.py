#!/usr/bin/env python3
"""Deep structured ingestion & cross-source conflict detector for Methods & Experiments."""

from __future__ import annotations

import argparse
import ast
import csv
import json
import re
import sys
from pathlib import Path
from typing import Any


CANONICAL_ALIASES = {
    "lr": "learning_rate",
    "learning_rate": "learning_rate",
    "batch_size": "batch_size",
    "epochs": "max_epochs",
    "max_epochs": "max_epochs",
    "seed": "seeds",
    "seeds": "seeds",
    "dropout": "dropout",
    "optimizer": "optimizer",
    "split_ratio": "split_ratio",
    "test_accuracy": "test_accuracy",
    "test_rmse": "test_rmse",
    "test_mae": "test_mae",
    "test_r2": "test_r2",
    "test_f1": "test_f1",
}


def _norm_num(val: Any) -> str:
    s = str(val).strip().rstrip("%")
    try:
        f = float(s)
        if f.is_integer():
            return str(int(f))
        return f"{f:.6g}"
    except ValueError:
        return s.lower()


def _parse_yaml_lite(text: str) -> tuple[dict[str, Any], str | None]:
    if "[" in text and "]" not in text:
        return {}, "corrupt_yaml: unclosed '[' bracket"
    out: dict[str, Any] = {}
    stack: list[tuple[int, dict[str, Any]]] = [(-1, out)]
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].rstrip()
        if not line.strip() or ":" not in line:
            continue
        indent = len(line) - len(line.lstrip(" "))
        k, v = line.lstrip(" ").split(":", 1)
        k, v = k.strip(), v.strip()
        while len(stack) > 1 and indent <= stack[-1][0]:
            stack.pop()
        parent = stack[-1][1]
        if v == "":
            child: dict[str, Any] = {}
            parent[k] = child
            stack.append((indent, child))
        else:
            parent[k] = v.strip("\"'")
    return out, None


def _flatten_dict(d: dict[str, Any], prefix: str = "") -> list[tuple[str, Any]]:
    items: list[tuple[str, Any]] = []
    for k, v in d.items():
        full = f"{prefix}.{k}" if prefix else k
        if isinstance(v, dict):
            items.extend(_flatten_dict(v, full))
        else:
            items.append((k, v))
    return items


def _ingest_py(text: str, source: str) -> list[dict[str, Any]]:
    facts: list[dict[str, Any]] = []
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return facts
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "__init__":
            defaults = node.args.defaults
            args = node.args.args[-len(defaults):] if defaults else []
            for arg, dval in zip(args, defaults):
                if isinstance(dval, ast.Constant):
                    facts.append({
                        "key": CANONICAL_ALIASES.get(arg.arg, arg.arg),
                        "raw_key": arg.arg,
                        "value": dval.value,
                        "source": source,
                        "category": "code",
                    })
    return facts


def _ingest_log(text: str, source: str) -> tuple[list[dict[str, Any]], list[str]]:
    facts: list[dict[str, Any]] = []
    warnings: list[str] = []
    for line in text.splitlines():
        if any(tag in line.upper() for tag in ("OOM", "OUT OF MEMORY", "WARN", "ERROR", "ABORT")):
            warnings.append(f"{source}: {line.strip()}")
        for k, v in re.findall(r"\b([A-Za-z_][A-Za-z0-9_]*)=([^\s,;]+)", line):
            facts.append({
                "key": CANONICAL_ALIASES.get(k, k),
                "raw_key": k,
                "value": v,
                "source": source,
                "category": "log",
            })
    return facts, warnings


def _ingest_draft_claims(text: str, source: str) -> list[dict[str, Any]]:
    claims: list[dict[str, Any]] = []
    patterns = [
        ("learning_rate", r"learning rate of\s+([0-9.eE+-]+)"),
        ("batch_size", r"batch size of\s+(\d+)"),
        ("max_epochs", r"for\s+(\d+)\s+epochs"),
        ("seeds", r"across\s+(\d+)\s+random seeds"),
        ("split_ratio", r"(\d+/\d+/\d+)\s+train/validation/test"),
        ("test_accuracy_pct", r"achieved\s+([0-9.]+)%\s+accuracy"),
        ("significance_claim", r"(p\s*<\s*0\.\d+|significantly outperforms)"),
    ]
    for key, pat in patterns:
        for m in re.finditer(pat, text, re.I):
            claims.append({"key": key, "value": m.group(1), "source": source, "category": "draft_claim"})
    return claims


def ingest_case(case_json_path: Path, out_path: Path) -> dict[str, Any]:
    case_data = json.loads(case_json_path.read_text(encoding="utf-8"))
    base_dir = case_json_path.parent
    facts: list[dict[str, Any]] = []
    draft_claims: list[dict[str, Any]] = []
    warnings: list[str] = []
    corrupt_or_empty: list[dict[str, str]] = []
    csv_files: list[str] = []

    for rel in case_data.get("materials", []):
        mp = base_dir / rel
        if not mp.exists():
            corrupt_or_empty.append({"file": rel, "issue": "missing_file"})
            continue
        if mp.stat().st_size == 0:
            corrupt_or_empty.append({"file": rel, "issue": "empty_file"})
            continue
        text = mp.read_text(encoding="utf-8", errors="replace")
        suf = mp.suffix.lower()
        if suf == ".json":
            try:
                obj = json.loads(text)
                if isinstance(obj, dict):
                    for k, v in _flatten_dict(obj):
                        facts.append({"key": CANONICAL_ALIASES.get(k, k), "raw_key": k, "value": v, "source": rel, "category": "config"})
            except Exception as exc:
                corrupt_or_empty.append({"file": rel, "issue": f"corrupt_json: {exc}"})
        elif suf in (".yaml", ".yml"):
            obj, err = _parse_yaml_lite(text)
            if err:
                corrupt_or_empty.append({"file": rel, "issue": err})
            else:
                for k, v in _flatten_dict(obj):
                    facts.append({"key": CANONICAL_ALIASES.get(k, k), "raw_key": k, "value": v, "source": rel, "category": "config"})
        elif suf == ".py":
            facts.extend(_ingest_py(text, rel))
        elif suf in (".log", ".txt"):
            lf, lw = _ingest_log(text, rel)
            facts.extend(lf)
            warnings.extend(lw)
            for raw_line in text.splitlines():
                if ":" in raw_line and not raw_line.startswith("["):
                    k, v = raw_line.split(":", 1)
                    facts.append({"key": CANONICAL_ALIASES.get(k.strip(), k.strip()), "raw_key": k.strip(), "value": v.strip(), "source": rel, "category": "metadata"})
        elif suf == ".csv":
            csv_files.append(rel)
        elif suf == ".md":
            draft_claims.extend(_ingest_draft_claims(text, rel))

    # Cross-source conflict detection
    conflicts: list[dict[str, Any]] = []
    ground_by_key: dict[str, list[dict[str, Any]]] = {}
    for f in facts:
        if f["category"] in ("config", "metadata", "log", "code"):
            ground_by_key.setdefault(f["key"], []).append(f)

    for c in draft_claims:
        ckey = c["key"]
        if ckey == "test_accuracy_pct" and "test_accuracy" in ground_by_key:
            actual = ground_by_key["test_accuracy"][0]
            pct_actual = float(actual["value"]) * 100.0 if float(actual["value"]) <= 1.0 else float(actual["value"])
            if abs(pct_actual - float(c["value"])) > 0.1:
                conflicts.append({
                    "key": "test_accuracy",
                    "draft_claim": f"{c['value']}% ({c['source']})",
                    "ground_truth": f"{pct_actual:.1f}% ({actual['source']})",
                    "severity": "critical",
                })
        elif ckey == "significance_claim":
            seed_vals = [f for f in facts if f["key"] == "seeds"]
            if any("Only 1 random seed" in w for w in warnings) or len(seed_vals) <= 1:
                conflicts.append({
                    "key": "statistical_significance",
                    "draft_claim": f"{c['value']} ({c['source']})",
                    "ground_truth": "Single-seed run only; p-value/significance unsupported",
                    "severity": "critical",
                })
        elif ckey in ground_by_key:
            for g in ground_by_key[ckey]:
                if _norm_num(g["value"]) != _norm_num(c["value"]) and str(c["value"]) not in str(g["value"]):
                    conflicts.append({
                        "key": ckey,
                        "draft_claim": f"{c['value']} ({c['source']})",
                        "ground_truth": f"{g['value']} ({g['source']})",
                        "severity": "high",
                    })
                    break

    ledger = {
        "case_id": case_data.get("case_id", "unknown"),
        "title": case_data.get("title", ""),
        "facts": facts,
        "draft_claims": draft_claims,
        "conflicts": conflicts,
        "warnings": warnings,
        "corrupt_or_empty_files": corrupt_or_empty,
        "csv_files": csv_files,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(ledger, indent=2, ensure_ascii=False), encoding="utf-8")
    return ledger


def main() -> int:
    p = argparse.ArgumentParser(prog="ingest_ledger.py", description="Ingest scientific materials into a verified Fact & Conflict Ledger.")
    p.add_argument("--case-json", required=True, help="Path to /input/case.json")
    p.add_argument("--out", required=True, help="Output fact_ledger.json path")
    args = p.parse_args()
    ledger = ingest_case(Path(args.case_json), Path(args.out))
    print(f"Ingested {len(ledger['facts'])} facts, {len(ledger['conflicts'])} conflicts, {len(ledger['corrupt_or_empty_files'])} corrupt/empty -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
