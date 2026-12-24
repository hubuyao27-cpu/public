#!/usr/bin/env python3
"""Advisory auditor for result.json, PNG/PDF/SVG, manifests (Py3.10+, exit 0)."""
from __future__ import annotations
import sys;sys.dont_write_bytecode=True
import argparse,json,math,re,struct,unicodedata,xml.etree.ElementTree as ET,zlib
from pathlib import Path
import numpy as np
from PIL import Image
ii=isinstance
PH=re.compile(r"\b(TODO|TBD|FIXME|placeholder|lorem ipsum)\b|待补充|占位符|建议使用柱状图",2)
ST=re.compile(r"^\*{1,4}$|(?:^|[\s(\[,])(\*{2,4})(?:$|[\s)\],;:])|(?:\s|^)(\*)(?=\s*[pP]\s*[<≤=])")
PV=re.compile(r"\b[pP]\s*(?:<=|[<≤=])\s*(?:0?\.\d+|\d+(?:\.\d+)?e-?\d+)")
PK={"p_value","pvalue","pearson_p","spearman_p","cmh_p","p_adj","adjusted_p","posthoc_p","welch_p","mannwhitney_p","kruskal_p","wilcoxon_p","fisher_p","chi2_p","ttest_p","anova_p"}
SK_N=("exclude","reject","raw","sentinel","delta","diff","change","slope","corr","pearson","spearman","resid","coef","intercept","log","z_score")
SK_O={"type","description","title","additionalProperties","enum","default","examples"}
NUM_K={"min","min_value","lower","ci_low","q25","median","mean","value","rate"}
BAD_CM={"jet","rainbow","hsv","gist_rainbow","nipy_spectral"}
EXA=(".png",".pdf",".svg",".py")
inm=lambda v:ii(v,(int,float))and not ii(v,bool)
vw=lambda s:sum(1.85 if unicodedata.east_asian_width(c)in("W","F")else 1 for c in str(s))
ad=lambda fs,sv,cd,m,t="":fs.append({"severity":sv,"code":cd,"target":t,"message":m})
def sj(p,fs,lb):
 r,bad=p.read_text("utf-8",errors="replace"),[]
 try:return json.loads(r,parse_constant=lambda c:(bad.append(c),(_ for _ in()).throw(ValueError(c)))[1]),r
 except Exception as e:
  if bad:
   ad(fs,"HIGH","non_rfc8259_constant",f"{lb}:{sorted(set(bad))}",p.name)
   try:return json.loads(r),r
   except Exception:return None,r
  ad(fs,"HIGH","invalid_json",f"{lb}:{e}",p.name);return None,r
def woc(n,pf=""):
 j=lambda k:f"{pf}.{k}"if pf else str(k)
 if ii(n,list):return[j(i)for i in n if ii(i,str)]
 if not ii(n,dict):return[]
 for lk in("required_fields","fields"):
  if ii(n.get(lk),list)and n[lk]:return[j(i)for i in n[lk]]
 src=n["properties"]if ii(n.get("properties"),dict)else(n["fields"]if ii(n.get("fields"),dict)else n)
 rq=set(map(str,n.get("required",())))if ii(n.get("properties"),dict)and ii(n.get("required"),list)else set()
 out=[]
 for k,v in src.items():
  if k in SK_O:continue
  if not rq or str(k)in rq:out.append(j(k))
  if ii(v,dict)and v:out+=woc(v,j(k))
 return list(dict.fromkeys(out))
def ganeg(o):
 if ii(o,dict):return o["allow_negative"]if ii(o.get("allow_negative"),bool)else next((r for v in o.values()if(r:=ganeg(v))is not None),None)
 return next((r for x in o if(r:=ganeg(x))is not None),None)if ii(o,list)else None
def gdot(o,p):
 for k in p.split("."):
  if ii(o,dict)and k in o:o=o[k]
  else:return False,None
 return True,o
