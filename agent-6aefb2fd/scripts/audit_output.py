#!/usr/bin/env python3
"""Non-blocking advisory auditor for Harbor scientific data analysis deliverables.
Checks result.json (strict RFC 8259, case_id, dynamic output_contract, honesty, placeholders),
reconciles report.md numbers against /app/work/analysis_facts.json, and checks PNG figures.
ALWAYS exits 0 (Advisory mode).
"""
from __future__ import annotations

import argparse, json, math, re, sys
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from inspect_case import parse_contract_requirements, sanitize_json

PH_PATS = [r"\bTODO\b", r"\bTBD\b", r"\bFIXME\b", r"lorem ipsum", r"\[insert\s+.*?\]", r"<fill\s+in.*?>", r"(?<![\\_^])\{\{\s*[A-Za-z_][A-Za-z0-9_.\- ]*\s*\}\}", r"\bPLACEHOLDER_[A-Z0-9_]+\b"]
EXACT_PH = {"placeholder", "todo", "tbd", "fixme", "...", "n/a_placeholder"}
UNICODE_MINUS = str.maketrans({"\u2212": "-", "\u2013": "-", "\u2014": "-", "\uff0d": "-"})
NUM_RE = re.compile(r"(?<![A-Za-z0-9_])([-+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:[eE][-+]?\d+)?)(\\%|%)?(?![0-9_])")
PURE_PATH_RE = re.compile(r"^(?:[A-Za-z]:[/\\]|/)?[^\s\"'<>|?*]+\.(?:md|csv|tsv|json|jsonl|ndjson|png|jpg|jpeg|pdf|svg|txt|py|sql|html|xlsx)$", re.I)
SKIP_KEYS = {"sources", "provenance", "data_sources", "evidence", "input_files", "source_path", "db_path"}

def strict_json_loads(txt: str) -> Any:
    def _rej(t: str) -> Any:
        raise ValueError(f"Non-standard JSON constant disallowed: {t}")
    return json.loads(txt, parse_constant=_rej)

def resolve_file(spec: str, odir: Path, wdir: Path | None = None) -> Path:
    n = spec.replace("\\", "/").strip()
    if n.startswith("/app/output/"): return odir / n[12:]
    if n.startswith("/app/work/") and wdir is not None: return wdir / n[10:]
    if n.startswith("output/"):
        c = odir / n[7:]
        if c.exists() or not (odir / n).exists(): return c
    p = Path(spec)
    return (p if p.exists() else odir / Path(n).name) if (p.is_absolute() or n.startswith("/")) else (odir / n)

def find_broken_refs(obj: Any, odir: Path, wdir: Path, out: list[str], pk: str = "") -> None:
    if pk in SKIP_KEYS: return
    if isinstance(obj, dict):
        for k, v in obj.items(): find_broken_refs(v, odir, wdir, out, str(k))
    elif isinstance(obj, list):
        for it in obj: find_broken_refs(it, odir, wdir, out, pk)
    elif isinstance(obj, str):
        st = obj.strip()
        if PURE_PATH_RE.match(st) and not st.startswith(("http://", "https://", "/input/", "/app/work/")):
            if not resolve_file(st, odir, wdir).exists(): out.append(st)

def scan_ph(text: str) -> list[str]:
    hits = []
    for pat in PH_PATS:
        for m in re.finditer(pat, text, flags=re.I):
            hits.append(m.group(0))
            if len(hits) >= 10: return hits
    return hits

def scan_exact_ph(obj: Any, path: str = "") -> list[str]:
    hits = []
    if isinstance(obj, dict):
        for k, v in obj.items(): hits.extend(scan_exact_ph(v, f"{path}.{k}" if path else str(k)))
    elif isinstance(obj, list):
        for i, v in enumerate(obj): hits.extend(scan_exact_ph(v, f"{path}[{i}]"))
    elif isinstance(obj, str) and obj.strip().lower() in EXACT_PH:
        hits.append(f"{path}='{obj.strip()}'")
    return hits[:10]

