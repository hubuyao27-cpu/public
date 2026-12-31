#!/usr/bin/env python3
"""Profile Harbor case contract, task.md, tabular files, and read-only SQLite DBs.
Writes /app/work/case_brief.json and compact /app/work/case_brief.md.
"""
from __future__ import annotations

import argparse, csv, hashlib, importlib, json, math, platform, re, sqlite3, sys
from pathlib import Path
from typing import Any
from urllib.parse import quote

sys.dont_write_bytecode = True

SENTINELS = {""} | set("na n/a nan null none missing unknown -999 -9999 9999 99999 . - --".split())
CENS_RE = re.compile(r"^(?:<|<=|≤)\s*[\d.]|^nd$|^n\.d\.$|^blq$|^bdl$|^<?\s*lod$|^<?\s*loq$", re.I)
MAX_BYTES = 50 * 1024 * 1024
UMINUS = str.maketrans({"\u2212": "-", "\u2013": "-", "\u2014": "-", "\uff0d": "-"})
THOU_RE = re.compile(r"^[-+]?[1-9]\d{0,2}(?:,\d{3})+(?:\.\d+)?$")
UNIT_RE = re.compile(r"^\s*([-+]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][-+]?\d+)?)\s*([A-Za-z%°µμΩ/][A-Za-z0-9%°µμΩ/^._-]{0,14})\s*$")
FILE_RE = re.compile(r"(?:^/|[/\\]|\.(?:json|jsonl|ndjson|md|csv|tsv|png|jpg|jpeg|pdf|svg|txt|py|sql|html|xlsx|xls|sqlite|db)$)", re.I)
META_KEYS = {"required_fields", "optional_fields", "required", "properties", "additionalProperties", "type", "$schema", "title", "fields", "files", "required_files", "deliverables", "artifacts", "description", "format", "schema"}

def sanitize_json(o: Any) -> Any:
    if isinstance(o, dict): return {str(k): sanitize_json(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)): return [sanitize_json(v) for v in o]
    if isinstance(o, float): return o if math.isfinite(o) else None
    if isinstance(o, (bytes, bytearray, memoryview)): return f"<BLOB:{len(o)} bytes>"
    return o[:197] + "..." if (isinstance(o, str) and len(o) > 200) else o

def read_text_fb(p: Path, limit: int | None = None) -> tuple[str, str]:
    if limit is None:
        raw = p.read_bytes()
    else:
        with p.open("rb") as f: raw = f.read(limit + 1)
        if len(raw) > limit:
            raw = raw[:limit]; nl = raw.rfind(b"\n")
            if nl > 0: raw = raw[: nl + 1]
            else:
                while raw and (raw[-1] & 0xC0) == 0x80: raw = raw[:-1]
                if raw and (raw[-1] & 0x80): raw = raw[:-1]
    for enc in ("utf-8-sig", "utf-8", "gb18030", "cp1252", "latin1"):
        try: return enc, raw.decode(enc)
        except UnicodeDecodeError: pass
    return "latin1", raw.decode("latin1", errors="replace")

def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for ch in iter(lambda: f.read(65536), b""): h.update(ch)
    return h.hexdigest()

def probe_env() -> dict[str, Any]:
    pkgs = {}
    for n in ("numpy", "pandas", "scipy", "matplotlib", "statsmodels", "sklearn", "openpyxl"):
        try: pkgs[n] = getattr(importlib.import_module(n), "__version__", "installed")
        except Exception: pkgs[n] = None
    return {"python": platform.python_version(), "sqlite3_version": sqlite3.sqlite_version, "packages": pkgs}

def _delim(sample: str, suf: str) -> str:
    if suf.lower() == ".tsv": return "\t"
    ls = [ln for ln in sample.splitlines() if ln.strip()][:20]
    if not ls: return ","
    try: return csv.Sniffer().sniff("\n".join(ls), delimiters=",\t;|").delimiter
    except Exception:
        cnt = {d: ls[0].count(d) for d in (",", "\t", ";", "|")}
        b = max(cnt, key=cnt.get); return b if cnt[b] > 0 else ","

