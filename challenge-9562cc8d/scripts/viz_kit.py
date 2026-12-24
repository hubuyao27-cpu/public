#!/usr/bin/env python3
"""Reusable publication-grade scientific visualization toolkit for Matplotlib (v2)."""

from __future__ import annotations

import sys
sys.dont_write_bytecode = True

import argparse, csv, hashlib, json, math, re, sqlite3, unicodedata
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import matplotlib
matplotlib.use("Agg")
import matplotlib.font_manager as fm
import matplotlib.lines as mlines
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

try:
    from scipy import stats as sp_stats
except Exception:
    sp_stats = None

SCRIPT_DIR = Path(__file__).resolve().parent
RULES_PATH = SCRIPT_DIR.parent / "resources" / "viz_rules.json"
CJK_RE = re.compile(r"[\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]")
LOD_PREFIX_RE = re.compile(r"^(?:<|<=|below[\s_-]?)\s*(?:lod|loq|dl|detection)\b", re.I)

# Strictly case-sensitive exact SI unit specs: unit -> (dimension, scale_to_base, offset_to_base)
SI_UNIT_SPECS: Dict[str, Tuple[str, float, float]] = {
    "ng/L": ("mass_conc", 1e-6, 0.0), "ug/L": ("mass_conc", 1e-3, 0.0), "μg/L": ("mass_conc", 1e-3, 0.0),
    "ng/mL": ("mass_conc", 1e-3, 0.0), "mg/L": ("mass_conc", 1.0, 0.0), "ug/mL": ("mass_conc", 1.0, 0.0),
    "μg/mL": ("mass_conc", 1.0, 0.0), "mg/dL": ("mass_conc", 10.0, 0.0), "mg/mL": ("mass_conc", 1e3, 0.0),
    "g/L": ("mass_conc", 1e3, 0.0), "kg/m3": ("mass_conc", 1e3, 0.0), "kg/m^3": ("mass_conc", 1e3, 0.0),
    "kg/m³": ("mass_conc", 1e3, 0.0), "g/dL": ("mass_conc", 1e4, 0.0), "g/mL": ("mass_conc", 1e6, 0.0),
    "pM": ("molar_conc", 1e-12, 0.0), "pmol/L": ("molar_conc", 1e-12, 0.0),
    "nM": ("molar_conc", 1e-9, 0.0), "nmol/L": ("molar_conc", 1e-9, 0.0),
    "uM": ("molar_conc", 1e-6, 0.0), "μM": ("molar_conc", 1e-6, 0.0),
    "umol/L": ("molar_conc", 1e-6, 0.0), "μmol/L": ("molar_conc", 1e-6, 0.0),
    "mM": ("molar_conc", 1e-3, 0.0), "mmol/L": ("molar_conc", 1e-3, 0.0),
    "M": ("molar_conc", 1.0, 0.0), "mol/L": ("molar_conc", 1.0, 0.0),
    "mol/dm3": ("molar_conc", 1.0, 0.0), "mol/dm^3": ("molar_conc", 1.0, 0.0), "mol/dm³": ("molar_conc", 1.0, 0.0),
    "mPa": ("pressure", 1e-3, 0.0), "Pa": ("pressure", 1.0, 0.0), "hPa": ("pressure", 1e2, 0.0),
    "mbar": ("pressure", 1e2, 0.0), "kPa": ("pressure", 1e3, 0.0), "bar": ("pressure", 1e5, 0.0),
    "atm": ("pressure", 101325.0, 0.0), "psi": ("pressure", 6894.757293168, 0.0),
    "MPa": ("pressure", 1e6, 0.0), "GPa": ("pressure", 1e9, 0.0),
    "ns": ("time", 1e-9, 0.0), "us": ("time", 1e-6, 0.0), "μs": ("time", 1e-6, 0.0),
    "ms": ("time", 1e-3, 0.0), "s": ("time", 1.0, 0.0), "sec": ("time", 1.0, 0.0),
    "min": ("time", 60.0, 0.0), "h": ("time", 3600.0, 0.0), "hr": ("time", 3600.0, 0.0),
    "d": ("time", 86400.0, 0.0), "day": ("time", 86400.0, 0.0), "days": ("time", 86400.0, 0.0),
    "K": ("temperature", 1.0, 0.0), "°C": ("temperature", 1.0, 273.15), "℃": ("temperature", 1.0, 273.15),
    "degC": ("temperature", 1.0, 273.15), "°F": ("temperature", 5.0 / 9.0, 459.67 * 5.0 / 9.0),
    "degF": ("temperature", 5.0 / 9.0, 459.67 * 5.0 / 9.0),
    "nm": ("length", 1e-9, 0.0), "um": ("length", 1e-6, 0.0), "μm": ("length", 1e-6, 0.0),
    "mm": ("length", 1e-3, 0.0), "cm": ("length", 1e-2, 0.0), "m": ("length", 1.0, 0.0), "km": ("length", 1e3, 0.0),
    "ng": ("mass", 1e-9, 0.0), "ug": ("mass", 1e-6, 0.0), "μg": ("mass", 1e-6, 0.0),
    "mg": ("mass", 1e-3, 0.0), "g": ("mass", 1.0, 0.0), "kg": ("mass", 1e3, 0.0),
    "nL": ("volume", 1e-9, 0.0), "uL": ("volume", 1e-6, 0.0), "μL": ("volume", 1e-6, 0.0),
    "mL": ("volume", 1e-3, 0.0), "cL": ("volume", 1e-2, 0.0), "dL": ("volume", 1e-1, 0.0),
    "L": ("volume", 1.0, 0.0), "m3": ("volume", 1e3, 0.0), "m^3": ("volume", 1e3, 0.0), "m³": ("volume", 1e3, 0.0),
    "fraction": ("ratio", 1.0, 0.0), "%": ("ratio", 1e-2, 0.0), "‰": ("ratio", 1e-3, 0.0), "permille": ("ratio", 1e-3, 0.0),
}


def load_rules() -> Dict[str, Any]:
    if RULES_PATH.exists():
        return json.loads(RULES_PATH.read_text(encoding="utf-8"))
    return {
        "journal_presets": {"nature_double": {"width_mm": 175.0, "height_mm": 109.0, "width_in": 6.89, "default_height_in": 4.291, "min_font_pt": 8.0, "title_font_pt": 10.5, "label_font_pt": 9.0, "tick_font_pt": 8.0, "legend_font_pt": 8.0, "line_width": 1.35, "dpi": 300}},
        "palettes": {"okabe_ito": ["#0072B2", "#D55E00", "#009E73", "#E69F00", "#CC79A7", "#332288", "#56B4E9", "#000000"], "markers": ["o", "s", "^", "D", "v", "P", "X", "*"], "linestyles": ["-", "--", "-.", ":"]},
        "missing_sentinels": {"text_tokens": ["", "na", "n/a", "nan", "null", "none", "missing"], "lod_tokens": ["nd", "n.d.", "<lod", "<loq", "bdl", "blq"], "numeric_sentinels": [-999, -9999, -999.0, -9999.0, 9999]},
        "cjk_font_candidates": ["Noto Sans CJK SC", "WenQuanYi Micro Hei", "Microsoft YaHei", "SimHei"],
    }


def figsize_from_mm(width_mm: float, height_mm: float) -> Tuple[float, float]:
    return (round(float(width_mm) / 25.4, 4), round(float(height_mm) / 25.4, 4))


def get_palette(kind: str = "okabe_ito", n: Optional[int] = None) -> List[str]:
    pal = list(load_rules().get("palettes", {}).get(kind, ["#0072B2", "#D55E00", "#009E73", "#E69F00", "#CC79A7", "#332288", "#56B4E9", "#000000"]))
    return pal if n is None else (pal[:n] if n <= len(pal) else [pal[i % len(pal)] for i in range(n)])


def get_markers(n: int) -> List[str]:
    m = load_rules().get("palettes", {}).get("markers", ["o", "s", "^", "D", "v", "P", "X", "*"])
    return [m[i % len(m)] for i in range(max(1, n))]


def get_linestyles(n: int) -> List[Any]:
    st: List[Any] = ["-", "--", "-.", ":", (0, (5, 1.5)), (0, (3, 1, 1, 1, 1, 1)), (0, (2, 1)), "-"]
    return [st[i % len(st)] for i in range(max(1, n))]


def get_redundant_series_styles(n: int, palette: str = "okabe_ito") -> List[Dict[str, Any]]:
    colors = get_palette(palette, max(1, n))
    specs = [
        ("o", True, "-", "filled_circle + solid"), ("s", False, "--", "hollow_square + dashed"),
        ("^", True, "-.", "filled_triangle + dashdot"), ("D", False, ":", "hollow_diamond + dotted"),
        ("v", True, (0, (5, 1.5)), "filled_tri_down + longdash"), ("o", False, (0, (3, 1, 1, 1, 1, 1)), "hollow_circle + dashdotdot"),
        ("P", True, (0, (2, 1)), "filled_plus + densedash"), ("X", True, "-", "filled_x + solid"),
    ]
    return [{
        "color": colors[i], "marker": mk, "filled": fl, "markerfacecolor": colors[i] if fl else "white",
        "markeredgecolor": "white" if (fl and colors[i] != "#56B4E9") else colors[i],
        "markeredgewidth": 0.6 if fl else 1.4, "linestyle": ls, "description": desc,
    } for i, (mk, fl, ls, desc) in ((i, specs[i % len(specs)]) for i in range(max(1, n)))]