def cpath(o,out):
 if ii(o,dict):
  for k,v in o.items():out.append(v)if ii(v,str)and not v.startswith(("http://","https://"))and(k.endswith(("_path","_file"))or v.startswith("/app/output/")or v.endswith(EXA+("_manifest.json",)))else cpath(v,out)
 elif ii(o,list):
  for x in o:cpath(x,out)if ii(x,(dict,list))else(out.append(x)if ii(x,str)and not x.startswith(("http://","https://"))and(x.startswith("/app/output/")or x.endswith(EXA))else None)
def phys(p):
 try:
  b,i=p.read_bytes(),8
  while b[:8]==b"\x89PNG\r\n\x1a\n"and i+12<=len(b):
   ln,ct=struct.unpack(">I",b[i:i+4])[0],b[i+4:i+8];cd=b[i+8:i+8+ln];i+=12+ln
   if ct==b"pHYs"and len(cd)==9:px,py,u=struct.unpack(">IIB",cd);return(True,round(px*.0254,2),round(py*.0254,2))if u==1 and px and py else(True,None,None)
   if ct==b"IEND":break
 except Exception:pass
 return False,None,None
def rbow(a):
 rgb=a[::2,::2].astype(np.float32)/255;mx=rgb.max(2);d=mx-rgb.min(2);m=(mx>.55)&(d/np.maximum(mx,1e-6)>.72)
 if m.mean()<.015:return False
 r,g,b,dv,mv=rgb[:,:,0][m],rgb[:,:,1][m],rgb[:,:,2][m],d[m],mx[m]
 h=np.where(mv==r,((g-b)/dv)%6,np.where(mv==g,(b-r)/dv+2,(r-g)/dv+4))*60;t=rgb.shape[0]*rgb.shape[1]
 bn=[((h>=l)&(h<u)).sum()/t for l,u in((0,45),(45,90),(90,145),(145,200),(200,260),(260,330))]
 return sum(x>.002 for x in bn)>=5 and bn[2]>.002 and bn[3]>.002
def cpng(p,tmm,fs):
 pok,px,py=phys(p)
 try:
  with Image.open(p)as im:
   rgb=im.convert("RGB");w,h=rgb.size;di=im.info.get("dpi");dx=px or(float(di[0])if di else None);dy=py or(float(di[1])if di and len(di)>1 else dx);a=np.asarray(rgb,np.float32)
 except Exception as e:ad(fs,"HIGH","corrupt_png",str(e),p.name);return{}
 ink=np.max(np.abs(a-np.median([a[0,0],a[0,-1],a[-1,0],a[-1,-1]],0)),2)>18;ir=float(ink.mean());ws=1-ir
 cl=[k for k,v in(("top",ink[:2]),("bottom",ink[-2:]),("left",ink[:,:2]),("right",ink[:,-2:]))if v.mean()>.002]
 if ir<.01:ad(fs,"HIGH","blank_png",f"{ir:.4f}",p.name)
 elif ws<.25:ad(fs,"WARN","overcrowded_png",f"{ws:.2f}",p.name)
 if cl:ad(fs,"WARN","possible_edge_clipping",str(cl),p.name)
 if not pok:ad(fs,"WARN","missing_png_phys_chunk","no pHYs",p.name)
 if dx and dx<295:ad(fs,"WARN","low_dpi",f"{dx:.1f}",p.name)
 wm,hm=(round(w/dx*25.4,2)if dx and dx>10 else None),(round(h/dy*25.4,2)if dy and dy>10 else None)
 for k,v,tl in(("width_mm",wm,.10),("height_mm",hm,.12)):
  if(tg:=tmm.get(k))and v and abs(v-float(tg))>max(4,tl*float(tg)):ad(fs,"WARN",f"physical_{k}_mismatch",f"{v}!={tg}",p.name)
 if rbow(a):ad(fs,"WARN","possible_rainbow_colormap","rainbow",p.name)
 return{"file":p.name,"px":[w,h],"mm":[wm,hm],"dpi":dx,"pHYs":pok,"ws":round(ws,3)}
