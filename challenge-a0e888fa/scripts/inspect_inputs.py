#!/usr/bin/env python3
"""Inspect /input/ files, create immutable SHA-256 snapshots, run post-decode audits, and emit brief."""
from __future__ import annotations
import sys
sys.dont_write_bytecode = True
import argparse,importlib.util,re,shutil
from pathlib import Path
from typing import Any,Dict,List,Optional
sys.path.insert(0,str(Path(__file__).resolve().parent))
from clean_engine import (
  AMBIGUOUS_DOMAIN_TOKENS,DEFAULT_MISSING_TOKENS,atomic_write_json,atomic_write_text,
  detect_encoding_with_audit,detect_mojibake,load_table,normalize_cell_text,
  parse_censored_value,parse_interval,parse_mean_sd,parse_number_and_unit,read_json_safe,sha256_file,
)
TABLE_EXTS={".csv",".tsv",".xlsx",".xlsm"}
BINARY_EXTS={".xlsx",".xlsm",".xls",".pdf",".png",".jpg",".jpeg",".gif",".webp",".zip",".gz",".tar",".docx",".pptx",".parquet",".sqlite",".db"}
DEC_COMMA_RE=re.compile(r"^[+-]?(?:[1-9]\d{0,2}(?:\.\d{3})+|\d+),\d{1,4}(?:\s*[A-Za-zμµ%°/·\-]+)?$")
EN_THOUS_RE=re.compile(r"^[+-]?\d{1,3}(?:,\d{3})+(?:\s*[A-Za-zμµ%°/·\-]+)?$")
def parse_output_contract(case_data:Optional[Dict[str,Any]])->Dict[str,Dict[str,Any]]:
  """Normalize Harbor case.json output_contract (dict/list/JSON Schema/nested containers/sibling keys)."""
  if not isinstance(case_data,dict) or not case_data.get("output_contract"):return{}
  out:Dict[str,Dict[str,Any]]={}
  pext=(".csv",".tsv",".md",".json",".txt",".jsonl",".xlsx")
  skip={"description","notes","version","title","type","$schema","additionalProperties"}
  cont={"fields","files","outputs","deliverables","result_fields","properties","schema","required_files","required_fields","required"}
  is_p=lambda v:v.lower().endswith(pext) or "/" in v or "\\" in v
  def _add(nm:str,sp:Any,dr:bool=True)->None:
    if not nm or nm in skip:return
    if isinstance(sp,dict):
      v=sp.get("value") or sp.get("path") or sp.get("filename")
      rt=str(sp.get("type") or "").lower()
      out[nm]={"type":"path" if rt in("path","file","filepath","file_path") else (rt or("path" if isinstance(v,str) and is_p(v) else "string")),"value":v,"required":bool(sp.get("required",dr))}
    elif isinstance(sp,str):
      ip=is_p(sp);out[nm]={"type":"path" if ip else "string","value":sp if ip else None,"required":dr}
  def _req(nm:str,fp:bool=False)->None:
    if not nm or nm in skip:return
    tgt=nm if(not fp or nm in out) else (Path(nm).stem or nm)
    if tgt in out:
      out[tgt]["required"]=True
      if fp:out[tgt]["type"],out[tgt]["value"]="path",out[tgt].get("value") or nm
    else:
      ip=fp or is_p(nm);out[tgt]={"type":"path" if ip else "string","value":nm if ip else None,"required":True}
  def _walk(obj:Any)->None:
    if isinstance(obj,list):
      for i,it in enumerate(obj):
        if isinstance(it, dict): _add(str(it.get("name") or it.get("key") or it.get("field") or (Path(it["path"]).stem if isinstance(it.get("path"), str) else f"field_{i}")), it)
        elif isinstance(it,str):_req(it,is_p(it))
      return
    if not isinstance(obj,dict):return
    if isinstance(obj.get("schema"),dict):_walk(obj["schema"])
    if isinstance(obj.get("properties"),dict):
      rl=obj.get("required") if isinstance(obj.get("required"),list) else None
      for k,v in obj["properties"].items():_add(str(k),v,rl is None)
    for ck in("fields","files","outputs","deliverables","result_fields"):
      sub=obj.get(ck)
      if isinstance(sub,dict):
        if any(k in cont for k in sub):_walk(sub)
        else:
          for k,v in sub.items():
            if isinstance(v,dict) and not any(x in v for x in("type","value","path","filename","required")) and any(isinstance(vv,(str,dict,list)) for vv in v.values()):_walk(v)
            else:_add(str(k),v)
      elif isinstance(sub,list):
        for i,it in enumerate(sub):
          if isinstance(it, dict): _add(str(it.get("name") or it.get("key") or it.get("field") or (Path(it["path"]).stem if isinstance(it.get("path"), str) else f"file_{i}")), it)
          elif isinstance(it,str):_req(it,ck=="files" or is_p(it))
    for fn in(obj.get("required_files") or[]):
      if isinstance(fn,str):_req(fn,True)
    for rk in("required_fields","required"):
      for fn in(obj.get(rk) or[]):
        if isinstance(fn,str):_req(fn,False)
    for k,v in obj.items():
      if k not in cont and k not in skip:_add(str(k),v)
  _walk(case_data["output_contract"])
  return out