def visual_text_width(text: str) -> float:
    return sum(1.85 if unicodedata.east_asian_width(ch) in ("W", "F") else 1.0 for ch in str(text))


def wrap_bilingual_label(text: str, max_visual_width: float = 16.0, max_lines: int = 2) -> str:
    s = str(text).strip()
    if not s or "\n" in s or visual_text_width(s) <= max_visual_width or max_lines <= 1:
        return s
    tot = visual_text_width(s)
    cum, best_i, best_sc = 0.0, None, float("inf")
    for idx in range(1, len(s)):
        cum += 1.85 if unicodedata.east_asian_width(s[idx - 1]) in ("W", "F") else 1.0
        if not (0.25 <= cum / max(tot, 1e-6) <= 0.78):
            continue
        p, c = s[idx - 1], s[idx]
        sc = abs(cum - tot / 2.0)
        if c in ("(", "（"):
            sc -= 4.0
        elif p in ("/", "—", "–", "-", " "):
            sc -= 3.0
        elif bool(CJK_RE.match(p)) != bool(CJK_RE.match(c)) and c != " ":
            sc -= 2.0
        elif p.isascii() and p.isalnum() and c.isascii() and c.isalnum():
            sc += 6.0
        if sc < best_sc:
            best_sc, best_i = sc, idx
    if best_i is None:
        return s
    l, r = s[:best_i].rstrip(" "), s[best_i:].lstrip(" ")
    return f"{l}\n{r}" if (l and r) else s