def cpdf(p,fs):
 raw,tx=p.read_bytes(),[]
 if not raw.startswith(b"%PDF-"):ad(fs,"HIGH","invalid_pdf_header","bad",p.name);return{"file":p.name,"ok":False},tx
 t3,oob=bool(re.search(rb"/Subtype\s*/Type3",raw)),0
 try:
  import pymupdf
  with pymupdf.open(p)as d:
   for pg in d:
    t3=t3 or any("type3"in str(f[2]).lower()for f in pg.get_fonts(True));r=pg.rect
    oob+=sum(b[0]<r.x0-4 or b[2]>r.x1+4 or b[1]<r.y0-4 or b[3]>r.y1+4 for b in pg.get_text("blocks"))
    tx+=[l.strip()for l in pg.get_text("text").splitlines()if l.strip()]
 except Exception:
  for s in re.findall(rb"stream\r?\n(.*?)\r?\nendstream",raw,re.S):
   try:dc=zlib.decompress(s).decode("latin1","ignore")
   except Exception:continue
   tx+=[c for m in re.finditer(r"\[([^\]]{1,400})\]\s*TJ|\(([^)]{1,180})\)\s*Tj",dc)if(c:="".join(re.findall(r"\(([^)]*)\)",m[1]or f"({m[2]})")).replace("\x00","").strip())]
 if t3:ad(fs,"WARN","pdf_type3_font_detected","pdf.fonttype=42",p.name)
 if oob:ad(fs,"WARN","pdf_text_out_of_bounds",f"oob={oob}",p.name)
 return{"file":p.name,"type3":t3,"oob":oob},tx
def csvg(p,fs):
 txt,tx=p.read_text("utf-8",errors="replace"),[]
 if"\ufffd"in txt:ad(fs,"HIGH","svg_missing_glyph","U+FFFD",p.name)
 try:root=ET.fromstring(txt)
 except Exception as e:ad(fs,"HIGH","invalid_svg_xml",str(e),p.name);return{"file":p.name,"ok":False},tx
 pm={c:pa for pa in root.iter()for c in pa};vb=[float(x)for x in root.attrib.get("viewBox","").replace(","," ").split()];oob=[]
 for el in root.iter():
  if not el.tag.endswith("text"):continue
  ts=[c for c in el if c.tag.endswith("tspan")]
  val=("".join((c.text or"").replace("\xa0"," ").strip()for c in ts)if ts else"".join(el.itertext()).replace("\xa0"," ")).strip()
  if not val:continue
  tx.append(val)
  if len(vb)!=4:continue
  ox=oy=0.0;cu=el
  while cu is not None:
   for m in re.finditer(r"translate\(\s*([-\d.]+)(?:[\s,]+([-\d.]+))?\s*\)",cu.attrib.get("transform","")):ox+=float(m[1]);oy+=float(m[2]or 0)
   cu=pm.get(cu)
  x,y=ox+float(el.attrib.get("x",0)),oy+float(el.attrib.get("y",0))
  st={k.strip().lower():v.strip()for pt in(el.attrib.get("style","")or(ts[0].attrib.get("style","")if ts else"")).split(";")if":"in pt for k,v in[pt.split(":",1)]}
  fz=float(m[1])if(m:=re.search(r"([\d.]+)",st.get("font-size","8")))else 8.0;an=st.get("text-anchor","start");sp=fz*.5*vw(val)
  rot=abs(float(m[1]))%180 if(m:=re.search(r"rotate\(\s*([-\d.]+)",el.attrib.get("transform","")))else 0.0
  x0,x1,y0,y1=(x-fz*.9,x+fz*.4,y-sp/(2 if an=="middle"else 1),y+sp/(2 if an=="middle"else 1))if 60<=rot<=120 else(x-(sp/2 if an=="middle"else sp if an=="end"else 0),x+(sp/2 if an=="middle"else 0 if an=="end"else sp),y-fz*.95,y+fz*.35)
  if x0<vb[0]-3 or x1>vb[0]+vb[2]+3 or y0<vb[1]-3 or y1>vb[1]+vb[3]+3:oob.append(val[:20])
 if oob:ad(fs,"WARN","svg_text_out_of_bounds",f"{len(oob)}:{oob[:3]}",p.name)
 return{"file":p.name,"oob":len(oob)},tx