def classify_file(p:Path)->str:
  nm,ext=p.name.lower(),p.suffix.lower()
  if nm=="case.json":return "case_meta"
  if nm=="task.md":return "task_prompt"
  if any(k in nm for k in("dict","schema","glossary","field","字典")):return "dictionary" if ext not in TABLE_EXTS else "data_table_or_dictionary"
  if any(k in nm for k in("rule","qc","unit","workorder","order","规则","工单")):return "rules_or_workorder" if ext not in TABLE_EXTS else "data_table_or_rules"
  return "data_table" if ext in TABLE_EXTS else ("json_asset" if ext==".json" else ("binary_asset" if ext in BINARY_EXTS else "other_doc"))
def _cap(d:Dict[str,int],lim:int=20)->Dict[str,int]:
  if len(d)<=lim:return d
  od=sorted(d.items(),key=lambda kv:(-kv[1],kv[0]))
  out=dict(od[:lim]);out["__other_unique_keys__"]=len(od)-lim;return out
def _profile_table(p:Path,info:Dict[str,Any],sheet:Optional[str]=None)->Dict[str,Any]:
  hdrs,rows=info["headers"],info["rows"]
  seen,edups=set(),0
  for r in rows:
    k=tuple(normalize_cell_text(c) for c in r)
    if k in seen:edups+=1
    else:seen.add(k)
  cols=[]
  for ci,h in enumerate(hdrs):
    ne=zc=nc=bl=au=msd=iv=inv=um=mj=dc=0
    mh:Dict[str,int]={};iu:Dict[str,int]={};amb:Dict[str,int]={};smp:List[str]=[]
    for r in rows:
      raw=r[ci] if ci<len(r) else ""
      if any(ch in raw for ch in("\ufeff","\u200b","\u200c","\u200d","\u00a0","\u3000","\x00")):inv+=1
      if "\u2212" in raw or "\u2013" in raw:um+=1
      if detect_mojibake(raw):mj+=1
      nv=normalize_cell_text(raw)
      if len(smp)<5 and nv and nv not in smp:smp.append(nv[:80])
      if nv in AMBIGUOUS_DOMAIN_TOKENS:amb[nv]=amb.get(nv,0)+1
      if not nv:mh["<blank>"]=mh.get("<blank>",0)+1;continue
      ne+=1
      if nv.lower() in DEFAULT_MISSING_TOKENS:mh[nv]=mh.get(nv,0)+1;continue
      cs=parse_censored_value(nv)
      if cs:
        if cs[0]=="below_lod":bl+=1;mh["<LOD_pattern>"]=mh.get("<LOD_pattern>",0)+1
        else:au+=1;mh[">ULOQ_pattern>"]=mh.get(">ULOQ_pattern>",0)+1
        continue
      if parse_mean_sd(nv):msd+=1;continue
      if parse_interval(nv):iv+=1;continue
      if DEC_COMMA_RE.match(nv) and not EN_THOUS_RE.match(nv):dc+=1
      dec,u,_=parse_number_and_unit(nv,require_known_unit=True)
      if dec is not None:
        nc+=1
        if dec==0:zc+=1
        if u:iu[u]=iu.get(u,0)+1
    ce:Dict[str,Any]={"column":h,"total_rows":len(rows),"non_empty":ne,"numeric_parseable":nc,"literal_zero_count":zc,"below_lod_count":bl,"above_uloq_count":au,"missing_token_hits":_cap(mh),"inline_units":_cap(iu),"invisible_char_hits":inv,"samples":smp}
    for k,v in(("mean_sd_count",msd),("interval_count",iv),("unicode_minus_hits",um),("mojibake_hits",mj),("decimal_comma_candidates",dc)):
      if v:ce[k]=v
    if amb:ce["ambiguous_domain_tokens"]=_cap(amb)
    cols.append(ce)
  res:Dict[str,Any]={"file":p.name,"encoding":info["encoding"],"encoding_audit":info.get("encoding_audit") or{},"delimiter":info["delimiter"],"row_count":len(rows),"col_count":len(hdrs),"headers":hdrs,"exact_duplicate_row_count":edups,"ragged_row_total":len(info["ragged_rows"]),"ragged_rows":info["ragged_rows"][:20],"warnings":info["warnings"][:30],"columns":cols}
  if sheet:res["sheet_name"]=sheet
  if info.get("sheet_names"):res["sheet_names"]=info["sheet_names"]
  if info.get("skipped_preamble_rows"):res["skipped_preamble_rows"]=info["skipped_preamble_rows"]
  return res
