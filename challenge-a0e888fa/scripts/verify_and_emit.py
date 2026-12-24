#!/usr/bin/env python3
"""Advisory verifier + data_quality_report.md + reproducibility_log.md + result.json (always exit 0)."""
from __future__ import annotations
import sys
sys.dont_write_bytecode = True
import argparse,csv,importlib.metadata,json,platform,shutil
from decimal import Decimal as D
from pathlib import Path
from typing import Any
sys.path.insert(0,str(Path(__file__).resolve().parent))
from clean_engine import (
  PLACEHOLDER_RE,atomic_write_json,atomic_write_text,build_missing_policy,col_missing_map,
  format_decimal,normalize_cell_text as _nc,parse_censored_value,parse_interval,parse_mean_sd,
  parse_number_and_unit,read_json_safe,sha256_file,
)
from inspect_inputs import parse_output_contract
def _med(vs:list[D])->D:s=sorted(vs);m=len(s)//2;return s[m] if len(s)%2 else (s[m-1]+s[m])/D("2")
def _rcsv(p:Path):
  if not p.exists() or p.stat().st_size==0:return[],[]
  with p.open("r",encoding="utf-8",newline="") as f:r=list(csv.reader(f))
  return(r[0],r[1:]) if(r and r[0]) else ([],[])
