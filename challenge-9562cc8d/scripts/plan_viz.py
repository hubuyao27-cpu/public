#!/usr/bin/env python3
"""Generate an evidence-backed scientific visualization blueprint from case_profile.json."""

from __future__ import annotations

import sys
sys.dont_write_bytecode = True

import argparse, json, re, unicodedata
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
RULES_PATH = SCRIPT_DIR.parent / "resources" / "viz_rules.json"
NUM_RE = re.compile(r"(^|_)(event|events|case|cases|positive|positives|pos|success|successes|death|deaths|hit|hits|responder|responders|numerator|num_events|发生数|阳性数|事件数|成功数)($|_)", re.I)
DEN_RE = re.compile(r"(^|_)(total|trials|trial_n|denominator|denom|population|subjects|tested|at_risk|n_total|sample_size|n_obs|样本数|总数|分母|受试者数|检测数)($|_)", re.I)
UNIT_RE = re.compile(r"(^|_)(unit|units|uom|单位)($|_)", re.I)
CJK_RE = re.compile(r"[\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]")


def load_rules() -> Dict[str, Any]:
    return json.loads(RULES_PATH.read_text(encoding="utf-8"))


def visual_width(text: str) -> float:
    return sum(1.85 if unicodedata.east_asian_width(ch) in ("W", "F") else 1.0 for ch in str(text))


def pick_table(profile: Dict[str, Any], table_query: Optional[str]) -> Optional[Dict[str, Any]]:
    ds = [d for d in profile.get("datasets", []) if "error" not in d and d.get("n_rows", 0) > 0]
    if not ds:
        return None
    if not table_query:
        return max(ds, key=lambda d: d.get("n_rows", 0) * max(1, d.get("n_cols", 1)))
    q = table_query.lower()
    for d in ds:
        if q in {d.get("table_name", "").lower(), str(d.get("sqlite_table", "")).lower()}:
            return d
    for d in ds:
        if q in d.get("table_name", "").lower():
            return d
    return ds[0]


def detect_rate_columns(table: Dict[str, Any]) -> Tuple[Optional[str], Optional[str]]:
    cmap = {c["name"]: c for c in table.get("columns", [])}
    nc, dc = None, None
    for col in table.get("numeric_columns", []):
        st = cmap.get(col, {}).get("stats") or {}
        if st.get("min") is not None and st["min"] < 0:
            continue
        if nc is None and NUM_RE.search(col):
            nc = col
        elif dc is None and DEN_RE.search(col):
            dc = col
    if nc and dc and nc != dc:
        sn, sd = cmap.get(nc, {}).get("stats") or {}, cmap.get(dc, {}).get("stats") or {}
        if (sd.get("max") or 0) >= (sn.get("max") or 0) and (sd.get("min") or 0) > 0:
            return nc, dc
    return None, None


def detect_unit_column(table: Dict[str, Any]) -> Optional[str]:
    return next((c for c in table.get("categorical_columns", []) if UNIT_RE.search(c)), None)


def infer_goal(table: Dict[str, Any], kws: List[str], x: Optional[str], y: Optional[str], grp: Optional[str], num: Optional[str], den: Optional[str]) -> str:
    nc, cc, dt = table.get("numeric_columns", []), table.get("categorical_columns", []), table.get("datetime_columns", [])
    if num and den:
        return "stratified_rate"
    an, ad = detect_rate_columns(table)
    if an and ad and (cc or "stratified_rate" in kws):
        return "stratified_rate"
    if grp and y:
        return "grouped_comparison"
    if x and y:
        return "trend" if x in dt else ("grouped_comparison" if (x in cc and y in nc) else "relationship")
    for kw in ("stratified_rate", "trend", "grouped_comparison", "comparison", "relationship", "multivariate", "distribution"):
        if kw in kws:
            if kw == "stratified_rate" and an and ad: return "stratified_rate"
            if kw == "comparison": return "grouped_comparison" if cc else ("multivariate" if len(nc) >= 3 else "relationship")
            if kw == "trend" and dt: return "trend"
            if kw in ("relationship", "multivariate", "distribution"): return kw
    return "trend" if (dt and nc) else ("grouped_comparison" if (cc and nc) else ("multivariate" if len(nc) >= 4 else ("relationship" if len(nc) >= 2 else "distribution_single")))