def profile_table_file(p:Path)->List[Dict[str,Any]]:
  if p.suffix.lower() in(".xlsx",".xlsm"):
    f=load_table(p);shs=f.get("sheet_names") or[]
    return[_profile_table(p,f,shs[0] if shs else None)]+[_profile_table(p,load_table(p,sheet_name=s),s) for s in shs[1:10]]
  return[_profile_table(p,load_table(p))]
def _looks_delim(txt:str)->bool:
  lns=[ln for ln in txt.splitlines() if ln.strip() and not ln.lstrip().startswith("#")][:10]
  return len(lns)>=2 and any(lns[0].count(d)>=1 and sum(1 for ln in lns if ln.count(d)==lns[0].count(d))>=max(2,len(lns)-1) for d in("\t",",",";","|"))
def _snip(p:Path,mx:int)->Dict[str,Any]:
  e,t,w,a=detect_encoding_with_audit(p.read_bytes());tr=len(t)>mx
  return{"encoding":e,"encoding_audit":a,"total_chars":len(t),"truncated":tr,"warnings":w,"text":t[:mx]+("\n...[truncated]" if tr else "")}
def _render_brief(prof:Dict[str,Any])->str:
  lns=[
    f"# Case Inspection Brief (`{prof['case_id']}`)", "",
    f"- **Files**: `{prof['file_count']}` snapshotted | **Tables**: `{len(prof['tables'])}` | **Unreadable**: `{len(prof['unreadable_files'])}`",
    f"- **Output contract**: `{list((prof.get('output_contract') or {}).keys())}`",
    f"- **Policy**: {prof['policy_reminder']}", "", "## Encoding & Post-Decode Audit",
  ]
  bad=(prof.get("encoding_audit") or{}).get("files_with_issues") or[]
  if not bad and not prof["unreadable_files"]:lns.append("- Healthy across all decoded files (0 NUL, 0 U+FFFD, 0 C0/C1 controls, 0 residual BOM, 0 mojibake).")
  else:
    lns.extend(f"- `{it['file']}` (`enc={it['encoding']}`, `bom={it.get('bom')}`): `{', '.join(it['issues'])}`" for it in bad[:20])
    lns.extend(f"- UNREADABLE `{u['relpath']}`: `{u['error']}`" for u in prof["unreadable_files"][:10])
  lns.extend(["","## Tables & Ambiguous Domain Token Alerts"])
  for t in prof["tables"]:
    if "error" in t: lns.append(f"- ERROR `{t['file']}`: `{t['error']}`"); continue
    st = f"[{t['sheet_name']}]" if t.get("sheet_name") else ""
    lns.append(f"- **`{t['file']}{st}`**: `{t['row_count']}`x`{t['col_count']}` | `enc={t['encoding']}` `delim={t['delimiter']!r}` dups=`{t['exact_duplicate_row_count']}` ragged=`{t['ragged_row_total']}` | headers=`{t['headers']}`")
    amb = [f"{c['column']}={list(c['ambiguous_domain_tokens'])}" for c in t["columns"] if c.get("ambiguous_domain_tokens")]
    if amb: lns.append(f"  - **AMBIGUOUS TOKENS (verify before blanking)**: `{', '.join(amb[:8])}`")
    iu = [f"{c['column']}={list(c['inline_units'])[:4]}" for c in t["columns"] if c.get("inline_units")]
    if iu: lns.append(f"  - Inline units: `{', '.join(iu[:8])}`")
    sc = [f"{c['column']}(±={c.get('mean_sd_count', 0)},range={c.get('interval_count', 0)})" for c in t["columns"] if c.get("mean_sd_count") or c.get("interval_count")]
    if sc: lns.append(f"  - Structured `±`/interval cells: `{', '.join(sc[:8])}`")
  docs=[k for k in(prof.get("docs_and_meta") or{}) if k not in("case_json","task_md")]
  if docs: lns.extend(["", "## Auxiliary Docs & Rules", f"- `{docs}`"])
  return "\n".join(lns)+"\n"