def _pfloat(v: str) -> float | None:
    s = v.strip().translate(UMINUS)
    if not s: return None
    if THOU_RE.match(s): s = s.replace(",", "")
    try:
        fv = float(s); return fv if math.isfinite(fv) else None
    except ValueError: return None

def profile_delimited(p: Path) -> dict[str, Any]:
    sz = p.stat().st_size
    info: dict[str, Any] = {"kind": "tabular_delimited", "path": str(p), "size_bytes": sz, "sha256": sha256_file(p)}
    if sz == 0: return {**info, "status": "empty_file", "row_count": 0, "columns": []}
    if sz > MAX_BYTES: return {**info, "status": "too_large_for_full_scan"}
    enc, sample = read_text_fb(p, 131072); sep = _delim(sample, p.suffix)
    info.update({"encoding": enc, "delimiter": sep})
    try:
        with p.open("r", encoding=enc, errors="replace", newline="") as f: rows = list(csv.reader(f, delimiter=sep))
    except Exception as exc: return {**info, "status": "csv_parse_error", "error": str(exc)}
    if not rows: return {**info, "status": "empty_table", "row_count": 0, "columns": []}
    hdr, data = [h.strip() for h in rows[0]], rows[1:]; nr, nc = len(data), len(hdr); cols = []
    for idx, col in enumerate(hdr):
        sents, ucnts, nums, vstrs, cens = {}, {}, [], [], 0
        for r in data:
            v = r[idx].strip() if idx < len(r) else ""; low = v.lower()
            if low in SENTINELS:
                k = "<EMPTY>" if v == "" else v; sents[k] = sents.get(k, 0) + 1
            elif CENS_RE.match(v) and _pfloat(v) is None: cens += 1
            else:
                vstrs.append(v); fv = _pfloat(v)
                if fv is not None: nums.append(fv)
                elif (um := UNIT_RE.match(v.translate(UMINUS))):
                    u = um.group(2).strip(); ucnts[u] = ucnts.get(u, 0) + 1
        nv, nn, nu = len(vstrs), len(nums), len(set(vstrs))
        it = "all_missing" if nv == 0 else "numeric" if nn == nv else "numeric_with_units" if (ucnts and nn + sum(ucnts.values()) >= max(1, int(0.8 * nv))) else "mixed_numeric_text" if nn > 0 else "categorical_or_text"
        cp: dict[str, Any] = {"name": col, "inferred_type": it, "n_valid": nv, "n_missing_or_sentinel": sum(sents.values()), "sentinel_breakdown": sents, "n_censored_or_lod": cens, "n_unique": nu, "candidate_key": bool(nr > 0 and nu == nr and not sents)}
        if ucnts:
            cp["detected_unit_suffixes"] = ucnts
            if len(ucnts) > 1 or (len(ucnts) == 1 and nn > 0): cp["mixed_units_suspected"] = True
        if nn > 0:
            sn = sorted(nums); m = nn // 2
            cp.update({"numeric_min": sn[0], "numeric_max": sn[-1], "numeric_median": (sn[m - 1] + sn[m]) / 2.0 if nn % 2 == 0 else sn[m], "n_zeros": sum(x == 0.0 for x in nums)})
            if nn < nv: cp["non_numeric_samples"] = [v[:80] for v in vstrs if _pfloat(v) is None][:5]
        else: cp["sample_values"] = [v[:80] for v in list(dict.fromkeys(vstrs))[:5]]
        cols.append(cp)
    return {**info, "status": "ok", "row_count": nr, "col_count": nc, "ragged_rows": sum(len(r) != nc for r in data), "exact_duplicate_rows": nr - len({tuple(c.strip() for c in r) for r in data}), "columns": cols, "sample_rows": [{k: v[:100] for k, v in zip(hdr, r)} for r in data[:3]]}

