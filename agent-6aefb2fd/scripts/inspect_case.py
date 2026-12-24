#!/usr/bin/env python3
"""Read-only profiler: contract, tables, SQLite & env."""
import argparse,csv,hashlib,importlib,json,math,platform,re,sqlite3,sys
from pathlib import Path
from urllib.parse import quote
sys.dont_write_bytecode=True

SENT={"",*"na n/a nan null none missing unknown -999 -9999 9999 99999 . - --".split()}
CENS=re.compile(r"^(?:<=?|≤)\s*[\d.]|^n\.?d\.?$|^b[ld]q$|^<?\s*lo[dq]$",re.I)
UM=str.maketrans("\u2212\u2013\u2014\uff0d","----")
TH=re.compile(r"^[-+]?[1-9]\d{0,2}(?:,\d{3})+(?:\.\d+)?$")
EU=re.compile(r"^[-+]?\d+,\d+$")
UN=re.compile(r"^\s*([-+]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][-+]?\d+)?)\s*([A-Za-z%°µμΩ/][\w%°µμΩ/^.-]{0,14})\s*$")
FRX=re.compile(r"(?:^/|[/\\]|\.(?:json[l]?|ndjson|md|csv|tsv|png|jpe?g|pdf|svg|txt|py|sql|html|xlsx?|sqlite|db)$)",re.I)
FKS={"required_files","files","deliverables","artifacts"}
SKS={"type","description","format","enum","default"}
MKS=FKS|SKS|{"required_fields","optional_fields","required","properties","additionalProperties","$schema","title","fields","schema","items"}
CJK="noto sans cjk|source han|wenquanyi|simhei|yahei|pingfang|heiti|droid sans|simsun|ar pl".split("|")
MAXB=50<<20
_D,_L,_S,_I=dict,list,str,isinstance

def clean_json(o):
 if _I(o,_D): return {_S(k):clean_json(v) for k,v in o.items()}
 if _I(o,(_L,tuple)): return [clean_json(v) for v in o]
 return (o if math.isfinite(o) else None) if _I(o,float) else f"<BLOB:{len(o)}B>" if _I(o,(bytes,bytearray)) else o[:197]+"..." if _I(o,_S) and len(o)>200 else o

def read_txt(p,lim=None):
 b=p.read_bytes() if lim is None else p.open("rb").read(lim+1)
 if lim and len(b)>lim:
  b=b[:lim]; i=b.rfind(b"\n")
  if i>0: b=b[:i+1]
  else:
   while b and b[-1]&192==128: b=b[:-1]
   if b and b[-1]&128: b=b[:-1]
 for e in ("utf-8-sig","utf-8","gb18030","cp1252","latin1"):
  try: return e,b.decode(e)
  except UnicodeDecodeError: pass
 return "latin1",b.decode("latin1","replace")

def sha256(p):
 h=hashlib.sha256()
 with p.open("rb") as f:
  for c in iter(lambda:f.read(65536),b""): h.update(c)
 return h.hexdigest()

def _pf(v,eu):
 s=v.strip().translate(UM); s=s.replace(",",".") if eu and EU.match(s) else s.replace(",","") if TH.match(s) else s
 try: x=float(s); return x if math.isfinite(x) else None
 except ValueError: return None
def _qt(s,q): x=(len(s)-1)*q; i=int(x); return s[i]+(s[min(i+1,len(s)-1)]-s[i])*(x-i)
def _isf(s): return bool(s and " " not in s and FRX.search(s))
def _fv(x): return next((x[k] for k in ("path","file","filename") if x.get(k)),None) if _I(x,_D) else None