def build_plan(profile: Dict[str, Any], table: Dict[str, Any], goal: str, x_col: Optional[str], y_col: Optional[str], group_col: Optional[str], strata_col: Optional[str], numerator_col: Optional[str], denominator_col: Optional[str], rate_scale: float, pooled_mode: str, journal: str, rules: Dict[str, Any]) -> Dict[str, Any]:
    cmap = {c["name"]: c for c in table.get("columns", [])}
    gk = goal if goal in rules["chart_selection_matrix"] else "grouped_comparison"
    sel = rules["chart_selection_matrix"][gk]
    preset = rules["journal_presets"].get(journal, rules["journal_presets"]["nature_double"])
    dc = profile.get("case", {}).get("data_contract", {})
    nc, cc, dt = table.get("numeric_columns", []), table.get("categorical_columns", []), table.get("datetime_columns", [])
    ucol = dc.get("unit_col") or detect_unit_column(table)
    cats = [c for c in cc if c != ucol]

    if gk == "stratified_rate":
        an, ad = detect_rate_columns(table)
        numerator_col = numerator_col or dc.get("numerator_col") or an
        denominator_col = denominator_col or dc.get("denominator_col") or ad
        if not strata_col and not group_col:
            strata_col, group_col = (cats[0], cats[1]) if len(cats) >= 2 else ((cats[0], None) if cats else (None, None))
        elif group_col and not strata_col:
            strata_col = next((c for c in cats if c != group_col), None)
        elif strata_col and not group_col:
            group_col = next((c for c in cats if c != strata_col), None)
    elif gk == "grouped_comparison":
        group_col, y_col = group_col or (cats[0] if cats else None), y_col or (nc[0] if nc else None)
    elif gk == "relationship":
        x_col = x_col or (nc[0] if nc else None)
        y_col = y_col or (nc[1] if len(nc) >= 2 else (nc[0] if nc else None))
        group_col = group_col or (cats[0] if cats else None)
    elif gk == "trend":
        x_col = x_col or (dt[0] if dt else (nc[0] if nc else None))
        y_col = y_col or (nc[0] if nc else None)
        group_col = group_col or (cats[0] if cats else None)
    elif gk == "distribution_single":
        x_col = x_col or (nc[0] if nc else None)

    scale_adv, skew_f, out_f, u_warn, alerts = {}, [], [], [], []
    if table.get("exact_duplicate_rows", 0) > 0:
        alerts.append(f"Exact duplicates={table['exact_duplicate_rows']}; apply explicit duplicate_policy.")
    if ucol and ucol in cmap:
        alerts.append(f"Unit column '{ucol}' (values={list((cmap[ucol].get('top_values') or {}).keys())}); convert via audit_and_normalize_dataframe(), exclude incompatible units.")
    if dc.get("allow_negative") is False:
        alerts.append("Contract allow_negative=False: exclude negatives as NaN; NEVER clip to 0.")

    focus = [c for c in [x_col, y_col, group_col, strata_col, numerator_col, denominator_col] if c and c in cmap] or [c["name"] for c in table.get("columns", [])[:8]]
    for cn in focus:
        c = cmap[cn]
        if c.get("total_missing_or_sentinel", 0) > 0:
            alerts.append(f"Col '{cn}': null={c['n_null_native']}, txt={c['n_text_missing']}, lod={c['n_lod_tokens']}, sent={c['n_numeric_sentinels']}; convert to NaN, never 0.")
        st = c.get("stats")
        if st:
            if abs(st.get("skewness") or 0.0) >= 1.0: skew_f.append(f"{cn} (skew={st['skewness']})")
            if st.get("iqr_outliers", 0) > 0: out_f.append(f"{cn} ({st['iqr_outliers']} IQR outliers)")
            dr = st.get("dynamic_range_ratio")
            scale_adv[cn] = f"log_candidate (max/min={dr:.1f})" if (st.get("all_positive") and dr and dr >= 100.0 and gk != "stratified_rate") else "linear"
            if not c.get("unit_hint") and not ucol and cn not in {numerator_col, denominator_col}: u_warn.append(cn)

    pcat = strata_col or group_col
    ng = cmap[group_col]["n_unique"] if (group_col and group_col in cmap) else 0
    clbls = list((cmap[pcat].get("top_values") or {}).keys()) if (pcat and pcat in cmap) else []
    mvw = max((visual_width(l) for l in clbls), default=0.0)
    hcjk = any(bool(CJK_RE.search(l)) for l in clbls)
    rec_h = bool(gk == "stratified_rate" or (float(preset.get("width_mm", 175)) <= 95 and (mvw >= 12 or (hcjk and mvw >= 9) or len(clbls) >= 5)) or (mvw >= 18 and len(clbls) >= 3))

    nonp = bool(skew_f) or (table.get("n_rows", 0) < 30)
    if gk == "stratified_rate":
        sm, stest = "Per-stratum rate ± 95% Wilson CI + denominator-weighted pooled rate", f"{rate_scale:g}*SUM({numerator_col})/SUM({denominator_col}) + 95% Wilson CI (pooled={pooled_mode}); true n=SUM({denominator_col}); flag unpaired strata"
    elif gk == "grouped_comparison":
        sm = "Median + IQR (with jittered raw points)" if nonp else "Mean + 95% CI (with boxplot & raw points)"
        stest = ("Mann-Whitney U + Cliff's delta" if nonp else "Welch's t-test + Hedges' g") if ng == 2 else (("Kruskal-Wallis + epsilon^2" if nonp else "One-way ANOVA + eta^2") if ng > 2 else "Descriptive summary only")
    elif gk == "relationship":
        sm, stest = "Regression line + 95% CI band + raw points", "Spearman rho + OLS 95% CI" if nonp else "Pearson r, R^2, OLS 95% CI"
    else:
        sm, stest = "Distribution + explicit error-bar definition", "Report n, median [IQR], mean +/- SD"

    cjk_req, cjk_f = bool(profile.get("cjk_required")), profile.get("environment", {}).get("cjk_fonts_available", [])
    return {
        "case_id": profile.get("case", {}).get("case_id"), "target_table": table.get("table_name"), "source_path": table.get("source_path"), "storage": table.get("storage"), "analysis_goal": gk,
        "suggested_bindings": {"x": x_col, "y": y_col, "group": group_col, "strata": strata_col, "numerator": numerator_col, "denominator": denominator_col, "unit_col": ucol, "rate_scale": rate_scale if gk == "stratified_rate" else None, "pooled_mode": pooled_mode if gk == "stratified_rate" else None, "all_numeric_columns": nc, "all_categorical_columns": cc},
        "chart_selection": {"primary": sel["primary"], "alternatives": sel["alternatives"], "rejected_antipatterns": sel["avoid"], "rationale": f"Matched num={len(nc)}, cat={len(cc)}, dt={len(dt)}, rows={table.get('n_rows',0)} with '{gk}'."},
        "statistical_spec": {"recommended_summary": sm, "recommended_test": stest, "skewed_columns": skew_f, "iqr_outlier_columns": out_f, "mandatory_annotations": ["True n (SUM(denominator) for rates)", "Explicit error-bar definition", "Canonical physical units", "Only draw */p-value when backed by computed test in manifest"]},
        "scale_advice": scale_adv,
        "encoding_advice": {"categorical_palette": rules["palettes"]["okabe_ito"][: max(1, min(8, ng or 4))], "sequential_cmap": rules["palettes"]["sequential_cmaps"][0], "diverging_cmap": rules["palettes"]["diverging_cmaps"][0], "redundant_channels": "Okabe-Ito + filled/hollow markers + distinct linestyles", "recommended_orientation": "horizontal" if rec_h else "vertical", "faceting_recommended": bool(ng > 6)},
        "journal_export_spec": {"preset": journal, **preset, "formats": ["png", "pdf", "svg"], "font_embedding": {"pdf.fonttype": 42, "ps.fonttype": 42, "svg.fonttype": "none"}, "cjk_required": cjk_req, "cjk_fonts_available": cjk_f[:3], "font_warning": "No CJK font found; use ASCII fallback." if (cjk_req and not cjk_f) else None},
        "cleaning_and_unit_alerts": alerts, "columns_missing_unit_hint": u_warn,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Build an evidence-backed visualization plan.")
    ap.add_argument("--profile", type=Path, default=Path("/app/work/case_profile.json"))
    ap.add_argument("--table", type=str, default=None)
    ap.add_argument("--goal", type=str, default="auto", choices=["auto", "distribution_single", "grouped_comparison", "stratified_rate", "relationship", "trend", "composition", "multivariate"])
    ap.add_argument("--x", type=str, default=None); ap.add_argument("--y", type=str, default=None)
    ap.add_argument("--group", type=str, default=None); ap.add_argument("--strata", type=str, default=None)
    ap.add_argument("--numerator", type=str, default=None); ap.add_argument("--denominator", type=str, default=None)
    ap.add_argument("--rate-scale", type=float, default=100.0); ap.add_argument("--pooled-mode", type=str, default="auto", choices=["auto", "on", "off"])
    ap.add_argument("--journal", type=str, default="nature_double", choices=["nature_single", "nature_1_5", "nature_double", "acs_single", "acs_double", "ieee_single", "report_wide"])
    ap.add_argument("--out", type=Path, default=Path("/app/work/viz_plan.json"))
    args = ap.parse_args()

    prof = json.loads(args.profile.read_text(encoding="utf-8")); rules = load_rules(); tbl = pick_table(prof, args.table)
    if tbl is None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps({"case_id": prof.get("case", {}).get("case_id"), "status": "no_tabular_data_found"}, indent=2), encoding="utf-8")
        print(f"[plan_viz] WARNING: no tabular dataset -> {args.out}"); return 0
    goal = infer_goal(tbl, prof.get("case", {}).get("task_keywords", []), args.x, args.y, args.group, args.numerator, args.denominator) if args.goal == "auto" else args.goal
    plan = build_plan(prof, tbl, goal, args.x, args.y, args.group, args.strata, args.numerator, args.denominator, args.rate_scale, args.pooled_mode, args.journal, rules)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(plan, indent=2, ensure_ascii=False), encoding="utf-8")
    b = plan["suggested_bindings"]
    print(f"[plan_viz] table={plan['target_table']} goal={plan['analysis_goal']} primary={plan['chart_selection']['primary']}")
    print(f"[plan_viz] bindings=num:{b['numerator']}/den:{b['denominator']} strata={b['strata']} group={b['group']} orient={plan['encoding_advice']['recommended_orientation']}")
    print(f"[plan_viz] plan written -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