def profile_sqlite(p: Path) -> dict[str, Any]:
    info: dict[str, Any] = {"kind": "sqlite_database", "path": str(p), "size_bytes": p.stat().st_size, "sha256": sha256_file(p), "tables": []}
    if p.stat().st_size == 0: return {**info, "status": "empty_file", "error": "SQLite file is 0 bytes."}
    ep = quote(p.resolve().as_posix(), safe="/:"); conn, last_exc = None, None
    for uri in (f"file:{ep}?mode=ro", f"file:{ep}?mode=ro&immutable=1"):
        cand = None
        try:
            cand = sqlite3.connect(uri, uri=True); cand.execute("PRAGMA query_only = ON")
            cand.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchall(); conn = cand
            if "immutable=1" in uri: info["read_mode"] = "ro_immutable_fallback"
            break
        except Exception as exc:
            last_exc = exc
            if cand:
                try: cand.close()
                except Exception: pass
    if conn is None: return {**info, "status": "corrupt_or_unreadable_db" if isinstance(last_exc, sqlite3.DatabaseError) else "open_error", "error": str(last_exc)}
    try:
        cur = conn.cursor()
        objs = cur.execute("SELECT type, name, sql FROM sqlite_master WHERE type IN ('table','view') AND name NOT LIKE 'sqlite_%' ORDER BY type, name").fetchall()
        if not objs: return {**info, "status": "empty_database", "warning": "0 user tables/views."}
        for ot, name, ddl in objs:
            qn = '"' + name.replace('"', '""') + '"'
            try:
                cm = cur.execute(f"PRAGMA table_info({qn})").fetchall()
                rc = int(cur.execute(f"SELECT COUNT(*) FROM {qn}").fetchone()[0])
                ci = []
                for _, cn, ct, _, _, pk in cm:
                    qc = '"' + cn.replace('"', '""') + '"'
                    nnul = int(cur.execute(f"SELECT COUNT(*) FROM {qn} WHERE {qc} IS NULL OR TRIM(CAST({qc} AS TEXT))=''").fetchone()[0])
                    tc = {str(t): int(n) for t, n in cur.execute(f"SELECT typeof({qc}), COUNT(*) FROM {qn} GROUP BY typeof({qc})").fetchall()}
                    rec: dict[str, Any] = {"name": cn, "declared_type": ct or "", "primary_key": bool(pk), "n_null_or_blank": nnul, "sqlite_storage_types": tc}
                    if "text" in tc and (set(tc) & {"integer", "real"}): rec["mixed_storage_types"] = True
                    ci.append(rec)
                cnames = [c[1] for c in cm]
                samps = [sanitize_json(dict(zip(cnames, r))) for r in cur.execute(f"SELECT * FROM {qn} LIMIT 3").fetchall()]
                info["tables"].append({"object_type": ot, "name": name, "row_count": rc, "columns": ci, "ddl": ddl, "sample_rows": samps})
            except Exception as exc: info["tables"].append({"object_type": ot, "name": name, "error": str(exc)})
        info["status"] = "ok"
    except Exception as exc: info.update({"status": "corrupt_or_unreadable_db", "error": str(exc)})
    finally: conn.close()
    return info