def parse_contract(c,p=""):
 rf,fl=[],[]
 def put(s,f=0):
  if (t:=_S(s).strip()): (fl if f or _isf(t) else rf).append(t if f or _isf(t) else p+t)
 if _I(c,_L): [put(_fv(x) or (x.get("name") if _I(x,_D) else x or ""),bool(_fv(x))) for x in c]
 elif _I(c,_D):
  for k in FKS&c.keys():
   v=c[k]
   if _I(v,_L): [put(_fv(x) or (x.get("name") if _I(x,_D) else x or ""),1) for x in v if x]
   elif _I(v,_D): [put(_fv(w) or (w if _I(w,_S) and _isf(w.strip()) else rk),1) for rk,w in v.items()]
  lr=[_S(x) for k in ("required_fields","required") for x in (c.get(k) if _I(c.get(k),_L) else [])]
  fd,pr,sc=c.get("fields"),c.get("properties"),c.get("schema")
  lr+=_L(fd) if _I(fd,_D) else [_S(x.get("name") if _I(x,_D) else x) for x in (fd if _I(fd,_L) else []) if x and (not _I(x,_D) or x.get("name"))]
  if _I(pr,_D): lr=lr or _L(pr)
  rf+=[p+n for n in lr]
  for k,v in (pr.items() if _I(pr,_D) else ()):
   if k in lr and _I(v,_D) and {"properties","required","fields"}&v.keys(): a,b=parse_contract(v,f"{p}{k}."); rf+=a; fl+=b
  if _I(sc,_D): a,b=parse_contract(sc,p); rf+=a; fl+=b
  elif not lr and not _I(pr,_D):
   for k,v in c.items():
    if k not in MKS:
     rf.append(p+k)
     if _I(v,_D) and not SKS&v.keys(): a,b=parse_contract(v,f"{p}{k}."); rf+=a; fl+=b
 return _L(_D.fromkeys(rf)),_L(_D.fromkeys(fl))

def probe_env():
 pk={}
 for n in ("numpy","pandas","scipy","statsmodels","matplotlib","openpyxl","PIL"):
  try: pk[n]=getattr(importlib.import_module(n),"__version__","ok")
  except Exception: pk[n]=None
 try: from matplotlib import font_manager as fm; cjk=_L(_D.fromkeys(f.name for f in fm.fontManager.ttflist if any(h in f.name.lower() for h in CJK)))[:3]
 except Exception: cjk=[]
 return {"py":platform.python_version(),"sqlite":sqlite3.sqlite_version,"pkgs":pk,"has_cjk":bool(cjk),"cjk":cjk}

def prof_csv(p):
 sz=p.stat().st_size; d={"kind":"csv","path":_S(p),"size":sz,"sha256":sha256(p)}
 if not sz or sz>MAXB: return {**d,"status":"empty" if not sz else "too_large"}
 enc,smp=read_txt(p,131072); ls=[l for l in smp.splitlines() if l.strip()][:20]
 try: sep="\t" if p.suffix.lower()==".tsv" else csv.Sniffer().sniff("\n".join(ls),",\t;|").delimiter
 except Exception: sep=max(",\t;|",key=ls[0].count) if ls and set(ls[0])&set(",\t;|") else ","
 try: rows=_L(csv.reader(p.open("r",encoding=enc,errors="replace",newline=""),delimiter=sep))
 except Exception as e: return {**d,"status":"err","err":_S(e)}
 if not rows: return {**d,"status":"empty"}
 hdr,data=[h.strip() for h in rows[0]],rows[1:]; nr,cols=len(data),[]
 for i,c in enumerate(hdr):
  raw=[r[i].strip() if i<len(r) else "" for r in data]
  eu=any(EU.match(v.translate(UM)) and (len(v.split(",")[1])!=3 or v.lstrip("+-").startswith("0,")) for v in raw if "," in v)
  snt,uc,ns,vs,lod={},{},[],[],0
  for v in raw:
   if v.lower() in SENT: snt[v or "<E>"]=snt.get(v or "<E>",0)+1
   elif CENS.match(v) and _pf(v,eu) is None: lod+=1
   else:
    vs.append(v); x=_pf(v,eu)
    if x is not None: ns.append(x)
    elif (m:=UN.match(v.translate(UM))): uc[m[2]]=uc.get(m[2],0)+1
  nv,nn,nu=len(vs),len(ns),len(set(vs))
  t="empty" if not nv else "num" if nn==nv else "num_u" if uc and nn+sum(uc.values())>=max(1,int(.8*nv)) else "mixed" if nn else "cat"
  cp={"name":c,"type":t,"v":nv,"m":sum(snt.values()),"lod":lod,"u":nu,"pk":bool(nr and nu==nr and not snt and not lod)}
  if snt: cp["sent"]=snt
  if uc: cp["units"],cp["mixed_u"]=uc,len(uc)>1 or bool(nn)
  if ns:
   sn=sorted(ns); q1,q3=_qt(sn,.25),_qt(sn,.75); iq=q3-q1; cp.update(min=sn[0],max=sn[-1],med=_qt(sn,.5),z=sn.count(0))
   if nn>=4 and iq>0 and (no:=sum(x<q1-1.5*iq or x>q3+1.5*iq for x in sn)): cp["out"]=no
  cols.append(cp)
 return {**d,"enc":enc,"sep":sep,"status":"ok","rows":nr,"ncols":len(hdr),"dups":nr-len({tuple(x.strip() for x in r) for r in data}),"cols":cols}