def _apply_wrapped_title_and_legend(ax: plt.Axes, title: Optional[str], legend_handles: Optional[List[Any]] = None) -> None:
    """Place wrapped title at top and external legend at bottom-center so they never collide or clip."""
    fig = ax.figure
    fw_mm = fig.get_figwidth() * 25.4
    single = len(fig.axes) == 1
    t_pt = float(plt.rcParams["axes.titlesize"])
    max_tvw = max(18.0, (fw_mm * (0.86 if single else 0.44)) / max(0.21 * t_pt, 1.0))
    wtitle = wrap_bilingual_label(title, max_visual_width=max_tvw, max_lines=2) if title else None
    if single and fig.get_constrained_layout():
        if wtitle:
            fig.suptitle(wtitle, fontsize=t_pt, fontweight="bold")
        if legend_handles:
            l_pt = float(plt.rcParams["legend.fontsize"])
            est_mm = max((visual_text_width(h.get_label()) for h in legend_handles), default=10.0) * (0.20 * l_pt) + 10.0
            ncol = max(1, min(len(legend_handles), int((fw_mm * 0.90) // max(est_mm, 14.0))))
            fig.legend(handles=legend_handles, loc="outside lower center", ncol=ncol, frameon=True, fontsize=l_pt, handlelength=2.0, columnspacing=0.9, borderpad=0.3)
    else:
        if wtitle:
            ax.set_title(wtitle, pad=6)
        if legend_handles:
            ax.legend(handles=legend_handles, loc="best", frameon=True, handlelength=1.9, borderpad=0.3)


def choose_category_orientation(labels: Sequence[Any], fig_width_mm: float = 85.0, orientation: str = "auto") -> Dict[str, Any]:
    sl = [str(l) for l in labels]
    cjk = any(bool(CJK_RE.search(l)) for l in sl)
    mvw = max((visual_text_width(l) for l in sl), default=0.0)
    base = {"max_visual_width": round(mvw, 2), "fig_width_mm": round(float(fig_width_mm), 2), "cjk_detected": cjk}
    ol = str(orientation).lower()
    if ol in ("horizontal", "h"):
        return {"orientation": "horizontal", "reason": "explicit_horizontal", **base}
    if ol in ("vertical", "v"):
        return {"orientation": "vertical", "reason": "explicit_vertical", **base}
    use_h = (float(fig_width_mm) <= 95.0 and (mvw >= 12.0 or (cjk and mvw >= 9.0) or len(sl) >= 5)) or (mvw >= 18.0 and len(sl) >= 3) or (0.84 * mvw > (float(fig_width_mm) * 0.72) / max(1, len(sl)) and len(sl) >= 2)
    tag = "horizontal" if use_h else "vertical"
    return {"orientation": tag, "reason": f"auto_{tag} (w={fig_width_mm:.1f}mm, vw={mvw:.1f}, n={len(sl)}, cjk={cjk})", **base}


def configure_publication_style(preset: str = "nature_double", cjk: str | bool = "auto", font_scale: float = 1.0, width_mm: Optional[float] = None, height_mm: Optional[float] = None) -> Dict[str, Any]:
    rules = load_rules()
    spec = dict(rules.get("journal_presets", {}).get(preset, rules["journal_presets"]["nature_double"]))
    w_mm = float(width_mm) if width_mm is not None else float(spec.get("width_mm", spec["width_in"] * 25.4))
    h_mm = float(height_mm) if height_mm is not None else float(spec.get("height_mm", spec["default_height_in"] * 25.4))
    w_in, h_in = figsize_from_mm(w_mm, h_mm)
    avail = {f.name for f in fm.fontManager.ttflist}
    cjk_f = [f for f in rules.get("cjk_font_candidates", []) if f in avail]
    sans = [f for f in ["DejaVu Sans", "Arial", "Liberation Sans", "Helvetica"] if f in avail] or ["DejaVu Sans"]
    chain = ([cjk_f[0]] + [f for f in sans if f != cjk_f[0]]) if (cjk is True and cjk_f) else sans
    s = float(font_scale)
    plt.rcParams.update({
        "font.family": "sans-serif", "font.sans-serif": chain, "mathtext.fontset": "dejavusans", "axes.unicode_minus": False,
        "pdf.fonttype": 42, "ps.fonttype": 42, "svg.fonttype": "none", "figure.dpi": 150, "savefig.dpi": spec["dpi"],
        "figure.facecolor": "white", "axes.facecolor": "white", "axes.edgecolor": "#222222", "axes.linewidth": 0.85,
        "axes.spines.top": False, "axes.spines.right": False, "axes.titlesize": round(spec["title_font_pt"] * s, 2),
        "axes.titleweight": "bold", "axes.titlepad": 6.0, "axes.labelsize": round(spec["label_font_pt"] * s, 2), "axes.labelpad": 4.0,
        "xtick.labelsize": round(spec["tick_font_pt"] * s, 2), "ytick.labelsize": round(spec["tick_font_pt"] * s, 2),
        "xtick.major.width": 0.75, "ytick.major.width": 0.75, "xtick.direction": "out", "ytick.direction": "out",
        "legend.fontsize": round(spec["legend_font_pt"] * s, 2), "legend.frameon": True, "legend.framealpha": 0.92,
        "legend.edgecolor": "#CCCCCC", "lines.linewidth": spec["line_width"], "grid.color": "#E2E6EA",
        "grid.linewidth": 0.6, "grid.alpha": 0.85, "axes.grid": True, "axes.axisbelow": True,
    })
    return {"preset": preset, "width_mm": w_mm, "height_mm": h_mm, "width_in": w_in, "default_height_in": h_in, "figsize": (w_in, h_in), "dpi": spec["dpi"], "font_chain": chain, "cjk_available": bool(cjk_f), "warning": "CJK requested but no CJK font found." if (cjk is True and not cjk_f) else None}


def load_dataset(path: str | Path, sqlite_table: Optional[str] = None, sql_query: Optional[str] = None) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    p = Path(path)
    ext = p.suffix.lower()
    meta: Dict[str, Any] = {"source_path": str(p), "storage": ext.lstrip(".")}
    if ext in {".db", ".sqlite", ".sqlite3"}:
        conn = sqlite3.connect(str(p))
        try:
            if not sql_query:
                if not sqlite_table:
                    cur = conn.cursor()
                    cur.execute("SELECT name FROM sqlite_master WHERE type IN ('table','view') AND name NOT LIKE 'sqlite_%' ORDER BY name")
                    rows = cur.fetchall()
                    if not rows:
                        raise ValueError(f"No user tables in SQLite: {p}")
                    sqlite_table = rows[0][0]
                sql_query = f'SELECT * FROM "{sqlite_table}"'
            meta.update({"sqlite_table": sqlite_table, "sql_query": sql_query})
            return pd.read_sql_query(sql_query, conn), meta
        finally:
            conn.close()
    if ext in {".csv", ".tsv"}:
        enc, sample = "utf-8", ""
        for e in ("utf-8-sig", "utf-8", "gb18030", "latin1"):
            try:
                with p.open("r", encoding=e) as fh:
                    sample = fh.read(8192)
                enc = e
                break
            except UnicodeDecodeError:
                continue
        delim = "\t" if ext == ".tsv" else ","
        if ext == ".csv" and sample:
            try:
                delim = csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
            except Exception:
                delim = ","
        meta.update({"encoding": enc, "delimiter": delim})
        return pd.read_csv(p, sep=delim, encoding=enc, keep_default_na=False), meta
    if ext == ".json":
        obj = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(obj, list):
            return pd.DataFrame(obj), meta
        for k in ("data", "rows", "records", "items"):
            if isinstance(obj.get(k), list):
                meta["json_root_key"] = k
                return pd.DataFrame(obj[k]), meta
        raise ValueError(f"JSON {p} is not tabular.")
    if ext == ".jsonl":
        return pd.DataFrame([json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]), meta
    if ext in {".xlsx", ".xls"}:
        return pd.read_excel(p), meta
    if ext == ".parquet":
        return pd.read_parquet(p), meta
    raise ValueError(f"Unsupported format: {p}")


def _norm_micro(u: str) -> str:
    return str(u).strip().replace("\u00b5", "\u03bc")


def _micro_key(u: str) -> str:
    return re.sub(r"\u03bc(?=(?:g|m|M|L|s|mol)\b|g/|mol/)", "u", _norm_micro(u))


def _unit_in_allowed(u: str, allowed: Sequence[str]) -> bool:
    return _norm_micro(u) in {_norm_micro(a) for a in allowed} or _micro_key(u) in {_micro_key(a) for a in allowed}


def convert_si_unit(value: float, from_unit: str, to_unit: str) -> Tuple[Optional[float], Optional[str], Optional[Dict[str, Any]]]:
    us, ud = _norm_micro(from_unit), _norm_micro(to_unit)
    if us not in SI_UNIT_SPECS:
        return None, "unknown_unit", None
    if ud not in SI_UNIT_SPECS:
        return None, "unknown_canonical_unit", None
    ds, ss, os_ = SI_UNIT_SPECS[us]
    dd, sd, od = SI_UNIT_SPECS[ud]
    if ds != dd:
        return None, f"incompatible_dimension({ds}!={dd})", None
    return float((float(value) * ss + os_ - od) / sd), None, {"dimension": ds, "factor": round(ss / sd, 12), "offset_applied": bool(os_ or od)}


def extract_data_contract(case_contract: Optional[Dict[str, Any] | str | Path]) -> Dict[str, Any]:
    if case_contract is None:
        return {}
    obj: Any = json.loads(Path(case_contract).read_text(encoding="utf-8", errors="replace")) if isinstance(case_contract, (str, Path)) and Path(case_contract).exists() else case_contract
    if not isinstance(obj, dict):
        return {}
    out: Dict[str, Any] = {}
    for src in (obj, obj.get("data_contract"), obj.get("cleaning_contract"), obj.get("constraints")):
        if isinstance(src, dict):
            for k in ("value_col", "unit_col", "canonical_unit", "allowed_units", "allow_negative", "duplicate_policy"):
                if src.get(k) is not None:
                    out[k] = src[k]
    return out


def audit_and_normalize_dataframe(
    df: pd.DataFrame, value_col: Optional[str] = None, numeric_cols: Optional[Sequence[str]] = None,
    categorical_cols: Optional[Sequence[str]] = None, unit_col: Optional[str] = None,
    canonical_unit: Optional[str] = None, allowed_units: Optional[Sequence[str]] = None,
    allow_negative: Optional[bool] = None, duplicate_policy: Optional[str] = None,
    case_contract: Optional[Dict[str, Any] | str | Path] = None,
) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    """Explicit-contract case-sensitive SI unit conversion, non-negative domain audit, and strict <LOD/true-0 separation."""
    c = extract_data_contract(case_contract)
    value_col = value_col or c.get("value_col")
    unit_col = unit_col or c.get("unit_col")
    canonical_unit = canonical_unit or c.get("canonical_unit")
    allowed_units = allowed_units if allowed_units is not None else c.get("allowed_units")
    allow_negative = allow_negative if allow_negative is not None else (bool(c["allow_negative"]) if "allow_negative" in c else None)
    dup_pol = str(duplicate_policy or c.get("duplicate_policy") or "keep").lower()

    sent = load_rules().get("missing_sentinels", {})
    txt_tok = {str(t).strip().lower() for t in sent.get("text_tokens", [])}
    lod_tok = {str(t).strip().lower() for t in sent.get("lod_tokens", [])}
    num_sent = {float(v) for v in sent.get("numeric_sentinels", [])}
    is_lod = lambda lw: (lw in lod_tok) or bool(LOD_PREFIX_RE.match(lw))

    out, raw_len = df.copy(), int(len(df))
    dups_found = int(df.duplicated().sum()) if raw_len > 0 else 0
    dups_drop, drop_idx = 0, []
    if dup_pol in ("drop", "drop_exact", "deduplicate") and dups_found > 0:
        dm = out.duplicated(keep="first")
        drop_idx = [int(i) for i in out.index[dm].tolist()[:30]]
        out = out.loc[~dm].reset_index(drop=True)
        dups_drop = raw_len - int(len(out))

    t_num = list(numeric_cols) if numeric_cols is not None else []
    if value_col and value_col not in t_num and value_col in out.columns:
        t_num.append(value_col)
    t_cat = list(categorical_cols) if categorical_cols is not None else []
    if unit_col and unit_col not in t_cat:
        t_cat.append(unit_col)

    cats_k = ("native_na", "text_missing", "lod_tokens", "numeric_sentinels", "non_finite_inf", "non_numeric", "unit_excluded", "illegal_negative")
    bd = {"exact_duplicates_dropped": dups_drop, **{k: 0 for k in cats_k}}
    convs, excl_u, excl_s, col_rep = {}, {}, [], {}
    tz_tot = neg_ret_tot = 0

    def _log(idx: int, reason: str, rv: Any, ru: Any = None) -> None:
        if len(excl_s) < 30:
            excl_s.append({"row": idx, "reason": reason, "raw_value": rv, **({"raw_unit": ru} if ru is not None else {})})

    for col in out.columns:
        s = out[col]
        is_ev, is_tn = (col == value_col), (col in t_num)
        try_n = is_tn or (not t_num and col not in t_cat)
        if try_n and not is_tn:
            sq = s.astype(str).str.strip()
            sl = sq.str.lower()
            sk = s.isna() | sl.isin(txt_tok) | sl.map(is_lod)
            ns = int((~sk).sum())
            try_n = bool(ns > 0 and pd.to_numeric(sq.where(~sk), errors="coerce").notna().sum() / ns >= 0.85)
        if not try_n:
            ss = s.astype(str).str.strip()
            isna = s.isna() | ss.str.lower().isin(txt_tok)
            out[col] = ss.mask(isna, np.nan)
            col_rep[str(col)] = {"type": "categorical_or_text", "missing_to_nan": int(isna.sum()), "n_unique": int(out[col].nunique(dropna=True))}
            continue

        cc = {k: 0 for k in (*cats_k, "true_zero", "negative_retained")}
        do_u = bool(unit_col and unit_col in out.columns and (is_ev or (value_col is None and is_tn)))
        do_nn = bool(allow_negative is False and (is_ev or value_col is None))
        uloc = out.columns.get_loc(unit_col) if do_u else -1
        vals: List[float] = []

        for idx, raw in enumerate(s.tolist()):
            ru = out.iat[idx, uloc] if do_u else None
            if pd.isna(raw):
                cc["native_na"] += 1; vals.append(np.nan)
                if is_ev: _log(idx, "native_na", None)
                continue
            if isinstance(raw, (int, float, np.number)):
                v = float(raw)
                if math.isnan(v): cc["native_na"] += 1; vals.append(np.nan); continue
                if math.isinf(v):
                    cc["non_finite_inf"] += 1; vals.append(np.nan)
                    if is_ev: _log(idx, "non_finite_inf", str(raw))
                    continue
            else:
                txt = str(raw).strip(); lw = txt.lower()
                if lw in txt_tok: cc["text_missing"] += 1; vals.append(np.nan); (is_ev and _log(idx, "text_missing", txt)); continue
                if is_lod(lw): cc["lod_tokens"] += 1; vals.append(np.nan); (is_ev and _log(idx, "lod_token", txt)); continue
                if lw in ("inf", "+inf", "-inf", "infinity", "+infinity", "-infinity"): cc["non_finite_inf"] += 1; vals.append(np.nan); (is_ev and _log(idx, "non_finite_inf", txt)); continue
                try:
                    v = float(txt)
                except ValueError:
                    cc["non_numeric"] += 1; vals.append(np.nan); (is_ev and _log(idx, "non_numeric", txt)); continue
                if not math.isfinite(v): cc["non_finite_inf"] += 1; vals.append(np.nan); continue
            if v in num_sent:
                cc["numeric_sentinels"] += 1; vals.append(np.nan); (is_ev and _log(idx, "numeric_sentinel", v)); continue
            if do_u:
                us = "" if pd.isna(ru) else str(ru).strip()
                if not us or us.lower() in txt_tok:
                    cc["unit_excluded"] += 1; excl_u.setdefault("<missing>", {"reason": "missing_unit", "count": 0})["count"] += 1; vals.append(np.nan); _log(idx, "missing_unit", v, us); continue
                if allowed_units is not None and not _unit_in_allowed(us, allowed_units):
                    rsn = "disallowed_unit"
                    if canonical_unit:
                        _, eu, _ = convert_si_unit(v, us, canonical_unit)
                        if eu and eu.startswith("incompatible_dimension"): rsn = eu
                    cc["unit_excluded"] += 1; excl_u.setdefault(us, {"reason": rsn, "count": 0})["count"] += 1; vals.append(np.nan); _log(idx, rsn, v, us); continue
                if canonical_unit:
                    vc, eu, ci = convert_si_unit(v, us, canonical_unit)
                    if eu or vc is None:
                        cc["unit_excluded"] += 1; excl_u.setdefault(us, {"reason": eu or "unit_error", "count": 0})["count"] += 1; vals.append(np.nan); _log(idx, eu or "unit_error", v, us); continue
                    convs.setdefault(f"{us} -> {canonical_unit}", {"count": 0, "factor": ci["factor"], "dimension": ci["dimension"]})["count"] += 1
                    v = vc; out.iat[idx, uloc] = canonical_unit
            if v < 0.0:
                if do_nn: cc["illegal_negative"] += 1; vals.append(np.nan); (is_ev and _log(idx, "illegal_negative", v)); continue
                cc["negative_retained"] += 1
            if v == 0.0: cc["true_zero"] += 1
            vals.append(v)

        cl = pd.Series(vals, index=out.index, dtype=float)
        out[col] = cl
        q25, q75 = cl.quantile(0.25), cl.quantile(0.75)
        iqr = float(q75 - q25) if pd.notna(q25) and pd.notna(q75) else 0.0
        col_rep[str(col)] = {
            "type": "numeric", "native_na": cc["native_na"], "text_missing_to_nan": cc["text_missing"],
            "lod_tokens_to_nan": cc["lod_tokens"], "numeric_sentinels_to_nan": cc["numeric_sentinels"],
            "non_finite_inf_to_nan": cc["non_finite_inf"], "coerced_invalid_to_nan": cc["non_numeric"],
            "unit_excluded_to_nan": cc["unit_excluded"], "illegal_negative_to_nan": cc["illegal_negative"],
            "true_zero_preserved": cc["true_zero"], "negative_retained": cc["negative_retained"],
            "iqr_outliers_flagged_not_dropped": int(((cl < q25 - 1.5 * iqr) | (cl > q75 + 1.5 * iqr)).sum()) if iqr > 0 else 0,
            "n_valid": int(cl.notna().sum()),
        }
        if is_ev or value_col is None:
            for k in cats_k: bd[k] += cc[k]
            tz_tot += cc["true_zero"]; neg_ret_tot += cc["negative_retained"]

    vp = int(out[value_col].notna().sum()) if (value_col and value_col in out.columns) else int(len(out))
    return out, {
        "zero_filled": False, "imputed": False, "negative_clipped_to_zero": False,
        "contract_applied": {"value_col": value_col, "unit_col": unit_col, "canonical_unit": canonical_unit, "allowed_units": list(allowed_units) if allowed_units is not None else None, "allow_negative": allow_negative, "duplicate_policy": dup_pol},
        "rows_raw": raw_len, "rows_after_cleaning": int(len(out)), "rows_valid_plottable": vp, "rows_excluded_total": raw_len - vp,
        "exact_duplicates_found": dups_found, "duplicates_dropped": dups_drop, "dropped_duplicate_indices": drop_idx,
        "true_zero_count": tz_tot, "negative_values_retained": neg_ret_tot, "exclusion_breakdown": bd,
        "unit_conversions": {"unit_col": unit_col, "canonical_unit": canonical_unit, "conversions_applied": convs, "excluded_units": excl_u},
        "excluded_row_samples": excl_s, "columns": col_rep,
    }


def clean_dataframe(
    df: pd.DataFrame, numeric_cols: Optional[Sequence[str]] = None, categorical_cols: Optional[Sequence[str]] = None,
    drop_exact_duplicates: bool = False, value_col: Optional[str] = None, unit_col: Optional[str] = None,
    canonical_unit: Optional[str] = None, allowed_units: Optional[Sequence[str]] = None,
    allow_negative: Optional[bool] = None, duplicate_policy: Optional[str] = None,
    case_contract: Optional[Dict[str, Any] | str | Path] = None,
) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    return audit_and_normalize_dataframe(df, value_col, numeric_cols, categorical_cols, unit_col, canonical_unit, allowed_units, allow_negative, duplicate_policy or ("drop_exact" if drop_exact_duplicates else "keep"), case_contract)


def wilson_ci(k: float, n: float, confidence: float = 0.95) -> Tuple[float, float]:
    if n <= 0:
        return (0.0, 0.0)
    p = max(0.0, min(1.0, float(k) / float(n)))
    z = float(sp_stats.norm.ppf(0.5 + confidence / 2.0)) if sp_stats is not None else 1.959963984540054
    z2 = z * z; den = 1.0 + z2 / n
    c = (p + z2 / (2.0 * n)) / den
    h = (z * math.sqrt((p * (1.0 - p) / n) + (z2 / (4.0 * n * n)))) / den
    return (max(0.0, c - h), min(1.0, c + h))


def compute_stratified_rates(
    df: pd.DataFrame, numerator_col: str, denominator_col: str, group_col: Optional[str] = None,
    strata_col: Optional[str] = None, rate_scale: float = 100.0, pooled_mode: str = "auto",
    confidence: float = 0.95, group_order: Optional[Sequence[Any]] = None,
    strata_order: Optional[Sequence[Any]] = None, enforce_proportion_bounds: bool = True,
) -> Dict[str, Any]:
    work = df.copy(); raw_n = int(len(work))
    num_s, den_s = pd.to_numeric(work[numerator_col], errors="coerce"), pd.to_numeric(work[denominator_col], errors="coerce")
    na_m = num_s.isna() | den_s.isna() | (~np.isfinite(num_s.fillna(0))) | (~np.isfinite(den_s.fillna(0)))
    if group_col: na_m |= work[group_col].isna()
    if strata_col: na_m |= work[strata_col].isna()
    valid = ~na_m
    bad_d = valid & (den_s <= 0); valid &= ~bad_d
    bad_n = valid & (num_s < 0); valid &= ~bad_n
    gt_d = (valid & (num_s > den_s)) if enforce_proportion_bounds else pd.Series(False, index=work.index); valid &= ~gt_d
    excl = {"missing_or_non_numeric": int(na_m.sum()), "non_positive_denominator": int(bad_d.sum()), "negative_numerator": int(bad_n.sum()), "numerator_exceeds_denominator": int(gt_d.sum())}

    sub = work.loc[valid].copy()
    sub["_num"], sub["_den"] = num_s.loc[valid].astype(float), den_s.loc[valid].astype(float)
    es, eg, so, go = (group_col, None, group_order, None) if (strata_col is None and group_col is not None) else (strata_col, group_col, strata_order, group_order)
    sub["_stratum"] = sub[es].astype(str) if es else "All"
    s_list = ([str(s) for s in so] if so is not None else sorted(sub["_stratum"].unique().tolist())) if es else ["All"]
    sub["_group"] = sub[eg].astype(str) if eg else "Overall"
    g_list = ([str(g) for g in go] if go is not None else sorted(sub["_group"].unique().tolist())) if eg else ["Overall"]
    nc = lambda v: int(round(v)) if abs(v - round(v)) < 1e-9 else round(float(v), 4)

    s_recs, unpaired = [], []
    for st in s_list:
        sdf = sub.loc[sub["_stratum"] == st]; by_g, pres = {}, []
        for g in g_list:
            cell = sdf.loc[sdf["_group"] == g]
            if len(cell) == 0: continue
            ks, ns = float(cell["_num"].sum()), float(cell["_den"].sum())
            if ns <= 0: continue
            pres.append(g); lo, hi = wilson_ci(ks, ns, confidence)
            by_g[g] = {"numerator": nc(ks), "denominator": nc(ns), "true_n": nc(ns), "source_rows": int(len(cell)), "rate": round(rate_scale * ks / ns, 4), "ci_low": round(rate_scale * lo, 4), "ci_high": round(rate_scale * hi, 4)}
        miss = [g for g in g_list if g not in pres]
        paired = (len(g_list) < 2) or (not miss)
        if not paired:
            unpaired.append({"stratum": st, "present_groups": pres, "missing_groups": miss, "note": f"Stratum '{st}' unpaired (missing {miss})."})
        sk, sn = float(sdf["_num"].sum()), float(sdf["_den"].sum())
        s_recs.append({"stratum": st, "paired": paired, "missing_groups": miss, "stratum_numerator": nc(sk), "stratum_denominator": nc(sn), "stratum_true_n": nc(sn), "stratum_source_rows": int(len(sdf)), "by_group": by_g})

    pooled_on = (pooled_mode == "on") or (pooled_mode == "auto" and len(s_list) >= 2)
    p_names = {r["stratum"] for r in s_recs if r["paired"]}
    p_by_g: Dict[str, Dict[str, Any]] = {}
    for g in g_list:
        gdf = sub.loc[sub["_group"] == g]
        if len(gdf) == 0: continue
        ka, na = float(gdf["_num"].sum()), float(gdf["_den"].sum())
        lo, hi = wilson_ci(ka, na, confidence); pr = rate_scale * ka / na if na > 0 else 0.0
        sr = [r["by_group"][g]["rate"] for r in s_recs if g in r["by_group"]]
        naive = float(np.mean(sr)) if sr else pr
        ent: Dict[str, Any] = {
            "numerator": nc(ka), "denominator": nc(na), "true_n": nc(na), "source_rows": int(len(gdf)),
            "rate": round(pr, 4), "ci_low": round(rate_scale * lo, 4), "ci_high": round(rate_scale * hi, 4),
            "aggregation_method": "denominator_weighted_sum_ratio", "formula": f"{rate_scale:g}*SUM({numerator_col})/SUM({denominator_col})",
            "diagnostic_naive_unweighted_mean_do_not_use": round(naive, 4), "weighting_delta_vs_unweighted": round(pr - naive, 4),
        }
        if unpaired and p_names:
            gpdf = gdf.loc[gdf["_stratum"].isin(p_names)]
            kp, np_ = float(gpdf["_num"].sum()), float(gpdf["_den"].sum())
            if np_ > 0:
                plo, phi = wilson_ci(kp, np_, confidence)
                ent["paired_strata_only"] = {"numerator": nc(kp), "denominator": nc(np_), "true_n": nc(np_), "rate": round(rate_scale * kp / np_, 4), "ci_low": round(rate_scale * plo, 4), "ci_high": round(rate_scale * phi, 4)}
        p_by_g[g] = ent

    tk, tn = float(sub["_num"].sum()), float(sub["_den"].sum())
    olo, ohi = wilson_ci(tk, tn, confidence)
    strat_test: Dict[str, Any] = {}
    if len(g_list) == 2 and eg is not None:
        g0, g1 = g_list; nc_m = vc_m = orn = ord_ = 0.0; np_c = 0
        for rec in s_recs:
            if not rec["paired"]: continue
            c0, c1 = rec["by_group"].get(g0), rec["by_group"].get(g1)
            if not c0 or not c1: continue
            a, b = float(c0["numerator"]), float(c0["denominator"]) - float(c0["numerator"])
            c, d = float(c1["numerator"]), float(c1["denominator"]) - float(c1["numerator"])
            t = a + b + c + d
            if t <= 1: continue
            np_c += 1; nc_m += a - (a + b) * (a + c) / t; vc_m += ((a + b) * (c + d) * (a + c) * (b + d)) / (t * t * (t - 1.0)); orn += (a * d) / t; ord_ += (b * c) / t
        if np_c >= 1 and vc_m > 0:
            chi2_v = ((max(0.0, abs(nc_m) - 0.5)) ** 2) / vc_m
            strat_test = {"test": "Cochran-Mantel-Haenszel chi-square (paired strata)", "paired_strata_count": np_c, "groups_compared": [g0, g1], "statistic": round(float(chi2_v), 4), "df": 1, "p_value": float(sp_stats.chi2.sf(chi2_v, df=1)) if sp_stats is not None else None, "mh_common_odds_ratio": round(orn / ord_, 4) if ord_ > 0 else None}

    return {
        "numerator_col": numerator_col, "denominator_col": denominator_col, "group_col": eg, "strata_col": es,
        "rate_scale": rate_scale, "confidence": confidence, "pooled_mode": pooled_mode, "pooled_enabled": pooled_on,
        "aggregation_method": "denominator_weighted_sum_ratio", "source_rows_raw": raw_n, "source_rows_valid": int(len(sub)),
        "source_rows_excluded": raw_n - int(len(sub)), "true_n_total": nc(tn), "exclusions": excl,
        "groups": g_list, "strata": s_recs, "unpaired_strata": unpaired, "pooled_by_group": p_by_g,
        "overall_pooled": {"numerator": nc(tk), "denominator": nc(tn), "true_n": nc(tn), "source_rows": int(len(sub)), "rate": round(rate_scale * tk / tn, 4) if tn > 0 else 0.0, "ci_low": round(rate_scale * olo, 4), "ci_high": round(rate_scale * ohi, 4), "aggregation_method": "denominator_weighted_sum_ratio"},
        "stratified_test": strat_test,
    }


def plot_stratified_rates(
    ax: plt.Axes, df: pd.DataFrame, numerator_col: str, denominator_col: str, group_col: Optional[str] = None,
    strata_col: Optional[str] = None, rate_scale: float = 100.0, pooled_mode: str = "auto", orientation: str = "auto",
    xlabel: Optional[str] = None, ylabel: Optional[str] = None, title: Optional[str] = None, unit_label: Optional[str] = None,
    group_order: Optional[Sequence[Any]] = None, strata_order: Optional[Sequence[Any]] = None, show_values: bool = True,
) -> Dict[str, Any]:
    stats = compute_stratified_rates(df, numerator_col, denominator_col, group_col, strata_col, rate_scale, pooled_mode, 0.95, group_order, strata_order)
    fw_mm = ax.figure.get_figwidth() * 25.4
    raw_lbls = [r["stratum"] for r in stats["strata"]]
    has_cjk = any(bool(CJK_RE.search(s)) for s in raw_lbls) or bool(title and CJK_RE.search(title))
    oi = choose_category_orientation(raw_lbls, fw_mm, "horizontal" if (orientation == "auto" and (len(raw_lbls) >= 2 or stats["pooled_enabled"])) else orientation)
    horiz = oi["orientation"] == "horizontal"
    groups, styles = stats["groups"], get_redundant_series_styles(len(stats["groups"]))
    usuf = unit_label if unit_label is not None else ("%" if abs(rate_scale - 100.0) < 1e-6 else "")
    rlbl = xlabel if (horiz and xlabel) else (ylabel if (not horiz and ylabel) else (f"Rate ({usuf})" if usuf else "Rate"))

    row_lbls = [f"{wrap_bilingual_label(r['stratum'], 16.0 if fw_mm <= 95 else 24.0)}{(' [未配对]' if has_cjk else ' [unpaired]') if not r['paired'] else ''}\n(n={r['stratum_true_n']})" for r in stats["strata"]]
    p_idx = len(row_lbls) if stats["pooled_enabled"] else None
    if p_idx is not None:
        row_lbls.append(f"{'分母加权汇总' if has_cjk else 'Pooled (denom-wt)'}\n(n={stats['true_n_total']})")

    offs = np.linspace(-0.18, 0.18, len(groups)) if len(groups) > 1 else np.array([0.0])
    max_ci, handles, afs = 0.0, [], max(6.0, plt.rcParams["xtick.labelsize"] - 0.7)

    for gi, (g, st) in enumerate(zip(groups, styles)):
        xs, ys, loe, hie, anns = [], [], [], [], []
        for si, rec in enumerate(stats["strata"]):
            cell = rec["by_group"].get(g)
            if not cell: continue
            pos, val = si + offs[gi], cell["rate"]
            max_ci = max(max_ci, cell["ci_high"])
            xs.append(val if horiz else pos); ys.append(pos if horiz else val)
            loe.append(max(0.0, val - cell["ci_low"])); hie.append(max(0.0, cell["ci_high"] - val))
            anns.append((val, cell["ci_high"], pos, cell["true_n"]))
        if xs:
            eb = ax.errorbar(xs, ys, xerr=[loe, hie] if horiz else None, yerr=None if horiz else [loe, hie], fmt=st["marker"], color=st["color"], markerfacecolor=st["markerfacecolor"], markeredgecolor=st["markeredgecolor"], markeredgewidth=st["markeredgewidth"], markersize=5.2, elinewidth=1.3, capsize=2.6, linestyle="none", zorder=4)
            for bc in eb[2]: bc.set_linestyle(st["linestyle"])
            if show_values and fw_mm >= 95.0:
                for val, chi, pos, tn in anns:
                    if horiz: ax.text(chi + 1.4, pos, f"{val:.1f}{usuf} (n={tn})", va="center", ha="left", fontsize=afs, color="#333333")
                    else: ax.text(pos, chi + 1.4, f"{val:.1f}{usuf}", va="bottom", ha="center", fontsize=afs, color="#333333")
        if p_idx is not None and g in stats["pooled_by_group"]:
            pc = stats["pooled_by_group"][g]; ppos, pval = p_idx + offs[gi], pc["rate"]; max_ci = max(max_ci, pc["ci_high"])
            eb_p = ax.errorbar([pval] if horiz else [ppos], [ppos] if horiz else [pval], xerr=[[max(0.0, pval - pc["ci_low"])], [max(0.0, pc["ci_high"] - pval)]] if horiz else None, yerr=None if horiz else [[max(0.0, pval - pc["ci_low"])], [max(0.0, pc["ci_high"] - pval)]], fmt=st["marker"], color=st["color"], markerfacecolor=st["markerfacecolor"], markeredgecolor=st["color"] if not st["filled"] else "white", markeredgewidth=1.8 if not st["filled"] else 0.7, markersize=6.4, elinewidth=1.85, capsize=3.0, linestyle="none", zorder=6)
            for bc in eb_p[2]: bc.set_linestyle(st["linestyle"])
            if show_values and horiz:
                ax.text(pc["ci_high"] + 1.5, ppos, f"{pval:.1f}{usuf} (n={pc['true_n']})", va="center", ha="left", fontweight="bold", fontsize=afs + 0.2, color="#111111")
        pn = stats["pooled_by_group"].get(g, {}).get("true_n", 0)
        handles.append(mlines.Line2D([], [], color=st["color"], marker=st["marker"], markerfacecolor=st["markerfacecolor"], markeredgecolor=st["markeredgecolor"], markeredgewidth=st["markeredgewidth"], linestyle=st["linestyle"], linewidth=1.3, markersize=5.2, label=f"{g} (n={pn})" if len(groups) > 1 else f"Rate ± 95% Wilson CI (n={pn})"))

    if p_idx is not None:
        sep = p_idx - 0.5
        if horiz: ax.axhline(sep, color="#666666", linestyle="--", linewidth=0.9, zorder=1); ax.axhspan(sep, p_idx + 0.55, color="#F2F5F8", alpha=0.85, zorder=0)
        else: ax.axvline(sep, color="#666666", linestyle="--", linewidth=0.9, zorder=1); ax.axvspan(sep, p_idx + 0.55, color="#F2F5F8", alpha=0.85, zorder=0)

    ticks = np.arange(len(row_lbls))
    if horiz:
        ax.set_yticks(ticks); ax.set_yticklabels(row_lbls); ax.invert_yaxis(); ax.set_xlabel(rlbl)
        if ylabel: ax.set_ylabel(ylabel)
        ax.set_xlim(0.0, max(10.0, max_ci + (32.0 if (show_values and fw_mm >= 95.0) else 8.0)))
        if abs(rate_scale - 100.0) < 1e-6:
            ax.set_xticks([0, 20, 40, 60, 80, 100])
        ax.grid(axis="x", linestyle="-", alpha=0.7); ax.grid(axis="y", visible=False)
    else:
        ax.set_xticks(ticks); ax.set_xticklabels(row_lbls); ax.set_ylabel(rlbl)
        if xlabel: ax.set_xlabel(xlabel)
        ax.set_ylim(0.0, max(10.0, min(rate_scale * 1.15, max_ci * 1.24 + 4.0)))
        ax.grid(axis="y", linestyle="-", alpha=0.7); ax.grid(axis="x", visible=False)

    _apply_wrapped_title_and_legend(ax, title, handles)
    stats["orientation_used"] = oi; stats["redundant_encoding_spec"] = [s["description"] for s in styles]
    return stats


def _hedges_g(a: np.ndarray, b: np.ndarray) -> Optional[float]:
    n1, n2 = len(a), len(b)
    if n1 < 2 or n2 < 2: return None
    sp = math.sqrt(((n1 - 1) * np.var(a, ddof=1) + (n2 - 1) * np.var(b, ddof=1)) / (n1 + n2 - 2))
    return 0.0 if sp == 0 else float(((np.mean(a) - np.mean(b)) / sp) * (1.0 - 3.0 / (4.0 * (n1 + n2) - 9.0)))


def _cliffs_delta(a: np.ndarray, b: np.ndarray) -> Optional[float]:
    if len(a) == 0 or len(b) == 0: return None
    diff = a[:, None] - b[None, :]
    return float((np.sum(diff > 0) - np.sum(diff < 0)) / (len(a) * len(b)))


def compute_group_summary(df: pd.DataFrame, group_col: str, value_col: str, order: Optional[Sequence[Any]] = None) -> Dict[str, Any]:
    sub = df[[group_col, value_col]].dropna().copy()
    sub[value_col] = pd.to_numeric(sub[value_col], errors="coerce"); sub = sub.dropna()
    groups = list(order) if order is not None else sorted(sub[group_col].unique().tolist(), key=str)
    by_g, arrs, non_norm = {}, [], False
    for g in groups:
        vals = sub.loc[sub[group_col] == g, value_col].to_numpy(dtype=float); n = int(len(vals)); arrs.append(vals)
        if n == 0: continue
        mv = float(np.mean(vals)); sd = float(np.std(vals, ddof=1)) if n > 1 else 0.0; sem = sd / math.sqrt(n) if n > 1 else 0.0
        tc = float(sp_stats.t.ppf(0.975, df=n - 1)) if (sp_stats is not None and n > 1) else 1.96
        q25, med, q75 = [float(x) for x in np.percentile(vals, [25, 50, 75])]
        sp_p = None
        if sp_stats is not None and 3 <= n <= 5000:
            try:
                sp_p = float(sp_stats.shapiro(vals).pvalue)
                if sp_p < 0.05: non_norm = True
            except Exception: pass
        by_g[str(g)] = {"n": n, "mean": round(mv, 6), "sd": round(sd, 6), "sem": round(sem, 6), "ci95_low": round(mv - tc * sem, 6), "ci95_high": round(mv + tc * sem, 6), "median": round(med, 6), "q25": round(q25, 6), "q75": round(q75, 6), "iqr": round(q75 - q25, 6), "min": round(float(np.min(vals)), 6), "max": round(float(np.max(vals)), 6), "shapiro_p": round(sp_p, 6) if sp_p is not None else None}

    va = [a for a in arrs if len(a) >= 2]
    ts: Dict[str, Any] = {"non_normal_detected": non_norm}
    if sp_stats is not None and len(va) == 2:
        a, b = va
        if non_norm or min(len(a), len(b)) < 15:
            st, pv = sp_stats.mannwhitneyu(a, b, alternative="two-sided"); ef = _cliffs_delta(a, b)
            ts.update({"test": "Mann-Whitney U", "statistic": round(float(st), 6), "p_value": float(pv), "effect_size_name": "Cliff's delta", "effect_size": round(ef, 4) if ef is not None else None})
        else:
            st, pv = sp_stats.ttest_ind(a, b, equal_var=False); ef = _hedges_g(a, b)
            ts.update({"test": "Welch's t-test", "statistic": round(float(st), 6), "p_value": float(pv), "effect_size_name": "Hedges' g", "effect_size": round(ef, 4) if ef is not None else None})
    elif sp_stats is not None and len(va) >= 3:
        nt, k = sum(len(a) for a in va), len(va)
        if non_norm or min(len(a) for a in va) < 15:
            st, pv = sp_stats.kruskal(*va)
            ts.update({"test": "Kruskal-Wallis H", "statistic": round(float(st), 6), "df": k - 1, "p_value": float(pv), "effect_size_name": "epsilon^2", "effect_size": round(max(0.0, (float(st) - k + 1.0) / max(1.0, nt - k)), 4)})
        else:
            st, pv = sp_stats.f_oneway(*va); gm = float(np.mean(np.concatenate(va)))
            ssb = sum(len(a) * (float(np.mean(a)) - gm) ** 2 for a in va); sst = float(np.sum((np.concatenate(va) - gm) ** 2))
            ts.update({"test": "One-way ANOVA", "statistic": round(float(st), 6), "df_between": k - 1, "df_within": nt - k, "p_value": float(pv), "effect_size_name": "eta^2", "effect_size": round(ssb / sst if sst > 0 else 0.0, 4)})
    return {"group_col": group_col, "value_col": value_col, "total_plotted": int(len(sub)), "by_group": by_g, "omnibus_test": ts}


def format_p_value(p: Optional[float]) -> str:
    return "p = N/A" if (p is None or math.isnan(p)) else (f"p = {p:.2e}" if p < 1e-4 else f"p = {p:.4f}")


def plot_point_interval_comparison(
    ax: plt.Axes, df: pd.DataFrame, category_col: str, value_col: str, hue_col: Optional[str] = None,
    orientation: str = "auto", xlabel: Optional[str] = None, ylabel: Optional[str] = None, title: Optional[str] = None,
    category_order: Optional[Sequence[Any]] = None, hue_order: Optional[Sequence[Any]] = None,
    show_raw_points: bool = True, seed: int = 42,
) -> Dict[str, Any]:
    cols = [category_col, value_col] + ([hue_col] if hue_col else [])
    sub = df[cols].copy(); sub[value_col] = pd.to_numeric(sub[value_col], errors="coerce"); sub = sub.dropna(subset=cols)
    sub["_cat"] = sub[category_col].astype(str)
    cats = [str(c) for c in category_order] if category_order is not None else sorted(sub["_cat"].unique().tolist())
    fw_mm = ax.figure.get_figwidth() * 25.4
    oi = choose_category_orientation(cats, fw_mm, orientation); horiz = oi["orientation"] == "horizontal"
    max_vw = 15.5 if fw_mm <= 95.0 else 22.0
    sub["_hue"] = sub[hue_col].astype(str) if hue_col else "All"
    hues = ([str(h) for h in hue_order] if hue_order is not None else sorted(sub["_hue"].unique().tolist())) if hue_col else ["All"]
    styles, rng = get_redundant_series_styles(len(hues)), np.random.default_rng(seed)
    offs = np.linspace(-0.20, 0.20, len(hues)) if len(hues) > 1 else np.array([0.0])
    by_cell, handles = {}, []

    for hi, (h, st) in enumerate(zip(hues, styles)):
        hs, pp, pv, pe = {}, [], [], []
        for ci, cat in enumerate(cats):
            vals = sub.loc[(sub["_cat"] == cat) & (sub["_hue"] == h), value_col].to_numpy(dtype=float)
            if len(vals) == 0: continue
            n, mv = int(len(vals)), float(np.mean(vals)); sd = float(np.std(vals, ddof=1)) if n > 1 else 0.0
            tc = float(sp_stats.t.ppf(0.975, df=n - 1)) if (sp_stats is not None and n > 1) else 1.96
            cih = tc * (sd / math.sqrt(n) if n > 1 else 0.0); pos = ci + offs[hi]
            hs[cat] = {"n": n, "mean": round(mv, 6), "sd": round(sd, 6), "ci95_low": round(mv - cih, 6), "ci95_high": round(mv + cih, 6), "median": round(float(np.median(vals)), 6), "min": round(float(np.min(vals)), 6), "max": round(float(np.max(vals)), 6)}
            if show_raw_points:
                jit = rng.uniform(-0.045, 0.045, size=n)
                ax.scatter(vals if horiz else (np.full(n, pos) + jit), (np.full(n, pos) + jit) if horiz else vals, color=st["color"], marker=st["marker"], facecolors=st["markerfacecolor"], edgecolors=st["color"], s=10 if fw_mm <= 95 else 15, alpha=0.35, linewidths=0.55, zorder=2)
            pp.append(pos); pv.append(mv); pe.append(cih)
        if pp:
            eb = ax.errorbar(pv if horiz else pp, pp if horiz else pv, xerr=pe if horiz else None, yerr=None if horiz else pe, fmt=st["marker"], color=st["color"], markerfacecolor=st["markerfacecolor"], markeredgecolor=st["markeredgecolor"], markeredgewidth=st["markeredgewidth"], markersize=4.5 if fw_mm <= 95 else 5.5, elinewidth=1.2, capsize=2.3, linestyle="none", zorder=5)
            for bc in eb[2]: bc.set_linestyle(st["linestyle"])
        by_cell[h] = hs; hn = int((sub["_hue"] == h).sum())
        handles.append(mlines.Line2D([], [], color=st["color"], marker=st["marker"], markerfacecolor=st["markerfacecolor"], markeredgecolor=st["markeredgecolor"], markeredgewidth=st["markeredgewidth"], linestyle=st["linestyle"], linewidth=1.2, markersize=4.5, label=f"{h} (n={hn})" if hue_col else f"Mean ± 95% CI (n={hn})"))

    wrapped = [wrap_bilingual_label(c, max_vw) for c in cats]; ticks = np.arange(len(cats))
    if horiz:
        ax.set_yticks(ticks); ax.set_yticklabels(wrapped); ax.invert_yaxis(); ax.set_xlabel(xlabel or value_col)
        if ylabel: ax.set_ylabel(ylabel)
        ax.grid(axis="x", linestyle="-", alpha=0.7); ax.grid(axis="y", visible=False)
    else:
        ax.set_xticks(ticks); ax.set_xticklabels(wrapped); ax.set_ylabel(ylabel or value_col)
        if xlabel: ax.set_xlabel(xlabel)
        ax.grid(axis="y", linestyle="-", alpha=0.7); ax.grid(axis="x", visible=False)
    _apply_wrapped_title_and_legend(ax, title, handles)
    return {"category_col": category_col, "value_col": value_col, "hue_col": hue_col, "total_plotted": int(len(sub)), "by_category_n": {c: int((sub["_cat"] == c).sum()) for c in cats}, "by_series": by_cell, "orientation_used": oi, "wrapped_labels": wrapped, "redundant_encoding_spec": [s["description"] for s in styles]}


def plot_grouped_distribution(
    ax: plt.Axes, df: pd.DataFrame, group_col: str, value_col: str, ylabel: Optional[str] = None,
    xlabel: Optional[str] = None, title: Optional[str] = None, order: Optional[Sequence[Any]] = None,
    show_mean_ci: bool = True, orientation: str = "auto", hue_col: Optional[str] = None, seed: int = 42,
) -> Dict[str, Any]:
    if hue_col is not None:
        return plot_point_interval_comparison(ax, df, group_col, value_col, hue_col, orientation, xlabel, ylabel, title, order, None, True, seed)
    summary = compute_group_summary(df, group_col, value_col, order)
    groups = list(summary["by_group"].keys()); fw_mm = ax.figure.get_figwidth() * 25.4
    oi = choose_category_orientation(groups, fw_mm, orientation); horiz = oi["orientation"] == "horizontal"
    styles, rng = get_redundant_series_styles(len(groups)), np.random.default_rng(seed)
    sub = df[[group_col, value_col]].dropna().copy(); sub[value_col] = pd.to_numeric(sub[value_col], errors="coerce"); sub = sub.dropna(); sub["_gstr"] = sub[group_col].astype(str)
    pos = np.arange(len(groups)); dlist = [sub.loc[sub["_gstr"] == g, value_col].to_numpy(dtype=float) for g in groups]

    bp = ax.boxplot(dlist, positions=pos, vert=not horiz, widths=0.46, patch_artist=True, showfliers=False, medianprops={"color": "#111111", "linewidth": 1.5}, whiskerprops={"color": "#444444", "linewidth": 0.95}, capprops={"color": "#444444", "linewidth": 0.95}, boxprops={"linewidth": 0.95}, zorder=2)
    for patch, st in zip(bp["boxes"], styles):
        patch.set_facecolor(st["color"]); patch.set_alpha(0.22); patch.set_edgecolor(st["color"])
    for idx, (vals, st) in enumerate(zip(dlist, styles)):
        jit = rng.uniform(-0.14, 0.14, size=len(vals))
        ax.scatter(vals if horiz else (np.full(len(vals), idx) + jit), (np.full(len(vals), idx) + jit) if horiz else vals, color=st["color"], marker=st["marker"], facecolors=st["markerfacecolor"], edgecolors=st["color"] if not st["filled"] else "white", s=18 if len(vals) <= 120 else 10, alpha=0.68 if len(vals) <= 120 else 0.35, linewidths=0.8 if not st["filled"] else 0.35, zorder=3)
        if show_mean_ci:
            gi = summary["by_group"][groups[idx]]; mv = gi["mean"]
            eb = ax.errorbar(mv if horiz else idx, idx if horiz else mv, xerr=(gi["ci95_high"] - mv) if horiz else None, yerr=None if horiz else (gi["ci95_high"] - mv), fmt="D", color="#111111", markerfacecolor="white", markeredgecolor="#111111", markersize=4.5, elinewidth=1.35, capsize=3.0, zorder=5, label="Mean ± 95% CI" if idx == 0 else None)
            for bc in eb[2]: bc.set_linestyle(st["linestyle"])

    ticks = [f"{wrap_bilingual_label(g, 15.5 if fw_mm <= 95 else 22.0)}\n(n={summary['by_group'][g]['n']})" for g in groups]
    if horiz:
        ax.set_yticks(pos); ax.set_yticklabels(ticks); ax.invert_yaxis(); ax.set_xlabel(ylabel or value_col)
        if xlabel: ax.set_ylabel(xlabel)
        ax.grid(axis="x", linestyle="-", alpha=0.7); ax.grid(axis="y", visible=False)
    else:
        ax.set_xticks(pos); ax.set_xticklabels(ticks)
        if xlabel: ax.set_xlabel(xlabel)
        ax.set_ylabel(ylabel or value_col)
        ymin, ymax = ax.get_ylim(); ax.set_ylim(ymin, ymax + 0.16 * max(ymax - ymin, 1e-6))
        ax.grid(axis="y", linestyle="-", alpha=0.7); ax.grid(axis="x", visible=False)
    _apply_wrapped_title_and_legend(ax, title, None)
    ti = summary.get("omnibus_test", {})
    if "test" in ti:
        en = str(ti.get("effect_size_name", "")).replace("epsilon^2", "ε²").replace("eta^2", "η²")
        et = f", {en}={ti['effect_size']:.3f}" if ti.get("effect_size") is not None else ""
        ax.text(0.02, 0.97, f"{ti['test']}: {format_p_value(ti.get('p_value'))}{et}", transform=ax.transAxes, ha="left", va="top", fontsize=max(6.4, plt.rcParams["legend.fontsize"]), bbox={"boxstyle": "round,pad=0.25", "facecolor": "white", "edgecolor": "#CCCCCC", "alpha": 0.92})
    if show_mean_ci:
        ax.legend(loc="upper right" if horiz else "upper left", bbox_to_anchor=(0.99, 0.97) if horiz else (0.01, 0.85), frameon=True)
    summary["orientation_used"] = oi; summary["redundant_encoding_spec"] = [s["description"] for s in styles]
    return summary


def plot_scatter_regression(ax: plt.Axes, df: pd.DataFrame, x_col: str, y_col: str, group_col: Optional[str] = None, xlabel: Optional[str] = None, ylabel: Optional[str] = None, title: Optional[str] = None) -> Dict[str, Any]:
    cols = [x_col, y_col] + ([group_col] if group_col else [])
    sub = df[cols].copy(); sub[x_col] = pd.to_numeric(sub[x_col], errors="coerce"); sub[y_col] = pd.to_numeric(sub[y_col], errors="coerce"); sub = sub.dropna(subset=[x_col, y_col])
    x, y = sub[x_col].to_numpy(dtype=float), sub[y_col].to_numpy(dtype=float); n = int(len(x))
    if group_col and group_col in sub.columns:
        gs = sorted(sub[group_col].dropna().astype(str).unique().tolist())
        for g, st in zip(gs, get_redundant_series_styles(len(gs))):
            m = sub[group_col].astype(str) == g
            ax.scatter(sub.loc[m, x_col], sub.loc[m, y_col], color=st["color"], marker=st["marker"], facecolors=st["markerfacecolor"], edgecolors=st["color"] if not st["filled"] else "white", s=22 if n <= 250 else 13, alpha=0.75 if n <= 250 else 0.45, linewidths=0.9 if not st["filled"] else 0.35, label=f"{g} (n={int(m.sum())})", zorder=3)
    else:
        ax.scatter(x, y, color="#0072B2", marker="o", s=22 if n <= 300 else 12, alpha=0.65 if n <= 300 else 0.40, edgecolors="white", linewidths=0.3, label=f"Observations (n={n})", zorder=3)
    reg: Dict[str, Any] = {"n": n}
    if n >= 3 and np.std(x) > 0 and np.std(y) > 0:
        slp, icp = np.polyfit(x, y, 1); xg = np.linspace(float(np.min(x)), float(np.max(x)), 120); yh = slp * xg + icp
        se = math.sqrt(float(np.sum((y - (slp * x + icp)) ** 2)) / max(1, n - 2)); xm = float(np.mean(x)); sxx = float(np.sum((x - xm) ** 2))
        tc = float(sp_stats.t.ppf(0.975, df=n - 2)) if sp_stats is not None else 1.96
        ci = tc * se * np.sqrt(1.0 / n + ((xg - xm) ** 2) / max(sxx, 1e-12))
        ax.plot(xg, yh, color="#D55E00", linewidth=1.6, linestyle="-", label="OLS fit (±95% CI)", zorder=4)
        ax.fill_between(xg, yh - ci, yh + ci, color="#D55E00", alpha=0.16, zorder=2)
        rv, pp, rhov, ps = (*sp_stats.pearsonr(x, y), *sp_stats.spearmanr(x, y)) if sp_stats is not None else (float(np.corrcoef(x, y)[0, 1]), None, None, None)
        reg.update({"slope": round(float(slp), 6), "intercept": round(float(icp), 6), "pearson_r": round(float(rv), 4), "r_squared": round(float(rv ** 2), 4), "pearson_p": float(pp) if pp is not None else None, "spearman_rho": round(float(rhov), 4) if rhov is not None else None, "spearman_p": float(ps) if ps is not None else None})
        ls = [f"n = {n}, R² = {reg['r_squared']:.3f}", f"Pearson r = {reg['pearson_r']:.3f} ({format_p_value(pp)})"] + ([f"Spearman ρ = {reg['spearman_rho']:.3f}"] if rhov is not None else [])
        ax.text(0.03, 0.97, "\n".join(ls), transform=ax.transAxes, ha="left", va="top", fontsize=max(6.6, plt.rcParams["legend.fontsize"]), bbox={"boxstyle": "round,pad=0.28", "facecolor": "white", "edgecolor": "#CCCCCC", "alpha": 0.92})
    ax.set_xlabel(xlabel or x_col); ax.set_ylabel(ylabel or y_col); _apply_wrapped_title_and_legend(ax, title, None); ax.legend(loc="lower right", frameon=True)
    return reg


def plot_correlation_heatmap(ax: plt.Axes, df: pd.DataFrame, cols: Sequence[str], method: str = "spearman", cmap: str = "PuOr", title: Optional[str] = None, short_labels: Optional[Sequence[str]] = None) -> Dict[str, Any]:
    corr = df[list(cols)].apply(pd.to_numeric, errors="coerce").corr(method=method); mat = corr.to_numpy(dtype=float)
    im = ax.imshow(mat, cmap=cmap, vmin=-1.0, vmax=1.0, aspect="auto")
    lbls = list(short_labels) if short_labels is not None else [str(c) for c in cols]
    ax.set_xticks(np.arange(len(lbls))); ax.set_yticks(np.arange(len(lbls))); ax.set_xticklabels(lbls, rotation=35, ha="right"); ax.set_yticklabels(lbls); ax.grid(False)
    for sp in ax.spines.values(): sp.set_visible(True); sp.set_color("#888888")
    for i in range(len(lbls)):
        for j in range(len(lbls)):
            if not math.isnan(mat[i, j]):
                ax.text(j, i, f"{mat[i, j]:.2f}", ha="center", va="center", color="white" if abs(mat[i, j]) >= 0.58 else "#111111", fontsize=max(6.3, plt.rcParams["xtick.labelsize"] - 0.5))
    ax.figure.colorbar(im, ax=ax, fraction=0.046, pad=0.04).set_label(f"{method.capitalize()} correlation")
    _apply_wrapped_title_and_legend(ax, title, None)
    return {"method": method, "columns": list(cols), "matrix": {str(r): {str(c): round(float(corr.loc[r, c]), 4) for c in corr.columns} for r in corr.index}}


def add_panel_labels(axes: Sequence[plt.Axes], style: str = "lower_paren", x_offset: float = -0.14, y_offset: float = 1.07) -> None:
    for i, ax in enumerate(axes):
        lt = chr(ord("a") + i)
        ax.text(x_offset, y_offset, f"({lt})" if style == "lower_paren" else lt.upper(), transform=ax.transAxes, fontsize=plt.rcParams["axes.titlesize"] + 0.5, fontweight="bold", va="bottom", ha="left")


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for ch in iter(lambda: fh.read(65536), b""): h.update(ch)
    return h.hexdigest()


def save_publication_figure(fig: plt.Figure, out_prefix: str | Path, manifest: Optional[Dict[str, Any]] = None, dpi: int = 300, formats: Sequence[str] = ("png", "pdf", "svg"), pad_inches: float = 0.08, exact_canvas: bool = False) -> Dict[str, Any]:
    prefix = Path(out_prefix); prefix.parent.mkdir(parents=True, exist_ok=True); exports: Dict[str, Any] = {}
    for fmt in formats:
        ext = fmt.lower().lstrip("."); op = prefix.with_suffix(f".{ext}")
        kw: Dict[str, Any] = {"facecolor": "white"}
        if not exact_canvas: kw.update({"bbox_inches": "tight", "pad_inches": pad_inches})
        if ext in {"png", "tiff", "jpg", "jpeg"}: kw["dpi"] = int(dpi)
        fig.savefig(op, **kw)
        ent: Dict[str, Any] = {"path": str(op), "size_bytes": op.stat().st_size, "sha256": _sha256_file(op)}
        if ext == "png":
            try:
                from PIL import Image
                with Image.open(op) as im:
                    w, h = im.size; di = im.info.get("dpi"); dx = float(di[0]) if di else float(dpi); dy = float(di[1]) if (di and len(di) > 1) else dx
                    ent.update({"width_px": w, "height_px": h, "dpi": round(dx, 1), "width_mm": round(w / max(dx, 1.0) * 25.4, 2), "height_mm": round(h / max(dy, 1.0) * 25.4, 2)})
            except Exception: ent["dpi"] = int(dpi)
        exports[ext] = ent
    fm_obj = dict(manifest or {}); fm_obj.setdefault("figure_id", prefix.name); fm_obj["exports"] = exports
    fm_obj["environment"] = {"python": sys.version.split()[0], "matplotlib": matplotlib.__version__, "numpy": np.__version__, "pandas": pd.__version__, "scipy": getattr(sp_stats, "__name__", None) and __import__("scipy").__version__, "font_family": list(plt.rcParams.get("font.sans-serif", []))[:4], "pdf_fonttype": plt.rcParams.get("pdf.fonttype"), "svg_fonttype": plt.rcParams.get("svg.fonttype")}
    mp = Path(f"{prefix}_manifest.json"); mp.write_text(json.dumps(fm_obj, indent=2, ensure_ascii=False), encoding="utf-8"); fm_obj["manifest_path"] = str(mp)
    return fm_obj


def generate_caption_draft(manifest: Dict[str, Any]) -> str:
    parts = [f"{manifest.get('title', 'Scientific data visualization')}."]
    if manifest.get("axes"):
        parts.append("Axes: " + "; ".join(f"panel ({a.get('panel','a')}): {a.get('y_label','Y')} ({a.get('y_unit','unitless')}) vs. {a.get('x_label','X')} ({a.get('x_unit','unitless')}, {a.get('y_scale','linear')} scale)" for a in manifest["axes"]) + ".")
    ss = manifest.get("sample_sizes", {})
    if ss:
        parts.append(f"Sample size: true n = {ss['true_n']} (SUM of denominators across {ss['source_rows_valid']} valid rows; excluded: {ss.get('excluded', 0)})." if (ss.get("true_n") is not None and ss.get("source_rows_valid") is not None) else f"Sample size: n = {ss.get('total_plotted')} plotted out of {ss.get('total_raw')} raw records (excluded/missing: {ss.get('excluded', 0)}).")
    if manifest.get("error_bar_definition") and manifest["error_bar_definition"] != "none":
        parts.append(f"Error bars/bands denote {manifest['error_bar_definition']}.")
    if manifest.get("statistical_note"):
        parts.append(str(manifest["statistical_note"]).rstrip(".") + ".")
    if manifest.get("source_files"):
        parts.append(f"Data source: {', '.join(Path(s).name for s in manifest['source_files'][:3])}; Okabe-Ito palette with redundant filled/hollow markers and linestyles.")
    return " ".join(parts)


def main() -> int:
    ap = argparse.ArgumentParser(description="Publication visualization helper CLI (importable as viz_kit).")
    ap.add_argument("--show-presets", action="store_true"); ap.add_argument("--check-style", type=str, default=None)
    args = ap.parse_args(); rules = load_rules()
    if args.show_presets: print(json.dumps({"presets": list(rules["journal_presets"].keys()), "palettes": list(rules["palettes"].keys())}, indent=2)); return 0
    if args.check_style: print(json.dumps(configure_publication_style(preset=args.check_style, cjk="auto"), indent=2, ensure_ascii=False)); return 0
    ap.print_help(); return 0


if __name__ == "__main__":
    raise SystemExit(main())
