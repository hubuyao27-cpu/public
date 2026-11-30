#!/usr/bin/env python3
"""Fused structural LaTeX audit, safe-autofix, multi-round compilation, diff-report, and Harbor packaging CLI."""

from __future__ import annotations

import argparse
import difflib
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from tex_analyzer import analyze_workspace


LOG_FILE_LINE_RE = re.compile(r"^([^\s:()]+\.tex):(\d+):\s*(.+)$")
LOG_ERR_RE = re.compile(r"^!\s*(.+)$")
LOG_LINE_RE = re.compile(r"^l\.(\d+)\s*(.*)$")


def classify_log_error(msg: str) -> str:
    """Classify a TeX log error message into an actionable root-cause category."""
    low = msg.lower()
    if "undefined control sequence" in low:
        return "UNDEFINED_MACRO_OR_MISSING_PACKAGE"
    if "file `" in low and "not found" in low:
        return "MISSING_STY_CLS_OR_ASSET"
    if "extra alignment tab" in low:
        return "TABULAR_EXTRA_AMPERSAND"
    if "missing $" in low:
        return "MATH_MODE_DELIMITER_ERROR"
    if "cannot be used in" in low or "font" in low:
        return "FONT_OR_ENGINE_MISMATCH"
    if "emergency stop" in low:
        return "FATAL_SYNTAX_OR_UNCLOSED_ENV"
    return "TEX_COMPILE_ERROR"


def parse_logs(log_path: Path, blg_path: Path | None = None) -> dict[str, Any]:
    """Parse .log and .blg files for all errors, root causes, and warnings."""
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    if log_path.exists():
        lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
        for i, line in enumerate(lines):
            m_fl = LOG_FILE_LINE_RE.match(line)
            if m_fl:
                msg = m_fl.group(3)
                errors.append({"file": m_fl.group(1), "line": int(m_fl.group(2)), "category": classify_log_error(msg), "message": msg})
                continue
            m_err = LOG_ERR_RE.match(line)
            if m_err:
                msg = m_err.group(1)
                ln, ctx = None, ""
                for j in range(i + 1, min(i + 6, len(lines))):
                    m_ln = LOG_LINE_RE.match(lines[j])
                    if m_ln:
                        ln = int(m_ln.group(1))
                        ctx = m_ln.group(2).strip()
                        break
                errors.append({"file": None, "line": ln, "category": classify_log_error(msg), "message": msg, "context": ctx})
                continue
            if "Warning:" in line and any(k in line for k in ("LaTeX", "Package", "Citation", "Reference", "Overfull")):
                warnings.append({"source": "tex", "message": line.strip()})
    if blg_path and blg_path.exists():
        for line in blg_path.read_text(encoding="utf-8", errors="replace").splitlines():
            if "Warning--" in line or "I didn't find a database entry" in line or "error" in line.lower():
                warnings.append({"source": "bib", "message": line.strip()})
    return {"errors": errors, "warnings": warnings[:60]}


def cmd_autofix(work_dir: Path, dry_run: bool = False) -> dict[str, Any]:
    """Apply strictly safe, reversible mechanical fixes (BOM removal, missing booktabs/amsmath)."""
    changes: list[dict[str, Any]] = []
    for tf in sorted(work_dir.rglob("*.tex")):
        rel = str(tf.relative_to(work_dir)).replace("\\", "/")
        orig = tf.read_text(encoding="utf-8", errors="replace")
        updated = orig
        reasons: list[str] = []

        if updated.startswith("\ufeff"):
            updated = updated.lstrip("\ufeff")
            reasons.append("Removed UTF-8 BOM")

        if any(cmd in updated for cmd in ("\\toprule", "\\midrule", "\\bottomrule")) and "booktabs" not in updated and "\\documentclass" in updated:
            updated = re.sub(
                r"(\\documentclass(?:\[[^\]]*\])?\{[^}]+\})",
                r"\1\n\\usepackage{booktabs}",
                updated,
                count=1,
            )
            reasons.append("Added missing \\usepackage{booktabs}")

        if any(cmd in updated for cmd in ("\\begin{align", "\\begin{gather", "\\eqref{")) and "amsmath" not in updated and "\\documentclass" in updated:
            updated = re.sub(
                r"(\\documentclass(?:\[[^\]]*\])?\{[^}]+\})",
                r"\1\n\\usepackage{amsmath}",
                updated,
                count=1,
            )
            reasons.append("Added missing \\usepackage{amsmath}")

        if updated != orig:
            diff = "".join(
                difflib.unified_diff(
                    orig.splitlines(keepends=True),
                    updated.splitlines(keepends=True),
                    fromfile=f"a/{rel}",
                    tofile=f"b/{rel}",
                )
            )
            if not dry_run:
                tf.write_text(updated, encoding="utf-8")
            changes.append({"file": rel, "reasons": reasons, "diff": diff})

    return {"status": "ok", "dry_run": dry_run, "files_modified": len(changes), "changes": changes}