def profile_json_any(p: Path, is_jsonl: bool) -> dict[str, Any]:
    info: dict[str, Any] = {"kind": "jsonl" if is_jsonl else "json", "path": str(p), "size_bytes": p.stat().st_size, "sha256": sha256_file(p)}
    if p.stat().st_size == 0: return {**info, "status": "empty_file", "row_count": 0}
    try:
        enc, txt = read_text_fb(p); info["encoding"] = enc
        if is_jsonl:
            recs, errs, keys = [], 0, []
            for ln in txt.splitlines():
                if not ln.strip(): continue
                try:
                    o = json.loads(ln)
                    if isinstance(o, dict):
                        recs.append(o); keys.extend(str(k) for k in o if str(k) not in keys)
                    else: errs += 1
                except Exception: errs += 1
            return {**info, "status": "ok", "row_count": len(recs), "parse_errors": errs, "columns": keys[:40], "sample_rows": [sanitize_json(r) for r in recs[:3]]}
        d = json.loads(txt)
        if isinstance(d, dict): return {**info, "status": "ok", "top_level_type": "object", "top_level_keys": list(d.keys())[:30]}
        if isinstance(d, list): return {**info, "status": "ok", "top_level_type": "array", "length": len(d), **({"item_keys": list(d[0].keys())[:30]} if d and isinstance(d[0], dict) else {})}
        return {**info, "status": "ok", "top_level_type": type(d).__name__}
    except Exception as exc: return {**info, "status": "parse_error", "error": str(exc)}

def profile_excel(p: Path) -> dict[str, Any]:
    info: dict[str, Any] = {"kind": "excel", "path": str(p), "size_bytes": p.stat().st_size, "sha256": sha256_file(p)}
    try:
        import pandas as pd  # type: ignore
        xl = pd.ExcelFile(p)
        sheets = [{"sheet": sn, "row_count": len(df := xl.parse(sn, dtype=str, keep_default_na=False, na_values=[""])), "col_count": len(df.columns), "columns": [str(c) for c in df.columns], "null_counts": {str(c): int(df[c].isna().sum()) for c in df.columns}} for sn in xl.sheet_names]
        return {**info, "status": "ok", "sheets": sheets}
    except Exception as exc: return {**info, "status": "excel_read_error", "error": str(exc)}

def _is_file(s: str) -> bool:
    st = s.strip(); return bool(st and " " not in st and FILE_RE.search(st))

def parse_contract_requirements(c: Any) -> tuple[list[str], list[str]]:
    rf, rfl = [], []
    if isinstance(c, list):
        for it in c:
            if isinstance(it, str): (rfl if _is_file(it) else rf).append(it)
            elif isinstance(it, dict):
                p = it.get("path") or it.get("file") or it.get("filename")
                if p: rfl.append(str(p))
                elif it.get("name"): (rfl if _is_file(str(it["name"])) else rf).append(str(it["name"]))
        return list(dict.fromkeys(rf)), list(dict.fromkeys(rfl))
    if not isinstance(c, dict): return [], []
    for fk in ("required_files", "files", "deliverables", "artifacts"):
        v = c.get(fk)
        if isinstance(v, list):
            for it in v:
                p = it if isinstance(it, str) else (it.get("path") or it.get("file") or it.get("filename") or it.get("name") if isinstance(it, dict) else None)
                if p: rfl.append(str(p))
        elif isinstance(v, dict):
            for k, val in v.items():
                rfl.append(str(val.get("path") or val.get("file") or val.get("filename") or k) if isinstance(val, dict) else (val if isinstance(val, str) and _is_file(val) else str(k)))
    for k in ("required_fields", "required"):
        if isinstance(c.get(k), list): rf.extend(str(x) for x in c[k])
    fld = c.get("fields")
    if isinstance(fld, dict): rf.extend(str(k) for k in fld)
    elif isinstance(fld, list): rf.extend(str(it["name"] if isinstance(it, dict) else it) for it in fld if isinstance(it, str) or (isinstance(it, dict) and it.get("name")))
    if isinstance(c.get("properties"), dict) and not rf: rf.extend(str(k) for k in c["properties"])
    if isinstance(c.get("schema"), dict):
        sf, sfl = parse_contract_requirements(c["schema"]); rf.extend(sf); rfl.extend(sfl)
    if not rf: rf.extend(str(k) for k in c if k not in META_KEYS)
    return list(dict.fromkeys(rf)), list(dict.fromkeys(rfl))