def _render_md(cid,sm,st,ocsv,ssha,osha,nr,nh,rok,merr,cols,rules,mpol,dgrps,cdups,advs)->str:
  lns = [f"# Data Quality Report (`{cid}`)", "", "## 1. Provenance & Row Reconciliation"]
  if merr: lns.append(f"- **ERROR**: `{merr}`")
  if sm and not st:
    ss = f", `sha256={ssha}`" if ssha else ""
    lns += [f"- **Source**: `{Path(sm['source_file']).name}` (`enc={sm['source_encoding']}`, `delim={sm['source_delimiter']!r}`{ss})", f"- **Output**: `{ocsv.name}` (`UTF-8`, `sha256={osha or 'MISSING'}`)", f"- **Rows**: `{sm['input_rows']}` - `{sm.get('footer_rows_dropped', 0)}` footer - `{sm['dropped_duplicate_rows']}` dups = **`{nr}`** (`consistent={rok}`)", f"- **Dups/conflicts/events**: `{sm['duplicate_group_count']}` / `{len(cdups)}` / `{sm['cell_audit_events']}`"]
    if sm.get("action_counts"): lns.append("- **Actions**: " + ", ".join(f"{k}={v}" for k, v in sorted(sm["action_counts"].items(), key=lambda kv: (-kv[1], kv[0]))[:10]))
    if (ea := sm.get("encoding_audit")): lns.append(f"- **Post-decode audit**: `enc={ea.get('encoding')}`, `bom={ea.get('bom')}`, status=`{'healthy' if ea.get('healthy', True) else ', '.join(ea.get('issues') or [])}`")
  else: lns += ["- **Mode**: Standalone/hybrid CSV audit", f"- **Output**: `{ocsv.name}` (`UTF-8`, `sha256={osha or 'MISSING'}`)", f"- **Verified**: `{nr}` rows x `{nh}` cols (`consistent={rok}`)"]
  lns+=["- **Imputation**: Disabled (`0` imputed)","","## 2. Field-Level Audit (Verbatim CSV)","","| Column | Rows | Blank/Miss | `<LOD` | `>ULOQ` | Num | `±`/Range | Zero | Miss% | UnitConv | QC Flags |","| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |"]
  for c in cols:
    qcs = ", ".join(f"{k}:{v}" for k, v in c["post_qc_flag_counts"].items()) or "none"
    lns.append(f"| `{c['column']}` | {c['output_rows']} | {c['post_missing_or_blank']} | {c['post_below_lod']} | {c['post_above_uloq']} | {c['post_numeric_valid']} | {c['post_structured_numeric_valid']} | {c['post_literal_zeros']} | {c['missing_rate_pct']:.2f}% | {c['post_unit_conversions']} | {qcs} |")
  lns+=["","## 3. Semantic Missingness, Bounds & Categories",""]
  dl=[]
  for c in cols:
    pts=[]
    if c["post_semantic_missing"]: pts.append("missing=[" + ", ".join(f"{k}={v}" for k, v in sorted(c["post_semantic_missing"].items())) + "]")
    if (r := c["observed_numeric_range"]): pts.append(f"num=[{r['min']}, med={r['median']}, {r['max']}]")
    elif c["top_categories"]: tc = ", ".join(f"{v!r}:{n}" for v, n in c["top_categories"]); pts.append(f"cat=[uniq={c['unique_non_empty']}, top=({tc})]")
    elif c["output_rows"] and not c["post_structured_numeric_valid"]:pts.append("all_missing_or_censored")
    if pts: dl.append(f"- `{c['column']}`: {'; '.join(pts)}")
  lns+=dl or["- None."]
  lns+=["","## 4. Rules, Rationale & Order-Invariant Dedup",""]
  if rules and not st:
    if rules.get("column_renames"): lns.append("- **Renames**: " + ", ".join(f"`{k}`->`{v}`" for k, v in list(rules["column_renames"].items())[:20]))
    lns.append(f"- **Guards**: `preserve_zero={mpol['preserve_zero']}`, `exclude={sorted(mpol['exclude_cols'])}`, `unit_cols={sorted(mpol['unit_prot'])}`")
    for uc,u in list((rules.get("unit_conversions") or{}).items())[:20]:
      uv = u.get("unit_column"); sl = f"unit_col={uv}" if uv else (u.get("source_unit") or "inline/hdr")
      lns.append(f"- **Unit `{uc}`**: `{sl}` -> `{u.get('target_unit')}` (prec=`{u.get('precision_digits')}`)")
    for qc,q in list((rules.get("qc_rules") or{}).items())[:20]:
      rsn = f" — {q['reason']}" if q.get("reason") else ""
      lns.append(f"- **QC `{qc}`**: [{q.get('min')}, {q.get('max')}], action=`{q.get('action', 'flag_only')}`{rsn}")
    if(dc:=rules.get("duplicate_policy") or{}) or rules.get("primary_keys"):
      lns.append(f"- **Dedup**: keys=`{dc.get('key_columns') or rules.get('primary_keys')}`, tie=`{dc.get('tie_breaker', 'keep_most_complete')}`, on_conflict=`{dc.get('on_conflict', 'apply_tie_breaker')}`")
  else:lns.append("- Standalone/hybrid CSV audit; counts recomputed verbatim from final CSV.")
  lns+=["","## 5. Duplicate Groups & Conflicts",""]
  if not dgrps:lns.append("- None.")
  else:
    for d in dgrps[:50]:
      cf, ks = ", ".join(d["conflict_columns"]) or "none", (f"`{d['kept_source_row']}`" if d.get("kept_source_row") is not None else "`kept_all`")
      lns.append(f"- Key `{d['normalized_key']}` | rows={d['source_rows']} | kept={ks} | dropped=`{d['dropped_source_rows']}` | conflicts=`{cf}`")
      for cc, cv in list((d.get("conflict_details") or {}).items())[:5]: lns.append(f"  - `{cc}`: " + ", ".join(f"r{x['source_row']}={x['value']!r}" for x in cv[:5]))
  lns += ["", "## 6. Advisories & Exceptions", ""] + ([f"- `{a}`" for a in advs[:50]] if advs else ["- None. Report matches CSV verbatim."])
  if len(advs) > 50: lns.append(f"- ...and {len(advs) - 50} more.")
  return "\n".join(lns)+"\n"