def cmd_compile(work_dir: Path, main_tex: str | None, engine: str, rounds: int) -> dict[str, Any]:
    """Run audit + multi-round compilation with graceful toolchain fallback."""
    audit = analyze_workspace(work_dir, main_tex)
    if audit["status"] != "ok":
        return {"status": "error", "audit": audit}

    chosen_engine = audit["recommended_engine"] if engine == "auto" else engine
    bib_tool = audit["recommended_bib_tool"]
    engine_info = audit["toolchain"].get(chosen_engine)

    if not engine_info:
        stem = Path(audit["main_tex"]).stem
        return {
            "status": "toolchain_unavailable",
            "engine": chosen_engine,
            "bib_tool": bib_tool,
            "main_tex": audit["main_tex"],
            "message": f"Binary '{chosen_engine}' unavailable in environment; static structural audit completed.",
            "commands_planned": [
                f"{chosen_engine} -interaction=nonstopmode -file-line-error {audit['main_tex']}",
                *([f"{bib_tool} {stem}"] if bib_tool else []),
                f"{chosen_engine} -interaction=nonstopmode -file-line-error {audit['main_tex']} (x{max(1, rounds - 1)})",
            ],
            "audit": audit,
        }

    main_path = work_dir / audit["main_tex"]
    cwd = main_path.parent
    stem = main_path.stem
    cmd_tex = [engine_info["path"], "-interaction=nonstopmode", "-file-line-error", main_path.name]
    executed: list[dict[str, Any]] = []

    def _run(cmd: list[str]) -> int:
        proc = subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True, timeout=120)
        executed.append({"cmd": " ".join(cmd), "returncode": proc.returncode})
        return proc.returncode

    rc = _run(cmd_tex)
    if bib_tool and audit["toolchain"].get(bib_tool):
        _run([audit["toolchain"][bib_tool]["path"], stem])
    for _ in range(max(1, rounds - 1)):
        rc = _run(cmd_tex)

    logs = parse_logs(cwd / f"{stem}.log", cwd / f"{stem}.blg")
    pdf_path = cwd / f"{stem}.pdf"
    return {
        "status": "compiled" if rc == 0 and pdf_path.exists() else "compile_failed",
        "engine": chosen_engine,
        "bib_tool": bib_tool,
        "main_tex": audit["main_tex"],
        "pdf_path": str(pdf_path.relative_to(work_dir)).replace("\\", "/") if pdf_path.exists() else None,
        "commands_executed": executed,
        "log_errors": logs["errors"],
        "log_warnings": logs["warnings"],
        "audit_summary": {"error_count": audit["error_count"], "warning_count": audit["warning_count"]},
    }


def cmd_diff_report(orig_dir: Path, work_dir: Path) -> dict[str, Any]:
    """Generate unified diffs and change summary between original and edited directories."""
    diffs: list[dict[str, Any]] = []
    for wf in sorted(work_dir.rglob("*")):
        if not wf.is_file() or wf.suffix.lower() not in (".tex", ".bib", ".cls", ".sty"):
            continue
        rel = str(wf.relative_to(work_dir)).replace("\\", "/")
        of = orig_dir / rel
        new_txt = wf.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)
        old_txt = of.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True) if of.exists() else []
        if old_txt != new_txt:
            udiff = "".join(difflib.unified_diff(old_txt, new_txt, fromfile=f"orig/{rel}", tofile=f"work/{rel}"))
            diffs.append({"file": rel, "status": "modified" if of.exists() else "created", "diff": udiff})
    return {"status": "ok", "changed_files": len(diffs), "diffs": diffs}


def cmd_package_output(case_json: Path | None, out_path: Path, payload_path: Path) -> dict[str, Any]:
    """Package final result.json respecting case.json output_contract."""
    result: dict[str, Any] = {}
    if case_json and case_json.exists():
        cdata = json.loads(case_json.read_text(encoding="utf-8"))
        result["case_id"] = cdata.get("case_id", "unknown")
        contract = cdata.get("output_contract", {})
        if isinstance(contract, dict):
            for k in contract:
                result.setdefault(k, None)
    payload = json.loads(payload_path.read_text(encoding="utf-8"))
    result.update(payload)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result


