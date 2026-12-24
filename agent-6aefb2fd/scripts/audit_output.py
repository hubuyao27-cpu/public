#!/usr/bin/env python3
"""Advisory non-blocking auditor (ALWAYS exits 0)."""
import argparse, json, math, re, struct, sys
from pathlib import Path
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from inspect_case import clean_json, parse_contract, read_txt, sha256

PHP = (r"\bTODO\b", r"\bTBD\b", r"\bFIXME\b", r"lorem ipsum", r"\[insert\s+.*?\]", r"<fill\s+in.*?>", r"(?<![\\_^])\{\{\s*[A-Za-z_][\w.\- ]*\s*\}\}", r"\bPLACEHOLDER_[A-Z0-9_]+\b")
EXPH = {"placeholder", "todo", "tbd", "fixme", "...", "n/a_placeholder"}
AEL = {"uncertainty", "limitations", "anomalies", "exceptions", "change_records"}
SKREF = {"sources", "provenance", "data_sources", "evidence", "input_files", "source_path", "db_path"}
SKFK = {"seed", "dpi", "version", "year", "port", "http_status", "exit_code", "timestamp", "mtime", "size_bytes", "size"}
UM = str.maketrans("\u2212\u2013\u2014\uff0d", "----")
NUMR = re.compile(r"(?<![A-Za-z0-9_])([-+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:[eE][-+]?\d+)?)(\\%|%)?(?![0-9_])")
PATHR = re.compile(r"^(?:[A-Za-z]:[/\\]|/)?[^\s\"'<>|?*]+\.(?:md|csv|tsv|json[l]?|ndjson|png|jpe?g|pdf|svg|txt|py|sql|html|xlsx)$", re.I)

def loads_strict(tx): return json.loads(tx, parse_constant=lambda t: (_ for _ in ()).throw(ValueError(f"Non-RFC8259:{t}")))
def is_fin(v): return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)

def resf(s, od, wd):
  n = s.replace("\\", "/").strip()
  if n.startswith("/app/output/"): return od / n[12:]
  if n.startswith("/app/work/"): return wd / n[10:]
  if n.startswith("output/") and ((od / n[7:]).exists() or not (od / n).exists()): return od / n[7:]
  p = Path(s); return (p if p.exists() else od / Path(n).name) if p.is_absolute() or n.startswith("/") else od / n

def get_dot(o, path):
  for k in path.split("."):
    if isinstance(o, dict) and k in o: o = o[k]
    else: return 0, None
  return 1, o

def bad_refs(o, od, wd, out, pk=""):
  if pk in SKREF: return
  if isinstance(o, dict): [bad_refs(v, od, wd, out, str(k)) for k, v in o.items()]
  elif isinstance(o, list): [bad_refs(x, od, wd, out, pk) for x in o]
  elif isinstance(o, str) and PATHR.match(st := o.strip()) and not st.startswith(("http://", "https://", "/input/", "/app/work/")) and not resf(st, od, wd).exists(): out.append(st)

def find_ph(tx): return [m[0] for p in PHP for m in re.finditer(p, tx, re.I)][:8]
def find_ex_ph(o, pfx=""):
  if isinstance(o, dict): return [h for k, v in o.items() for h in find_ex_ph(v, f"{pfx}.{k}" if pfx else str(k))][:8]
  if isinstance(o, list): return [h for i, v in enumerate(o) for h in find_ex_ph(v, f"{pfx}[{i}]")][:8]
  return [f"{pfx}='{o.strip()}'"] if isinstance(o, str) and o.strip().lower() in EXPH else []

def get_nums(tx):
  ns = []
  for m in NUMR.finditer(tx.translate(UM)):
    try:
      v = float(m[1].replace(",", ""))
      if math.isfinite(v): ns.append(v); m[2] and ns.append(v / 100)
    except ValueError: pass
  return ns