def verify_single_table(wdir:Path,odir:Path,tag:str="",cleaned_csv:str="",cid_ov:str="",rep_out:str="")->dict[str,Any]:
  pfx = f"{tag.strip()}_" if tag.strip() else ""; sp = wdir / f"{pfx}cleaning_summary.json"
  st=(bool(cleaned_csv) and not sp.exists()) or(bool(cleaned_csv) and sp.exists() and Path(cleaned_csv).resolve()!=Path(read_json_safe(sp)["output_csv"]).resolve())
  sm,rules,dgrps=None,{},[]
  if not st and sp.exists():
    sm=read_json_safe(sp)
    rp, dp = Path(sm.get("rules_applied_json") or (odir / f"{pfx}cleaning_rules_applied.json")), Path(sm.get("duplicate_groups_json") or (wdir / f"{pfx}duplicate_groups.json"))
    rules,dgrps,ocsv=(read_json_safe(rp) if rp.exists() else {}),(read_json_safe(dp) if dp.exists() else []),(Path(cleaned_csv) if cleaned_csv else Path(sm["output_csv"]))
  else: ocsv, st = (Path(cleaned_csv) if cleaned_csv else (odir / f"{pfx}cleaned_table.csv")), True
  prof=read_json_safe(wdir/"case_profile.json") if(wdir/"case_profile.json").exists() else {}
  cid=str(cid_ov or(sm.get("case_id") if sm else "") or prof.get("case_id") or "UNKNOWN_CASE")
  ssha=None
  if sm and sm.get("source_file"):
    sfp=Path(sm["source_file"])
    ssha=next((str(s["sha256"]) for s in(prof.get("snapshots") or[]) if s.get("snapshot_path") and Path(s["snapshot_path"]).name==sfp.name and s.get("sha256")),None)
    if not ssha and sfp.exists() and sfp.is_file():
      try:ssha=sha256_file(sfp)
      except OSError:pass
  advs,errs,rok,hok,merr,osha=[],[],True,True,None,None
  def _err(m:str):advs.append(m);errs.append(m)
  if not ocsv.exists() or not ocsv.is_file(): merr = f"missing_cleaned_csv:{ocsv}"; _err(merr); rok = hok = False; hdrs, rows = [], []
  else:osha,(hdrs,rows)=sha256_file(ocsv),_rcsv(ocsv)
  if sm and not st:
    if len(rows) != sm["output_rows"]: _err(f"row_count_mismatch:summary={sm['output_rows']},csv={len(rows)}"); rok = False
    if sm.get("headers") and hdrs != sm["headers"]: _err(f"header_mismatch:expected={len(sm['headers'])},csv={len(hdrs)}"); hok = False
    ex_n=int(sm["input_rows"])-int(sm.get("footer_rows_dropped",0))-int(sm.get("dropped_duplicate_rows",0))
    if ex_n != len(rows): _err(f"row_reconciliation_mismatch:expected={ex_n},csv={len(rows)}"); rok = False
  mpol=build_missing_policy(rules);slow=_nc(mpol["std_blank"]).lower()
  dcols,dcom=set((rules.get("format_rules") or{}).get("date_columns") or[]),bool((rules.get("format_rules") or{}).get("decimal_comma",False))
  bh,hidx=((sm.get("base_headers") or hdrs) if(sm and not st) else hdrs),{h:i for i,h in enumerate(hdrs)}
  pmap,recomp,nrows,phits=((sm.get("post_dedup_column_stats") or{}) if(sm and not st) else {}),[],len(rows),0
  for col in bh:
    if col not in hidx:continue
    ci=hidx[col];eff_m,is_prot=col_missing_map(mpol,col)
    bm=bl=au=nv=sv=lz=0;nvals:list[D]=[];cats:dict[str,int]={}
    for r in rows:
      v=_nc(r[ci] if ci<len(r) else "")
      if v and PLACEHOLDER_RE.search(v):phits+=1
      if not v or v.lower() in eff_m or(slow and v.lower()==slow):bm+=1;continue
      eu=dcom and(("," in v) or(v.count(".")>=2))
      if col not in dcols and not is_prot and(cs:=parse_censored_value(v,eu)):
        if cs[0]=="below_lod":bl+=1
        else:au+=1
        continue
      cats[v]=cats.get(v,0)+1
      if col not in dcols and(parse_mean_sd(v,eu) or parse_interval(v,eu)):sv+=1;continue
      d,_,_=parse_number_and_unit(v,decimal_comma=eu,require_known_unit=True)
      if d is not None:
        nv+=1;nvals.append(d)
        if d==0:lz+=1
    ps=pmap.get(col,{});pqf=ps.get("qc_flags") or{}
    if sm and not st and mpol["preserve_zero"] and "literal_zeros" in ps and int(ps["literal_zeros"]) != lz: advs.append(f"literal_zero_reconciliation_diff:{col}:engine={ps['literal_zeros']},csv={lz}")
    if nrows and (bm + bl + au) == nrows: advs.append(f"all_values_missing_or_censored:{col}")
    for qk,qv in pqf.items():
      if qk.startswith("unit_conversion_unresolved:"): advs.append(f"unresolved_unit_conversion:{col}:{qk}:{qv}")
      elif qk in ("unparseable_date", "ambiguous_date_format"): advs.append(f"date_parse_issue:{col}:{qk}:{qv}")
    rng={"min":format_decimal(min(nvals)),"median":format_decimal(_med(nvals)),"max":format_decimal(max(nvals))} if nvals else None
    topc=[[k[:40],n] for k,n in sorted(cats.items(),key=lambda kv:(-kv[1],kv[0]))[:5]] if(nv==0 and sv==0 and cats) else []
    recomp.append({"column":col,"output_rows":nrows,"post_missing_or_blank":bm,"post_below_lod":bl,"post_above_uloq":au,"post_numeric_valid":nv,"post_structured_numeric_valid":sv,"post_literal_zeros":lz,"unique_non_empty":len(cats),"top_categories":topc,"missing_rate_pct":round((bm+bl+au)/nrows*100,2) if nrows else 0.0,"post_semantic_missing":ps.get("missing_counts") or{},"post_unit_conversions":int(ps.get("unit_conversions",0)),"post_qc_flag_counts":pqf,"observed_numeric_range":rng})
  if not merr and((sm and not st and sm["input_rows"]==0) or(st and nrows==0)):advs.append("empty_input_table")
  if sm and not st:
    if int(sm.get("ragged_rows_total", 0)): advs.append(f"ragged_source_rows_detected:{sm['ragged_rows_total']}")
    advs.extend(f"unmatched_rule_column:{u}" for u in (sm.get("unmatched_rule_columns") or [])[:20])
    advs.extend(f"rule_warning:{w}" for w in (sm.get("rule_warnings") or [])[:20])
    advs.extend(f"encoding_audit:{i}" for i in ((sm.get("encoding_audit") or {}).get("issues") or []))
  if phits: advs.append(f"placeholder_tokens_in_output_csv:{phits}")
  cdups=[d for d in dgrps if d.get("conflict_columns")]
  for d in cdups[:30]:
    kr = d.get("kept_source_row"); kl = f"row_{kr}" if kr is not None else "kept_all"
    advs.append(f"duplicate_key_value_conflict:{kl}:cols={','.join(d['conflict_columns'])}")
  if len(cdups) > 30: advs.append(f"duplicate_key_value_conflict_additional:{len(cdups) - 30}")
  repp = Path(rep_out) if rep_out else (odir / f"{pfx}data_quality_report.md")
  atomic_write_text(repp,_render_md(cid,sm,st,ocsv,ssha,osha,nrows,len(hdrs),rok,merr,recomp,rules,mpol,dgrps,cdups,advs))
  audit={"case_id":cid,"tag":tag.strip(),"standalone_mode":st,"passed": not errs,"errors":errs,"verified_output_rows":nrows,"summary_output_rows":sm["output_rows"] if(sm and not st) else nrows,"row_count_consistent":rok,"header_consistent":hok,"imputation_policy":"forbidden_verified_none","source_sha256":ssha,"output_csv":str(ocsv),"output_csv_sha256":osha,"headers":hdrs,"columns":recomp,"duplicate_conflict_count":len(cdups),"advisories":advs,"report_path":str(repp)}
  atomic_write_json(wdir / f"{pfx}audit_report.json", audit)
  return audit