def render_brief_md(b: dict[str, Any]) -> str:
    c, env = b["contract"], b["environment"]
    pkgs = " ".join(f"{k}={v}" for k, v in env["packages"].items() if v)
    out = [f"# Case Brief: `{c['case_id']}`", f"- Required fields: `{c['required_fields']}` | Required files: `{c['required_files']}`", f"- Env: Py {env['python']} | SQLite {env['sqlite3_version']} | {pkgs}", "", "## Inputs"]
    for f in b["input_files"]:
        rel, k, sha = f["relative_path"], f.get("kind"), (f.get("sha256") or "")[:12]
        if k == "tabular_delimited":
            out.append(f"### `{rel}` ({f.get('row_count')}x{f.get('col_count')}, enc=`{f.get('encoding')}`, sep=`{repr(f.get('delimiter'))}`, dups={f.get('exact_duplicate_rows')}, sha={sha})")
            if f.get("status") != "ok": out.append(f"- Status: `{f.get('status')}` {f.get('error', '')}"); continue
            out.extend(["| Col | Type | V/M/LOD | Uniq | Range / Alerts |", "|---|---|---|---|---|"])
            for cp in f.get("columns", [])[:40]:
                al = ([f"[{cp['numeric_min']},{cp['numeric_max']}] 0s={cp.get('n_zeros',0)}"] if cp.get("numeric_min") is not None else [f"ex={cp['sample_values'][:3]}"] if cp.get("sample_values") else [])
                if cp.get("mixed_units_suspected"): al.append(f"MIXED_UNITS:{cp.get('detected_unit_suffixes')}")
                elif cp.get("detected_unit_suffixes"): al.append(f"units:{cp.get('detected_unit_suffixes')}")
                if cp.get("sentinel_breakdown"): al.append(f"sent:{dict(list(cp['sentinel_breakdown'].items())[:3])}")
                out.append(f"| `{cp['name']}` | {cp['inferred_type']} | {cp['n_valid']}/{cp['n_missing_or_sentinel']}/{cp['n_censored_or_lod']} | {cp['n_unique']} | {'; '.join(al)[:105]} |")
        elif k == "sqlite_database":
            out.append(f"### `{rel}` (SQLite, status=`{f.get('status')}`, sha={sha})")
            if f.get("error") or f.get("warning"): out.append(f"- Note: {f.get('error') or f.get('warning')}")
            for t in f.get("tables", [])[:15]:
                if t.get("error"): out.append(f"- `{t['name']}` ERROR: {t['error']}"); continue
                mc = [f"{x['name']}:{x['sqlite_storage_types']}" for x in t.get("columns", []) if x.get("mixed_storage_types")]
                out.append(f"- **{t['object_type']} `{t['name']}`** ({t['row_count']} rows)" + (f" | **TYPEOF_MIXED**: {', '.join(mc)}" if mc else ""))
                if t.get("ddl"): out.append(f"  - DDL: `{' '.join(str(t['ddl']).split())[:190]}`")
                if t.get("sample_rows"): out.append(f"  - Row0: `{json.dumps(t['sample_rows'][0], ensure_ascii=False)[:150]}`")
        elif k == "excel": out.append(f"- Excel `{rel}` (sheets={[s['sheet'] for s in f.get('sheets', [])[:8]]}, sha={sha})")
        elif k in ("json", "jsonl") and rel != "case.json": out.append(f"- {k.upper()} `{rel}` (status={f.get('status')}, sha={sha})")
        elif k == "text_or_other": out.append(f"- `{rel}` ({f.get('size_bytes')}B, sha={sha})" + (f" — `{f['preview']}`" if f.get("preview") else ""))
    if b.get("warnings"): out.extend(["", "## Warnings"] + [f"- {w}" for w in b["warnings"]])
    return "\n".join(out) + "\n"

