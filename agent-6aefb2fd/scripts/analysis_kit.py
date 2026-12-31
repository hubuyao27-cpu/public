#!/usr/bin/env python3
"""Auditable scientific data-analysis library for Harbor multistep workflows.
API: ProvenanceRecorder, load_table, query_sqlite_ro, clean_table, describe_vars,
compare_groups, compare_paired, correlate_vars, fit_ols, contingency_test,
one_sample_test, run_sensitivity, plot_chart, check_figure_png.
"""
from __future__ import annotations

import csv, datetime, decimal, hashlib, importlib, json, math, platform, re, sqlite3, struct, sys, textwrap, time, warnings as py_warnings
from pathlib import Path
from typing import Any, Callable, Sequence
from urllib.parse import quote

sys.dont_write_bytecode = True

import matplotlib
matplotlib.use("Agg")
import matplotlib.font_manager as fm
import matplotlib.image as mpimg
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

try:
    from scipy import stats  # type: ignore
except ImportError:
    stats = None  # type: ignore

DEFAULT_MISSING_TOKENS = {""} | set("na n/a nan null none missing unknown -999 -9999 9999 99999 . - --".split())
CENSORED_RE = re.compile(r"^(?:<|<=|≤)\s*\d+(?:\.\d+)?$|^nd$|^n\.d\.$|^blq$|^bdl$|^<\s*lod$|^<\s*loq$", re.I)
UMINUS = str.maketrans({"\u2212": "-", "\u2013": "-", "\u2014": "-", "\uff0d": "-"})
THOU_RE = re.compile(r"^[-+]?[1-9]\d{0,2}(?:,\d{3})+(?:\.\d+)?$")
EU_RE = re.compile(r"^[-+]?\d+,\d+$")
UNIT_RE = re.compile(r"^\s*([-+]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][-+]?\d+)?)(\s*)([A-Za-z%°µμΩ/][A-Za-z0-9%°µμΩ/^._-]{0,14})\s*$")
COMPACT_UNITS = set("% °c °f c f k mg ug µg μg ng pg kg g ml ul µl μl dl l mm cm km nm um µm μm m ms us µs ns min hr hrs h s d day days mpa kpa gpa pa bar mbar atm psi torr mol mmol umol µmol ppm ppb wt% vol% hz khz mhz ghz v mv kv ma ua w mw kw j kj mj ev kev mev ohm ω".split())
QC_SFX = ("__censored_raw", "__unit", "__outlier_flag", "__raw_orig_unit", "__imputed_flag")
QC_EXACT = {"__duplicate_flag"}
SQL_WRITE_RE = re.compile(r"\b(?:INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|REPLACE|ATTACH|DETACH|VACUUM|REINDEX|PRAGMA)\b", re.I)
OKABE_ITO = ["#0072B2", "#D55E00", "#009E73", "#CC79A7", "#E69F00", "#56B4E9", "#F0E442", "#333333"]
LATIN_FONTS = ["DejaVu Sans", "Arial", "Liberation Sans"]
CJK_CANDS = ["Noto Sans CJK SC", "Noto Sans CJK JP", "WenQuanYi Micro Hei", "WenQuanYi Zen Hei", "Microsoft YaHei", "SimHei", "PingFang SC", "Source Han Sans SC"]
CJK_RE = re.compile(r"[\u4e00-\u9fff\u3000-\u303f\uff00-\uffef]")
_CJK_CACHE: Optional[list[str]] = None

