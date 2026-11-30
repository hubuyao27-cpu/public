#!/usr/bin/env python3
"""Unified Harbor Literature Knowledge Card CLI (Red Candidate)."""

from __future__ import annotations

import argparse
import json
import pathlib
import sys
import tempfile

SCRIPT_DIR = pathlib.Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from card_builder import build_cards
from conflict_verifier import compare_and_verify
from corpus_ingest import ingest_case


def cmd_ingest(args: argparse.Namespace) -> int:
    corpus = ingest_case(pathlib.Path(args.case), pathlib.Path(args.out))
    ok = sum(1 for s in corpus["sources"] if s["health"] == "ok")
    print(f"INGEST OK: {ok}/{len(corpus['sources'])} sources readable -> {args.out}")
    return 0


def cmd_build_cards(args: argparse.Namespace) -> int:
    corpus = json.loads(pathlib.Path(args.corpus).read_text(encoding="utf-8"))
    claims = build_cards(corpus, pathlib.Path(args.out_jsonl), pathlib.Path(args.out_md))
    print(f"CARDS OK: {len(claims)} claims -> {args.out_jsonl}, {args.out_md}")
    return 0


def cmd_compare_verify(args: argparse.Namespace) -> int:
    res = compare_and_verify(
        pathlib.Path(args.case),
        pathlib.Path(args.corpus),
        pathlib.Path(args.claims),
        pathlib.Path(args.out_json),
    )
    av = res["anchor_verification"]
    print(
        f"VERIFY OK: case_id={res['case_id']} status={res['status']} "
        f"conflicts={len(res['conflicts'])} anchors={av['verified']}/{av['total']}"
    )
    return 0


def cmd_run_all(args: argparse.Namespace) -> int:
    work_dir = pathlib.Path(args.work_dir)
    out_dir = pathlib.Path(args.out_dir)
    corpus_p = work_dir / "corpus_index.json"
    claims_p = work_dir / "claims.jsonl"
    md_p = out_dir / "knowledge_card.md"
    json_p = out_dir / "result.json"

    corpus = ingest_case(pathlib.Path(args.case), corpus_p)
    claims = build_cards(corpus, claims_p, md_p)
    res = compare_and_verify(pathlib.Path(args.case), corpus_p, claims_p, json_p)
    av = res["anchor_verification"]
    print(
        f"RUN-ALL OK: case_id={res['case_id']} status={res['status']} "
        f"claims={len(claims)} conflicts={len(res['conflicts'])} anchors={av['verified']}/{av['total']}"
    )
    return 0


def cmd_self_test(_: argparse.Namespace) -> int:
    with tempfile.TemporaryDirectory() as tmp:
        tdir = pathlib.Path(tmp)
        (tdir / "doc_a.md").write_text(
            "# 1. Abstract\nOverpotential of 210 mV.\n"
            "# 2. Results\n| Catalyst | Overpotential (mV) |\n|---|---|\n| CatX | 235 |\n"
            "Long-term stability was not reported.\n",
            encoding="utf-8",
        )
        (tdir / "doc_b.md").write_text(
            "# 1. Results\nOverpotential of 250 mV.\n",
            encoding="utf-8",
        )
        (tdir / "bad.pdf").write_bytes(b"BAD_PDF")
        case_p = tdir / "case.json"
        case_p.write_text(
            json.dumps(
                {
                    "case_id": "red_self_test",
                    "materials": ["doc_a.md", "doc_b.md", "bad.pdf", "missing.pdf"],
                    "output_contract": {
                        "required_fields": ["case_id", "status", "sections", "claims", "conflicts", "unreported", "sources"]
                    },
                }
            ),
            encoding="utf-8",
        )
        work_d = tdir / "work"
        out_d = tdir / "output"
        assert cmd_run_all(argparse.Namespace(case=str(case_p), work_dir=str(work_d), out_dir=str(out_d))) == 0
        res = json.loads((out_d / "result.json").read_text(encoding="utf-8"))
        assert res["status"] == "partial"
        assert len(res["conflicts"]) >= 2, f"Expected >=2 conflicts, got {res['conflicts']}"
        assert len(res["unreported"]) >= 3
        av = res["anchor_verification"]
        assert av["verified"] == av["total"] and av["total"] > 0
    print("RED SELF-TEST PASSED")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Red Candidate: Deep Literature Knowledge Card & Verification CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p1 = sub.add_parser("ingest", help="Ingest case.json and multi-format materials")
    p1.add_argument("--case", required=True, help="Path to input case.json")
    p1.add_argument("--out", required=True, help="Path to output corpus_index.json")
    p1.set_defaults(func=cmd_ingest)

    p2 = sub.add_parser("build-cards", help="Build JSONL claims and Markdown knowledge card")
    p2.add_argument("--corpus", required=True, help="Path to corpus_index.json")
    p2.add_argument("--out-jsonl", required=True, help="Path to output claims.jsonl")
    p2.add_argument("--out-md", required=True, help="Path to output knowledge_card.md")
    p2.set_defaults(func=cmd_build_cards)

    p3 = sub.add_parser("compare-verify", help="Detect conflicts and verify result.json")
    p3.add_argument("--case", required=True, help="Path to input case.json")
    p3.add_argument("--corpus", required=True, help="Path to corpus_index.json")
    p3.add_argument("--claims", required=True, help="Path to claims.jsonl")
    p3.add_argument("--out-json", required=True, help="Path to output result.json")
    p3.set_defaults(func=cmd_compare_verify)

    p4 = sub.add_parser("run-all", help="Run ingest, build-cards, and compare-verify end-to-end")
    p4.add_argument("--case", required=True, help="Path to input case.json")
    p4.add_argument("--work-dir", required=True, help="Working directory for intermediate artifacts")
    p4.add_argument("--out-dir", required=True, help="Output directory for result.json and knowledge_card.md")
    p4.set_defaults(func=cmd_run_all)

    p5 = sub.add_parser("self-test", help="Run built-in end-to-end self-test")
    p5.set_defaults(func=cmd_self_test)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