def wval(o,pv,ng,kp=""):
 if ii(o,dict):
  for k,v in o.items():
   kl=str(k).lower();p=f"{kp}.{k}"if kp else str(k)
   if kl in PK and inm(v)and 0<=float(v)<=1 and math.isfinite(float(v)):pv.append(float(v))
   if not any(s in kl for s in SK_N):ng.append((p,float(v)))if kl in NUM_K and inm(v)and float(v)<0 else wval(v,pv,ng,p)
 elif ii(o,list):
  for i,x in enumerate(o):wval(x,pv,ng,f"{kp}[{i}]")
def cmf(mf,tx,aneg,nm,fs):
 for k in("source_files","axes","error_bar_definition"):
  if not mf.get(k):ad(fs,"WARN",f"missing_{k}",k,nm)
 if len(str(mf.get("caption")or"").strip())<25:ad(fs,"WARN","short_or_missing_caption","<25ch",nm)
 if str(mf.get("colormap")or"").lower()in BAD_CM:ad(fs,"HIGH","forbidden_colormap",str(mf.get("colormap")),nm)
 ss=mf.get("sample_sizes")or{};pl,ex,tr=ss.get("total_plotted"),ss.get("excluded"),ss.get("true_n")
 if tr is None and None not in(ss.get("total_raw"),pl,ex)and int(pl)+int(ex)!=int(ss["total_raw"]):ad(fs,"WARN","sample_count_mismatch","sum!=raw",nm)
 crs=mf.get("cleaning_rules")or[]
 for cr in(crs if ii(crs,list)else[crs]):
  if not ii(cr,dict):continue
  if cr.get("allow_negative")is False or(cr.get("contract_applied")or{}).get("allow_negative")is False:aneg=False
  if cr.get("zero_filled")is True:ad(fs,"HIGH","zero_filled_missing","zero_filled",nm)
  if cr.get("negative_clipped_to_zero")is True:ad(fs,"HIGH","negative_clipped_to_zero","clipped",nm)
  vc,et=cr.get("rows_valid_plottable"),cr.get("rows_excluded_total")
  if vc is not None and tr is None and pl is not None and int(pl)>int(vc):ad(fs,"HIGH","excluded_rows_leaked",f"{pl}>{vc}",nm)
  if et is not None and ex is not None and int(ex)<int(et):ad(fs,"HIGH","excluded_rows_unaccounted",f"{ex}<{et}",nm)
  if cr.get("excluded_ids")and cr.get("plotted_ids")and set(cr["excluded_ids"])&set(cr["plotted_ids"]):ad(fs,"HIGH","excluded_ids_leaked","overlap",nm)
 ps=mf.get("plotted_statistics")or{};pv,ng=[],[];wval(ps,pv,ng)
 if ii(ps.get("stratified"),dict)and tr is None and pl is not None and pl==ps["stratified"].get("source_rows_valid")and ps["stratified"].get("true_n_total")!=pl:ad(fs,"WARN","row_count_used_as_n",f"pl={pl}",nm)
 if aneg is False and ng:ad(fs,"HIGH","negative_value_leaked",str(ng[:3]),nm)
 st=[str(t).strip()[:20]for t in tx if ST.search(str(t).strip())]+[f"a:{str(x).strip()[:16]}"for x in(mf.get("annotations")or[])if ST.search(str(x).strip())]
 pc=[str(t).strip()[:36]for t in tx if PV.search(str(t))]+([f"cap:{m[0]}"]if(m:=PV.search(str(mf.get("caption")or"")))else[])
 if(st or pc)and not pv:ad(fs,"HIGH","fabricated_or_unbacked_significance",f"st={st[:3]} p={pc[:2]}",nm)
 elif st and pv:
  mp,ms=min(pv),max((len(re.search(r"\*+",s)[0])for s in st if re.search(r"\*+",s)),default=0)
  if mp>=.05:ad(fs,"HIGH","significance_contradicts_pvalue",f"p={mp:.4g}",nm)
  elif(ms>=3 and mp>=.001)or(ms==2 and mp>=.01):ad(fs,"WARN","star_threshold_mismatch",f"{ms}* p={mp:.4g}",nm)