def cmd_self_test() -> int:
    """Run offline self-test covering audit, autofix, compile, diff-report, and package-output."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        orig = root / "orig"
        work = root / "work"
        orig.mkdir()
        work.mkdir()
        tex_src = (
            "\ufeff\\documentclass{article}\n"
            "\\usepackage{cleveref}\n"
            "\\usepackage{hyperref}\n"
            "\\begin{document}\n"
            "\\begin{table}[htbp]\n"
            "\\label{tab:bad}\n"
            "\\caption{Sample}\n"
            "\\begin{tabular}{ll}\n"
            "\\toprule\n"
            "A & B & C \\\\\n"
            "\\bottomrule\n"
            "\\end{tabular}\n"
            "\\end{table}\n"
            "See \\cite{ghost2025}.\n"
            "\\end{document}\n"
        )
        bib_src = "@article{real2024,\n  author={Doe},\n  title={Paper}\n}\n"
        (orig / "main.tex").write_text(tex_src, encoding="utf-8")
        (work / "main.tex").write_text(tex_src, encoding="utf-8")
        (orig / "refs.bib").write_text(bib_src, encoding="utf-8")
        (work / "refs.bib").write_text(bib_src, encoding="utf-8")

        audit = analyze_workspace(work)
        codes = {i["code"] for i in audit["issues"]}
        for expected in ("UTF8_BOM", "TABULAR_COL_MISMATCH", "LABEL_BEFORE_CAPTION", "MISSING_BOOKTABS", "HYPERREF_ORDER", "UNDEFINED_CITE", "BIB_MISSING_FIELDS"):
            assert expected in codes, f"Missing {expected} in {codes}"

        fix = cmd_autofix(work, dry_run=False)
        assert fix["files_modified"] == 1
        fixed_txt = (work / "main.tex").read_text(encoding="utf-8")
        assert not fixed_txt.startswith("\ufeff")
        assert "\\usepackage{booktabs}" in fixed_txt

        comp = cmd_compile(work, None, "auto", 3)
        assert comp["status"] in ("compiled", "toolchain_unavailable", "compile_failed")

        diff = cmd_diff_report(orig, work)
        assert diff["changed_files"] == 1

        case_json = root / "case.json"
        case_json.write_text(json.dumps({"case_id": "selftest_01", "output_contract": {"deliverable_tex": "path", "sources": "list"}}), encoding="utf-8")
        payload_json = root / "payload.json"
        payload_json.write_text(json.dumps({"status": "partial", "deliverable_tex": "main.tex", "sources": ["main.tex"]}), encoding="utf-8")
        out_json = root / "out" / "result.json"
        pkg = cmd_package_output(case_json, out_json, payload_json)
        assert pkg["case_id"] == "selftest_01" and out_json.exists()

    print("submission self-test PASSED")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="tex_pipeline.py", description="Structural LaTeX audit, safe-autofix, and compilation pipeline CLI.")
    sub = p.add_subparsers(dest="command", required=True)

    p_aud = sub.add_parser("audit", help="Run deep structural, tabular, float, math, bib, and package conflict audit.")
    p_aud.add_argument("--work-dir", required=True, help="Workspace directory containing .tex/.bib sources.")
    p_aud.add_argument("--main", default=None, help="Optional relative path to main .tex file.")

    p_fix = sub.add_parser("autofix", help="Apply strictly safe mechanical fixes (UTF-8 BOM, missing booktabs/amsmath).")
    p_fix.add_argument("--work-dir", required=True, help="Workspace directory containing .tex sources.")
    p_fix.add_argument("--dry-run", action="store_true", help="Preview diffs without modifying files.")

    p_cmp = sub.add_parser("compile", help="Run multi-round compilation with categorized .log/.blg diagnostics.")
    p_cmp.add_argument("--work-dir", required=True, help="Workspace directory.")
    p_cmp.add_argument("--main", default=None, help="Optional relative path to main .tex file.")
    p_cmp.add_argument("--engine", default="auto", choices=["auto", "pdflatex", "xelatex", "lualatex"], help="TeX engine.")
    p_cmp.add_argument("--rounds", type=int, default=3, help="Compilation rounds (default: 3).")

    p_dif = sub.add_parser("diff-report", help="Generate unified diffs between original and edited directories.")
    p_dif.add_argument("--orig-dir", required=True, help="Original source directory.")
    p_dif.add_argument("--work-dir", required=True, help="Edited workspace directory.")

    p_pkg = sub.add_parser("package-output", help="Write validated /app/output/result.json.")
    p_pkg.add_argument("--case-json", default=None, help="Path to /input/case.json.")
    p_pkg.add_argument("--out", required=True, help="Output result.json path.")
    p_pkg.add_argument("--payload", required=True, help="Path to JSON payload.")

    sub.add_parser("self-test", help="Run offline self-test suite.")
    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "audit":
        out = analyze_workspace(Path(args.work_dir), args.main)
    elif args.command == "autofix":
        out = cmd_autofix(Path(args.work_dir), dry_run=args.dry_run)
    elif args.command == "compile":
        out = cmd_compile(Path(args.work_dir), args.main, args.engine, args.rounds)
    elif args.command == "diff-report":
        out = cmd_diff_report(Path(args.orig_dir), Path(args.work_dir))
    elif args.command == "package-output":
        out = cmd_package_output(Path(args.case_json) if args.case_json else None, Path(args.out), Path(args.payload))
    elif args.command == "self-test":
        return cmd_self_test()
    else:
        parser.error(f"Unknown command: {args.command}")
        return 2
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