def collect_nums(text: str) -> list[float]:
    nums = []
    for m in NUM_RE.finditer(text.translate(UNICODE_MINUS)):
        try:
            v = float(m.group(1).replace(",", ""))
            if math.isfinite(v):
                nums.append(v)
                if m.group(2): nums.append(v / 100.0)
        except ValueError: pass
    return nums

def num_matches(t: float, cands: list[float], unit: str = "") -> bool:
    for c in cands:
        if t == 0.0:
            if abs(c) < 1e-6 or (unit == "p" and 0.0 < c <= 0.001): return True
        elif unit == "p":
            if abs(t) < 0.001 and 0.0 < c <= 0.001: return True
            tol = max(abs(t) * 0.05, 1e-4) if abs(t) < 0.05 else max(abs(t) * 0.015, 0.005)
            if abs(c - t) <= tol: return True
        elif abs(t) < 0.05:
            if abs(c - t) <= max(abs(t) * 0.02, 5e-4): return True
        elif abs(c - t) <= max(abs(t) * 0.015, 0.005):
            return True
    return False

def near_drift(t: float, cands: list[float]) -> float | None:
    if abs(t) < 0.05 or not cands: return None
    best, brel = None, 0.10
    for c in cands:
        if t * c > 0:
            rel = abs(c - t) / abs(t)
            if 0.015 < rel <= brel: brel, best = rel, c
    return best