def main()->int:
  ap=argparse.ArgumentParser(description="Inspect /input/ files, create snapshots, and run post-decode audit.")
  ap.add_argument("--input-dir",default="/input");ap.add_argument("--work-dir",default="/app/work");ap.add_argument("--case",default="");ap.add_argument("--task",default="")
  args=ap.parse_args()
  in_dir,wdir=Path(args.input_dir),Path(args.work_dir)
  snap=wdir/"snapshots";snap.mkdir(parents=True,exist_ok=True)
  if not in_dir.exists():
    atomic_write_json(wdir / "case_profile.json", {"status": "error", "error": f"missing_input_dir:{in_dir}"})
    print(f"ERROR: input directory not found: {in_dir}"); return 1
  snaps,unreadable,tables,meta,eauds=[],[],[],{},{}
  cid,contract,oroot="UNKNOWN_CASE",{},"/app/output"
  def _lcase(p:Path,kn:str)->None:
    nonlocal cid,contract,oroot
    eauds[kn]=detect_encoding_with_audit(p.read_bytes())[3]
    cd=read_json_safe(p);cid=str(cd.get("case_id") or cd.get("id") or cid)
    contract,oroot,meta["case_json"]=parse_output_contract(cd),str(cd.get("output_root") or oroot),cd
  if args.case and Path(args.case).exists():
    try:_lcase(Path(args.case),Path(args.case).name)
    except Exception as e:meta["case_json_error"]=str(e)
  if args.task and Path(args.task).exists():
    try:sn=_snip(Path(args.task),8000);meta["task_md"],eauds[Path(args.task).name]=sn,sn["encoding_audit"]
    except Exception as e:meta["task_md_error"]=str(e)
  for p in sorted(x for x in in_dir.rglob("*") if x.is_file()):
    rel=str(p.relative_to(in_dir)).replace("\\","/")
    ext,kind,dst=p.suffix.lower(),classify_file(p),snap/p.relative_to(in_dir)
    try:
      dst.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(p,dst)
      fb,fs=p.stat().st_size,sha256_file(p)
      snaps.append({"relpath":rel,"snapshot_path":str(dst),"bytes":fb,"sha256":fs,"kind":kind})
    except OSError as exc:
      err = f"os_error:{exc}"; unreadable.append({"relpath": rel, "kind": kind, "error": err})
      snaps.append({"relpath":rel,"snapshot_path":None,"bytes":None,"sha256":None,"kind":kind,"error":err});continue
    if ext in TABLE_EXTS:
      try:
        tl=profile_table_file(p);tables.extend(tl)
        if tl and tl[0].get("encoding_audit"):eauds[rel]=tl[0]["encoding_audit"]
      except Exception as e:tables.append({"file":p.name,"relpath":rel,"error":str(e)})
      if kind in("data_table_or_dictionary","data_table_or_rules") and ext not in BINARY_EXTS:
        try:meta[rel]=_snip(p,4000)
        except Exception as e: meta[f"{rel}_error"] = str(e)
    elif ext in BINARY_EXTS:meta[rel]={"kind":kind,"binary_asset":True,"bytes":fb}
    elif p.name.lower()=="case.json" and "case_json" not in meta:
      try:_lcase(p,rel)
      except Exception as e:meta["case_json_error"]=str(e)
    elif p.name.lower()=="task.md" and "task_md" not in meta:
      try:sn=_snip(p,8000);meta["task_md"],eauds[rel]=sn,sn["encoding_audit"]
      except Exception as e:meta["task_md_error"]=str(e)
    elif kind in("dictionary","rules_or_workorder","json_asset"):
      try:
        eauds[rel]=detect_encoding_with_audit(p.read_bytes())[3]
        if ext==".json":
          obj=read_json_safe(p)
          ist=(isinstance(obj,list) and bool(obj) and isinstance(obj[0],dict)) or(isinstance(obj,dict) and any(isinstance(obj.get(k),list) and obj.get(k) and isinstance(obj[k][0],dict) for k in("rows","records","data","items","table")))
          if ist and kind=="json_asset":tables.extend(profile_table_file(p))
          else:meta[rel]=obj
        else:meta[rel]=_snip(p,6000)
      except Exception as e: meta[f"{rel}_error"] = str(e)
    elif ext in(".txt",".dat",".md",".yaml",".yml"):
      try:
        _,txt,_,aud=detect_encoding_with_audit(p.read_bytes());eauds[rel]=aud
        if ext in(".txt",".dat") and _looks_delim(txt):tables.extend(profile_table_file(p))
        else:meta[rel]=_snip(p,4000)
      except Exception as e: meta[f"{rel}_error"] = str(e)
  bad=[{"file":f,"encoding":a.get("encoding"),"bom":a.get("bom"),"issues":a.get("issues") or[]} for f,a in sorted(eauds.items()) if not a.get("healthy",True)]
  rmap={t["file"]:t["ragged_row_total"] for t in tables if t.get("ragged_row_total")}
  prof={
    "case_id":cid,"input_dir":str(in_dir),"work_dir":str(wdir),"output_root":oroot,"output_contract":contract,
    "file_count":len(snaps),"snapshots":snaps,"unreadable_files":unreadable,
    "encoding_audit":{"files_audited":len(eauds),"all_healthy":(not bad and not unreadable and not rmap),"files_with_issues":bad,"ragged_rows_by_table":rmap,"unreadable_file_count":len(unreadable),"per_file":eauds},
    "tables":tables,"docs_and_meta":meta,
    "runtime_capabilities":{"python_version":sys.version.split()[0],"python_modules":{m:importlib.util.find_spec(m) is not None for m in("openpyxl","pandas","numpy","scipy","yaml")}},
    "policy_reminder":"NEVER impute missing/invalid values or infer population statistics. Verify ambiguous tokens ('Na', 'None', '-999', 'ND') against the data dictionary before blanking.",
  }
  atomic_write_json(wdir/"case_profile.json",prof);atomic_write_text(wdir/"case_brief.md",_render_brief(prof))
  print(f"case_id={cid} | files={len(snaps)} | tables={len(tables)} | enc_issues={len(bad)} | unreadable={len(unreadable)} | contract={list(contract)}")
  for t in tables:
    if "error" in t: print(f"  TABLE_ERR {t['file']}: {t['error']}")
    else:
      st = f"[{t['sheet_name']}]" if t.get("sheet_name") else ""
      amb = [f"{c['column']}({list(c['ambiguous_domain_tokens'])})" for c in t["columns"] if c.get("ambiguous_domain_tokens")]
      print(f"  TABLE {t['file']}{st}: rows={t['row_count']} cols={t['col_count']} enc={t['encoding']} delim={t['delimiter']!r} dups={t['exact_duplicate_row_count']} ragged={t['ragged_row_total']}" + (f" | verify={amb[:4]}" if amb else ""))
  print(f"Wrote {wdir / 'case_profile.json'} and {wdir / 'case_brief.md'}")
  return 0
if __name__=="__main__":
  raise SystemExit(main())
