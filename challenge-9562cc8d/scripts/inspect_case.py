#!/usr/bin/env python3
"""Case, contract, tabular/SQLite, and font inspector (Py3.10+)."""
from __future__ import annotations
import sys; sys.dont_write_bytecode = True
import argparse, csv, importlib.util, json, math, re, sqlite3, unicodedata
from pathlib import Path
import numpy as np, pandas as pd

MISS = {"","na","n/a","nan","null","none","missing","-","--"}
LOD = {"nd","n.d.","<lod","<loq","bdl","blq","n/d"}
SENT = {-999.0,-9999.0,9999.0,-99999.0}
CJK = re.compile(r"[\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]")
PAR = re.compile(r"[\(\[（【]\s*([^()\[\]（）【】]{1,20})\s*[\)\]）】]")
NRE = re.compile(r"num|event|pos|hit|case|count|阳|事件|分子",2)
DRE = re.compile(r"den|total|trial|tested|pop|分母|总数",2)
URE = re.compile(r"^(?:[munpμµkMG]?(?:g|mol|M|m|L|l|Pa|s)|%|°C|K|ppm|min|h|day)(?:/(?:[munpμµkMG]?[Ll]|mL|g|kg|s))?$")
CJK_F = ("Noto Sans CJK SC","Source Han Sans SC","WenQuanYi Micro Hei","Microsoft YaHei","SimHei","PingFang SC","DengXian","SimSun")
DC_K = {"canonical_unit","allowed_units","unit_col","allow_negative","duplicate_policy","numerator_col","denominator_col","rate_scale","pooled_mode","strata_col","figure_spec","target_width_mm","target_height_mm"}
SUF = (("_mg_l","mg/L"),("_ug_ml","ug/mL"),("_g_l","g/L"),("_mmol_l","mmol/L"),("_mpa","MPa"),("_kpa","kPa"),("_mm","mm"),("_cm","cm"),("_degc","°C"),("_pct","%"))
SK = {"type","description","title","additionalProperties","enum","default","examples"}
hcjk = lambda s: bool(s and CJK.search(str(s)))
vw = lambda s: sum(1.85 if unicodedata.east_asian_width(c) in ("W","F") else 1 for c in str(s))

def sf(v):
 try: f=float(v); return None if math.isnan(f) or math.isinf(f) else round(f,6)
 except Exception: return None

def cln(o):
 if isinstance(o,(float,np.floating)): return sf(o)
 if isinstance(o,np.integer): return int(o)
 if isinstance(o,np.bool_): return bool(o)
 if isinstance(o,dict): return {str(k):cln(v) for k,v in o.items()}
 return [cln(v) for v in o] if isinstance(o,(list,tuple)) else o

def walk_oc(n, pf=""):
 j = lambda k: f"{pf}.{k}" if pf else str(k)
 if isinstance(n,list): return [j(i) for i in n if isinstance(i,str)]
 if not isinstance(n,dict): return []
 for lk in ("required_fields","fields"):
  if isinstance(n.get(lk),list) and n[lk]: return [j(i) for i in n[lk]]
 src = n["properties"] if isinstance(n.get("properties"),dict) else (n["fields"] if isinstance(n.get("fields"),dict) else n)
 rq = set(map(str,n.get("required",()))) if isinstance(n.get("properties"),dict) and isinstance(n.get("required"),list) else set()
 out = []
 for k,v in src.items():
  if k in SK: continue
  if not rq or str(k) in rq: out.append(j(k))
  if isinstance(v,dict) and v: out += walk_oc(v,j(k))
  elif isinstance(v,list) and v and isinstance(v[0],dict): out += walk_oc(v[0],f"{j(k)}[]")
 return list(dict.fromkeys(out))

def walk_dc(o, out):
 if isinstance(o,dict):
  for k,v in o.items():
   if k in DC_K and v is not None: out.setdefault(k,v)
   if isinstance(v,dict) and k in ("data_contract","cleaning_contract","constraints","figure_spec","export_spec"): walk_dc(v,out)

def read_tab(p, mr):
 ex = p.suffix.lower()
 try:
  if ex in (".csv",".tsv"):
   for enc in ("utf-8-sig","utf-8","gb18030","latin1"):
    try: raw=p.read_text(enc)[:4096]; break
    except UnicodeDecodeError: pass
   sep = "\t" if ex==".tsv" else ","
   if ex==".csv":
    try: sep = csv.Sniffer().sniff(raw,",;\t|").delimiter
    except Exception: pass
   return pd.read_csv(p,sep=sep,encoding=enc,keep_default_na=False,nrows=mr,low_memory=False)
  if ex==".jsonl": return pd.DataFrame([json.loads(l) for i,l in enumerate(p.open(encoding="utf-8",errors="replace")) if i<mr and l.strip()])
  if ex==".json":
   o=json.loads(p.read_text("utf-8",errors="replace"))
   rows=o if isinstance(o,list) else next((o[k] for k in ("data","rows","records") if isinstance(o,dict) and isinstance(o.get(k),list)),None)
   return pd.DataFrame(rows[:mr]) if rows and isinstance(rows[0],dict) else None
  if ex in (".xlsx",".xls"): return pd.read_excel(p,nrows=mr,keep_default_na=False)
 except Exception: pass