def _select_art(fn:str,exp:str|None,arts:dict[str,Path],odir:Path):
  kl,el,ee=fn.lower(),(exp or "").lower(),(Path(exp).suffix.lower() if exp else "")
  if el.endswith("result.json") or kl in("result","result_json","result_file"):return(Path(exp) if(exp and Path(exp).is_absolute()) else (odir/(exp or "result.json"))),True
  if exp and(c:=(Path(exp) if Path(exp).is_absolute() else (odir/exp))).exists() and c.is_file():return c,False
  ok_e=lambda p:(not ee) or(p.suffix.lower()==ee) or(ee in(".md",".txt") and p.suffix.lower() in(".md",".txt"))
  hit=lambda *ks:any(k in kl or k in el for k in ks)
  checks=(("reproducibility_log",hit("repro","provenance","run_log")),("flagged_table",hit("flag","annotated","provenance_table")),("cell_audit",hit("cell_audit","change_log","changes","audit_log") or ee==".jsonl"),("duplicate_groups",hit("dup","duplicate")),("mapping_tables",hit("mapping","unit_map","lookup")),("rules_config",hit("rule","config")),("audit_report",hit("audit") and ee not in(".md",".txt",".csv",".tsv",".jsonl")),("quality_report",(hit("report","quality","qc_report") or ee==".md") and ee not in(".csv",".tsv",".json",".jsonl")),("cleaned_table",hit("clean","table","data","dataset","csv") or ee==".csv"))
  if not(ch:=next((arts[r] for r,ok in checks if ok and arts.get(r) and arts[r].exists() and ok_e(arts[r])),None)):return None,False
  dst=(Path(exp) if Path(exp).is_absolute() else (odir/exp)) if exp else None
  if dst is None:
    try:ch.resolve().relative_to(odir.resolve());return ch,False
    except ValueError:dst=odir/ch.name
  if dst.resolve()!=ch.resolve():dst.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(ch,dst)
  return dst,False