def main():
 try:
  ap=argparse.ArgumentParser()
  for f,d in(("--case","/input/case.json"),("--output-dir","/app/output"),("--result",None),("--out","/app/work/audit_report.json")):ap.add_argument(f,type=Path,default=Path(d)if d else None)
  a=ap.parse_args();fs=[];co=sj(a.case,fs,"case.json")[0]if a.case.exists()else{}
  co=co if ii(co,dict)else{};aneg=ganeg(co);rp=a.result or a.output_dir/"result.json";ro=None
  if not rp.exists():ad(fs,"HIGH","missing_result_json",str(rp),rp.name)
  else:
   po,rt=sj(rp,fs,"result.json");ro=po if ii(po,dict)else None
   if(mh:=PH.search(rt)):ad(fs,"WARN","placeholder_text",mh[0],rp.name)
  if ro:
   if(eid:=co.get("case_id")or co.get("id"))and ro.get("case_id")!=eid:ad(fs,"HIGH","case_id_mismatch",f"{ro.get('case_id')!r}!={eid!r}","result.json")
   for ek in("case_id","status","sources","uncertainty","change_records"):
    if ek not in ro:ad(fs,"WARN","missing_envelope_key",ek,"result.json")
   for ck in woc(co.get("output_contract")):
    ok,val=gdot(ro,ck)
    if not ok:ad(fs,"HIGH","missing_contract_field",ck,"result.json")
    elif val in(None,"",[]):ad(fs,"WARN","empty_contract_field",ck,"result.json")
   refs=[];cpath(ro,refs)
   for r in dict.fromkeys(refs):
    if not(fp:=Path(r)if Path(r).is_absolute()else a.output_dir/r).exists()or fp.stat().st_size==0:ad(fs,"HIGH","missing_or_empty_artifact",r,"result.json")
  pngs,pdfs,svgs,mfs,scr=[],[],[],{},[]
  for p in(sorted(a.output_dir.rglob("*"))if a.output_dir.exists()else[]):
   if not p.is_file():continue
   ex=p.suffix.lower()
   if ex==".png":pngs.append(p)
   elif ex==".pdf":pdfs.append(p)
   elif ex==".svg":svgs.append(p)
   elif ex==".py":scr.append(p.name)
   elif p.name.endswith("_manifest.json")and ii((mo:=sj(p,fs,p.name)[0]),dict):mfs[p.stem.replace("_manifest","")]=mo
  if not pngs:ad(fs,"HIGH","no_png_found","no png")
  if not(pdfs or svgs):ad(fs,"WARN","no_vector_found","no vec")
  if not scr:ad(fs,"WARN","no_plot_script","no .py")
  tx={};pr=[cpng(p,(mfs.get(p.stem)or{}).get("target_size_mm")or{},fs)for p in pngs];pdr=[];svr=[]
  for p in pdfs:i,t=cpdf(p,fs);pdr.append(i);tx.setdefault(p.stem,[]).extend(t)
  for p in svgs:i,t=csvg(p,fs);svr.append(i);tx.setdefault(p.stem,[]).extend(t)
  for sm,mf in mfs.items():cmf(mf,tx.get(sm,[]),aneg,f"{sm}_manifest.json",fs)
  nh,nw=sum(f["severity"]=="HIGH"for f in fs),sum(f["severity"]=="WARN"for f in fs)
  rep={"advisory_exit_code":0,"status":"needs_fix"if nh else("pass_with_warnings"if nw else"pass"),"high_count":nh,"warn_count":nw,"findings":fs,"artifacts":{"pngs":pr,"pdfs":pdr,"svgs":svr,"manifests":sorted(mfs),"scripts":scr}}
  a.out.parent.mkdir(parents=True,exist_ok=True);a.out.write_text(json.dumps(rep,indent=2,ensure_ascii=False),"utf-8")
  print(f"[audit_output] status={rep['status']} high={nh} warn={nw} pngs={len(pr)} vecs={len(pdr)+len(svr)}")
  for f in fs[:12]:print(f"  - [{f['severity']}] {f['code']} ({f['target']}): {f['message']}")
 except Exception as e:print(f"[audit_output] advisory_error: {type(e).__name__}: {e}")
 return 0
if __name__=="__main__":raise SystemExit(main())