def flat_facts(o, pfx="", out=None):
  out = {} if out is None else out
  if isinstance(o, dict):
    if is_fin(o.get("value")): out[pfx or "value"] = (float(o["value"]), str(o.get("unit", ""))); return out
    for k, v in o.items():
      kl, sub = str(k).lower(), f"{pfx}.{k}" if pfx else str(k)
      if kl in SKFK or kl.endswith(("_sha256", "warnings")): continue
      if is_fin(v): out[sub] = (float(v), "p" if re.search(r"(?:^|[._])(?:p_?val(?:ue)?|p_?adj|fdr|q_?val(?:ue)?)(?:$|[._])", kl) else "")
      elif isinstance(v, (dict, list)): flat_facts(v, sub, out)
  elif isinstance(o, list): [flat_facts(x, f"{pfx}[{i}]", out) for i, x in enumerate(o) if isinstance(x, dict)]
  return out

def num_ok(t, cs, u=""):
  for c in cs:
    if (t == 0 and (abs(c) < 1e-6 or (u == "p" and 0 < c <= .001))) or (u == "p" and abs(t) < .001 and 0 < c <= .001): return True
    tol = max(abs(t) * .05, 1e-4) if u == "p" and abs(t) < .05 else max(abs(t) * .02, 5e-4) if abs(t) < .05 else max(abs(t) * .015, .005)
    if abs(c - t) <= tol: return True
  return False

def check_png(p):
  m, iss = {"file": p.name}, []
  if not p.stat().st_size: return m, [("high", "0-byte PNG")]
  raw = p.read_bytes()
  if raw[:8] != b"\x89PNG\r\n\x1a\n": return m, [("high", "Bad PNG header")]
  dpi = None
  try:
    import numpy as np
    try:
      from PIL import Image
      with Image.open(p) as im:
        im.load(); d = im.info.get("dpi"); dpi = float(min(d[:2])) if d else None
        ra = im.convert("RGBA"); rgb = np.asarray(Image.alpha_composite(Image.new("RGBA", ra.size, (255,) * 4), ra).convert("RGB"), float) / 255
    except ImportError:
      import matplotlib.image as mpimg; off = 8
      while off + 12 <= len(raw):
        ln, ct = struct.unpack(">I4s", raw[off:off + 8])
        if ct == b"pHYs" and ln == 9: px, py, u = struct.unpack(">IIB", raw[off + 8:off + 17]); dpi = min(px, py) * .0254 if u == 1 else None; break
        if ct == b"IEND": break
        off += 12 + ln
      a = mpimg.imread(str(p)); rgb = a[:, :, :3].astype(float) / (255 if a[:, :, :3].max() > 1 else 1)
      if a.shape[2] == 4: al = a[:, :, 3:4].astype(float) / (255 if a[:, :, 3:4].max() > 1 else 1); rgb = rgb * al + 1 - al
    h, w = rgb.shape[:2]; m.update(w=int(w), h=int(h), dpi=round(dpi, 1) if dpi else None)
    if not dpi or dpi < 295: iss.append(("medium", f"DPI={m['dpi']}(<300)"))
    bg = np.median(np.vstack([rgb[0], rgb[-1]]), 0); ink = np.max(np.abs(rgb - bg), 2) > .04; ir = float(ink.mean()); m["ink"] = round(ir, 4)
    if ir < .008: iss.append(("medium", f"Blank(ink={ir:.4f})"))
    bm = np.zeros((h, w), bool); bm[:2] = bm[-2:] = bm[:, :2] = bm[:, -2:] = True; bi = float(ink[bm].mean()); m["border_2px"] = round(bi, 4)
    if bi > .03: iss.append(("medium", f"2px border ink={bi:.3f}"))
  except Exception as e: iss.append(("high", f"Unreadable:{e}"))
  return m, iss