def main() -> int:
    ap = argparse.ArgumentParser(description="Profile Harbor case contract, tabular files, and SQLite DBs.")
    ap.add_argument("--case", default="/input/case.json"); ap.add_argument("--task", default="/input/task.md")
    ap.add_argument("--input-dir", default="/input"); ap.add_argument("--out", default="/app/work/case_brief.json")
    ap.add_argument("--out-md", default=None)
    args = ap.parse_args()
    out_p, out_md = Path(args.out), Path(args.out_md) if args.out_md else Path(args.out).with_suffix(".md")
    out_p.parent.mkdir(parents=True, exist_ok=True); out_md.parent.mkdir(parents=True, exist_ok=True)

    case_obj, warns = {}, []
    cp, tp, idir = Path(args.case), Path(args.task), Path(args.input_dir)
    if cp.exists():
        try:
            d = json.loads(read_text_fb(cp)[1])
            if isinstance(d, dict): case_obj = d
            else: warns.append(f"Expected JSON object in {cp}, got {type(d).__name__}.")
        except Exception as exc: warns.append(f"Failed to parse {cp}: {exc}")
    else: warns.append(f"Case file not found: {cp}")
    task_prev = read_text_fb(tp)[1][:2000] if tp.exists() else ""
    if not tp.exists(): warns.append(f"Task markdown not found: {tp}")

    disc = []
    if idir.exists():
        for p in sorted(idir.rglob("*")):
            if not p.is_file(): continue
            rel, suf = str(p.relative_to(idir)).replace("\\", "/"), p.suffix.lower()
            if suf in (".csv", ".tsv", ".dat"): pr = profile_delimited(p)
            elif suf in (".sqlite", ".sqlite3", ".db"): pr = profile_sqlite(p)
            elif suf in (".xlsx", ".xls"): pr = profile_excel(p)
            elif suf in (".jsonl", ".ndjson"): pr = profile_json_any(p, True)
            elif suf == ".json": pr = profile_json_any(p, False)
            else:
                pr = {"kind": "text_or_other", "path": str(p), "size_bytes": p.stat().st_size, "sha256": sha256_file(p) if p.stat().st_size <= MAX_BYTES else None, "status": "listed"}
                if suf in (".md", ".txt", ".yaml", ".yml", ".sql") and rel != "task.md" and p.stat().st_size <= 65536:
                    pr["preview"] = " ".join(read_text_fb(p)[1].split())[:150]
            pr["relative_path"] = rel; disc.append(pr)
    else: warns.append(f"Input directory not found: {idir}")

    rc = case_obj.get("output_contract")
    if rc is None: rc = case_obj.get("expected_output") or {}
    rf, rfl = parse_contract_requirements(rc)
    brief = sanitize_json({"contract": {"case_id": case_obj.get("case_id") or case_obj.get("id") or "unknown", "title": case_obj.get("title") or case_obj.get("name") or "", "output_contract": rc, "required_fields": rf, "required_files": rfl, "case_keys": list(case_obj.keys())}, "environment": probe_env(), "task_preview": task_prev, "input_files": disc, "warnings": warns})
    out_p.write_text(json.dumps(brief, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    out_md.write_text(render_brief_md(brief), encoding="utf-8")

    tn = sum(f.get("kind") in ("tabular_delimited", "excel", "jsonl") for f in disc)
    sn = sum(f.get("kind") == "sqlite_database" for f in disc)
    print(f"[inspect_case] case_id={brief['contract']['case_id']} files={len(disc)} tabular={tn} sqlite={sn}")
    for f in disc[:12]:
        k = f.get("kind")
        if k == "tabular_delimited": print(f"  - CSV/TSV {f['relative_path']}: {f.get('row_count')}x{f.get('col_count')} dups={f.get('exact_duplicate_rows')} enc={f.get('encoding')}")
        elif k == "sqlite_database":
            tlist = [f"{t['name']}({t.get('row_count', '?')})" for t in f.get("tables", [])[:10]]
            print(f"  - SQLite {f['relative_path']}: status={f.get('status')} tables={tlist}")
    print(f"[inspect_case] wrote {out_p} & {out_md}")
    return 0

if __name__ == "__main__":
    sys.exit(main())
