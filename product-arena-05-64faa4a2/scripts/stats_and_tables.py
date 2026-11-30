#!/usr/bin/env python3
"""Compute multi-seed statistics and synthesize Markdown/LaTeX tables from Fact Ledger & CSVs."""

from __future__ import annotations

import argparse
import csv
import json
import math
import statistics
from pathlib import Path
from typing import Any


def compute_csv_stats(csv_path: Path) -> dict[str, dict[str, Any]]:
    rows = list(csv.DictReader(csv_path.read_text(encoding="utf-8").splitlines()))
    if not rows:
        return {}
    by_model: dict[str, list[dict[str, str]]] = {}
    for r in rows:
        by_model.setdefault(r.get("model", "default"), []).append(r)

    numeric_cols = [c for c in rows[0].keys() if c not in ("model", "seed", "train_budget_epochs")]
    summary: dict[str, dict[str, Any]] = {}
    for model, mrows in by_model.items():
        stats: dict[str, Any] = {"n_seeds": len(mrows)}
        for col in numeric_cols:
            vals = [float(r[col]) for r in mrows if r.get(col)]
            if vals:
                mean = statistics.mean(vals)
                std = statistics.stdev(vals) if len(vals) > 1 else 0.0
                stats[col] = {"mean": round(mean, 4), "std": round(std, 4), "n": len(vals)}
        summary[model] = stats
    return summary


def write_parameter_table(ledger: dict[str, Any], out_md: Path) -> None:
    seen: set[tuple[str, str]] = set()
    lines = [
        "# Parameter Provenance Table",
        "",
        "| Parameter | Value | Source | Category |",
        "|---|---|---|---|",
    ]
    for f in ledger.get("facts", []):
        if f["category"] not in ("config", "code", "metadata"):
            continue
        pair = (f["key"], str(f["value"]))
        if pair in seen:
            continue
        seen.add(pair)
        lines.append(f"| `{f['key']}` | `{f['value']}` | `{f['source']}` | {f['category']} |")
    if len(lines) == 4:
        lines.append("| `[NEEDS_AUTHOR_CONFIRMATION]` | `N/A` | `No valid config/metadata parsed` | gap |")
    out_md.parent.mkdir(parents=True, exist_ok=True)
    out_md.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_baseline_tables(stats_by_file: dict[str, dict[str, dict[str, Any]]], out_md: Path) -> None:
    lines = ["# Baseline & Multi-Seed Statistical Summary", ""]
    for csv_name, models in stats_by_file.items():
        lines.append(f"## Source: `{csv_name}`")
        if not models:
            continue
        sample_metrics = [k for k in next(iter(models.values())).keys() if k != "n_seeds"]
        lines.append("| Model | N | " + " | ".join(sample_metrics) + " |")
        lines.append("|---|---|" + "|".join(["---"] * len(sample_metrics)) + "|")
        for m, mstats in models.items():
            cells = [f"{mstats[k]['mean']:.3f} ± {mstats[k]['std']:.3f}" if k in mstats else "N/A" for k in sample_metrics]
            lines.append(f"| {m} | {mstats['n_seeds']} | " + " | ".join(cells) + " |")
        lines.append("")
        # LaTeX booktabs block
        lines.append("```latex")
        lines.append("\\begin{tabular}{lc" + "c" * len(sample_metrics) + "}")
        lines.append("\\toprule")
        lines.append("Model & $N$ & " + " & ".join(m.replace("_", "\\_") for m in sample_metrics) + " \\\\")
        lines.append("\\midrule")
        for m, mstats in models.items():
            cells = [f"${mstats[k]['mean']:.3f} \\pm {mstats[k]['std']:.3f}$" if k in mstats else "N/A" for k in sample_metrics]
            lines.append(f"{m} & {mstats['n_seeds']} & " + " & ".join(cells) + " \\\\")
        lines.append("\\bottomrule")
        lines.append("\\end{tabular}")
        lines.append("```")
        lines.append("")
    out_md.parent.mkdir(parents=True, exist_ok=True)
    out_md.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    p = argparse.ArgumentParser(prog="stats_and_tables.py", description="Compute multi-seed stats and generate Markdown/LaTeX tables.")
    p.add_argument("--ledger", required=True, help="Path to fact_ledger.json")
    p.add_argument("--case-dir", required=True, help="Input case directory containing CSV files")
    p.add_argument("--param-out", required=True, help="Output parameter_table.md path")
    p.add_argument("--baseline-out", default=None, help="Optional output baseline_tables.md path")
    args = p.parse_args()

    ledger = json.loads(Path(args.ledger).read_text(encoding="utf-8"))
    write_parameter_table(ledger, Path(args.param_out))

    stats_by_file: dict[str, dict[str, dict[str, Any]]] = {}
    for rel_csv in ledger.get("csv_files", []):
        cp = Path(args.case_dir) / rel_csv
        if cp.exists():
            stats_by_file[rel_csv] = compute_csv_stats(cp)
    if args.baseline_out and stats_by_file:
        write_baseline_tables(stats_by_file, Path(args.baseline_out))
    print(f"Generated parameter table -> {args.param_out} (CSVs summarized: {len(stats_by_file)})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
