#!/usr/bin/env python3
"""Fused Numeric Grounding Gate, 6-Element Coverage Audit & Harbor result.json emitter."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path


REQUIRED_ELEMENTS = [
    ("method_steps", ["step", "input", "output", "procedure", "workflow", "步骤", "流程", "输入", "输出"]),
    ("experimental_setup", ["train", "validation", "test", "seed", "hardware", "gpu", "cpu", "python", "pytorch", "训练", "验证", "测试", "种子", "硬件", "环境"]),
    ("parameters_provenance", ["parameter", "learning_rate", "batch_size", "epoch", "source", "参数", "来源", "学习率"]),
    ("dataset_splits", ["dataset", "split", "scaffold", "stratified", "preprocess", "数据集", "划分", "预处理"]),
    ("baselines_stats", ["baseline", "mean", "std", "rmse", "mae", "accuracy", "f1", "基线", "对照", "指标"]),
    ("reproducibility_limitations", ["reproduc", "command", "limitation", "failure", "复现", "命令", "限制", "失效"]),
]


def _extract_ledger_numbers(ledger: dict) -> set[str]:
    nums: set[str] = set()
    for f in ledger.get("facts", []):
        for tok in re.findall(r"\b\d+(?:\.\d+)?(?:e-?\d+)?\b", str(f.get("value", ""))):
            nums.add(tok)
    return nums


def cmd_verify(args: argparse.Namespace) -> int:
    ledger = json.loads(Path(args.ledger).read_text(encoding="utf-8"))
    draft_text = Path(args.draft).read_text(encoding="utf-8")
    lower = draft_text.lower()

    ledger_nums = _extract_ledger_numbers(ledger)
    draft_nums = set(re.findall(r"\b\d+(?:\.\d+)?(?:e-?\d+)?\b", draft_text))
    ungrounded = sorted(n for n in draft_nums if n not in ledger_nums and len(n) > 1)

    coverage = {
        elem: any(kw in lower for kw in kws)
        for elem, kws in REQUIRED_ELEMENTS
    }
    provenance_tags = len(re.findall(r"\[src:[^\]]+\]", draft_text))
    confirmation_tags = len(re.findall(r"\[NEEDS_AUTHOR_CONFIRMATION[^\]]*\]", draft_text))
    unwanted_placeholders = len(re.findall(r"\b(?:TBD|TODO|XXX|\?\?\?)\b", draft_text))

    report = {
        "case_id": ledger.get("case_id"),
        "six_elements_covered": sum(1 for v in coverage.values() if v),
        "coverage": coverage,
        "provenance_tag_count": provenance_tags,
        "author_confirmation_count": confirmation_tags,
        "unwanted_placeholder_count": unwanted_placeholders,
        "ledger_conflicts": len(ledger.get("conflicts", [])),
        "corrupt_or_empty_files": len(ledger.get("corrupt_or_empty_files", [])),
        "draft_numeric_tokens": len(draft_nums),
        "potentially_ungrounded_numbers": ungrounded[:20],
    }
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


def cmd_emit(args: argparse.Namespace) -> int:
    case_data = json.loads(Path(args.case_json).read_text(encoding="utf-8"))
    ledger = json.loads(Path(args.ledger).read_text(encoding="utf-8"))
    contract = dict(case_data.get("output_contract", {}))
    contract["case_id"] = case_data.get("case_id", contract.get("case_id", "unknown"))
    contract["status"] = args.status

    sources = sorted({f["source"] for f in ledger.get("facts", [])})
    uncertainty = [f"CORRUPT/EMPTY: {c['file']} ({c['issue']})" for c in ledger.get("corrupt_or_empty_files", [])]
    uncertainty.extend(ledger.get("warnings", []))
    changes = [
        f"CONFLICT [{c['severity']}] {c['key']}: draft '{c['draft_claim']}' -> ground truth '{c['ground_truth']}'"
        for c in ledger.get("conflicts", [])
    ]
    contract["sources"] = sources
    contract["uncertainty"] = uncertainty
    contract["change_records"] = changes

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(contract, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Emitted result.json (status={args.status}, conflicts={len(changes)}) -> {out_path}")
    return 0


def cmd_self_test(_args: argparse.Namespace) -> int:
    scripts_dir = Path(__file__).resolve().parent
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        case_f = t / "case.json"
        case_f.write_text(json.dumps({
            "case_id": "fused-selftest",
            "output_contract": {"case_id": "fused-selftest", "status": "complete", "sources": [], "uncertainty": [], "change_records": []},
            "materials": ["cfg.json", "res.csv", "draft.md"],
        }), encoding="utf-8")
        (t / "cfg.json").write_text('{"learning_rate": 0.0001, "batch_size": 32}', encoding="utf-8")
        (t / "res.csv").write_text("model,seed,rmse\nA,42,0.50\nA,123,0.52\n", encoding="utf-8")
        (t / "draft.md").write_text(
            "Step 1: Input dataset split 80/10/10 [src:cfg.json]. Train seed=42 learning_rate=0.001 batch size of 64. "
            "Baseline mean rmse 0.51. Reproducibility command: python train.py. Limitation: small N. "
            "[NEEDS_AUTHOR_CONFIRMATION: commit hash]",
            encoding="utf-8",
        )

        ledger_p = t / "ledger.json"
        param_p = t / "param.md"
        base_p = t / "base.md"
        res_p = t / "result.json"

        subprocess.run([sys.executable, "-B", str(scripts_dir / "ingest_ledger.py"), "--case-json", str(case_f), "--out", str(ledger_p)], check=True)
        subprocess.run([sys.executable, "-B", str(scripts_dir / "stats_and_tables.py"), "--ledger", str(ledger_p), "--case-dir", str(t), "--param-out", str(param_p), "--baseline-out", str(base_p)], check=True)
        assert cmd_verify(argparse.Namespace(ledger=str(ledger_p), draft=str(t / "draft.md"), out=None)) == 0
        assert cmd_emit(argparse.Namespace(case_json=str(case_f), ledger=str(ledger_p), status="complete", out=str(res_p))) == 0
        data = json.loads(res_p.read_text(encoding="utf-8"))
        assert len(data["change_records"]) >= 1
    print("submission self-test PASSED")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(prog="verify_and_emit.py", description="Verify numeric grounding, 6-element coverage, and emit Harbor result.json.")
    sub = p.add_subparsers(dest="command", required=True)

    pv = sub.add_parser("verify", help="Verify draft numbers and 6-element coverage against fact_ledger.json.")
    pv.add_argument("--ledger", required=True, help="Path to fact_ledger.json")
    pv.add_argument("--draft", required=True, help="Path to methods_experiments.md")
    pv.add_argument("--out", default=None, help="Optional verification report JSON")
    pv.set_defaults(func=cmd_verify)

    pe = sub.add_parser("emit", help="Emit Harbor result.json from ledger.")
    pe.add_argument("--case-json", required=True, help="Path to /input/case.json")
    pe.add_argument("--ledger", required=True, help="Path to fact_ledger.json")
    pe.add_argument("--status", required=True, choices=["complete", "partial", "failed"], help="Completion status")
    pe.add_argument("--out", required=True, help="Output result.json path")
    pe.set_defaults(func=cmd_emit)

    ps = sub.add_parser("self-test", help="Run fused submission self-test.")
    ps.set_defaults(func=cmd_self_test)

    args = p.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