def prof_db(p):
 sz=p.stat().st_size; d={"kind":"sqlite","path":_S(p),"size":sz,"sha256":sha256(p),"tables":[]}
 if not sz: return {**d,"status":"empty_file"}
 ep,cn,ex=quote(p.resolve().as_posix(),safe="/:"),None,None
 for q in ("?mode=ro","?mode=ro&immutable=1"):
  try: cn=sqlite3.connect(f"file:{ep}{q}",uri=True); cn.execute("PRAGMA query_only=ON"); cn.execute("SELECT 1 FROM sqlite_master LIMIT 1"); break
  except Exception as e: ex,cn=e,None
 if not cn: return {**d,"status":"corrupt_db" if _I(ex,sqlite3.DatabaseError) else "err","err":_S(ex)}
 try:
  cu=cn.cursor(); objs=cu.execute("SELECT type,name,sql FROM sqlite_master WHERE type IN('table','view')AND name NOT LIKE'sqlite_%'ORDER BY 1,2").fetchall()
  if not objs: return {**d,"status":"empty_db"}
  for ot,nm,ddl in objs:
   qn='"'+nm.replace('"','""')+'"'
   try:
    cm=cu.execute(f"PRAGMA table_info({qn})").fetchall(); rc=cu.execute(f"SELECT COUNT(*)FROM {qn}").fetchone()[0]
    ci=[{"name":n,"typeof":(tc:={_S(t):int(k) for t,k in cu.execute(f"SELECT typeof({qc}),COUNT(*)FROM {qn} GROUP BY 1")}),"mixed":"text" in tc and bool({"integer","real"}&tc.keys())} for _,n,_,_,_,_ in cm if (qc:='"'+n.replace('"','""')+'"')]
    d["tables"].append({"type":ot,"name":nm,"rows":rc,"cols":ci,"ddl":ddl})
   except Exception as e: d["tables"].append({"name":nm,"err":_S(e)})
  d["status"]="ok"
 except Exception as e: d.update(status="corrupt_db",err=_S(e))
 finally: cn.close()
 return d

def prof_other(p,sf):
 sz=p.stat().st_size; d={"path":_S(p),"size":sz,"sha256":sha256(p) if sz<=MAXB else None}
 try:
  if sf in (".xlsx",".xls"):
   import pandas as pd; xl=pd.ExcelFile(p)
   return {**d,"kind":"excel","status":"ok","sheets":[{"sheet":s,"rows":len(df:=xl.parse(s,dtype=str,keep_default_na=False,na_values=[""])),"cols":_L(map(_S,df.columns))} for s in xl.sheet_names]}
  if sf in (".jsonl",".ndjson",".json") and sz:
   e,t=read_txt(p); o=json.loads(t) if sf==".json" else None
   return {**d,"kind":sf[1:],"status":"ok","enc":e,"rows":len(o) if _I(o,_L) else sum(bool(l.strip()) for l in t.splitlines()) if sf!=".json" else None}
  return {**d,"kind":"other","status":"ok"}
 except Exception as e: return {**d,"kind":sf[1:] or "other","status":"err","err":_S(e)}