def main():
  ap = argparse.ArgumentParser()
  for fl in ("--case", "--case-brief", "--facts"): ap.add_argument(fl)
  ap.add_argument("--output-dir", default="/app/output"); ap.add_argument("--work-dir", default="/app/work")
  ap.add_argument("--out", default="/app/work/audit_report.json"); a = ap.parse_args()
  od, wd, outp = Path(a.output_dir), Path(a.work_dir), Path(a.out); outp.parent.mkdir(parents=True, exist_ok=True)
  advs, chk = [], {}; adv = lambda s, ar, ms: advs.append({"severity": s, "area": ar, "message": ms})
  try:
    bp, bobj, cid, rf, rfl = (Path(a.case_brief) if a.case_brief else wd / "case_brief.json"), {}, None, [], []
    if a.case and Path(a.case).exists():
      try:
        co = json.loads(read_txt(Path(a.case))[1])
        if isinstance(co, dict): cid = co.get("case_id") or co.get("id"); rc = co.get("output_contract"); rf, rfl = parse_contract(co.get("expected_output") if rc is None else rc)
      except Exception as e: adv("warn", "case", str(e))
    if bp.exists():
      try:
        b = json.loads(read_txt(bp)[1])
        if isinstance(b, dict):
          bobj = b
          if not rf and not rfl and isinstance(b.get("contract"), dict): cid = cid or b["contract"].get("case_id"); rf, rfl = parse_contract(b["contract"].get("output_contract"))
      except Exception as e: adv("warn", "brief", str(e))
    rp, res = od / "result.json", {}
    if not rp.exists(): chk["result_ok"] = 0; adv("high", "result_json", "Missing result.json")
    else:
      try: p = loads_strict(read_txt(rp)[1]); res, chk["result_ok"] = (p, 1) if isinstance(p, dict) else ({}, 0); (not chk["result_ok"]) and adv("high", "result_json", "Root not object")
      except Exception as e: chk["result_ok"] = 0; adv("high", "result_json", f"Invalid JSON:{e}")
    if chk.get("result_ok"):
      gc = res.get("case_id")
      if (cid and cid != "unknown" and gc != cid) or gc in (None, ""): adv("high", "contract", f"case_id exp '{cid}' got '{gc}'")
      miss = [fp for fp in rf if not (ok := get_dot(res, fp))[0] or ok[1] is None or ok[1] in ("", {}) or (ok[1] == [] and fp.split(".")[-1] not in AEL)]
      chk.update(req_fields=rf, miss_fields=miss); miss and adv("high", "contract", f"Missing fields:{miss}")
      for mk, al, ae in (("status", ("status",), 0), ("sources", ("sources", "provenance", "data_sources", "evidence"), 0), ("uncertainty", ("uncertainty", "limitations", "anomalies", "exceptions"), 1), ("change_records", ("change_records", "cleaning_rules", "cleaning_audit", "reproducibility"), 1)):
        if not any(k in res and res[k] not in (None, "") and (ae or res[k] not in ([], {})) for k in al): adv("medium", "honesty", f"Missing '{mk}'")
      if (ph := find_ph(json.dumps(res, ensure_ascii=False)) + find_ex_ph(res)): adv("high", "placeholder", f"result.json:{ph[:5]}")
      br = []; bad_refs(res, od, wd, br); chk["broken_refs"] = br = list(dict.fromkeys(br)); br and adv("medium", "artifacts", f"Missing refs:{br[:5]}")
    mfl = [f for f in rfl if not (tp := resf(f, od, wd)).exists() or not tp.stat().st_size]; chk.update(req_files=rfl, miss_files=mfl); mfl and adv("high", "contract", f"Missing/empty files:{mfl}")
    rtxts = []
    for p in (sorted(od.rglob("*.md")) if od.exists() else []):
      tx = read_txt(p)[1]; rtxts.append(tx); (ph := find_ph(tx)) and adv("high", "placeholder", f"{p.name}:{ph[:5]}")
    rn, cn = get_nums("\n".join(rtxts)), get_nums("\n".join(rtxts) + "\n" + json.dumps(res, ensure_ascii=False))
    fc = [Path(a.facts)] if a.facts else ([wd / n for n in ("facts.json", "analysis_facts.json") if (wd / n).exists()] if wd.exists() else [])
    facts = {}
    for fp in fc:
      if not fp.exists(): adv("warn", "facts", f"Missing {fp}"); continue
      try: fo = loads_strict(read_txt(fp)[1]); flat_facts(fo["facts"] if isinstance(fo, dict) and isinstance(fo.get("facts"), dict) else fo, "", facts)
      except Exception as e: adv("warn", "facts", f"{fp.name}:{e}")
    mr, ur, ma, dr = [], [], [], []
    for fk, (fv, u) in facts.items():
      num_ok(fv, cn, u) and ma.append(fk)
      if rtxts:
        if num_ok(fv, rn, u): mr.append(fk)
        else:
          ur.append(f"{fk}={fv}"); cand = [(abs(c - fv) / abs(fv), c) for c in rn if abs(fv) >= .05 and fv * c > 0 and .015 < abs(c - fv) / abs(fv) <= .10]
          cand and dr.append(f"{fk}:{fv}~{min(cand)[1]}")
    nf = len(facts); rr = len(mr) / nf if rtxts and nf else None
    chk["backfill"] = {"n": nf, "comb": len(ma), "rep": len(mr) if rtxts else None, "rep_ratio": round(rr, 4) if rr is not None else None, "unmatched": ur[:12], "drift": dr[:6]}
    if rtxts and nf and rr < .8: adv("medium", "backfill", f"report backfill {len(mr)}/{nf}({rr:.0%}):{ur[:4]}")
    dr and adv("medium", "drift", f"Drift:{dr[:4]}")
    if (ef := [str(p.relative_to(od)).replace("\\", "/") for p in sorted(od.rglob("*")) if p.is_file() and not p.stat().st_size] if od.exists() else []): adv("high", "artifacts", f"0-byte:{ef}")
    pngs = []
    for p in (sorted(od.rglob("*.png")) if od.exists() else []):
      pm, pi = check_png(p); pm["issues"] = [m for _, m in pi]; pngs.append(pm); [adv(s, "visual", f"{p.name}:{ms}") for s, ms in pi]
    chk["pngs"] = pngs; sm, sc = [], 0
    for r in bobj.get("input_files") or []:
      sp, old = r.get("path"), r.get("sha256")
      if not sp or not old: continue
      p = Path(sp)
      if not p.exists(): adv("warn", "immutability", f"Missing {r.get('rel', sp)}"); continue
      sc += 1
      if sha256(p) != old: sm.append(r.get("rel", sp)); adv("high", "immutability", f"SHA changed:{r.get('rel', sp)}")
    chk["immutability"] = {"checked": sc, "modified": sm}
  except Exception as e: adv("warn", "internal", str(e))
  rep = {"mode": "advisory_non_blocking", "summary": {f"n_{k}": sum(x["severity"] == k for x in advs) for k in ("high", "medium", "warn")}, "checks": chk, "advisories": advs}
  outp.write_text(json.dumps(clean_json(rep), ensure_ascii=False, indent=2, allow_nan=False), "utf-8")
  s, bf = rep["summary"], chk.get("backfill", {})
  print(f"[audit_output] high={s['n_high']} med={s['n_medium']} warn={s['n_warn']} backfill={bf.get('rep','-')}/{bf.get('n',0)} pngs={len(chk.get('pngs',[]))} sha_mod={len(chk.get('immutability',{}).get('modified',[]))} -> {outp}")
  for x in advs[:10]: print(f"  [{x['severity'].upper()}] ({x['area']}) {x['message']}")
  return 0

if __name__ == "__main__": sys.exit(main())