def prof(df, nm, path, ex=None):
 nr=len(df); cjk=any(hcjk(c) for c in df.columns); mvw=max((vw(c) for c in df.columns),default=0)
 cols,nc,dc,uc=[],[],[],{}
 for c in df.columns:
  cs,s=str(c),df[c]; na=s.isna(); ss=s.astype(str).str.strip(); sl=ss.str.lower(); sp=ss.head(80).tolist()
  cjk=cjk or any(hcjk(v) for v in sp); mvw=max(mvw,max((vw(v) for v in sp if v),default=0))
  mm,lm=(~na)&sl.isin(MISS),(~na)&(sl.isin(LOD)|sl.str.match(r"^<\s*\d")); vm=~(na|mm|lm); sv=ss[vm]
  pn=pd.to_numeric(sv,errors="coerce"); nf=pn.isin([np.inf,-np.inf]); pf=pn[~nf]; vc=int(vm.sum())
  pm=PAR.search(cs); uh=pm[1].strip() if pm and not pm[1].strip().isdigit() else next((u for k,u in SUF if cs.lower().endswith(k)),None)
  ci={"name":cs,"unit":uh,"null":int(na.sum()),"miss":int(mm.sum()),"lod":int(lm.sum()),"nonfin":int(nf.sum()),"sent":0,"zero":0,"neg":0}
  if not vc: ci["type"]="empty"
  elif int(pf.notna().sum())/vc>=.85:
   nv=pf.dropna(); sm=nv.isin(SENT); cl=nv[~sm]
   ci.update(type="num" if int(pf.notna().sum())==vc else "mixed_num",sent=int(sm.sum()),dirty=vc-int(pn.notna().sum()),zero=int((cl==0).sum()),neg=int((cl<0).sum()))
   if len(cl): mn,mx=float(cl.min()),float(cl.max()); ci.update(n=len(cl),min=sf(mn),med=sf(cl.median()),max=sf(mx),dyn=sf(mx/mn) if mn>0 else None)
   if NRE.search(cs): nc.append(cs)
   if DRE.search(cs): dc.append(cs)
  else:
   ci["type"]="cat"; vt=sv.value_counts(); ci["top"]={str(k):int(v) for k,v in vt.head(6).items()}
   if re.search(r"unit|单位",cs,2) or (len(vt)<=10 and sum(bool(URE.match(str(k))) for k in vt.index)>=max(1,len(vt)//2)): uc[cs]={str(k):int(v) for k,v in vt.items()}
  cols.append(ci)
 return {"table":nm,"path":path,"rows":nr,"cols":df.shape[1],"dups":int(df.duplicated().sum()) if nr else 0,"cjk":cjk,"long_lbl":mvw>=16,"num_cands":nc,"den_cands":dc,"unit_cols":uc,"columns":cols,**(ex or {})}

def insp_sql(db, mr):
 out,con=[],sqlite3.connect(f"file:{db.resolve().as_posix()}?mode=ro",uri=True)
 try:
  con.execute("PRAGMA query_only=ON"); cur=con.cursor()
  for tn,_,ddl in cur.execute("SELECT name,type,sql FROM sqlite_master WHERE type IN ('table','view') AND name NOT LIKE 'sqlite_%' ORDER BY name").fetchall():
   try:
    qt='"'+tn.replace('"','""')+'"'; tot=cur.execute(f"SELECT COUNT(*) FROM {qt}").fetchone()[0]; mx={}
    for _,cn,*_ in cur.execute(f"PRAGMA table_info({qt})").fetchall():
     qc='"'+str(cn).replace('"','""')+'"'
     ts=[str(x[0]) for x in cur.execute(f"SELECT DISTINCT typeof({qc}) FROM {qt} LIMIT 8")]
     if sum(t!="null" for t in ts)>1: mx[str(cn)]=ts
    out.append(prof(pd.read_sql_query(f"SELECT * FROM {qt} LIMIT {mr}",con),f"{db.name}::{tn}",str(db),{"storage":"sqlite","total_rows":tot,"ddl":(ddl or "")[:160],"mixed_typeof":mx}))
   except Exception as e: out.append({"table":f"{db.name}::{tn}","storage":"sqlite","error":str(e)})
 finally: con.close()
 return out

def env_info():
 pk={p:(None if not importlib.util.find_spec(p) else getattr(__import__(p),"__version__","ok")) for p in ("pandas","numpy","scipy","matplotlib","PIL","pymupdf")}
 ck,sk=[],[]
 try:
  import matplotlib.font_manager as fm; av={f.name for f in fm.fontManager.ttflist}
  ck=[f for f in CJK_F if f in av]; sk=[f for f in ("DejaVu Sans","Arial","Liberation Sans") if f in av]
 except Exception: pass
 return {"py":sys.version.split()[0],"pkgs":pk,"cjk_fonts_available":ck,"sans_fonts_available":sk}

def to_md(b):
 c,e=b["case"],b["environment"]
 ls=[f"# Brief: `{c['case_id']}`",f"- OC: `{c['oc_keys']}` | paths: `{c['oc_paths'][:8]}`",f"- DC: `{json.dumps(c['data_contract'],ensure_ascii=False)}`",f"- CJK_req: `{b['cjk_required']}` | CJK_fonts: `{e['cjk_fonts_available'][:3]}`",""]
 for d in b["datasets"][:8]:
  if "error" in d: ls.append(f"- `{d['table']}` ERR:{d['error']}"); continue
  ls.append(f"## `{d['table']}` ({d['storage']}, n={d['rows']}, dups={d['dups']}, long={d['long_lbl']})")
  if d.get("mixed_typeof"): ls.append(f"- mixed typeof: `{d['mixed_typeof']}`")
  if d.get("num_cands") or d.get("den_cands"): ls.append(f"- num/den: `{d['num_cands']}` / `{d['den_cands']}`")
  if d.get("unit_cols"): ls.append(f"- unit_cols: `{d['unit_cols']}`")
  for x in d["columns"][:12]:
   fl=" ".join(f"{k}={x[k]}" for k in ("null","miss","lod","sent","nonfin","zero","neg","dirty") if x.get(k)) or "ok"
   ls.append(f"  - `{x['name']}`"+(f" [{x['unit']}]" if x.get("unit") else "")+f" ({x['type']}): {fl}"+(f" [{x['min']}..{x['max']}]" if "min" in x else ""))
 if b["docs"]: ls+=["","## Docs"]+[f"- `{x['rel']}`: {x['prev'][:90]}" for x in b["docs"][:3]]
 if b["cjk_required"] and not e["cjk_fonts_available"]: ls.append("\n> FONT ALERT: no CJK font; use ASCII & log `cjk_font_fallback`.")
 return "\n".join(ls[:78])+"\n"

def main():
 ap=argparse.ArgumentParser()
 for f,d in (("--input-dir","/input"),("--case",None),("--task",None),("--out","/app/work/case_brief.json"),("--md-out",None)): ap.add_argument(f,type=Path,default=Path(d) if d else None)
 ap.add_argument("--max-rows",type=int,default=50000); a=ap.parse_args()
 cp,tp,mp=a.case or a.input_dir/"case.json",a.task or a.input_dir/"task.md",a.md_out or a.out.with_suffix(".md")
 cm={"case_id":None,"oc_keys":[],"oc_paths":[],"data_contract":{},"lang":"en"}
 if cp.exists():
  try:
   o=json.loads(cp.read_text("utf-8",errors="replace")); ps=walk_oc(o.get("output_contract"))
   cm.update(case_id=o.get("case_id") or o.get("id"),oc_paths=ps,oc_keys=list(dict.fromkeys(p.split(".")[0].rstrip("[]") for p in ps))); walk_dc(o,cm["data_contract"])
  except Exception as e: cm["error"]=str(e)
 if tp.exists(): cm["lang"]="zh" if hcjk(tp.read_text("utf-8",errors="replace")) else "en"
 tabs,docs,files,skip=[],[],[],{p.resolve() for p in (cp,tp) if p.exists()}
 for p in (sorted(a.input_dir.rglob("*")) if a.input_dir.exists() else []):
  if not p.is_file(): continue
  rel=str(p.relative_to(a.input_dir)); files.append(rel); ex=p.suffix.lower()
  if p.resolve() in skip: continue
  if ex in (".db",".sqlite",".sqlite3"): tabs+=insp_sql(p,a.max_rows)
  elif ex in (".csv",".tsv",".json",".jsonl",".xlsx",".xls") and (df:=read_tab(p,a.max_rows)) is not None: tabs.append(prof(df,rel,str(p),{"storage":ex[1:]}))
  elif ex in (".md",".txt",".yaml",".yml"): docs.append({"rel":rel,"prev":p.read_text("utf-8",errors="replace").replace("\n"," ")[:220]})
 env=env_info(); b=cln({"case":cm,"environment":env,"files":files,"cjk_required":cm["lang"]=="zh" or any(t.get("cjk") for t in tabs),"datasets":tabs,"docs":docs})
 a.out.parent.mkdir(parents=True,exist_ok=True); a.out.write_text(json.dumps(b,indent=2,ensure_ascii=False,allow_nan=False),"utf-8")
 md=to_md(b); mp.write_text(md,"utf-8"); print(f"[inspect_case] id={cm['case_id']} tables={len(tabs)} cjk={b['cjk_required']} md={len(md.splitlines())}L"); return 0

if __name__=="__main__": raise SystemExit(main())