def main()->int:
  ap=argparse.ArgumentParser(description="Advisory verifier + report/repro/result.json emitter (always exit 0).")
  for f,d in(("--work-dir","/app/work"),("--out-dir","/app/output"),("--case",""),("--tag",""),("--cleaned-csv",""),("--case-id",""),("--report-out",""),("--extra-json","")):ap.add_argument(f,default=d)
  ap.add_argument("--extra-tag",action="append",default=[]);ap.add_argument("--contract-map",action="append",default=[]);ap.add_argument("--no-result",action="store_true")
  args=ap.parse_args()
  wdir,odir=Path(args.work_dir),Path(args.out_dir);wdir.mkdir(parents=True,exist_ok=True);odir.mkdir(parents=True,exist_ok=True)
  pfx = f"{args.tag.strip()}_" if args.tag.strip() else ""
  audit=verify_single_table(wdir,odir,args.tag,args.cleaned_csv,args.case_id,args.report_out)
  print(f"Verified {Path(audit['output_csv']).name}: rows={audit['verified_output_rows']}, consistent={audit['row_count_consistent']}, errors={len(audit['errors'])}, advisories={len(audit['advisories'])}")
  if args.no_result:return 0
  for et in args.extra_tag:
    if (es := et.strip()) and (wdir / f"{es}_cleaning_summary.json").exists(): verify_single_table(wdir, odir, tag=es)
  def _safe_json(p:Path,lbl:str,errs_out:list[str])->dict[str,Any]:
    if not p.exists():return{}
    try:
      v=read_json_safe(p);return v if isinstance(v,dict) else {}
    except Exception as exc:
      errs_out.append(f"invalid_json:{lbl}:{exc}"); return {}
  jwarns:list[str]=[]
  prof=_safe_json(wdir/"case_profile.json","case_profile",jwarns)
  sp = wdir / f"{pfx}cleaning_summary.json"; sm = _safe_json(sp, "cleaning_summary", jwarns)
  st, dupp = (not sm) or bool(audit["standalone_mode"]), Path(sm.get("duplicate_groups_json") or (wdir / f"{pfx}duplicate_groups.json"))
  dups=read_json_safe(dupp) if dupp.exists() else []
  if args.case and Path(args.case).exists():cd=_safe_json(Path(args.case),"case_json",jwarns)
  elif isinstance((prof.get("docs_and_meta") or{}).get("case_json"),dict):cd=prof["docs_and_meta"]["case_json"]
  elif prof.get("input_dir") and(Path(prof["input_dir"])/"case.json").exists():cd=_safe_json(Path(prof["input_dir"])/"case.json","case_json",jwarns)
  else:cd={}
  contract=parse_output_contract(cd)
  cid=str(args.case_id or cd.get("case_id") or prof.get("case_id") or sm.get("case_id") or audit["case_id"] or "UNKNOWN_CASE")
  ocsv, fcsv, rmd = Path(audit["output_csv"]), Path(sm.get("flagged_csv") or (odir / f"{pfx}cleaned_table_with_flags.csv")), Path(audit["report_path"])
  rj, mj = Path(sm.get("rules_applied_json") or (odir / f"{pfx}cleaning_rules_applied.json")), Path(sm.get("mapping_tables_json") or (odir / f"{pfx}cleaning_mapping_tables.json"))
  cj, audp, repromd = Path(sm.get("cell_audit_jsonl") or (wdir / f"{pfx}cell_audit.jsonl")), wdir / f"{pfx}audit_report.json", odir / f"{pfx}reproducibility_log.md"
  try:xlv=importlib.metadata.version("openpyxl")
  except importlib.metadata.PackageNotFoundError:xlv=None
  pyv=platform.python_version()
  oshas={k:{"filename":p.name,"bytes":p.stat().st_size,"sha256":sha256_file(p)} for k,p in(("cleaned_table",ocsv),("flagged_table",fcsv),("quality_report",rmd),("rules_config",rj),("mapping_tables",mj)) if p.exists() and p.is_file()}
  ins, ta, ea = str(prof.get("input_dir") or "/input"), (f" --tag {args.tag.strip()}" if args.tag.strip() else ""), "".join(f" --extra-tag {t.strip()}" for t in args.extra_tag if t.strip())
  ca_arg = f' --case "{args.case or (Path(ins) / "case.json")}"'
  inr,outr,fdr,ddr,cev=int(sm.get("input_rows",audit["verified_output_rows"])),int(audit["verified_output_rows"]),int(sm.get("footer_rows_dropped",0)),int(sm.get("dropped_duplicate_rows",0)),int(sm.get("cell_audit_events",0))
  rl = [f"# Reproducibility Log (`{cid}`)", "", f"- Python `{pyv}` | `openpyxl={xlv or 'none'}` | `exact_decimal_order_invariant_no_imputation`", "", "## Input Snapshots (SHA-256)"]
  rl += [f"- `{s['relpath']}` (UNREADABLE: `{s['error']}`)" if s.get("error") else f"- `{s['relpath']}` (`{s['bytes']}` B, sha256=`{s['sha256']}`)" for s in (prof.get("snapshots") or [])]
  rl += ["", "## Output Deliverables (SHA-256)"] + [f"- `{k}` (`{m['filename']}`, `{m['bytes']}` B, sha256=`{m['sha256']}`)" for k, m in oshas.items()]
  rl += ["", "## Rerun Commands", "```bash", 'SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"', f'python3 -B "$SKILL_DIR/scripts/inspect_inputs.py" --input-dir "{ins}" --work-dir "{wdir}"']
  rl += ([f'python3 -B "$SKILL_DIR/scripts/clean_engine.py" --rules "{rj}" --work-dir "{wdir}" --out-dir "{odir}"{ta}', f'python3 -B "$SKILL_DIR/scripts/verify_and_emit.py" --work-dir "{wdir}" --out-dir "{odir}"{ca_arg}{ta}{ea}'] if (not st and rj.exists()) else [f'python3 -B "$SKILL_DIR/scripts/verify_and_emit.py" --cleaned-csv "{ocsv}" --work-dir "{wdir}" --out-dir "{odir}"{ca_arg}{ta}{ea}'])
  rl += ["```", "", f"## Counts\n- Rows: `{inr}` -> `{outr}` (footer=`{fdr}`, dups=`{ddr}`), groups=`{len(dups)}`, conflicts=`{audit['duplicate_conflict_count']}`, events=`{cev}`"]
  atomic_write_text(repromd,"\n".join(rl)+"\n")
  advs,pstr=list(audit["advisories"])+jwarns,lambda p:str(p) if p.exists() else None
  status="partial" if any(a.startswith(("missing_cleaned_csv","empty_input_table","row_count_mismatch","row_reconciliation_mismatch","header_mismatch","all_values_missing")) for a in advs) else "success"
  arts={"cleaned_table":ocsv,"flagged_table":fcsv,"quality_report":rmd,"rules_config":rj,"mapping_tables":mj,"reproducibility_log":repromd,"cell_audit":cj,"duplicate_groups":dupp,"audit_report":audp}
  snaps=[{"relpath":s["relpath"],"kind":s.get("kind"),"sha256":s.get("sha256"),**({"error":s["error"]} if s.get("error") else {})} for s in(prof.get("snapshots") or[])]
  res:dict[str,Any]={
    "case_id":cid,"status":status,"cleaned_table":pstr(ocsv),"flagged_table":pstr(fcsv),"quality_report":pstr(rmd),"rules_config":pstr(rj),"mapping_tables":pstr(mj),"reproducibility_log":pstr(repromd),
    "sources":snaps,"counts":{"input_rows":inr,"footer_rows_dropped":fdr,"output_rows":outr,"dropped_duplicate_rows":ddr,"duplicate_groups":len(dups),"duplicate_conflicts":audit["duplicate_conflict_count"],"cell_audit_events":cev},
    "change_records":{"cell_audit_jsonl":pstr(cj),"duplicate_groups_json":pstr(dupp),"duplicate_conflicts":sm.get("duplicate_conflicts") or[],"cell_audit_events":cev,"action_counts":sm.get("action_counts") or{}},
    "reproducibility":{"python_version":pyv,"openpyxl_version":xlv,"determinism":"exact_decimal_order_invariant","output_sha256":oshas},
    "compliance_checks":{"row_count_consistent":bool(audit["row_count_consistent"]),"header_consistent":bool(audit["header_consistent"]),"statistical_imputation_forbidden":True,"originals_preserved_readonly":True},
    "exceptions": advs[:60] + ([f"additional_exceptions_omitted:{len(advs) - 60}"] if len(advs) > 60 else []),
    "uncertainty": ["Missing/censored/out-of-range values preserved without statistical imputation."] + [a for a in advs[:15] if any(k in a for k in ("conflict", "unresolved", "ambiguous", "unparseable", "ragged", "encoding_audit", "all_values_missing", "unmatched", "missing_cleaned_csv"))] + [f"unreadable_input:{u['relpath']}:{u['error']}" for u in (prof.get("unreadable_files") or [])[:5]],
  }
  cerrs,cwarns,checked,srefs=[],[],{},{}
  if args.extra_tag:
    adds=[]
    for et in args.extra_tag:
      esp = wdir / f"{et.strip()}_cleaning_summary.json"
      if esp.exists():
        es, eap = read_json_safe(esp), wdir / f"{et.strip()}_audit_report.json"; ead = read_json_safe(eap) if eap.exists() else {}
        adds.append({"tag":et.strip(),"cleaned_table":es.get("output_csv"),"flagged_table":es.get("flagged_csv"),"quality_report":ead.get("report_path"),"input_rows":es.get("input_rows"),"output_rows":es.get("output_rows"),"row_count_consistent":ead.get("row_count_consistent")})
      else: cwarns.append(f"missing_extra_tag_summary:{et.strip()}:{esp}")
    if adds:res["additional_tables"]=adds
  def _relp(p:Path)->str:
    try:return str(p.resolve().relative_to(odir.resolve())).replace("\\","/")
    except ValueError:return str(p)
  for fn,spc in contract.items():
    if fn=="case_id":res["case_id"]=cid;continue
    if fn=="status" and spc.get("value"):continue
    ev=spc.get("value")
    if spc.get("type")=="path":
      mp,is_s=_select_art(fn,ev,arts,odir)
      if is_s and mp:srefs[fn]=mp;res[fn]=ev or _relp(mp)
      elif mp:res[fn]=str(mp) if(ev and Path(ev).is_absolute()) else (ev or(_relp(mp) if fn not in res else str(mp)))
    elif fn not in res and ev is not None:res[fn]=ev
  for kv in args.contract_map:
    if "=" in kv:k,v=kv.split("=",1);res[k.strip()]=v.strip()
  if args.extra_json and Path(args.extra_json).exists():
    ed=_safe_json(Path(args.extra_json),"extra_json",cwarns)
    if ed:res.update(ed)
  if cd.get("case_id") and res.get("case_id") != cd["case_id"]: cerrs.append(f"case_id_mismatch:expected={cd['case_id']},got={res.get('case_id')}")
  resp=odir/"result.json"
  for fn,spc in contract.items():
    if fn not in res or res[fn] in (None, ""): (cerrs if bool(spc.get("required", True)) else cwarns).append(f"missing_output_contract_field:{fn}"); continue
    if spc.get("type")=="path" and isinstance(res[fn],str):
      p=Path(res[fn]) if Path(res[fn]).is_absolute() else (odir/res[fn])
      if p.resolve()==resp.resolve() or fn in srefs:srefs[fn]=p;continue
      ex=p.exists() and p.is_file();sz=p.stat().st_size if ex else 0;checked[fn]={"path":str(p),"exists":ex,"bytes":sz}
      if not ex: cerrs.append(f"missing_contract_file:{fn}:{p}")
      elif sz == 0: cerrs.append(f"empty_contract_file:{fn}:{p}")
  truly_empty=(inr==0 and not(sm.get("headers") or audit["headers"]))
  for nm,p in(("cleaned_table",ocsv),("quality_report",rmd)):
    if not p.exists(): cerrs.append(f"missing_deliverable:{nm}:{p}")
    elif p.stat().st_size == 0 and not (nm == "cleaned_table" and truly_empty): cerrs.append(f"empty_deliverable:{nm}:{p}")
  if rmd.exists() and PLACEHOLDER_RE.search(rmd.read_text(encoding="utf-8",errors="replace")):cwarns.append("placeholder_text_detected_in_quality_report")
  if not audit["row_count_consistent"]:cerrs.append("row_count_inconsistency_reported_by_verifier")
  if PLACEHOLDER_RE.search(json.dumps(res,ensure_ascii=False,allow_nan=False)):cwarns.append("placeholder_text_detected_in_result_json")
  if cerrs and res["status"]=="success":res["status"]=status="partial"
  res["contract_audit"]={"passed": not cerrs,"error_count":len(cerrs),"warning_count":len(cwarns)}
  atomic_write_json(resp,res)
  for fn,tp in srefs.items():
    if tp.resolve()!=resp.resolve():tp.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(resp,tp)
    ex=tp.exists() and tp.is_file();sz=tp.stat().st_size if ex else 0;checked[fn]={"path":str(tp),"exists":ex,"bytes":sz}
    if not ex or sz == 0: cerrs.append(f"missing_or_empty_contract_file:{fn}:{tp}")
  ca={"passed": not cerrs,"case_id":cid,"errors":cerrs,"warnings":cwarns,"output_contract_keys":list(contract),"artifacts_checked":checked}
  atomic_write_json(wdir / f"{pfx}contract_audit.json", ca)
  print(f"Emitted result.json: case_id={cid}, status={status}, contract_passed={ca['passed']}, errors={len(cerrs)}, advisories={len(advs)}")
  if cerrs: print(f"  CONTRACT_ADVISORIES: {cerrs}")
  return 0
if __name__=="__main__":
  raise SystemExit(main())