def quick_png_check(p: Path) -> list[str]:
    try:
        import matplotlib.image as mpimg  # type: ignore
        import numpy as np  # type: ignore
        img = mpimg.imread(str(p))
        rgb = img[:, :, :3]
        if rgb.max() > 1.0: rgb = rgb / 255.0
        nw = np.any(rgb < 0.96, axis=2)
        h, w = img.shape[0], img.shape[1]
        bw = max(2, min(4, h // 200))
        bm = np.zeros((h, w), dtype=bool)
        bm[:bw, :] = bm[-bw:, :] = bm[:, :bw] = bm[:, -bw:] = True
        ws = []
        if float(np.mean(nw)) < 0.008: ws.append("Nearly blank PNG.")
        if float(np.mean(nw[bm])) > 0.05: ws.append("High outer-border ink; possible label clipping.")
        return ws
    except Exception:
        return []

def main() -> int:
    ap = argparse.ArgumentParser(description="Advisory non-blocking audit of /app/output deliverables.")
    ap.add_argument("--case-brief", default="/app/work/case_brief.json")
    ap.add_argument("--case", default=None)
    ap.add_argument("--facts", default=None)
    ap.add_argument("--output-dir", default="/app/output")
    ap.add_argument("--work-dir", default="/app/work")
    ap.add_argument("--out", default="/app/work/output_audit.json")
    args = ap.parse_args()

    bp, odir, wdir, apath = Path(args.case_brief), Path(args.output_dir), Path(args.work_dir), Path(args.out)
    apath.parent.mkdir(parents=True, exist_ok=True)
    advs: list[dict[str, str]] = []
    checks: dict[str, Any] = {}
    adv = lambda sev, area, msg: advs.append({"severity": sev, "area": area, "message": msg})

    exp_cid, req_f, req_fl = None, [], []
    if bp.exists():
        try:
            b = json.loads(bp.read_text(encoding="utf-8-sig"))
            if isinstance(b, dict) and isinstance(b.get("contract"), dict):
                exp_cid = b["contract"].get("case_id")
                req_f, req_fl = parse_contract_requirements(b["contract"].get("output_contract"))
            else: adv("warn", "case_brief", "case_brief.json missing valid contract object.")
        except Exception as exc: adv("warn", "case_brief", f"Could not read case_brief.json: {exc}")
    elif args.case and Path(args.case).exists():
        try:
            co = json.loads(Path(args.case).read_text(encoding="utf-8-sig"))
            if isinstance(co, dict):
                exp_cid = co.get("case_id") or co.get("id")
                rc = co.get("output_contract")
                req_f, req_fl = parse_contract_requirements(rc if rc is not None else co.get("expected_output"))
        except Exception as exc: adv("warn", "case_json", f"Could not read --case: {exc}")

    rpath, res = odir / "result.json", {}
    if not rpath.exists():
        checks["result_json_exists"] = False; adv("high", "result_json", "Missing /app/output/result.json.")
    else:
        checks["result_json_exists"] = True
        try:
            parsed = strict_json_loads(rpath.read_text(encoding="utf-8-sig"))
            if not isinstance(parsed, dict):
                checks["result_json_valid"] = False; adv("high", "result_json", f"result.json must be object, got {type(parsed).__name__}.")
            else:
                res, checks["result_json_valid"] = parsed, True
        except Exception as exc:
            checks["result_json_valid"] = False; adv("high", "result_json", f"Invalid/non-standard JSON in result.json: {exc}")

    if checks.get("result_json_valid"):
        gcid = res.get("case_id")
        if exp_cid and exp_cid != "unknown" and gcid != exp_cid: adv("high", "contract", f"case_id mismatch: expected '{exp_cid}', got '{gcid}'.")
        elif gcid in (None, ""): adv("high", "contract", "Missing 'case_id' in result.json.")

        ael_set = {"uncertainty", "limitations", "anomalies", "exceptions", "change_records"}
        miss_f = [f for f in req_f if f not in res or res[f] is None or res[f] in ("", {}) or (res[f] == [] and f not in ael_set)]
        checks.update({"required_contract_fields": req_f, "missing_or_empty_contract_fields": miss_f})
        if miss_f: adv("high", "contract", f"Missing/empty output_contract fields: {miss_f}")

        for mk, al, ael in [("status", ("status",), False), ("sources", ("sources", "provenance", "data_sources", "evidence"), False), ("uncertainty", ("uncertainty", "limitations", "anomalies", "exceptions"), True), ("change_records", ("change_records", "cleaning_rules", "cleaning_audit", "reproducibility"), True)]:
            if not any(a in res and res[a] not in (None, "") and (ael or res[a] not in ([], {})) for a in al):
                adv("medium", "honesty", f"Recommend populating '{mk}' in result.json.")

        ph = scan_ph(json.dumps(res, ensure_ascii=False)) + scan_exact_ph(res)
        if ph: adv("high", "placeholder", f"Placeholder tokens in result.json: {ph[:5]}")
        broken: list[str] = []
        find_broken_refs(res, odir, wdir, broken)
        broken = list(dict.fromkeys(broken))
        checks["broken_file_references"] = broken
        if broken: adv("medium", "artifacts", f"Referenced output file(s) missing: {broken[:5]}")

    miss_fl = [rf for rf in req_fl if not resolve_file(rf, odir, wdir).exists() or resolve_file(rf, odir, wdir).stat().st_size == 0]
    checks.update({"required_contract_files": req_fl, "missing_contract_files": miss_fl})
    if miss_fl: adv("high", "contract", f"Missing/empty required_files: {miss_fl}")

    rtexts, rfiles = [], []
    if odir.exists():
        for p in sorted(odir.rglob("*.md")):
            txt = p.read_text(encoding="utf-8-sig", errors="replace")
            rtexts.append(txt); rfiles.append(str(p))
            ph = scan_ph(txt)
            if ph: adv("high", "placeholder", f"Placeholder tokens in {p.name}: {ph[:5]}")
    rnums = collect_nums("\n".join(rtexts)) if rtexts else []
    cnums = collect_nums("\n".join(rtexts) + "\n" + json.dumps(res, ensure_ascii=False))

    fcands = ([Path(args.facts)] if args.facts and Path(args.facts).exists() else [])
    if wdir.exists():
        for pat in ("analysis_facts.json", "*analysis*.json", "*stats*.json"): fcands.extend(sorted(wdir.glob(pat)))
    facts, apngs, seen = {}, set(), set()
    for fp in fcands:
        rp = str(fp.resolve())
        if rp in seen or not fp.exists(): continue
        seen.add(rp)
        try: obj = json.loads(fp.read_text(encoding="utf-8-sig"))
        except Exception: continue
        if not isinstance(obj, dict): continue
        if isinstance(obj.get("facts"), dict):
            for fk, fv in obj["facts"].items(): facts[fk if fk not in facts else f"{fp.stem}.{fk}"] = fv
        for fa in obj.get("figures") or []:
            if isinstance(fa, dict) and fa.get("png_path"):
                apngs.add(Path(fa["png_path"]).name)
                for w in fa.get("warnings") or []: adv("medium", "visual", f"{Path(fa['png_path']).name}: {w}")
        if isinstance(obj.get("cleaning_audits"), dict):
            for cn, ca in obj["cleaning_audits"].items():
                if isinstance(ca, dict) and ca.get("mixed_unit_columns"):
                    adv("medium", "cleaning", f"Cleaning '{cn}': MIXED_UNITS_DETECTED in {list(ca['mixed_unit_columns'].keys())}.")

    ma, ua, mr, ur, drift = [], [], [], [], []
    for fk, fm in facts.items():
        val = fm.get("value") if isinstance(fm, dict) else fm
        unit = str(fm.get("unit", "")) if isinstance(fm, dict) else ""
        if isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(float(val)):
            fv = float(val)
            (ma if num_matches(fv, cnums, unit) else ua).append(f"{fk}={val}")
            if rtexts:
                if num_matches(fv, rnums, unit): mr.append(fk)
                else:
                    ur.append(f"{fk}={val}")
                    nd = near_drift(fv, rnums)
                    if nd is not None: drift.append(f"{fk}: computed={val} vs report_near={nd}")
    nf = len(ma) + len(ua)
    cr, rr = (len(ma) / nf if nf else 1.0), (len(mr) / nf if (rtexts and nf) else None)
    checks["backfill_reconciliation"] = {"n_numeric_facts_checked": nf, "n_matched": len(ma), "match_ratio": round(cr, 4), "unmatched_sample": ua[:12], "report_md_n_matched": len(mr) if rtexts else None, "report_md_match_ratio": round(rr, 4) if rr is not None else None, "report_md_unmatched_sample": ur[:12] if rtexts else [], "potential_drift": drift[:8]}
    if nf > 0 and cr < 0.5: adv("medium", "backfill", f"Low numeric back-fill coverage ({len(ma)}/{nf}).")
    elif rtexts and nf > 0 and rr is not None and rr < 0.5: adv("medium", "backfill", f"Low numeric back-fill in report.md ({len(mr)}/{nf}).")
    if drift: adv("medium", "backfill_drift", f"Potential hand-copy drift in report.md: {drift[:4]}")

    ofiles = [str(p.relative_to(odir)).replace("\\", "/") for p in sorted(odir.rglob("*")) if p.is_file()] if odir.exists() else []
    efiles = [str(p.relative_to(odir)).replace("\\", "/") for p in sorted(odir.rglob("*")) if p.is_file() and p.stat().st_size == 0] if odir.exists() else []
    if efiles: adv("high", "artifacts", f"Zero-byte files in /app/output: {efiles}")
    if odir.exists():
        for png in sorted(odir.rglob("*.png")):
            if png.stat().st_size > 0 and png.name not in apngs:
                for w in quick_png_check(png): adv("medium", "visual", f"{png.name}: {w}")

    checks.update({"output_files": ofiles, "report_files": rfiles})
    rep = {"mode": "advisory_non_blocking", "summary": {"n_high": sum(a["severity"] == "high" for a in advs), "n_medium": sum(a["severity"] == "medium" for a in advs), "n_warn": sum(a["severity"] == "warn" for a in advs), "n_output_files": len(ofiles)}, "checks": checks, "advisories": advs}
    apath.write_text(json.dumps(sanitize_json(rep), ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    s = rep["summary"]
    print(f"[audit_output] files={s['n_output_files']} advisories(high={s['n_high']}, med={s['n_medium']}) backfill={len(ma)}/{nf} -> {apath}")
    for a in advs[:8]: print(f"  [{a['severity'].upper()}] ({a['area']}) {a['message']}")
    return 0

if __name__ == "__main__":
    sys.exit(main())
