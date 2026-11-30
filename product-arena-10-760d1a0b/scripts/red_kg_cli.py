"""CLI entrypoint for Fused Literature KG Skill."""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from conflict_resolver import resolve_cross_paper_conflicts
from export_and_query import execute_red_queries, export_artifacts
from incremental_kg import ingest_paper, init_state
from verify_provenance import verify_kg_provenance


def _read_json(path: Path) -> tuple[dict | None, str | None]:
    if not path.exists():
        return None, f"missing_file:{path.name}"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return (data, None) if isinstance(data, dict) else (None, f"invalid_json_root:{path.name}")
    except Exception as exc:
        return None, f"corrupt_json:{path.name}:{exc}"


def run_pipeline(input_dir: Path, work_dir: Path, output_dir: Path, incremental_add: Path | None = None) -> dict:
    work_dir.mkdir(parents=True, exist_ok=True)
    case_data, err = _read_json(input_dir / "case.json")
    if err or not case_data:
        raise RuntimeError(f"Cannot load case.json: {err}")

    manifest, merr = _read_json(input_dir / "corpus-manifest.json")
    material_index, _ = _read_json(input_dir / "material.json")
    state_path = work_dir / "kg_state.json"

    if incremental_add and state_path.exists():
        state = json.loads(state_path.read_text(encoding="utf-8"))
        raw_p, perr = _read_json(incremental_add)
        sid = (raw_p or {}).get("source_id", f"paper_{len(state['ingested_sources']) + 1}")
        ingest_paper(state, {"source_id": sid, "role": "incremental"}, raw_p, perr)
    else:
        state = init_state(case_data.get("case_id", "unknown_case"))
        if merr:
            state["errors"].append(merr)
        paper_specs = (manifest or {}).get("papers", [
            {"source_id": "paper_1", "role": "primary", "file": "primary-material.json"},
            {"source_id": "paper_2", "role": "secondary", "file": "secondary-material.json"},
        ])
        for spec in paper_specs:
            raw_p, perr = _read_json(input_dir / spec.get("file", ""))
            ingest_paper(state, spec, raw_p, perr)

    state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")

    raw_lookup: dict[str, dict[str, str]] = {}
    for spec in (manifest or {}).get("papers", []):
        raw_p, _ = _read_json(input_dir / spec.get("file", ""))
        if raw_p:
            raw_lookup[spec["source_id"]] = {
                str(p.get("paragraph_id", "")): str(p.get("text", ""))
                for p in raw_p.get("paragraphs", [])
            }

    merge_decisions, conflicts = resolve_cross_paper_conflicts(state)
    verification = verify_kg_provenance(state, raw_lookup, case_data.get("root_doi"), material_index)
    query_results = execute_red_queries(case_data, state, conflicts)

    loaded_count = sum(1 for s in state["ingested_sources"] if s["status"] == "loaded")
    total_count = len(state["ingested_sources"])
    status = "success" if loaded_count == total_count and not state["errors"] and verification["passed"] else ("partial" if loaded_count > 0 else "failed")

    uncertainty = list(state["errors"]) + list(verification["violations"])
    for q in query_results:
        if q["status"] != "answered":
            uncertainty.append(f"{q['query_id']}:{q['status']}")

    result = {
        "case_id": state["case_id"],
        "status": status,
        "kg": {"nodes": state["nodes"], "edges": state["edges"]},
        "queries": query_results,
        "merge_decisions": merge_decisions,
        "non_merge_conflicts": conflicts,
        "sources": state["ingested_sources"],
        "uncertainty": uncertainty,
        "change_records": state["change_records"],
        "verification": verification,
    }
    export_artifacts(output_dir, result, verification)
    return result


def run_self_test() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        tp = Path(tmp)
        inp, wrk, out = tp / "input", tp / "work", tp / "output"
        inp.mkdir()
        (inp / "case.json").write_text(json.dumps({
            "case_id": "self_test_fused",
            "root_doi": "10.1000/p1",
            "queries": [
                {"query_id": "Q1", "question": "How is ZIF-8 used between Paper 1 and Paper 2?", "type": "general"},
                {"query_id": "Q2", "question": "Is MPC a homonym?", "type": "homonym_disambiguation"},
                {"query_id": "Q3", "question": "What is BET surface area?", "type": "unreported_check"},
            ],
        }), encoding="utf-8")
        (inp / "corpus-manifest.json").write_text(json.dumps({
            "papers": [
                {"source_id": "paper_1", "role": "primary", "file": "primary-material.json", "doi": "10.1000/p1"},
                {"source_id": "paper_2", "role": "secondary", "file": "secondary-material.json", "doi": "10.1000/p2"},
            ]
        }), encoding="utf-8")
        (inp / "primary-material.json").write_text(json.dumps({
            "source_id": "paper_1",
            "doi": "10.1000/p1",
            "paragraphs": [{"paragraph_id": "sec1-p1", "text": "Model Predictive Control (MPC) guided ZIF-8 at 25 C."}],
        }), encoding="utf-8")
        (inp / "secondary-material.json").write_text(json.dumps({
            "source_id": "paper_2",
            "doi": "10.1000/p2",
            "paragraphs": [{"paragraph_id": "sec1-p1", "text": "Mesoporous Carbon (MPC) supported ZIF-8 at 120 C."}],
        }), encoding="utf-8")

        res1 = run_pipeline(inp, wrk, out)
        assert res1["status"] == "success", f"Unexpected status: {res1['status']}"
        assert res1["verification"]["passed"], f"Verification failed: {res1['verification']}"
        assert res1["queries"][0]["status"] == "answered", "Q1 ('between') must be answered, not unreported"
        assert res1["queries"][2]["status"] == "unreported_or_undetermined", "Q3 ('BET') must be unreported"
        first_ids = {n["id"] for n in res1["kg"]["nodes"]}

        inc_file = tp / "paper_3.json"
        inc_file.write_text(json.dumps({
            "source_id": "paper_3",
            "doi": "10.1000/p3",
            "paragraphs": [{"paragraph_id": "sec1-p1", "text": "HKUST-1 tested at 298 K."}],
        }), encoding="utf-8")
        res2 = run_pipeline(inp, wrk, out, incremental_add=inc_file)
        second_ids = {n["id"] for n in res2["kg"]["nodes"]}
        assert first_ids.issubset(second_ids), "Incremental add did not preserve existing node IDs"
        assert (out / "kg_summary.md").exists(), "kg_summary.md not exported"
        print("FUSED_SELF_TEST_OK")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Incremental Provenance-Anchored Literature KG Pipeline")
    parser.add_argument("--input-dir", type=Path, default=Path("/input"), help="Directory containing case.json and paper materials")
    parser.add_argument("--work-dir", type=Path, default=Path("/app/work"), help="Working directory for kg_state.json")
    parser.add_argument("--output-dir", type=Path, default=Path("/app/output"), help="Output directory for result.json and exports")
    parser.add_argument("--incremental-add", type=Path, default=None, help="Optional new paper JSON to incrementally append to kg_state.json")
    parser.add_argument("--self-test", action="store_true", help="Run built-in self-test fixture and exit")
    args = parser.parse_args()

    if args.self_test:
        return run_self_test()
    run_pipeline(args.input_dir, args.work_dir, args.output_dir, incremental_add=args.incremental_add)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