plt.rcParams.update({"font.sans-serif": LATIN_FONTS + CJK_CANDS, "axes.unicode_minus": False, "figure.dpi": 150, "savefig.dpi": 300, "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True, "grid.alpha": 0.25, "grid.linestyle": "--", "axes.titlesize": 12, "axes.labelsize": 10.5, "xtick.labelsize": 9.5, "ytick.labelsize": 9.5})

def _req_scipy() -> None:
    if stats is None: raise RuntimeError("scipy is required for statistical inference.")

def is_qc_col(c: str) -> bool: return c in QC_EXACT or c.endswith(QC_SFX)

def _is_na(v: Any) -> bool:
    if v is None: return True
    if isinstance(v, (list, dict, tuple, set, np.ndarray)): return False
    try: r = pd.isna(v); return bool(r) if isinstance(r, (bool, np.bool_)) else False
    except Exception: return False

def _to_str(v: Any) -> str:
    return "" if _is_na(v) else (json.dumps(sanitize_json(v), ensure_ascii=False) if isinstance(v, (list, dict)) else str(v).strip())

def sanitize_json(o: Any) -> Any:
    if isinstance(o, dict): return {str(k): sanitize_json(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)): return [sanitize_json(v) for v in o]
    if isinstance(o, np.ndarray): return [sanitize_json(v) for v in o.tolist()]
    if o is pd.NA or o is pd.NaT: return None
    if isinstance(o, (pd.Timestamp, datetime.datetime, datetime.date)): return o.isoformat()
    if isinstance(o, (decimal.Decimal, np.floating, float)):
        f = float(o); return f if math.isfinite(f) else None
    if isinstance(o, np.integer): return int(o)
    if isinstance(o, np.bool_): return bool(o)
    if isinstance(o, (bytes, bytearray, memoryview)): return f"<BLOB:{len(o)} bytes>"
    return o

def save_json(o: Any, path: str | Path) -> Path:
    p = Path(path); p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(sanitize_json(o), ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    return p

def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for ch in iter(lambda: f.read(65536), b""): h.update(ch)
    return h.hexdigest()

def _cfloat(v: Any) -> float | None:
    if v is None: return None
    try: f = float(v); return f if math.isfinite(f) else None
    except Exception: return None

def _ropt(v: Any, d: int = 6) -> float | None:
    f = _cfloat(v); return None if f is None else round(f, d)

def _t_ci(est: float, se: float, df: float) -> list[float | None]:
    tc = float(stats.t.ppf(0.975, df=max(df, 1.0))) if stats is not None else 1.959964
    return [_ropt(est - tc * se), _ropt(est + tc * se)]

def _fin_arr(s: pd.Series) -> np.ndarray:
    a = pd.to_numeric(s, errors="coerce").dropna().to_numpy(dtype=float)
    return a[np.isfinite(a)]

def _clean_num_df(df: pd.DataFrame, num_cols: Sequence[str], req_cols: Sequence[str] = (), keep_cols: Sequence[str] = ()) -> pd.DataFrame:
    cols = list(dict.fromkeys(list(req_cols) + list(num_cols) + list(keep_cols)))
    sub = df[cols].copy()
    for c in num_cols: sub[c] = pd.to_numeric(sub[c], errors="coerce")
    sub = sub.dropna(subset=list(dict.fromkeys(list(req_cols) + list(num_cols))))
    if sub.empty: return sub
    mask = np.ones(len(sub), dtype=bool)
    for c in num_cols: mask &= np.isfinite(sub[c].to_numpy(dtype=float))
    return sub.loc[mask].reset_index(drop=True)

def _fin_res(res: dict[str, Any], rec: ProvenanceRecorder | None, owner: str) -> dict[str, Any]:
    out = sanitize_json(res)
    if rec: rec.record_analysis(owner, out)
    return out

def deduplicate_columns(df: pd.DataFrame, warns: Optional[list[str]] = None, ctx: str = "") -> pd.DataFrame:
    if not df.columns.duplicated().any(): return df
    seen: dict[str, int] = {}; ncols, dups = [], []
    for c in df.columns:
        nm = str(c); cnt = seen.get(nm, 0) + 1; seen[nm] = cnt
        if cnt == 1: ncols.append(nm)
        else:
            nn = f"{nm}__dup{cnt}"
            while nn in seen: cnt += 1; nn = f"{nm}__dup{cnt}"
            seen[nn] = 1; ncols.append(nn); dups.append(f"{nm}->{nn}")
    out = df.copy(); out.columns = ncols
    if warns is not None: warns.append(f"Deduplicated colliding columns ({ctx}): {dups[:10]}")
    return out

def detect_numeric_columns(df: pd.DataFrame) -> list[str]:
    cols = []
    for c in df.columns:
        cs = str(c)
        if is_qc_col(cs) or pd.api.types.is_bool_dtype(df[c]): continue
        if pd.api.types.is_numeric_dtype(df[c]): cols.append(cs); continue
        s = df[c].dropna(); s = s[s.astype(str).str.strip() != ""]
        if len(s) and len(_fin_arr(s)) >= max(1, int(0.5 * len(s))): cols.append(cs)
    return cols

class ProvenanceRecorder:
    """Unified audit & facts ledger (saves strict RFC 8259 /app/work/analysis_facts.json)."""

    def __init__(self, seed: int = 42) -> None:
        self.seed = int(seed)
        pkgs = {}
        for n in ("numpy", "pandas", "scipy", "matplotlib", "statsmodels", "sklearn"):
            try: pkgs[n] = getattr(importlib.import_module(n), "__version__", "installed")
            except Exception: pkgs[n] = None
        self.environment = {"python": platform.python_version(), "sqlite3": sqlite3.sqlite_version, "packages": pkgs}
        self.sources: list[dict[str, Any]] = []
        self.sql_queries: list[dict[str, Any]] = []
        self.cleaning_audits: dict[str, Any] = {}
        self.analyses: dict[str, Any] = {}
        self.sensitivity: dict[str, Any] = {}
        self.figures: list[dict[str, Any]] = []
        self.limitations: list[str] = []
        self.facts: dict[str, dict[str, Any]] = {}
        self._owners: dict[str, str] = {}

    def record_source(self, m: dict[str, Any]) -> None: self.sources.append(sanitize_json(m))
    def record_sql(self, m: dict[str, Any]) -> None: self.sql_queries.append(sanitize_json(m))
    def record_cleaning(self, name: str, a: dict[str, Any]) -> None: self.cleaning_audits[name] = sanitize_json(a)
    def record_analysis(self, name: str, r: dict[str, Any]) -> None: self.analyses[name] = sanitize_json(r)
    def record_sensitivity(self, name: str, r: dict[str, Any]) -> None: self.sensitivity[name] = sanitize_json(r)
    def record_figure(self, a: dict[str, Any]) -> None: self.figures.append(sanitize_json(a))
    def add_limitation(self, msg: str) -> None:
        if msg and msg not in self.limitations: self.limitations.append(msg)

    def record_fact(self, key: str, val: Any, unit: str = "", owner: str | None = None) -> None:
        cv = sanitize_json(val)
        if cv is None: return
        ent = {"value": cv, "unit": unit}
        if key not in self.facts and key not in self._owners:
            self.facts[key] = ent
            if owner: self._owners[key] = owner
        else:
            if key in self.facts and key in self._owners: self.facts[f"{self._owners[key]}.{key}"] = self.facts.pop(key)
            self.facts[f"{owner or f'f{len(self.facts)}'}.{key}"] = ent

    def to_dict(self) -> dict[str, Any]:
        return sanitize_json({"status": "ok", "random_seed": self.seed, "environment": self.environment, "sources": self.sources, "sql_queries": self.sql_queries, "cleaning_audits": self.cleaning_audits, "analyses": self.analyses, "sensitivity": self.sensitivity, "figures": self.figures, "limitations": self.limitations, "facts": self.facts})

    def save_facts(self, path: str | Path = "/app/work/analysis_facts.json") -> Path:
        return save_json(self.to_dict(), path)

# --- Data Loading & Read-Only SQLite ---

def _decode(raw: bytes) -> tuple[str, str]:
    for enc in ("utf-8-sig", "utf-8", "gb18030", "cp1252", "latin1"):
        try: return enc, raw.decode(enc)
        except UnicodeDecodeError: pass
    return "latin1", raw.decode("latin1", errors="replace")

def _strip_sql(sql: str) -> str:
    out, i, n = [], 0, len(sql)
    while i < n:
        ch = sql[i]
        if ch == "-" and i + 1 < n and sql[i + 1] == "-":
            i += 2
            while i < n and sql[i] != "\n": i += 1
            out.append(" ")
        elif ch == "/" and i + 1 < n and sql[i + 1] == "*":
            i += 2
            while i + 1 < n and not (sql[i] == "*" and sql[i + 1] == "/"): i += 1
            i += 2; out.append(" ")
        elif ch in ("'", '"'):
            q = ch; i += 1
            while i < n:
                if sql[i] == q:
                    if i + 1 < n and sql[i + 1] == q: i += 2; continue
                    i += 1; break
                i += 1
            out.append(" '' ")
        else: out.append(ch); i += 1
    return "".join(out).strip()

def validate_readonly_sql(sql: str) -> None:
    body = _strip_sql(sql).rstrip(";").strip()
    if ";" in body: raise ValueError("Rejected multi-statement SQL; single read-only SELECT/WITH only.")
    up = body.lstrip("(").upper()
    if not (up.startswith("SELECT") or up.startswith("WITH")): raise ValueError("Only read-only SELECT/WITH SQL permitted.")
    if SQL_WRITE_RE.search(body): raise ValueError("Rejected SQL containing write/DDL/PRAGMA keyword.")

def load_table(path: str | Path, *, sheet: str | int | None = None, delimiter: str | None = None, preserve_strings: bool = True, rec: ProvenanceRecorder | None = None) -> pd.DataFrame:
    p = Path(path); suf = p.suffix.lower(); meta: dict[str, Any] = {"source_path": str(p), "raw_sha256": sha256_file(p)}
    if p.stat().st_size == 0: df = pd.DataFrame(); meta["status"] = "empty_file"
    elif suf in (".xlsx", ".xls"):
        df = pd.read_excel(p, sheet_name=0 if sheet is None else sheet, dtype=str if preserve_strings else None, keep_default_na=False, na_values=[""])
        meta["excel_sheet"] = 0 if sheet is None else sheet
    elif suf in (".jsonl", ".ndjson"):
        enc, txt = _decode(p.read_bytes()); df = pd.DataFrame([json.loads(ln) for ln in txt.splitlines() if ln.strip()]); meta["encoding"] = enc
    elif suf == ".json":
        enc, txt = _decode(p.read_bytes()); parsed = json.loads(txt)
        if isinstance(parsed, list): df = pd.DataFrame(parsed)
        elif isinstance(parsed, dict):
            uw = next((parsed[k] for k in ("data", "records", "rows", "items", "results") if isinstance(parsed.get(k), list) and (not parsed[k] or isinstance(parsed[k][0], dict))), None)
            df = pd.DataFrame(uw) if uw is not None else (pd.DataFrame(parsed) if (parsed and all(isinstance(v, list) for v in parsed.values())) else pd.DataFrame([parsed]))
        else: raise ValueError(f"Unsupported JSON root type: {type(parsed).__name__}")
        meta["encoding"] = enc
    else:
        enc, txt = _decode(p.read_bytes())
        if delimiter: sep = delimiter
        elif suf == ".tsv": sep = "\t"
        else:
            ls = [ln for ln in txt[:131072].splitlines() if ln.strip()][:20]; sep = ","
            if ls:
                try: sep = csv.Sniffer().sniff("\n".join(ls), delimiters=",\t;|").delimiter
                except Exception:
                    cnt = {d: ls[0].count(d) for d in (",", "\t", ";", "|")}
                    b = max(cnt, key=cnt.get); sep = b if cnt[b] > 0 else ","
        try: df = pd.read_csv(p, sep=sep, encoding=enc, dtype=str if preserve_strings else None, keep_default_na=False, na_values=[""])
        except pd.errors.EmptyDataError: df = pd.DataFrame()
        meta.update({"encoding": enc, "delimiter": sep})
    if not df.empty: df = deduplicate_columns(df.rename(columns=lambda c: str(c).strip()))
    meta["shape"] = [len(df), len(df.columns)]
    if rec: rec.record_source(meta)
    return df

def query_sqlite_ro(db_path: str | Path, sql: str, *, params: Any | None = None, export_csv: str | Path | None = None, rec: ProvenanceRecorder | None = None) -> pd.DataFrame:
    p = Path(db_path)
    if p.stat().st_size == 0: raise ValueError("SQLite file is 0 bytes.")
    validate_readonly_sql(sql)
    ep = quote(p.resolve().as_posix(), safe="/:"); t0, conn, rmode, last_exc = time.time(), None, "ro", None
    for uri, ml in ((f"file:{ep}?mode=ro", "ro"), (f"file:{ep}?mode=ro&immutable=1", "ro_immutable_fallback")):
        cand = None
        try:
            cand = sqlite3.connect(uri, uri=True); cand.execute("PRAGMA query_only = ON")
            df = pd.read_sql_query(sql, cand, params=params); conn, rmode = cand, ml; break
        except Exception as exc:
            last_exc = exc
            if cand:
                try: cand.close()
                except Exception: pass
    if conn is None: raise ValueError(f"SQLite read-only query failed: {last_exc}")
    conn.close(); df = deduplicate_columns(df)
    meta: dict[str, Any] = {"db_path": str(p), "db_sha256": sha256_file(p), "sql": sql, "read_mode": rmode, "elapsed_sec": round(time.time() - t0, 4), "row_count": len(df), "col_count": len(df.columns), "columns": [str(c) for c in df.columns], "result_sha256": hashlib.sha256(df.to_csv(index=False).encode("utf-8")).hexdigest()}
    if export_csv:
        epc = Path(export_csv); epc.parent.mkdir(parents=True, exist_ok=True); df.to_csv(epc, index=False, encoding="utf-8"); meta["exported_csv"] = str(epc)
    if rec: rec.record_sql(meta)
    return df

# --- Auditable Reversible Cleaning ---

def _norm_nums(s: pd.Series) -> tuple[pd.Series, dict[str, int]]:
    st = {"unicode_minus": 0, "thousands_sep": 0, "eu_comma_decimal": 0}; nn = s.dropna()
    if len(nn) == 0: return s, st
    strs = [_to_str(v) for v in nn]
    has_dot = any(re.match(r"^[-+]?\d+(?:,\d{3})*\.\d+$", v.translate(UMINUS)) for v in strs)
    eu = (not has_dot) and any(EU_RE.match(v.translate(UMINUS)) and not THOU_RE.match(v.translate(UMINUS)) for v in strs)
    out = []
    for raw in s:
        if _is_na(raw): out.append(np.nan); continue
        v = _to_str(raw); vm = v.translate(UMINUS)
        if vm != v: st["unicode_minus"] += 1; v = vm
        if eu and EU_RE.match(v): v = v.replace(",", "."); st["eu_comma_decimal"] += 1
        elif THOU_RE.match(v): v = v.replace(",", ""); st["thousands_sep"] += 1
        out.append(v)
    return pd.Series(out, index=s.index), st

def _try_num(s: pd.Series) -> tuple[pd.Series, int, int, dict[str, int]]:
    nn = s.dropna()
    if len(nn) == 0: return pd.to_numeric(s, errors="coerce"), 0, 0, {"unicode_minus": 0, "thousands_sep": 0, "eu_comma_decimal": 0}
    ns, st = _norm_nums(s); num = pd.to_numeric(ns, errors="coerce")
    im = num.notna() & (~np.isfinite(num.to_numpy(dtype=float, na_value=np.nan)))
    if im.any(): num = num.mask(im, np.nan)
    nok = int(num.notna().sum()); return num, nok, len(nn) - nok, st

def _is_unit_match(m: re.Match | None) -> bool:
    return bool(m and (len(m.group(2)) > 0 or "/" in m.group(3) or "°" in m.group(3) or "%" in m.group(3) or m.group(3).strip().lower() in COMPACT_UNITS))

def _detect_units(s: pd.Series) -> Optional[dict[str, Any]]:
    nn = s.dropna()
    if len(nn) == 0: return None
    ns, _ = _norm_nums(s); nums, units, ucnt = [], [], {}; nu = np_n = no = 0
    for val in ns:
        if pd.isna(val): nums.append(np.nan); units.append(""); continue
        sv = str(val).strip(); m = UNIT_RE.match(sv)
        if _is_unit_match(m):
            fv = float(m.group(1))
            if math.isfinite(fv): u = m.group(3).strip(); nums.append(fv); units.append(u); ucnt[u] = ucnt.get(u, 0) + 1; nu += 1; continue
        try:
            fv = float(sv)
            if math.isfinite(fv): nums.append(fv); units.append(""); np_n += 1; continue
        except ValueError: pass
        nums.append(np.nan); units.append(""); no += 1
    if nu == 0 or (nu + np_n) < max(1, int(0.6 * len(nn))): return None
    du = list(ucnt.keys())
    return {"n_with_unit": nu, "n_plain": np_n, "n_unparsed": no, "unit_counts": ucnt, "distinct": du, "mixed": len(du) > 1 or (len(du) == 1 and np_n > 0), "nums": pd.Series(nums, index=s.index, dtype=float), "units": pd.Series(units, index=s.index, dtype=object)}

def _calc_out(s: pd.Series, method: str, k: float) -> tuple[pd.Series, dict[str, Any]]:
    v = s.dropna()
    if len(v) < 4: return pd.Series(False, index=s.index), {"method": method, "k": k, "status": "insufficient_n"}
    if method == "mad":
        med = float(np.median(v)); mad = float(np.median(np.abs(v - med)))
        if mad == 0.0: return pd.Series(False, index=s.index), {"method": "mad", "k": k, "median": med, "mad": 0.0, "status": "zero_mad"}
        hw = k * mad / 0.6745; return ((0.6745 * (s - med) / mad).abs() > k).fillna(False), {"method": "mad", "k": k, "median": med, "mad": mad, "lower": med - hw, "upper": med + hw}
    q1, q3 = float(np.percentile(v, 25)), float(np.percentile(v, 75)); iqr = q3 - q1
    if iqr == 0.0: return pd.Series(False, index=s.index), {"method": "iqr", "k": k, "q1": q1, "q3": q3, "iqr": 0.0, "status": "zero_iqr"}
    lo, hi = q1 - k * iqr, q3 + k * iqr
    return ((s < lo) | (s > hi)).fillna(False), {"method": "iqr", "k": k, "q1": q1, "q3": q3, "iqr": iqr, "lower": lo, "upper": hi}

def clean_table(
    df: pd.DataFrame, *, column_rename: Optional[dict[str, str]] = None, group_cols: Optional[Sequence[str]] = None,
    id_cols: Optional[Sequence[str]] = None, preserve_tokens_cols: Optional[Sequence[str]] = None,
    blank_group_missing_tokens: bool = False, blank_none_in_text_cols: bool = False,
    missing_tokens: Optional[Sequence[str]] = None, type_casts: Optional[dict[str, str]] = None,
    unit_conversions: Optional[list[dict[str, Any]]] = None, missing_strategy: Union[str, dict[str, str]] = "flag_only",
    dedup_keys: Optional[Sequence[str]] = None, dedup_keep: str = "flag_only", dedup_normalize_text: bool = True,
    outlier_method: str = "iqr", outlier_k: float | None = None, outlier_action: str = "flag",
    outlier_bounds: Optional[dict[str, tuple[float | None, float | None]]] = None, outlier_cols: Optional[Sequence[str]] = None,
    name: str = "main", out_csv: str | Path | None = None, out_no_outliers_csv: str | Path | None = None,
    rec: ProvenanceRecorder | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, Any]]:
    """Non-destructive auditable cleaning returning (cleaned_df, no_outliers_df, audit_dict)."""
    rshape = [len(df), len(df.columns)]
    if df.empty:
        ea = {"status": "empty_input", "raw_shape": rshape, "cleaned_shape": rshape, "warnings": ["Input has 0 rows."]}
        if rec: rec.record_cleaning(name, ea)
        return df.copy(), df.copy(), ea

    warns: list[str] = []
    out = deduplicate_columns(df.copy().rename(columns=lambda c: str(c).strip()), warns, "raw")
    raw_cols = list(out.columns); rmap = column_rename or {}; ren = {k: v for k, v in rmap.items() if k in out.columns}
    if ren: out = deduplicate_columns(out.rename(columns=ren), warns, "post_rename")
    if (mren := [k for k in rmap if k not in raw_cols]): warns.append(f"Missing rename keys: {mren}")

    mc = lambda seq: list(dict.fromkeys(ren.get(str(c).strip(), str(c).strip()) for c in (seq or []) if str(c).strip()))
    gc, ic, pc, dkl = set(mc(group_cols)), set(mc(id_cols)), set(mc(preserve_tokens_cols)), mc(dedup_keys)
    prot = ic | pc | set(dkl) | (set() if blank_group_missing_tokens else gc)
    nocoerce = ic | gc | pc | set(dkl)
    mtoks = DEFAULT_MISSING_TOKENS | {str(x).strip().lower() for x in (missing_tokens or [])}
    qc = [c for c in out.columns if is_qc_col(c)]; msumm: dict[str, Any] = {}

    for col in list(out.columns):
        if col in qc: continue
        sr = out[col]; ss = sr.apply(_to_str); nrnull = sum(_is_na(x) for x in sr)
        shits, cidx, cvals, ptoks, cout = {}, [], {}, {}, []; is_p = col in prot
        has_num = False
        if not is_p:
            for v in ss:
                if not v or v.lower() in mtoks or CENSORED_RE.match(v): continue
                vn = v.translate(UMINUS)
                vn = vn.replace(",", "") if THOU_RE.match(vn) else (vn.replace(",", ".") if EU_RE.match(vn) else vn)
                try:
                    if math.isfinite(float(vn)): has_num = True; break
                except ValueError:
                    if _is_unit_match(UNIT_RE.match(vn)):
                        has_num = True; break
        for i, val in enumerate(ss):
            low = val.lower()
            if _is_na(sr.iloc[i]): cout.append(np.nan)
            elif val == "": shits["<EMPTY>"] = shits.get("<EMPTY>", 0) + 1; cout.append(np.nan)
            elif is_p:
                if low in mtoks or CENSORED_RE.match(val): ptoks[val] = ptoks.get(val, 0) + 1
                cout.append(val)
            elif (not has_num) and (not blank_none_in_text_cols) and low == "none":
                ptoks[val] = ptoks.get(val, 0) + 1; cout.append(val)
            elif low in mtoks: shits[val] = shits.get(val, 0) + 1; cout.append(np.nan)
            elif CENSORED_RE.match(val): cidx.append(i); cvals[val] = cvals.get(val, 0) + 1; cout.append(np.nan)
            else: cout.append(val)
        out[col] = cout
        if cidx:
            fc = f"{col}__censored_raw"; cs = set(cidx)
            out[fc] = [ss.iloc[i] if i in cs else "" for i in range(len(out))]
            if fc not in qc: qc.append(fc)
        msumm[col] = {"n_raw_null": int(nrnull), "sentinel_converted_to_na": shits, "n_censored_below_lod": len(cidx), "censored_tokens": cvals, "total_na_after_classification": int(out[col].isna().sum()), "missing_rate": round(float(out[col].isna().mean()), 6), **({"preserved_literal_tokens": ptoks} if ptoks else {})}

    tcasts, tissues, fnorms, dunits, munits, num_cols = type_casts or {}, {}, {}, {}, {}, []
    for col in list(out.columns):
        if col in qc: continue
        tt = tcasts.get(col)
        if tt in ("float", "int", "numeric"):
            num, _, nf, nst = _try_num(out[col])
            if any(nst.values()): fnorms[col] = nst
            if nf > 0: tissues[col] = {"target": tt, "n_coercion_failed": nf, "sample_bad_values": out.loc[out[col].notna() & num.isna(), col].astype(str).head(10).tolist()}
            out[col] = num.round().astype("Int64") if tt == "int" else num; num_cols.append(col)
        elif tt == "datetime":
            dt = pd.to_datetime(out[col], errors="coerce"); nf = int((out[col].notna() & dt.isna()).sum())
            if nf > 0: tissues[col] = {"target": "datetime", "n_coercion_failed": nf}
            out[col] = dt.dt.strftime("%Y-%m-%dT%H:%M:%S")
        elif tt == "str": out[col] = out[col].astype("string")
        elif col in nocoerce: continue
        else:
            num, nok, nf, nst = _try_num(out[col])
            if nok > 0 and nf == 0:
                out[col] = num; num_cols.append(col)
                if any(nst.values()): fnorms[col] = nst
            elif (ui := _detect_units(out[col])):
                uc = f"{col}__unit"; out[uc] = ui["units"]; qc.append(uc)
                if ui["mixed"]:
                    munits[col] = {"unit_counts": ui["unit_counts"], "n_plain_numeric_without_unit": ui["n_plain"], "unit_column": uc, "action": "preserved_raw_and_extracted_unit_column"}
                    warns.append(f"MIXED_UNITS_DETECTED in '{col}': {ui['unit_counts']}; extracted '{uc}' without mixing.")
                else:
                    su = ui["distinct"][0]
                    if ui["n_unparsed"] > 0: tissues[col] = {"target": f"single_unit({su})", "n_coercion_failed": ui["n_unparsed"]}
                    out[col] = ui["nums"]; num_cols.append(col); dunits[col] = {"unit": su, "n_parsed": ui["n_with_unit"], "unit_column": uc}
            elif nok > 0 and nf > 0: tissues[col] = {"target": "auto_kept_as_text", "n_numeric_like": nok, "n_non_numeric": nf}
    for col in num_cols: msumm[col]["n_true_zero"] = int((out[col] == 0).sum())

    uconvs = []
    for cv in (unit_conversions or []):
        col = ren.get(cv.get("column"), cv.get("column"))
        if col not in out.columns: warns.append(f"Unit conversion skipped; '{col}' missing."); continue
        fac, off, nc = float(cv.get("factor", 1.0)), float(cv.get("offset", 0.0)), cv.get("new_column") or col
        sn, _, _, _ = _try_num(out[col])
        if nc == col:
            bk = f"{col}__raw_orig_unit"; out[bk] = out[col]
            if bk not in qc: qc.append(bk)
        out[nc] = sn * fac + off
        if nc not in num_cols: num_cols.append(nc)
        uconvs.append({"source_column": col, "target_column": nc, "from_unit": cv.get("from_unit", ""), "to_unit": cv.get("to_unit", ""), "formula": f"x*{fac}+{off}", "n_converted": int(out[nc].notna().sum())})

    def _imp(cn: str, st: str) -> Optional[dict[str, Any]]:
        nna = int(out[cn].isna().sum())
        if nna <= 0: return None
        fr = out[cn].median() if st == "impute_median" else out[cn].mean()
        if pd.isna(fr): warns.append(f"Skipped {st} for all-NA '{cn}'."); return None
        fv = float(fr); icf = f"{cn}__imputed_flag"; out[icf] = out[cn].isna()
        if icf not in qc: qc.append(icf)
        casted = str(out[cn].dtype) == "Int64" and not fv.is_integer()
        out[cn] = out[cn].astype("float64").fillna(fv) if casted else (out[cn].fillna(int(round(fv))) if str(out[cn].dtype) == "Int64" else out[cn].fillna(fv))
        return {"column": cn, "strategy": st, "fill_value": fv, "n_imputed": nna, **({"cast_from_int64_to_float64": True} if casted else {})}

    macts = []
    if isinstance(missing_strategy, str):
        if missing_strategy == "drop_rows":
            bn = len(out); out = out.dropna(subset=[c for c in out.columns if c not in set(qc)]).reset_index(drop=True)
            macts.append({"scope": "all", "strategy": "drop_rows", "rows_dropped": bn - len(out)})
        elif missing_strategy in ("impute_median", "impute_mean"): macts.extend(r for c in num_cols if (r := _imp(c, missing_strategy)))
        else: macts.append({"scope": "all", "strategy": "flag_only"})
    elif isinstance(missing_strategy, dict):
        for rcol, st in missing_strategy.items():
            c = ren.get(rcol, rcol)
            if c not in out.columns: continue
            if st == "drop_rows" and int(out[c].isna().sum()) > 0:
                bn = len(out); out = out.dropna(subset=[c]).reset_index(drop=True); macts.append({"column": c, "strategy": "drop_rows", "rows_dropped": bn - len(out)})
            elif st in ("impute_median", "impute_mean") and c in num_cols and (r := _imp(c, st)): macts.append(r)

    vk = [k for k in dkl if k in out.columns]
    if dkl and len(vk) != len(dkl): warns.append(f"Missing dedup_keys: {sorted(set(dkl) - set(vk))}")
    nq = [c for c in out.columns if c not in set(qc)]; kf, ff = out[vk if vk else nq].copy(), out[nq].copy()
    if dedup_normalize_text:
        for fr in (kf, ff):
            for c in fr.columns:
                if not pd.api.types.is_numeric_dtype(fr[c]): fr[c] = fr[c].fillna("").astype(str).str.strip().str.lower().str.replace(r"\s+", " ", regex=True)
    karg = "last" if dedup_keep == "last" else "first"
    dm, em = kf.duplicated(keep=karg), ff.duplicated(keep=karg)
    nd, ne, nc = int(dm.sum()), int(em.sum()), int((dm & (~em)).sum()) if vk else 0
    if nc > 0: warns.append(f"Detected {nc} conflicting duplicate key row(s) on {vk}.")
    didx = out.index[dm].tolist()
    if nd > 0 and dedup_keep in ("first", "last"): out = out.loc[~dm].reset_index(drop=True); dact = f"dropped_{dedup_keep}_kept"
    else:
        if nd > 0:
            out["__duplicate_flag"] = dm
            if "__duplicate_flag" not in qc: qc.append("__duplicate_flag")
        dact = "flagged_only" if nd > 0 else "no_duplicates_found"
    dsumm = {"keys_used": vk if vk else "all_data_columns", "n_duplicate_rows_detected": nd, "n_exact_duplicates": ne, "n_conflicting_id_duplicates": nc, "duplicate_row_indices_sample": didx[:20], "action": dact}

    kv = float(outlier_k if outlier_k is not None else (1.5 if outlier_method == "iqr" else 3.5)); eb = outlier_bounds or {}
    tocols = list(outlier_cols) if outlier_cols is not None else [c for c in num_cols if not c.endswith("__raw_orig_unit") and c not in munits]
    osumm, any_out = {}, pd.Series(False, index=out.index)
    for col in tocols:
        if col not in out.columns or not pd.api.types.is_numeric_dtype(out[col]): continue
        s = out[col].astype(float)
        if col in eb:
            lo, hi = eb[col]; m = pd.Series(False, index=out.index)
            if lo is not None: m |= s < float(lo)
            if hi is not None: m |= s > float(hi)
            om = {"method": "physical_bounds", "lower": lo, "upper": hi}
        else: m, om = _calc_out(s, outlier_method, kv)
        no = int(m.sum())
        if no > 0:
            any_out |= m
            if outlier_action == "winsorize" and "lower" in om and "upper" in om: out[f"{col}__outlier_flag"] = m; out[col] = s.clip(lower=om["lower"], upper=om["upper"])
            elif outlier_action != "drop": out[f"{col}__outlier_flag"] = m
        osumm[col] = {**om, "n_outliers": no, "action": outlier_action if no > 0 else "none", "sample_indices": out.index[m].tolist()[:15], "sample_values": [float(x) for x in s.loc[m].head(10).tolist()]}

    no_out_df = out.loc[~any_out].reset_index(drop=True)
    if outlier_action == "drop" and int(any_out.sum()) > 0: out = no_out_df.copy()

    def _wcsv(d: pd.DataFrame, p_opt: str | Path | None) -> str | None:
        if not p_opt: return None
        pp = Path(p_opt); pp.parent.mkdir(parents=True, exist_ok=True); d.to_csv(pp, index=False, encoding="utf-8"); return sha256_file(pp)

    audit = sanitize_json({"status": "ok", "name": name, "raw_shape": rshape, "cleaned_shape": [len(out), len(out.columns)], "no_outliers_shape": [len(no_out_df), len(no_out_df.columns)], "rows_removed_total": rshape[0] - len(out), "n_rows_flagged_outliers": int(any_out.sum()), "cleaned_sha256": _wcsv(out, out_csv), "no_outliers_sha256": _wcsv(no_out_df, out_no_outliers_csv), "renames_applied": ren, "missing_summary": msumm, "missing_actions": macts, "numeric_format_normalizations": fnorms, "detected_units": dunits, "mixed_unit_columns": munits, "protected_label_columns": sorted(prot), "type_cast_issues": tissues, "unit_conversions_applied": uconvs, "duplicate_summary": dsumm, "outlier_summary": osumm, "warnings": warns})
    if rec:
        rec.record_cleaning(name, audit)
        rec.record_fact(f"clean.{name}.n_rows_raw", rshape[0], "count", owner=f"clean_{name}")
        rec.record_fact(f"clean.{name}.n_rows_cleaned", len(out), "count", owner=f"clean_{name}")
        rec.record_fact(f"clean.{name}.n_rows_no_outliers", len(no_out_df), "count", owner=f"clean_{name}")
    return out, no_out_df, audit

# --- Assumption-Driven Statistical Engine ---

def holm_bonferroni(pvals: Sequence[float]) -> list[float]:
    m = len(pvals); adj, rmax = [0.0] * m, 0.0
    for rk, (oi, p) in enumerate(sorted(enumerate(pvals), key=lambda x: x[1])):
        rmax = max(rmax, min(1.0, p * (m - rk))); adj[oi] = rmax
    return adj

def bh_fdr(pvals: Sequence[float]) -> list[float]:
    m = len(pvals); adj, rmin = [0.0] * m, 1.0
    for ri, (oi, p) in enumerate(sorted(enumerate(pvals), key=lambda x: x[1], reverse=True)):
        rmin = min(rmin, min(1.0, p * m / (m - ri))); adj[oi] = rmin
    return adj

def _boot_ci(a: np.ndarray, fn: Callable, n_boot: int = 1000, seed: int = 42) -> list[float | None]:
    if len(a) < 2: return [None, None]
    s = fn(a[np.random.default_rng(seed).integers(0, len(a), (n_boot, len(a)))], axis=1)
    return [_ropt(np.percentile(s, 2.5)), _ropt(np.percentile(s, 97.5))]

def _boot_diff_ci(a: np.ndarray, b: np.ndarray, fn: Callable, n_boot: int = 1000, seed: int = 42) -> list[float | None]:
    if len(a) < 2 or len(b) < 2: return [None, None]
    rng = np.random.default_rng(seed)
    d = fn(a[rng.integers(0, len(a), (n_boot, len(a)))], axis=1) - fn(b[rng.integers(0, len(b), (n_boot, len(b)))], axis=1)
    return [_ropt(np.percentile(d, 2.5)), _ropt(np.percentile(d, 97.5))]

def _norm_test(a: np.ndarray) -> dict[str, Any]:
    _req_scipy(); n = len(a)
    if n < 3: return {"test": "none", "n": n, "normal": None, "reason": "n < 3"}
    if float(np.std(a, ddof=1)) == 0.0: return {"test": "none", "n": n, "normal": False, "reason": "zero variance"}
    sk, ku = _ropt(stats.skew(a, bias=False)), (_ropt(stats.kurtosis(a, bias=False)) if n >= 4 else None)
    if n <= 5000:
        st, p = stats.shapiro(a)
        return {"test": "shapiro_wilk", "n": n, "statistic": _ropt(st), "p_value": _ropt(p), "normal": bool(p >= 0.05), "skewness": sk, "excess_kurtosis": ku, **({"large_n_caveat": "Shapiro-Wilk sensitive at n > 300; check skew/kurt & sensitivity."} if n > 300 else {})}
    st, p = stats.normaltest(a)
    return {"test": "dagostino_pearson", "n": n, "statistic": _ropt(st), "p_value": _ropt(p), "normal": bool(p >= 0.05), "skewness": sk, "excess_kurtosis": ku}

def _hedges_g(a: np.ndarray, b: np.ndarray) -> dict[str, Any]:
    n1, n2 = len(a), len(b)
    if n1 < 2 or n2 < 2: return {"hedges_g": None, "ci95": [None, None], "reason": "n < 2"}
    sp2 = ((n1 - 1) * np.var(a, ddof=1) + (n2 - 1) * np.var(b, ddof=1)) / (n1 + n2 - 2)
    if sp2 <= 0: return {"hedges_g": None, "ci95": [None, None], "reason": "zero pooled variance"}
    d = float(np.mean(a) - np.mean(b)) / math.sqrt(float(sp2)); df = n1 + n2 - 2
    g = d * (1.0 - 3.0 / (4.0 * df - 1.0) if df > 1 else 1.0)
    se = math.sqrt((n1 + n2) / (n1 * n2) + g * g / (2.0 * (n1 + n2)))
    return {"hedges_g": _ropt(g), "cohens_d": _ropt(d), "ci95": [_ropt(g - 1.959964 * se), _ropt(g + 1.959964 * se)]}

def _cliffs_d(a: np.ndarray, b: np.ndarray) -> float | None:
    if not len(a) or not len(b): return None
    if len(a) * len(b) <= 500000:
        d = a[:, None] - b[None, :]; return _ropt((np.sum(d > 0) - np.sum(d < 0)) / (len(a) * len(b)))
    u, _ = stats.mannwhitneyu(a, b, alternative="two-sided"); return _ropt(2.0 * float(u) / (len(a) * len(b)) - 1.0)

def _extract_paired(df: pd.DataFrame, *, col_a=None, col_b=None, target=None, group=None, id_col=None, level_a=None, level_b=None) -> tuple[Optional[tuple[np.ndarray, np.ndarray, str, str, str]], Optional[dict[str, Any]]]:
    if col_a is not None and col_b is not None:
        if col_a == col_b: return None, {"status": "invalid_arguments", "error": "col_a and col_b must be distinct."}
        if col_a not in df.columns or col_b not in df.columns: return None, {"status": "missing_column", "col_a": col_a, "col_b": col_b}
        sub = df[[col_a, col_b]].apply(pd.to_numeric, errors="coerce").dropna()
        a, b, la, lb, uk = sub[col_a].to_numpy(dtype=float), sub[col_b].to_numpy(dtype=float), str(col_a), str(col_b), str(col_a)
    else:
        miss = [c for c in (target, group, id_col) if not c or c not in df.columns]
        if miss: return None, {"status": "missing_column", "missing": miss}
        if len({target, group, id_col}) < 3: return None, {"status": "invalid_arguments", "error": "target, group, id_col must be distinct."}
        sub = df[[id_col, group, target]].copy(); sub[target] = pd.to_numeric(sub[target], errors="coerce"); sub = sub.dropna(subset=[id_col, group, target])
        if level_a is None or level_b is None:
            uq = sorted(sub[group].astype(str).unique().tolist())
            if len(uq) != 2: return None, {"status": "ambiguous_levels", "levels_found": uq, "limitations": ["Specify level_a and level_b."]}
            level_a, level_b = uq[0], uq[1]
        la, lb = str(level_a), str(level_b)
        if la == lb: return None, {"status": "invalid_arguments", "error": "level_a and level_b must be distinct."}
        sub["_g"] = sub[group].astype(str)
        if la not in set(sub["_g"]) or lb not in set(sub["_g"]):
            try:
                fa, fb = float(level_a), float(level_b); ng = pd.to_numeric(sub[group], errors="coerce")
                sub = sub.loc[(ng == fa) | (ng == fb)].copy(); sub["_g"] = np.where(pd.to_numeric(sub[group], errors="coerce") == fa, la, lb)
            except Exception: pass
        piv = sub[sub["_g"].isin([la, lb])].pivot_table(index=id_col, columns="_g", values=target, aggfunc="mean")
        if la not in piv.columns or lb not in piv.columns: return None, {"status": "missing_paired_levels", "level_a": la, "level_b": lb}
        piv = piv[[la, lb]].dropna(); a, b, uk = piv[la].to_numpy(dtype=float), piv[lb].to_numpy(dtype=float), str(target)
    fin = np.isfinite(a) & np.isfinite(b); return (a[fin], b[fin], la, lb, uk), None

def describe_vars(df: pd.DataFrame, columns: Optional[Sequence[str]] = None, *, group: str | None = None, units: Optional[dict[str, str]] = None, seed: int = 42, rec: ProvenanceRecorder | None = None, name: str | None = None) -> dict[str, Any]:
    _req_scipy(); umap = units or {}; cols = list(columns) if columns is not None else detect_numeric_columns(df)
    owner = name or (f"desc_by_{group}" if group else "describe")
    if group is not None:
        if group not in df.columns: return {"status": "missing_column", "group_col": group}
        res = sanitize_json({"status": "ok", "group_col": group, "overall": describe_vars(df, cols, units=umap, seed=seed, rec=rec, name=f"{owner}_overall"), "by_group": {str(gv): describe_vars(gdf, cols, units=umap, seed=seed) for gv, gdf in df.dropna(subset=[group]).groupby(group, sort=True)}})
        if rec: rec.record_analysis(owner, res)
        return res
    out = {}
    for col in cols:
        if col not in df.columns: out[col] = {"status": "missing_column"}; continue
        valid = _fin_arr(df[col]); nt, nv, u = len(df), len(valid), umap.get(col, "")
        if nv == 0: out[col] = {"status": "no_valid_numeric_values", "n_total": nt, "n_valid": 0, "n_missing": nt, "unit": u}; continue
        m, sd = float(np.mean(valid)), (float(np.std(valid, ddof=1)) if nv > 1 else 0.0)
        se = sd / math.sqrt(nv) if nv > 1 else None; q25, med, q75 = [float(x) for x in np.percentile(valid, [25, 50, 75])]
        cim = _t_ci(m, se, nv - 1) if (nv > 1 and sd > 0 and se is not None) else ([_ropt(m), _ropt(m)] if nv > 1 else [None, None])
        rc = {"status": "ok", "unit": u, "n_total": nt, "n_valid": nv, "n_missing": nt - nv, "mean": _ropt(m), "sd": _ropt(sd), "se": _ropt(se), "ci95_mean": cim, "median": _ropt(med), "q25": _ropt(q25), "q75": _ropt(q75), "iqr": _ropt(q75 - q25), "ci95_median": _boot_ci(valid, np.median, seed=seed), "min": _ropt(float(np.min(valid))), "max": _ropt(float(np.max(valid))), "skewness": _ropt(stats.skew(valid, bias=False)) if nv >= 3 and sd > 0 else None, "kurtosis": _ropt(stats.kurtosis(valid, bias=False)) if nv >= 4 and sd > 0 else None, "normality": _norm_test(valid)}
        out[col] = rc
        if rec:
            for fk, fv, fu in ((f"desc.{col}.n_valid", nv, "count"), (f"desc.{col}.mean", rc["mean"], u), (f"desc.{col}.sd", rc["sd"], u), (f"desc.{col}.median", rc["median"], u), (f"desc.{col}.iqr", rc["iqr"], u)): rec.record_fact(fk, fv, fu, owner=owner)
    out = sanitize_json(out)
    if rec: rec.record_analysis(owner, out)
    return out

def compare_groups(df: pd.DataFrame, target: str, group: str, *, units: dict[str, str] | None = None, seed: int = 42, rec: ProvenanceRecorder | None = None, name: str | None = None) -> dict[str, Any]:
    _req_scipy(); owner, kp = name or f"group_{target}_by_{group}", f"group.{target}_by_{group}"
    if target == group: return _fin_res({"status": "invalid_arguments", "error": "target and group must be distinct."}, rec, owner)
    if target not in df.columns or group not in df.columns: return _fin_res({"status": "missing_column", "target": target, "group_col": group}, rec, owner)
    sub = _clean_num_df(df, [target], [group])
    if sub.empty: return _fin_res({"status": "no_valid_observations", "target": target, "group_col": group}, rec, owner)
    unit, grouped, gsumm, norms = (units or {}).get(target, ""), {}, {}, {}
    for gv, gdf in sub.groupby(group, sort=True):
        gn, arr = str(gv), gdf[target].to_numpy(dtype=float); grouped[gn] = arr
        q25, med, q75 = [float(x) for x in np.percentile(arr, [25, 50, 75])]
        gsumm[gn] = {"n": len(arr), "mean": _ropt(np.mean(arr)), "sd": _ropt(np.std(arr, ddof=1) if len(arr) > 1 else 0.0), "median": _ropt(med), "iqr": _ropt(q75 - q25)}
        norms[gn] = _norm_test(arr)
    gnames, k = list(grouped.keys()), len(grouped)
    if k < 2: return _fin_res({"status": "insufficient_groups", "n_groups": k, "groups": gsumm, "limitations": ["Need >=2 groups."]}, rec, owner)
    arrays = [grouped[g] for g in gnames]; min_n = min(len(a) for a in arrays)
    any_zv = any(len(a) < 2 or float(np.std(a, ddof=1)) == 0.0 for a in arrays)
    all_n = all(norms[g].get("normal") is True for g in gnames)
    if min_n >= 2 and any(len(a) >= 3 for a in arrays) and not all(float(np.std(a, ddof=1)) == 0.0 for a in arrays):
        with py_warnings.catch_warnings():
            py_warnings.simplefilter("ignore", RuntimeWarning); ls, lp = stats.levene(*arrays, center="median")
        lsc, lpc = _cfloat(ls), _cfloat(lp)
        lev = {"test": "levene_brown_forsythe", "statistic": _ropt(lsc), "p_value": _ropt(lpc), "equal_variance": bool(lpc >= 0.05)} if (lsc is not None and lpc is not None) else {"test": "levene_brown_forsythe", "equal_variance": None, "reason": "degenerate"}
    else: lev = {"test": "levene_brown_forsythe", "equal_variance": None, "reason": "insufficient_n_or_zero_variance"}
    lims = ([f"Small group sample size (min n={min_n})."] if min_n < 3 else []) + (["Zero variance or n < 2 in >=1 group."] if any_zv else [])
    res: dict[str, Any] = {"status": "ok", "target": target, "group_col": group, "unit": unit, "n_groups": k, "groups": gsumm, "assumptions": {"normality_by_group": norms, "all_groups_normal": all_n, "variance_homogeneity": lev, "min_group_n": min_n, "any_zero_variance": any_zv}, "limitations": lims}
    if k == 2:
        g1, g2 = gnames; a, b = grouped[g1], grouped[g2]; wr = {}
        if len(a) >= 2 and len(b) >= 2 and not (np.std(a, ddof=1) == 0 and np.std(b, ddof=1) == 0):
            ts, tp = stats.ttest_ind(a, b, equal_var=False); v1, v2 = np.var(a, ddof=1) / len(a), np.var(b, ddof=1) / len(b)
            dfw = ((v1 + v2) ** 2) / ((v1 ** 2) / (len(a) - 1) + (v2 ** 2) / (len(b) - 1)) if (v1 + v2) > 0 else len(a) + len(b) - 2
            dm = float(np.mean(a) - np.mean(b))
            wr = {"method": "welch_t_test", "statistic": _ropt(ts), "df": _ropt(dfw, 3), "p_value": _ropt(tp), "mean_diff": _ropt(dm), "ci95_mean_diff": _t_ci(dm, math.sqrt(v1 + v2), dfw)}
        try:
            us, up = stats.mannwhitneyu(a, b, alternative="two-sided")
            mwu = {"method": "mann_whitney_u", "statistic": _ropt(us), "p_value": _ropt(up), "median_diff": _ropt(float(np.median(a) - np.median(b))), "ci95_median_diff_boot": _boot_diff_ci(a, b, np.median, seed=seed)}
        except Exception as exc: mwu = {"method": "mann_whitney_u", "error": str(exc)}
        if all_n and not any_zv and wr.get("p_value") is not None: pri, rr = wr, "Normality met; Welch's t primary."
        elif mwu.get("p_value") is not None: pri, rr = mwu, "Non-normal/small/zero-var; Mann-Whitney U primary."
        elif wr.get("p_value") is not None: pri, rr = wr, "MWU unavailable; Welch's t reported."
        else: pri, rr = {"method": "none", "status": "degenerate_no_valid_test", "p_value": None}, "All values identical or n < 2."
        hg, cd = _hedges_g(a, b), _cliffs_d(a, b)
        res.update({"comparison_direction": f"{g1} - {g2}", "routing_reason": rr, "primary_test": pri, "sensitivity_tests": {"welch_t_test": wr, "mann_whitney_u": mwu}, "effect_sizes": {**hg, "cliffs_delta": cd}})
        if rec:
            rec.record_fact(f"{kp}.p_value", pri.get("p_value"), "p", owner=owner); rec.record_fact(f"{kp}.hedges_g", hg.get("hedges_g"), "SD", owner=owner); rec.record_fact(f"{kp}.cliffs_delta", cd, "delta", owner=owner)
        return _fin_res(res, rec, owner)
    nt = sum(len(a) for a in arrays); gm = float(np.mean(np.concatenate(arrays)))
    ssb = sum(len(a) * (float(np.mean(a)) - gm) ** 2 for a in arrays); ssw = sum(float(np.sum((a - np.mean(a)) ** 2)) for a in arrays); sst = ssb + ssw
    eta2 = ssb / sst if sst > 0 else None; msw = ssw / (nt - k) if nt > k else None
    om2 = max(0.0, (ssb - (k - 1) * msw) / (sst + msw)) if (sst > 0 and msw is not None and (sst + msw) > 0) else None
    an = {"method": "one_way_anova", "statistic": _ropt((f := stats.f_oneway(*arrays))[0]), "df_between": k - 1, "df_within": nt - k, "p_value": _ropt(f[1])} if (not any_zv and nt > k) else {}
    wan = {}
    if not any_zv and min_n >= 2:
        try: ag = stats.alexandergovern(*arrays); wan = {"method": "alexander_govern_heteroscedastic_anova", "statistic": _ropt(ag.statistic), "p_value": _ropt(ag.pvalue)}
        except Exception: pass
    try:
        hs, kpv = stats.kruskal(*arrays); eps2 = max(0.0, (float(hs) - k + 1.0) / (nt - k)) if nt > k else None
        kw = {"method": "kruskal_wallis", "statistic": _ropt(hs), "df": k - 1, "p_value": _ropt(kpv), "epsilon_squared": _ropt(eps2)}
    except Exception as exc: kw = {"method": "kruskal_wallis", "error": str(exc)}
    eqv = lev.get("equal_variance") is True
    if all_n and eqv and an.get("p_value") is not None: pri, upar, rr = an, True, "Normality + equal var; one-way ANOVA primary."
    elif all_n and not eqv and wan.get("p_value") is not None: pri, upar, rr = wan, True, "Normality met, Levene p<0.05; Alexander-Govern ANOVA primary."
    elif kw.get("p_value") is not None: pri, upar, rr = kw, False, "Non-normal/degenerate var; Kruskal-Wallis primary."
    elif an.get("p_value") is not None: pri, upar, rr = an, True, "KW unavailable; one-way ANOVA reported."
    else: pri, upar, rr = {"method": "none", "status": "degenerate_all_identical", "p_value": None}, False, "All values identical; omnibus skipped."; lims.append(rr)
    pw, vi, rps = [], [], []
    for i in range(k):
        for j in range(i + 1, k):
            g1, g2 = gnames[i], gnames[j]; a, b = grouped[g1], grouped[g2]
            pm = "welch_t" if (upar and len(a) >= 2 and len(b) >= 2 and not (np.std(a, ddof=1) == 0 and np.std(b, ddof=1) == 0)) else "mann_whitney_u"
            stv = pvc = perr = None
            try:
                st, pv = stats.ttest_ind(a, b, equal_var=False) if pm == "welch_t" else stats.mannwhitneyu(a, b, alternative="two-sided")
                stv, pvc = _cfloat(st), _cfloat(pv)
            except Exception as exc: perr = str(exc)
            hg = _hedges_g(a, b)
            row = {"pair": f"{g1} vs {g2}", "method": pm, "statistic": _ropt(stv), "p_raw": _ropt(pvc), "mean_diff": _ropt(float(np.mean(a) - np.mean(b))), "median_diff": _ropt(float(np.median(a) - np.median(b))), "hedges_g": hg.get("hedges_g"), "hedges_g_ci95": hg.get("ci95"), "cliffs_delta": _cliffs_d(a, b), **({"error": perr} if perr else {})}
            if pvc is not None: vi.append(len(pw)); rps.append(pvc)
            pw.append(row)
    for idx_p, hp, fp in zip(vi, holm_bonferroni(rps), bh_fdr(rps)): pw[idx_p].update({"p_holm": _ropt(hp), "p_bh_fdr": _ropt(fp), "family_size_m": len(rps)})
    res.update({"routing_reason": rr, "primary_test": pri, "sensitivity_tests": {"one_way_anova": an, "heteroscedastic_anova": wan, "kruskal_wallis": kw}, "effect_sizes": {"eta_squared": _ropt(eta2), "omega_squared": _ropt(om2), "epsilon_squared": kw.get("epsilon_squared")}, "pairwise_posthoc": pw})
    if rec:
        rec.record_fact(f"{kp}.p_value", pri.get("p_value"), "p", owner=owner); rec.record_fact(f"{kp}.omega_squared", _ropt(om2), "proportion", owner=owner); rec.record_fact(f"{kp}.epsilon_squared", kw.get("epsilon_squared"), "proportion", owner=owner)
    return _fin_res(res, rec, owner)

def compare_paired(df: pd.DataFrame, *, col_a=None, col_b=None, target=None, group=None, id_col=None, level_a=None, level_b=None, units: dict[str, str] | None = None, seed: int = 42, rec: ProvenanceRecorder | None = None, name: str | None = None) -> dict[str, Any]:
    _req_scipy(); owner = name or "paired_comparison"
    ext, err = _extract_paired(df, col_a=col_a, col_b=col_b, target=target, group=group, id_col=id_col, level_a=level_a, level_b=level_b)
    if err is not None: return _fin_res(err, rec, owner)
    a, b, la, lb, uk = ext  # type: ignore[misc]
    n, unit = len(a), (units or {}).get(uk, "")
    if n < 2: return _fin_res({"status": "insufficient_pairs", "n_pairs": n, "limitations": ["Need >=2 pairs."]}, rec, owner)
    diffs = a - b; md, sdd, medd, norm = float(np.mean(diffs)), float(np.std(diffs, ddof=1)), float(np.median(diffs)), _norm_test(diffs)
    lims = ([f"Small paired n={n}."] if n < 3 else []) + (["Zero variance of diffs."] if sdd == 0.0 else [])
    tr = {"method": "paired_t_test", "statistic": _ropt((tt := stats.ttest_rel(a, b))[0]), "df": n - 1, "p_value": _ropt(tt[1]), "mean_diff": _ropt(md), "ci95_mean_diff": _t_ci(md, sdd / math.sqrt(n), n - 1)} if sdd > 0 else {}
    nz = diffs[diffs != 0.0]
    if len(nz) >= 1:
        try:
            ws, wp = stats.wilcoxon(a, b, zero_method="wilcox", alternative="two-sided"); rks = stats.rankdata(np.abs(nz))
            rbr = (float(np.sum(rks[nz > 0])) - float(np.sum(rks[nz < 0]))) / (len(nz) * (len(nz) + 1) / 2.0)
            wr = {"method": "wilcoxon_signed_rank", "statistic": _ropt(ws), "n_nonzero_diffs": len(nz), "p_value": _ropt(wp), "median_diff": _ropt(medd), "ci95_median_diff_boot": _boot_ci(diffs, np.median, seed=seed), "rank_biserial_r": _ropt(rbr)}
        except Exception as exc: wr = {"method": "wilcoxon_signed_rank", "error": str(exc)}
    else: wr = {"method": "wilcoxon_signed_rank", "status": "all_zero_differences", "p_value": None}
    dz = md / sdd if sdd > 0 else None
    pri, rr = (tr, "Paired diffs normal; paired t primary.") if (norm.get("normal") is True and tr.get("p_value") is not None) else ((wr, "Non-normal/small n; Wilcoxon primary.") if wr.get("p_value") is not None else ((tr, "Paired t reported.") if tr.get("p_value") is not None else ({"method": "none", "status": "degenerate_zero_variance_diffs", "p_value": None}, "All diffs identical.")))
    kp = f"paired.{uk}.{la}_minus_{lb}" if target else f"paired.{la}_minus_{lb}"
    if rec:
        rec.record_fact(f"{kp}.n_pairs", n, "count", owner=owner); rec.record_fact(f"{kp}.mean_diff", _ropt(md), unit, owner=owner)
        rec.record_fact(f"{kp}.p_value", pri.get("p_value"), "p", owner=owner); rec.record_fact(f"{kp}.cohens_dz", _ropt(dz), "SD", owner=owner)
    return _fin_res({"status": "ok", "comparison_direction": f"{la} - {lb}", "unit": unit, "n_pairs": n, "mean_diff": _ropt(md), "sd_diff": _ropt(sdd), "median_diff": _ropt(medd), "assumptions": {"diff_normality": norm}, "routing_reason": rr, "primary_test": pri, "sensitivity_tests": {"paired_t_test": tr, "wilcoxon_signed_rank": wr}, "effect_sizes": {"cohens_dz": _ropt(dz), "rank_biserial_r": wr.get("rank_biserial_r")}, "limitations": lims}, rec, owner)

def correlate_vars(df: pd.DataFrame, columns: Sequence[str] | None = None, *, rec: ProvenanceRecorder | None = None, name: str | None = None) -> dict[str, Any]:
    _req_scipy(); owner = name or "correlation"
    cols = list(dict.fromkeys(c for c in (columns if columns is not None else detect_numeric_columns(df)) if c in df.columns))
    if len(cols) < 2: return _fin_res({"status": "insufficient_columns", "columns": cols}, rec, owner)
    ndf = df[cols].apply(pd.to_numeric, errors="coerce"); pairs, vpi, pp, vsi, ps = [], [], [], [], []
    for i in range(len(cols)):
        for j in range(i + 1, len(cols)):
            c1, c2 = cols[i], cols[j]; sub = _clean_num_df(ndf, [c1, c2]); n = len(sub)
            if n < 3 or float(sub[c1].std(ddof=1)) == 0.0 or float(sub[c2].std(ddof=1)) == 0.0:
                pairs.append({"x": c1, "y": c2, "n": n, "status": "insufficient_n_or_zero_variance"}); continue
            r, rp = stats.pearsonr(sub[c1], sub[c2]); rho, sp = stats.spearmanr(sub[c1], sub[c2])
            rc, rpc, rhoc, spc = _cfloat(r), _cfloat(rp), _cfloat(rho), _cfloat(sp)
            rci = ([_ropt(np.tanh((z := np.arctanh(rc)) - 1.959964 / math.sqrt(n - 3))), _ropt(np.tanh(z + 1.959964 / math.sqrt(n - 3)))] if abs(rc) < 0.999999 else [_ropt(rc), _ropt(rc)]) if (rc is not None and n > 3) else [None, None]
            idx = len(pairs)
            pairs.append({"x": c1, "y": c2, "n": n, "pearson_r": _ropt(rc), "pearson_ci95": rci, "pearson_p": _ropt(rpc), "spearman_rho": _ropt(rhoc), "spearman_p": _ropt(spc)})
            if rpc is not None: vpi.append(idx); pp.append(rpc)
            if spc is not None: vsi.append(idx); ps.append(spc)
            if rec: rec.record_fact(f"corr.{c1}_vs_{c2}.pearson_r", _ropt(rc), "r", owner=owner); rec.record_fact(f"corr.{c1}_vs_{c2}.spearman_rho", _ropt(rhoc), "rho", owner=owner)
    for idx, hp, fp in zip(vpi, holm_bonferroni(pp), bh_fdr(pp)): pairs[idx].update({"pearson_p_holm": _ropt(hp), "pearson_p_bh_fdr": _ropt(fp), "family_size_m": len(pp)})
    for idx, hs, fs in zip(vsi, holm_bonferroni(ps), bh_fdr(ps)): pairs[idx].update({"spearman_p_holm": _ropt(hs), "spearman_p_bh_fdr": _ropt(fs)})
    return _fin_res({"status": "ok", "n_pairs": len(pairs), "n_tested_pairs": len(pp), "pairs": pairs}, rec, owner)

def fit_ols(df: pd.DataFrame, target: str, features: Sequence[str], *, rec: ProvenanceRecorder | None = None, name: str | None = None) -> dict[str, Any]:
    _req_scipy(); owner = name or f"ols_{target}"
    feats = list(dict.fromkeys(f for f in features if f != target))
    lims = ["Removed duplicate/target-identical feature(s)."] if len(feats) != len(features) else []
    if not feats: return _fin_res({"status": "invalid_features", "target": target, "limitations": ["No valid predictors."]}, rec, owner)
    if any(c not in df.columns for c in [target] + feats): return _fin_res({"status": "missing_columns", "missing": [c for c in [target] + feats if c not in df.columns]}, rec, owner)
    sub = _clean_num_df(df, [target] + feats); n, p = len(sub), len(feats)
    if n <= p + 2: return _fin_res({"status": "insufficient_rows", "n": n, "p": p, "limitations": ["Need n > p + 2 for OLS."]}, rec, owner)
    y, Xr = sub[target].to_numpy(dtype=float), sub[feats].to_numpy(dtype=float)
    cfeats = [f for i, f in enumerate(feats) if float(np.std(Xr[:, i], ddof=1)) == 0.0]
    if cfeats: lims.append(f"Constant predictor(s): {cfeats}.")
    X = np.column_stack([np.ones(n), Xr]); names = ["__intercept__" if "intercept" in feats else "intercept"] + feats
    beta, _, rank, _ = np.linalg.lstsq(X, y, rcond=None); resid = y - X @ beta
    rss, tss = float(np.sum(resid ** 2)), float(np.sum((y - np.mean(y)) ** 2))
    if tss == 0.0: lims.append("Target has zero variance; R^2 undefined.")
    r2, rk = (1.0 - rss / tss if tss > 0 else None), int(rank); rdef, dfm, dfr = rk < X.shape[1], max(rk - 1, 0), n - rk
    adj_r2 = 1.0 - (1.0 - r2) * (n - 1) / dfr if (r2 is not None and dfr > 0) else None
    rmse, mae = math.sqrt(rss / n), float(np.mean(np.abs(resid)))
    cnum = None
    if not rdef and not cfeats and p >= 1 and np.all((cstds := np.std(Xr, axis=0, ddof=1)) > 0):
        ss = np.linalg.svd((Xr - np.mean(Xr, axis=0)) / cstds, compute_uv=False)
        if len(ss) and ss[-1] > max(Xr.shape) * np.finfo(float).eps * ss[0]: cnum = _ropt(float(ss[0] / ss[-1]), 2)
    s2 = rss / dfr if dfr > 0 else 0.0; us, ss, vts = np.linalg.svd(X, full_matrices=False)
    tol = max(X.shape) * np.finfo(float).eps * (ss[0] if len(ss) else 1.0)
    se = np.sqrt(np.maximum(0.0, np.sum((vts.T * np.where(ss > tol, 1.0 / ss, 0.0)) ** 2, axis=1) * s2))
    coefs = []
    for nm, b, sei in zip(names, beta, se):
        ic = nm in cfeats; ok = not ic and not rdef
        tv = float(b / sei) if (sei > 0 and ok) else None
        pv = float(2.0 * stats.t.sf(abs(tv), df=dfr)) if (tv is not None and dfr > 0) else None
        cr = {"term": nm, "estimate": _ropt(b), "se": _ropt(sei) if not rdef else None, "t_value": _ropt(tv), "p_value": _ropt(pv), "ci95": _t_ci(float(b), float(sei), dfr) if ok else [None, None]}
        if ic: cr["note"] = "zero_variance_predictor"
        elif rdef: cr["note"] = "unidentifiable_under_exact_collinearity"
        coefs.append(cr)
    fstat = ((tss - rss) / dfm) / s2 if (s2 > 0 and dfm > 0) else None
    fpv = float(stats.f.sf(fstat, dfm, dfr)) if (fstat is not None and dfr > 0) else None
    cooks = {}
    if s2 > 0 and rk > 0:
        h = np.sum(us[:, ss > tol] ** 2, axis=1); cd = (resid ** 2) / (rk * s2) * (h / (np.maximum(1.0 - h, 1e-12) ** 2))
        thr = 4.0 / n; ninf = int(np.sum(cd > thr))
        cooks = {"max_cooks_d": _ropt(float(np.max(cd))), "threshold_4_over_n": _ropt(thr), "n_influential": ninf, "max_leverage": _ropt(float(np.max(h)))}
        if ninf > 0: lims.append(f"Detected {ninf} influential point(s) (Cook's D > {thr:.4f}).")
    bp = {}
    if rss > 0 and dfm > 0:
        r2y = resid ** 2; bbp, _, _, _ = np.linalg.lstsq(X, r2y, rcond=None)
        tbp, rbp = float(np.sum((r2y - np.mean(r2y)) ** 2)), float(np.sum((r2y - X @ bbp) ** 2))
        lm = n * (max(0.0, min(1.0, 1.0 - rbp / tbp)) if tbp > 0 else 0.0); bpp = float(stats.chi2.sf(lm, df=dfm))
        bp = {"lm_statistic": _ropt(lm), "df": dfm, "p_value": _ropt(bpp), "homoscedastic": bool(bpp >= 0.05)}
    vifs = {}
    if p >= 2:
        for i, f in enumerate(feats):
            yi = Xr[:, i]; Xi = np.column_stack([np.ones(n), np.delete(Xr, i, axis=1)])
            bi, _, _, _ = np.linalg.lstsq(Xi, yi, rcond=None)
            ti, ri = float(np.sum((yi - np.mean(yi)) ** 2)), float(np.sum((yi - Xi @ bi) ** 2))
            r2i = max(0.0, min(1.0, 1.0 - ri / ti)) if ti > 0 else 1.0
            vifs[f] = _ropt(1.0 / (1.0 - r2i)) if r2i < 0.999999 else None
    if rdef: lims.append("Rank-deficient design matrix; coefficient SE/t/p suppressed.")
    if bp.get("homoscedastic") is False: lims.append("Breusch-Pagan indicates heteroscedasticity (p<0.05).")
    if (hv := [f for f, v in vifs.items() if v is None or v >= 10.0]): lims.append(f"High multicollinearity (VIF>=10) in {hv}.")
    if rec:
        for kf, vf, uf in ((f"regress.{target}.r2", _ropt(r2), "proportion"), (f"regress.{target}.adj_r2", _ropt(adj_r2), "proportion"), (f"regress.{target}.rmse", _ropt(rmse), ""), (f"regress.{target}.n", n, "count")): rec.record_fact(kf, vf, uf, owner=owner)
    return _fin_res({"status": "ok", "target": target, "features": feats, "n": n, "rank": rk, "df_model": dfm, "df_resid": dfr, "r2": _ropt(r2), "adj_r2": _ropt(adj_r2), "rmse": _ropt(rmse), "mae": _ropt(mae), "f_statistic": _ropt(fstat), "f_p_value": _ropt(fpv), "coefficients": coefs, "diagnostics": {"residual_normality": _norm_test(resid), "breusch_pagan": bp, "vif": vifs, "cooks_distance": cooks, "condition_number": cnum}, "limitations": lims}, rec, owner)

def contingency_test(df: pd.DataFrame, col_a: str, col_b: str, *, rec: ProvenanceRecorder | None = None, name: str | None = None) -> dict[str, Any]:
    _req_scipy(); owner = name or f"contingency_{col_a}_x_{col_b}"
    if col_a == col_b: return _fin_res({"status": "invalid_arguments", "error": "col_a and col_b must be distinct."}, rec, owner)
    if col_a not in df.columns or col_b not in df.columns: return _fin_res({"status": "missing_column", "col_a": col_a, "col_b": col_b}, rec, owner)
    sub = df[[col_a, col_b]].dropna()
    if sub.empty: return _fin_res({"status": "no_valid_observations", "col_a": col_a, "col_b": col_b}, rec, owner)
    ct = pd.crosstab(sub[col_a].astype(str), sub[col_b].astype(str)); rd, cd = ct.shape; nt = int(ct.to_numpy().sum())
    if rd < 2 or cd < 2 or nt == 0: return _fin_res({"status": "insufficient_levels", "shape": [rd, cd], "n_total": nt, "limitations": ["Need >=2x2 table."]}, rec, owner)
    obs = ct.to_numpy(dtype=float); c2, c2p, dof, exp = stats.chi2_contingency(obs, correction=False)
    me, cv = float(np.min(exp)), math.sqrt(c2 / (nt * min(rd - 1, cd - 1)))
    c2r = {"method": "pearson_chi_square", "statistic": _ropt(c2), "df": int(dof), "p_value": _ropt(c2p)}
    fr, ori = {}, {}
    if rd == 2 and cd == 2:
        forv, fp = stats.fisher_exact(obs.astype(int), alternative="two-sided")
        fr = {"method": "fisher_exact_2x2", "odds_ratio": _ropt(forv), "p_value": _ropt(fp)}
        a0, b0, c0, d0 = obs[0, 0], obs[0, 1], obs[1, 0], obs[1, 1]; corr = any(v == 0 for v in (a0, b0, c0, d0))
        a1, b1, c1, d1 = (a0 + 0.5, b0 + 0.5, c0 + 0.5, d0 + 0.5) if corr else (a0, b0, c0, d0)
        orv, sel = (a1 * d1) / (b1 * c1), math.sqrt(1 / a1 + 1 / b1 + 1 / c1 + 1 / d1); lo = math.log(orv)
        ori = {"odds_ratio": _ropt(orv), "ci95": [_ropt(math.exp(lo - 1.959964 * sel)), _ropt(math.exp(lo + 1.959964 * sel))], "haldane_anscombe_0_5_applied": corr}
    pri, rr = (fr, "2x2 sparse/small n (<40); Fisher exact primary.") if (rd == 2 and cd == 2 and (me < 5.0 or nt < 40)) else (c2r, "Pearson chi-square primary.")
    if rec:
        kp = f"contingency.{col_a}_x_{col_b}"
        rec.record_fact(f"{kp}.n_total", nt, "count", owner=owner); rec.record_fact(f"{kp}.p_value", pri.get("p_value"), "p", owner=owner); rec.record_fact(f"{kp}.cramers_v", _ropt(cv), "V", owner=owner)
    return _fin_res({"status": "ok", "col_a": col_a, "col_b": col_b, "n_total": nt, "shape": [rd, cd], "observed_table": {str(r): {str(c): int(ct.loc[r, c]) for c in ct.columns} for r in ct.index}, "min_expected_count": _ropt(me, 3), "routing_reason": rr, "primary_test": pri, "sensitivity_tests": {"pearson_chi_square": c2r, **({"fisher_exact_2x2": fr} if fr else {})}, "effect_sizes": {"cramers_v": _ropt(cv), **({"odds_ratio_2x2": ori} if ori else {})}, "limitations": [f"Sparse table (min expected={me:.2f})."] if me < 5.0 else []}, rec, owner)

def one_sample_test(df: pd.DataFrame, target: str, mu0: float = 0.0, *, units: dict[str, str] | None = None, seed: int = 42, rec: ProvenanceRecorder | None = None, name: str | None = None) -> dict[str, Any]:
    _req_scipy(); owner = name or f"one_sample_{target}"
    if target not in df.columns: return _fin_res({"status": "missing_column", "target": target}, rec, owner)
    s = _fin_arr(df[target]); n = len(s)
    if n < 2: return _fin_res({"status": "insufficient_n", "n": n, "limitations": ["Need >=2 observations."]}, rec, owner)
    m, sd, med, norm, diffs = float(np.mean(s)), float(np.std(s, ddof=1)), float(np.median(s)), _norm_test(s), s - mu0
    tr = {"method": "one_sample_t_test", "statistic": _ropt((tt := stats.ttest_1samp(s, popmean=mu0))[0]), "df": n - 1, "p_value": _ropt(tt[1]), "mean_minus_mu0": _ropt(m - mu0), "ci95_mean": _t_ci(m, sd / math.sqrt(n), n - 1)} if sd > 0 else {}
    nz = diffs[diffs != 0.0]
    if len(nz) >= 1:
        try: ws, wp = stats.wilcoxon(diffs, alternative="two-sided"); wr = {"method": "wilcoxon_signed_rank", "statistic": _ropt(ws), "p_value": _ropt(wp), "median_minus_mu0": _ropt(med - mu0), "ci95_median_boot": _boot_ci(s, np.median, seed=seed)}
        except Exception as exc: wr = {"method": "wilcoxon_signed_rank", "error": str(exc)}
    else: wr = {"method": "wilcoxon_signed_rank", "status": "all_equal_to_mu0", "p_value": None}
    dv = (m - mu0) / sd if sd > 0 else None
    pri, rr = (tr, "Normal; one-sample t primary.") if (norm.get("normal") is True and tr.get("p_value") is not None) else ((wr, "Non-normal/small n; Wilcoxon primary.") if wr.get("p_value") is not None else ({"method": "none", "status": "degenerate", "p_value": None}, "Degenerate."))
    if rec: rec.record_fact(f"one_sample.{target}.p_value", pri.get("p_value"), "p", owner=owner); rec.record_fact(f"one_sample.{target}.cohens_d", _ropt(dv), "SD", owner=owner)
    return _fin_res({"status": "ok", "target": target, "mu0": _ropt(mu0), "unit": (units or {}).get(target, ""), "n": n, "mean": _ropt(m), "sd": _ropt(sd), "median": _ropt(med), "assumptions": {"normality": norm}, "routing_reason": rr, "primary_test": pri, "sensitivity_tests": {"one_sample_t_test": tr, "wilcoxon_signed_rank": wr}, "effect_sizes": {"cohens_d": _ropt(dv)}}, rec, owner)

def _sig_extract(res: dict[str, Any]) -> tuple[float | None, float | None, str]:
    if not isinstance(res, dict) or res.get("status") != "ok": return None, None, "none"
    if "r2" in res and "coefficients" in res: return _cfloat(res.get("f_p_value")), _cfloat(res.get("r2")), "r2"
    pv, eff = _cfloat((res.get("primary_test") or {}).get("p_value")), res.get("effect_sizes") or {}
    for k in ("hedges_g", "cohens_dz", "cliffs_delta", "omega_squared", "epsilon_squared", "cramers_v", "cohens_d"):
        if (v := _cfloat(eff.get(k))) is not None: return pv, v, k
    return pv, _cfloat(res.get("mean_diff")), "mean_diff"

def run_sensitivity(primary_fn: Callable[..., dict[str, Any]], views: dict[str, pd.DataFrame], *, primary_result: Optional[dict[str, Any]] = None, alpha: float = 0.05, rec: ProvenanceRecorder | None = None, name: str = "sensitivity", **kwargs: Any) -> dict[str, Any]:
    ckw = {k: v for k, v in kwargs.items() if k not in ("rec", "name")}
    if primary_result is None:
        if "primary" not in views: raise ValueError("Pass primary_result or include 'primary' in views.")
        primary_result = primary_fn(views["primary"], **ckw)
    p0, e0, en0 = _sig_extract(primary_result); cmps = {}
    for vn, vdf in views.items():
        if vn == "primary": continue
        vr = primary_fn(vdf, **ckw); p1, e1, en1 = _sig_extract(vr)
        sig_ok = (p0 < alpha) == (p1 < alpha) if (p0 is not None and p1 is not None) else None
        dir_ok = ((e0 == 0 and e1 == 0) or (e0 * e1 > 0)) if (e0 is not None and e1 is not None and en0 == en1) else None
        verdict = "inconclusive" if sig_ok is None else ("sensitive_direction" if dir_ok is False else ("sensitive_significance" if sig_ok is False else "robust"))
        cmps[vn] = {"n_rows": len(vdf), "primary_p": _ropt(p0), "sensitivity_p": _ropt(p1), "effect_metric": en0, "primary_effect": _ropt(e0), "sensitivity_effect": _ropt(e1), "effect_delta": _ropt(e1 - e0) if (e0 is not None and e1 is not None and en0 == en1) else None, "significance_consistent": sig_ok, "direction_consistent": dir_ok, "robustness_verdict": verdict, "result": vr}
        if rec:
            rec.record_fact(f"sens.{name}.{vn}.p_value", _ropt(p1), "p", owner=f"sens_{name}")
            if e1 is not None: rec.record_fact(f"sens.{name}.{vn}.{en1}", _ropt(e1), "", owner=f"sens_{name}")
    out = sanitize_json({"status": "ok", "name": name, "alpha": alpha, "comparisons": cmps})
    if rec: rec.record_sensitivity(name, out)
    return out

# --- Publication-Grade Plotting & Automated Visual QA ---

def _cfg_fonts(texts: Sequence[Any]) -> str | None:
    global _CJK_CACHE
    if _CJK_CACHE is None: _CJK_CACHE = [c for c in CJK_CANDS if c in {f.name for f in fm.fontManager.ttflist}]
    has_cjk = any(CJK_RE.search(str(t)) for t in texts if t is not None)
    plt.rcParams["font.sans-serif"] = (_CJK_CACHE + LATIN_FONTS) if (has_cjk and _CJK_CACHE) else (LATIN_FONTS + _CJK_CACHE)
    return "CJK text detected but no CJK font installed." if (has_cjk and not _CJK_CACHE) else None

def _read_dpi(p: Path) -> Optional[tuple[int, int]]:
    try:
        d = p.read_bytes(); pos = 8
        if not d.startswith(b"\x89PNG\r\n\x1a\n"): return None
        while pos + 12 <= len(d):
            ln, ct = struct.unpack(">I", d[pos:pos + 4])[0], d[pos + 4:pos + 8]
            if ct == b"pHYs" and ln == 9:
                px, py, u = struct.unpack(">IIB", d[pos + 8:pos + 17])
                if u == 1: return (round(px * 0.0254), round(py * 0.0254))
            pos += 12 + ln
    except Exception: pass
    return None

def check_figure_png(png_path: str | Path, *, fig: plt.Figure | None = None, extra_warnings: Optional[Sequence[str]] = None, rec: ProvenanceRecorder | None = None) -> dict[str, Any]:
    """Automated visual QA: blank canvas, border clipping, DPI, and (with fig) text overlap & bounds."""
    p = Path(png_path); ovs, oob, ntxt = [], [], 0
    if fig is not None:
        fig.canvas.draw(); rnd = fig.canvas.get_renderer(); fbb = fig.get_window_extent(renderer=rnd)
        try: tb = fig.get_tightbbox(rnd); cbb = matplotlib.transforms.Bbox.union([fbb, tb.transformed(fig.dpi_scale_trans)]) if tb is not None else fbb
        except Exception: cbb = fbb
        ign, tmap = set(), {}
        for ax in fig.axes:
            for axis, lims, tr, tag in ((ax.xaxis, sorted(ax.get_xlim()), ax.get_xaxis_transform(), "xtick"), (ax.yaxis, sorted(ax.get_ylim()), ax.get_yaxis_transform(), "ytick")):
                for tk in axis.get_major_ticks() + axis.get_minor_ticks():
                    loc = tk.get_loc()
                    if loc < lims[0] - 1e-9 or loc > lims[1] + 1e-9: ign.update((tk.label1, tk.label2))
                    else:
                        anc = float(tr.transform((loc, 0.0) if tag == "xtick" else (0.0, loc))[0 if tag == "xtick" else 1])
                        for lb in (tk.label1, tk.label2): tmap[id(lb)] = (tag, id(ax), float(lb.get_rotation() or 0.0), anc)
        tboxes = []
        for txt in fig.findobj(match=matplotlib.text.Text):
            if txt in ign or not txt.get_visible() or not txt.get_text().strip(): continue
            try: bb = txt.get_window_extent(renderer=rnd)
            except Exception: continue
            if bb.width <= 0 or bb.height <= 0: continue
            tboxes.append((txt.get_text().strip()[:40], bb, tmap.get(id(txt)), float(txt.get_fontsize()) * float(fig.dpi) / 72.0))
            if bb.x0 < cbb.x0 - 2 or bb.y0 < cbb.y0 - 2 or bb.x1 > cbb.x1 + 2 or bb.y1 > cbb.y1 + 2: oob.append(txt.get_text().strip()[:40])
        ntxt = len(tboxes)
        for i in range(ntxt):
            li, bi, gi, fi = tboxes[i]
            for j in range(i + 1, ntxt):
                lj, bj, gj, fj = tboxes[j]
                if gi and gj and gi[0] == "xtick" and gj[0] == "xtick" and gi[1] == gj[1] and abs(gi[2]) >= 15.0 and abs(gj[2]) >= 15.0:
                    if abs(gi[3] - gj[3]) < 0.72 * max(fi, fj): ovs.append(f"'{li}' <-> '{lj}'")
                elif not (bi.x1 - 1.0 <= bj.x0 or bj.x1 - 1.0 <= bi.x0 or bi.y1 - 1.0 <= bj.y0 or bj.y1 - 1.0 <= bi.y0): ovs.append(f"'{li}' <-> '{lj}'")
                if len(ovs) >= 8: break
            if len(ovs) >= 8: break

    img = mpimg.imread(str(p)); h, w = int(img.shape[0]), int(img.shape[1])
    rgb = img[:, :, :3]; rgb = rgb / 255.0 if rgb.max() > 1.0 else rgb
    nw = np.any(rgb < 0.96, axis=2); ink = float(np.mean(nw))
    bw = max(2, min(4, h // 200)); bm = np.zeros((h, w), dtype=bool); bm[:bw, :] = bm[-bw:, :] = bm[:, :bw] = bm[:, -bw:] = True
    bink, dpi_m = float(np.mean(nw[bm])), _read_dpi(p)
    warns = [ws for ws in (extra_warnings or []) if ws]
    if ink < 0.008: warns.append(f"Nearly blank canvas (ink={ink:.4f}).")
    if bink > 0.05: warns.append(f"High border ink ({bink:.3f}); possible clipping.")
    if dpi_m and min(dpi_m) < 150: warns.append(f"Low DPI ({dpi_m}); recommend >=300.")
    if oob: warns.append(f"Text out of bounds: {oob[:5]}")
    if ovs: warns.append(f"Text overlaps: {ovs[:5]}")
    audit = sanitize_json({"png_path": str(p), "pixels": [w, h], "dpi": list(dpi_m) if dpi_m else None, "file_bytes": p.stat().st_size, "ink_ratio": round(ink, 4), "border_ink_ratio": round(bink, 4), "text_artists_checked": ntxt, "overlaps": ovs, "out_of_bounds": oob, "warnings": warns, "status": "ok" if not warns else "needs_visual_review"})
    if rec: rec.record_figure(audit)
    return audit

def _fsize(fs: Optional[tuple[float, float]], dw: float, dh: float) -> tuple[float, float]:
    return (float(fs[0]), float(fs[1])) if (fs and len(fs) == 2 and all(math.isfinite(float(v)) and 2.0 <= float(v) <= 24.0 for v in fs)) else (dw, dh)

def plot_chart(df: pd.DataFrame, kind: str, out_path: str | Path, *, x=None, y=None, hue=None, columns=None, col_a=None, col_b=None, target=None, group=None, id_col=None, level_a=None, level_b=None, method: str = "spearman", title=None, subtitle=None, xlabel=None, ylabel=None, figsize=None, rec: ProvenanceRecorder | None = None) -> dict[str, Any]:
    """Generate a 300-DPI Okabe-Ito chart (group/box/scatter/corr/hist/paired) + auto visual QA."""
    p = Path(out_path); p.parent.mkdir(parents=True, exist_ok=True)
    err_r = lambda st, w: {"status": st, "png_path": str(p), "warnings": [w]}
    sc_kw = {"edgecolors": "white", "linewidths": 0.35}
    lg_kw = {"frameon": True, "framealpha": 0.9}
    try:
        if kind in ("group", "box"):
            if not x or not y or x not in df.columns or y not in df.columns or x == y:
                return err_r("invalid_or_missing_column", f"Invalid group columns: {x}, {y}")
            sub = _clean_num_df(df, [y], [x])
            if sub.empty: return err_r("empty_data", "No valid rows.")
            grps = sorted(sub[x].astype(str).unique().tolist()); dlist = [sub.loc[sub[x].astype(str) == g, y].to_numpy(dtype=float) for g in grps]
            tt, st = title or f"{y} by {x}", subtitle or "Box: median & IQR | Points: observations | Diamond: mean ± 95% CI"
            fw = _cfg_fonts([tt, st, xlabel or x, ylabel or y] + grps); ml = max((len(g) for g in grps), default=0)
            fig, ax = plt.subplots(figsize=_fsize(figsize, min(max(6.8, 1.55 * len(grps) + 2.2), 12.5), 5.6 if (len(grps) > 5 or ml > 15) else 5.2), constrained_layout=True)
            pos = np.arange(1, len(grps) + 1)
            bp = ax.boxplot(dlist, positions=pos, widths=0.40, patch_artist=True, showfliers=False, medianprops={"color": "#111111", "linewidth": 1.8}, whiskerprops={"color": "#444444", "linewidth": 1.2}, capprops={"color": "#444444", "linewidth": 1.2})
            rng = np.random.default_rng(42)
            for i, (ptch, arr, px) in enumerate(zip(bp["boxes"], dlist, pos)):
                c = OKABE_ITO[i % len(OKABE_ITO)]; ptch.set(facecolor=c, alpha=0.28, edgecolor=c, linewidth=1.5)
                ax.scatter(np.full(len(arr), px) + rng.uniform(-0.13, 0.13, len(arr)), arr, color=c, alpha=0.65, s=22 if len(arr) <= 150 else 10, zorder=3, **sc_kw)
                m, sd = float(np.mean(arr)), (float(np.std(arr, ddof=1)) if len(arr) > 1 else 0.0)
                ci = (float(stats.t.ppf(0.975, df=len(arr) - 1)) if stats is not None else 1.959964) * sd / math.sqrt(len(arr)) if (len(arr) > 1 and sd > 0) else 0.0
                ax.errorbar(px + 0.24, m, yerr=ci if math.isfinite(ci) else 0.0, fmt="D", color="#111111", markersize=5, capsize=3.5, linewidth=1.3, zorder=4, label="Mean ± 95% CI" if i == 0 else None)
            rot = len(grps) > 5 or ml > 15; ax.set_xlim(0.45, len(grps) + 0.65); ax.set_xticks(pos)
            ax.set_xticklabels([f"{textwrap.fill(g, 16)}\n(n={len(a)})" for g, a in zip(grps, dlist)], rotation=22 if rot else 0, ha="right" if rot else "center")
            ax.set(xlabel=xlabel or x, ylabel=ylabel or y); ax.set_title(f"{tt}\n{st}", pad=10); ax.legend(loc="best", fontsize=8.8, **lg_kw)

        elif kind == "scatter":
            if not x or not y or x not in df.columns or y not in df.columns: return err_r("missing_column", f"Missing columns: {x}, {y}")
            uh = bool(hue and hue in df.columns and hue not in (x, y))
            sub = _clean_num_df(df, [x, y], keep_cols=[hue] if uh else ())
            if sub.empty: return err_r("empty_data", "No valid rows.")
            hl = []
            if uh: sub[hue] = sub[hue].where(sub[hue].notna(), "(Missing)").astype(str); hl = sorted(sub[hue].unique().tolist())
            tt = title or f"{y} vs {x} (n={len(sub)})"; fw = _cfg_fonts([tt, xlabel or x, ylabel or y, hue or ""] + hl)
            fig, ax = plt.subplots(figsize=_fsize(figsize, 8.4 if len(hl) > 5 else 7.2, 5.2), constrained_layout=True)
            if uh:
                for i, gv in enumerate(hl):
                    gdf = sub[sub[hue] == gv]
                    ax.scatter(gdf[x], gdf[y], color=OKABE_ITO[i % len(OKABE_ITO)], alpha=0.72, s=28 if len(gdf) <= 200 else 14, label=f"{gv} (n={len(gdf)})", **sc_kw)
            else: ax.scatter(sub[x], sub[y], color=OKABE_ITO[0], alpha=0.68, s=26 if len(sub) <= 250 else 12, label=f"Observations (n={len(sub)})", **sc_kw)
            xa, ya = sub[x].to_numpy(dtype=float), sub[y].to_numpy(dtype=float)
            if len(xa) >= 3 and np.std(xa, ddof=1) > 0:
                if stats is not None: sl, ic, rv, pv, _ = stats.linregress(xa, ya); tc = float(stats.t.ppf(0.975, df=len(xa) - 2))
                else: sl, ic = [float(v) for v in np.polyfit(xa, ya, 1)]; rv, pv, tc = float(np.corrcoef(xa, ya)[0, 1]), float("nan"), 1.959964
                if math.isfinite(sl) and math.isfinite(ic):
                    xg = np.linspace(np.min(xa), np.max(xa), 120); yg = ic + sl * xg
                    serr, ssx = np.sqrt(np.sum((ya - (ic + sl * xa)) ** 2) / (len(xa) - 2)), float(np.sum((xa - np.mean(xa)) ** 2))
                    if ssx > 0:
                        sel = serr * np.sqrt(1.0 / len(xa) + (xg - np.mean(xa)) ** 2 / ssx)
                        ax.plot(xg, yg, color="#222222", linewidth=1.8, label=f"OLS fit (r={f'{rv:.3f}' if math.isfinite(rv) else 'NA'}, p={f'{pv:.2e}' if math.isfinite(pv) else 'NA'})")
                        ax.fill_between(xg, yg - tc * sel, yg + tc * sel, color="#222222", alpha=0.12, label="95% CI of mean")
            ax.legend(title=hue if uh else None, fontsize=8.2 if len(hl) > 5 else 8.5, **lg_kw, **({"bbox_to_anchor": (1.02, 1.0), "loc": "upper left"} if len(hl) > 5 else {"loc": "best"}))
            ax.set(xlabel=xlabel or x, ylabel=ylabel or y); ax.set_title(tt, pad=10)

        elif kind == "corr":
            cols = list(dict.fromkeys(c for c in (columns if columns is not None else detect_numeric_columns(df)[:20]) if c in df.columns))
            if len(cols) < 2: return err_r("insufficient_columns", "Need >=2 numeric columns.")
            num = df[cols].apply(pd.to_numeric, errors="coerce"); vals = num.corr(method=method).to_numpy()
            if np.all(np.isnan(vals)): return err_r("empty_data", "Correlation matrix all-NaN.")
            tt = title or f"{method.title()} Correlation Matrix (n={len(num)}, complete={len(num.dropna())})"; fw = _cfg_fonts([tt] + cols)
            sz = max(5.8, 0.72 * len(cols) + 2.2)
            fig, ax = plt.subplots(figsize=_fsize(figsize, min(sz, 13.5), min(sz * 0.90, 11.5)), constrained_layout=True)
            im = ax.imshow(vals, cmap="coolwarm", vmin=-1.0, vmax=1.0, aspect="equal")
            fig.colorbar(im, ax=ax, fraction=0.046, pad=0.04).set_label(f"{method.title()} correlation")
            dc = [c if len(c) <= 22 else c[:19] + "..." for c in cols]; tfs = 8.2 if len(cols) >= 10 else 9.2
            ax.set_xticks(np.arange(len(cols))); ax.set_yticks(np.arange(len(cols)))
            ax.set_xticklabels(dc, rotation=35, ha="right", fontsize=tfs); ax.set_yticklabels(dc, fontsize=tfs); ax.grid(False)
            for sp in ax.spines.values(): sp.set_visible(True)
            cfs = max(6.0, min(8.8, 78.0 / max(len(cols), 1)))
            for i in range(len(cols)):
                for j in range(len(cols)):
                    if not np.isnan(vals[i, j]): ax.text(j, i, f"{vals[i, j]:.2f}", ha="center", va="center", color="white" if abs(vals[i, j]) > 0.58 else "#111111", fontsize=cfs)
            ax.set_title(tt, pad=10)

        elif kind == "hist":
            col = x or y
            if not col or col not in df.columns: return err_r("missing_column", f"Missing column: {col}")
            s = _fin_arr(df[col])
            if len(s) == 0: return err_r("empty_data", "No valid numeric data.")
            tt = title or f"Distribution of {col} (n={len(s)})"; fw = _cfg_fonts([tt, xlabel or col])
            fig, ax = plt.subplots(figsize=_fsize(figsize, 7.0, 4.8), constrained_layout=True)
            ax.hist(s, bins=1 if len(np.unique(s)) <= 1 else "auto", color=OKABE_ITO[0], alpha=0.65, edgecolor="white", linewidth=0.6)
            ax.axvline(float(np.mean(s)), color=OKABE_ITO[1], linestyle="--", linewidth=1.8, label=f"Mean = {float(np.mean(s)):.3g}")
            ax.axvline(float(np.median(s)), color=OKABE_ITO[2], linestyle="-", linewidth=1.8, label=f"Median = {float(np.median(s)):.3g}")
            ax.set(xlabel=xlabel or col, ylabel="Frequency (count)"); ax.set_title(tt, pad=10); ax.legend(fontsize=9.0, **lg_kw)

        elif kind == "paired":
            ext, err = _extract_paired(df, col_a=col_a or x if not id_col else None, col_b=col_b or y if not id_col else None, target=target or y if id_col else None, group=group or x if id_col else None, id_col=id_col, level_a=level_a, level_b=level_b)
            if err is not None: return {**err, "png_path": str(p), "warnings": [err.get("error") or err.get("status", "paired error")]}
            a, b, la, lb, uk = ext
            if len(a) == 0: return err_r("empty_data", "No complete pairs.")
            tt, dyl = title or f"Paired Comparison: {la} vs {lb} (n={len(a)} pairs)", str(target or uk if id_col else "Value")
            fw = _cfg_fonts([tt, la, lb, ylabel or dyl])
            fig, ax = plt.subplots(figsize=_fsize(figsize, 6.8, 5.0), constrained_layout=True)
            for va, vb in zip(a, b): ax.plot([0, 1], [va, vb], color="#888888", alpha=0.45, linewidth=0.9, zorder=2)
            ax.scatter(np.zeros(len(a)), a, color=OKABE_ITO[0], s=30, alpha=0.8, zorder=3, label=la, **sc_kw)
            ax.scatter(np.ones(len(b)), b, color=OKABE_ITO[1], s=30, alpha=0.8, zorder=3, label=lb, **sc_kw)
            ax.plot([0, 1], [float(np.mean(a)), float(np.mean(b))], color="#111111", marker="D", markersize=6.5, linewidth=2.0, zorder=4, label="Mean trajectory")
            ax.set_xlim(-0.35, 1.35); ax.set_xticks([0, 1]); ax.set_xticklabels([f"{la}\n(n={len(a)})", f"{lb}\n(n={len(b)})"])
            ax.set_ylabel(ylabel or dyl); ax.set_title(tt, pad=10); ax.legend(fontsize=8.8, loc="best", **lg_kw)
        else: return {"status": "unsupported_kind", "kind": kind, "png_path": str(p)}

        fig.savefig(p, dpi=300, bbox_inches="tight", pad_inches=0.20)
        audit = check_figure_png(p, fig=fig, extra_warnings=[fw] if fw else None, rec=rec)
        plt.close(fig); return audit
    except Exception as exc:
        plt.close("all"); return err_r("plot_error", f"Plot failed: {exc}")