def to_md(b):
 c,ev=b["contract"],b["env"]; pk=" ".join(f"{k}={v}" for k,v in ev["pkgs"].items() if v)
 ls=[f"# `{c['case_id']}`",f"- F:`{c['required_fields']}` Files:`{c['required_files']}`",f"- Py{ev['py']} SQL{ev['sqlite']} CJK={','.join(ev['cjk'][:2]) or 'NONE'} {pk}",""]
 for f in b["input_files"]:
  rel,k,sh=f["rel"],f["kind"],(f.get("sha256") or "")[:8]
  if k=="csv":
   ls.append(f"## `{rel}` {f.get('rows')}x{f.get('ncols')} {f.get('enc')} sep={repr(f.get('sep'))} dup={f.get('dups')} {sh}")
   if f["status"]!="ok": ls.append(f"- `{f['status']}`"); continue
   ls+=["|Col|T|V/M/L|U|Alerts|","|---|---|---|---|---|"]
   for x in f["cols"][:25]:
    al=([f"[{x['min']},{x['max']}]z={x['z']}"] if "min" in x else [])+([f"o={x['out']}"] if x.get("out") else [])+([f"MU:{x['units']}"] if x.get("mixed_u") else [])+([f"s:{_D(_L(x['sent'].items())[:3])}"] if x.get("sent") else [])
    ls.append(f"|`{x['name']}`|{x['type']}|{x['v']}/{x['m']}/{x['lod']}|{x['u']}|{';'.join(al)[:60]}|")
  elif k=="sqlite":
   ls.append(f"## `{rel}` DB `{f['status']}` {sh}")
   for t in f.get("tables",[])[:12]:
    mc=[f"{x['name']}:{x['typeof']}" for x in t.get("cols",[]) if x.get("mixed")]
    ls.append(f"- `{t['name']}` {t.get('rows','?')}r"+(f" MIX:{mc}" if mc else "")+(f" ERR:{t['err']}" if "err" in t else ""))
    if t.get("ddl"): ls.append(f"  `{' '.join(t['ddl'].split())[:90]}`")
  elif rel!="case.json": ls.append(f"- {k} `{rel}` {f['size']}B {sh}")
 return "\n".join((ls+(["","## Warn"]+[f"- {w}" for w in b["warnings"][:4]] if b["warnings"] else []))[:77])+"\n"

def main():
 ap=argparse.ArgumentParser(); [ap.add_argument(f) for f in ("--case","--task","--out-md")]
 ap.add_argument("--input-dir",default="/input"); ap.add_argument("--out",default="/app/work/case_brief.json"); a=ap.parse_args()
 id_,op=Path(a.input_dir),Path(a.out); om=Path(a.out_md or op.with_suffix(".md"))
 op.parent.mkdir(parents=True,exist_ok=True); om.parent.mkdir(parents=True,exist_ok=True); co,ws={},[]
 try: d=json.loads(read_txt(Path(a.case or id_/"case.json"))[1]); co=d if _I(d,_D) else {}
 except Exception as e: ws.append(f"case.json:{e}")
 if not Path(a.task or id_/"task.md").exists(): ws.append("Missing task.md")
 disc=[{**(prof_csv(p) if p.suffix.lower() in (".csv",".tsv",".dat") else prof_db(p) if p.suffix.lower() in (".sqlite",".sqlite3",".db") else prof_other(p,p.suffix.lower())),"rel":_S(p.relative_to(id_)).replace("\\","/")} for p in (sorted(id_.rglob("*")) if id_.exists() else []) if p.is_file()]
 rc=co.get("output_contract"); rc=co.get("expected_output") or {} if rc is None else rc; rf,fl=parse_contract(rc)
 b=clean_json({"contract":{"case_id":co.get("case_id") or co.get("id") or "unknown","output_contract":rc,"required_fields":rf,"required_files":fl},"env":probe_env(),"input_files":disc,"warnings":ws})
 op.write_text(json.dumps(b,ensure_ascii=False,indent=1,allow_nan=False),"utf-8"); om.write_text(to_md(b),"utf-8")
 print(f"[inspect_case] id={b['contract']['case_id']} files={len(disc)} warns={len(ws)} -> {op}, {om}"); return 0

if __name__=="__main__": sys.exit(main())
