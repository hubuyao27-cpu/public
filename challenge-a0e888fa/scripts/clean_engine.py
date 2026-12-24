#!/usr/bin/env python3
"""Deterministic scientific data cleaning engine & library (Python 3.10+, zero imputation)."""
from __future__ import annotations
import sys
sys.dont_write_bytecode = True
import argparse,csv,functools,hashlib,io,json,os,re,unicodedata
from datetime import datetime,timedelta,timezone
from decimal import Decimal as D,InvalidOperation,ROUND_HALF_UP,localcontext
from pathlib import Path
from typing import Any
DEFAULT_MISSING_TOKENS:dict[str,str]={
  t:c for ln in(
    "missing_entry|,na,n/a,nan,null,none,--,-,—,–,-999,-9999,-999.0,-9999.0,#n/a,#na\n"
    "unmeasured|nd,n.d.,not detected,未检出,未检测\nbelow_lod|bdl,blq,bql,<lod,<loq,低于检出限\n"
    "above_uloq|>uloq,above uloq\nnot_applicable|n/app,不适用\ninvalid_token|#value!,#ref!,#div/0!,#name?,#num!,#null!"
  ).splitlines() for c,ts in[ln.split("|",1)] for t in ts.split(",")
}
AMBIGUOUS_DOMAIN_TOKENS={"Na","ND","None","NA","-999","-9999","9999","999"}
FORBIDDEN_IMPUTE_WORDS=("mean","median","mode","impute","regress","knn","interpolate","infer_population")
UTF8_AS_LATIN_MARKERS=("Âµ","Â°","Â±","Â·","Â²","Â³","Î¼","Î±","Î²","Î³","Î”","Î©","Ïƒ","âˆ’","â‰¤","â‰¥","â€“","â€”","â€°","â„ƒ","Ã—","Ã·","Ã…","Ã©","Ã¨","Ã¶","Ã¼","Ã¤","Ã±","ï»¿")
DOUBLE_BYTE_MOJIBAKE_MARKERS=("锟斤拷","烫烫烫","屯屯屯","癈","礸","锘?")
MOJIBAKE_MARKERS=UTF8_AS_LATIN_MARKERS+DOUBLE_BYTE_MOJIBAKE_MARKERS
PLACEHOLDER_RE=re.compile(r"\b(?:TODO|TBD|FIXME|PLACEHOLDER)\b|<INSERT[^>]*>",re.I)
_SN=r"[+-]?(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d+)?"
_SX=r"(?:\s*[xX×\*]\s*10(?:\s*\^\s*[+-]?\d+|\s*[+-]\d+))?"
_EN=r"[+-]?(?:(?:[1-9]\d{0,2}(?:\.\d{3})+,\d+)|(?:[1-9]\d{0,2}(?:\.\d{3}){2,})|(?:\d+,\d+))(?:[eE][+-]?\d+)?"
_UT=r"[(\[]?[A-Za-zμµ%°℃℉‰Å\u4e00-\u9fff][A-Za-zμµ%°℃℉‰Å\u4e00-\u9fff0-9/·•⋅\*\^\-]*[)\]]?"
def _mk_pats(n:str,sep:str):
  return(
    re.compile(rf"^\s*([<≤>≥])\s*({n})\s*(.*)$"),
    re.compile(rf"^\s*\(\s*({n})\s*(?:±|\+/-|\+-)\s*({n})\s*\)\s*(.*?)\s*$"),
    re.compile(rf"^\s*({n})(?:\s*({_UT}))?\s*(?:±|\+/-|\+-)\s*({n})\s*(.*?)\s*$"),
    re.compile(rf"^\s*\[\s*({n})\s*{sep}\s*({n})\s*\]\s*(.*?)\s*$"),
    re.compile(rf"^\s*({n})(?:\s*({_UT}))?\s*(?:([–—~])|\s+(-)\s+|\s+(to)\s+|(?<=\d)(-)(?=\s*(?:\d|[+-]\d)))\s*({n})\s*(.*?)\s*$", re.I),
  )
_P_STD, _P_EU = _mk_pats(f"(?:{_SN}){_SX}", ","), _mk_pats(f"(?:{_EN}){_SX}", ";")
SCI_T10_RE=re.compile(r"^([+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|[+-]?\.\d+)\s*[xX×\*]\s*10(?:\s*\^\s*([+-]?\d+)|\s*([+-]\d+))\s*(.*)$")
SUP_TR,TEN_SUP_RE=str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻","0123456789+-"),re.compile(r"([xX×\*]\s*10)([⁺⁻]?[⁰¹²³⁴⁵⁶⁷⁸⁹]+)")
ZERO_LIT_RE=re.compile(r"^[+-]?(?:0+(?:[.,]0+)?|[.,]0+)(?:[eE][+-]?\d+)?$")
_CTRL_RE=re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")
ERR_QUAL_RE=re.compile(r"^(?:(.*?)\s+)?(\(?(?:SD|SE|SEM|CI)\)?)$",re.I)
CASE_SENSITIVE_UNITS:dict[str,str]=dict(p.split("=",1) for p in(
  "M=mol/l mM=mmol/l uM=umol/l μM=umol/l nM=nmol/l pM=pmol/l m=m_len mm=mm_len um=um_len μm=um_len nm=nm_len pm=pm_len "
  "mS=ms_cond ms=ms_time S=s_cond s=s_time uS=us_cond μS=us_cond mPa=mpa_small MPa=mpa mA=ma MA=ma_mega mV=mv MV=mv_mega mW=mw_small MW=mw mJ=mj_small MJ=mj C=degc °C=degc K=kelvin F=degf °F=degf"
).split())
UNIT_DIMENSIONS:dict[str,list[tuple[str,D]]]={}
for _ln in(
  "cm:kg/m3=1e3 g/l=1e3 mg/ml=1e3 mg/l=1 g/m3=1 ug/ml=1 mcg/ml=1 ppm=1 ug/l=1e-3 mg/m3=1e-3 mcg/l=1e-3 ppb=1e-3 ng/ml=1e-3 ng/l=1e-6 ug/m3=1e-6 pg/ml=1e-6 ppt=1e-6\n"
  "mf:kg/kg=1e6 g/g=1e6 g/100g=1e4 wt%=1e4 %=1e4 permille=1e3 ‰=1e3 mg/g=1e3 g/kg=1e3 mg/kg=1 ug/g=1 ppm=1 ug/kg=1e-3 ng/g=1e-3 ppb=1e-3 ng/kg=1e-6 ppt=1e-6\n"
  "rt:kg/kg=100 g/g=100 fraction=100 decimal=100 %=1 wt%=1 g/100g=1 permille=0.1 ‰=0.1\ncmol:mol/l=1e3 mmol/l=1 mol/m3=1 umol/l=1e-3 mmol/m3=1e-3 nmol/l=1e-6 pmol/l=1e-9\n"
  "mlt:mol/kg=1e3 mmol/kg=1 umol/kg=1e-3\nmass:t=1e9 tonne=1e9 kg=1e6 g=1e3 mg=1 ug=1e-3 mcg=1e-3 ng=1e-6 pg=1e-9\nvol:m3=1e6 l=1e3 dm3=1e3 ml=1 cm3=1 cc=1 ul=1e-3 nl=1e-6\n"
  "den:g/cm3=1e3 g/ml=1e3 kg/l=1e3 kg/m3=1 g/l=1 mg/ml=1 mg/cm3=1\nlen:km=1e6 m_len=1e3 dm=100 cm=10 mm_len=1 um_len=1e-3 nm_len=1e-6 pm_len=1e-9 angstrom=1e-7\n"
  "ar:km2=1e6 ha=1e4 m2=1 dm2=0.01 cm2=1e-4 mm2=1e-6\nsa:m2/g=1 cm2/g=1e-4 m2/kg=1e-3\ntm:d=86400 day=86400 days=86400 h=3600 hr=3600 hrs=3600 min=60 s_time=1 sec=1 ms_time=1e-3 us=1e-6 ns=1e-9\n"
  "pr:gpa=1e9 mpa=1e6 kpa=1e3 hpa=100 pa=1 mpa_small=1e-3 bar=1e5 mbar=100 atm=101325 torr=133.32236842105263 mmhg=133.322387415 psi=6894.757293168\n"
  "en:mj=1e6 kj=1e3 j=1 mj_small=1e-3 kwh=3.6e6 wh=3600 kcal=4184 cal=4.184\nme:kj/mol=1 j/mol=1e-3 kcal/mol=4.184 cal/mol=0.004184\nse:j/g=1 kj/kg=1 wh/kg=3.6 kwh/kg=3600 wh/g=3600\n"
  "pw:gw=1e9 mw=1e6 kw=1e3 w=1 mw_small=1e-3 uw=1e-6\ncu:ma_mega=1e6 ka=1e3 a=1 ma=1e-3 ua=1e-6\nv:mv_mega=1e6 kv=1e3 v=1 mv=1e-3 uv=1e-6\n"
  "cd:s_cond=1 ms_cond=1e-3 us_cond=1e-6\ncv:s/m=1 s/cm=100 ms/cm=0.1 us/cm=1e-4\nsc:mah/g=1 ah/g=1000 mah/kg=1e-3 ah/kg=1\nj:ma/cm2=1 a/cm2=1000 a/m2=0.1 ua/cm2=1e-3"
).splitlines():
  _dm,_rs=_ln.split(":",1)
  for _it in _rs.split():_u,_v=_it.split("=",1);UNIT_DIMENSIONS.setdefault(_u,[]).append((_dm,D(_v)))
UNIT_ALIASES:dict[str,str]=dict(p.split("=",1) for p in(
  "å=angstrom degc=degc °c=degc ℃=degc kelvin=kelvin degf=degf °f=degf ℉=degf 毫克/升=mg/l 微克/毫升=ug/ml 微克/升=ug/l 克/升=g/l 毫克/毫升=mg/ml 毫克/千克=mg/kg 微克/千克=ug/kg 毫摩尔/升=mmol/l 摩尔/升=mol/l 微摩尔/升=umol/l 毫升=ml 微升=ul 升=l 千克=kg 克=g 毫克=mg 微克=ug 小时=h 分钟=min 秒=s_time 摄氏度=degc 开尔文=kelvin 帕=pa 千帕=kpa 兆帕=mpa"
).split())
DATE_INPUT_FORMATS=("%Y-%m-%d","%Y/%m/%d","%Y.%m.%d","%Y年%m月%d日","%Y-%m-%d %H:%M:%S","%Y/%m/%d %H:%M:%S","%Y.%m.%d %H:%M:%S","%Y-%m-%d %H:%M","%Y/%m/%d %H:%M","%d-%b-%Y","%d %b %Y","%b %d, %Y","%B %d, %Y","%Y%m%d")
AMBIG_DATE_RE,TZ_RE,NO_COLON_TZ_RE=re.compile(r"^(\d{1,2})[/\-](\d{1,2})[/\-](\d{4})$"),re.compile(r"^([+-])(\d{2}):?(\d{2})$"),re.compile(r"([+-]\d{2})(\d{2})$")
EXCEL_EPOCH,_Z,_O=datetime(1899,12,30),D("0"),D("1")
_TEMP_AFFINE={("kelvin","degc"):(D("-273.15"),_O,_O,_Z),("degc","kelvin"):(D("273.15"),_O,_O,_Z),("degf","degc"):(D("-32"),D("5"),D("9"),_Z),("degc","degf"):(_Z,D("9"),D("5"),D("32")),("degf","kelvin"):(D("-32"),D("5"),D("9"),D("273.15")),("kelvin","degf"):(D("-273.15"),D("9"),D("5"),D("32"))}
@functools.total_ordering
class _Rev:
  __slots__=("v",)
  def __init__(self,v:Any):self.v=v
  def __eq__(self,o:object):return isinstance(o,_Rev) and self.v==o.v
  def __lt__(self,o:"_Rev"):return self.v>o.v
def sha256_file(p:Path)->str:
  h=hashlib.sha256()
  with p.open("rb") as f:
    for ch in iter(lambda:f.read(65536),b""):h.update(ch)
  return h.hexdigest()
def atomic_write_text(p:Path,text:str,encoding:str="utf-8")->None:
  p.parent.mkdir(parents=True, exist_ok=True); t = p.with_name(f".{p.name}.tmp.{os.getpid()}")
  t.write_text(text,encoding=encoding,newline="");t.replace(p)
def atomic_write_json(p:Path,data:Any)->None:atomic_write_text(p,json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False)+"\n")
def read_json_safe(p:Path)->Any:return json.loads(detect_encoding(p.read_bytes())[1])
def normalize_cell_text(val:Any,use_nfkc:bool=True,strip_invisible:bool=True,strip_ws:bool=True,normalize_minus:bool=True)->str:
  if val is None:return ""
  s=str(val)
  if strip_invisible:
    s=_CTRL_RE.sub("",s)
    for ch in "\ufeff\u200b\u200c\u200d\u2060\u00ad":s=s.replace(ch,"")
    for sp in "\u00a0\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u202f\u3000":s=s.replace(sp," ")
  if use_nfkc: s = unicodedata.normalize("NFKC", TEN_SUP_RE.sub(lambda m: f"{m.group(1)}^{m.group(2).translate(SUP_TR)}", s))
  if normalize_minus:
    for ch in "\u2212\u2010\u2011\uff0d":s=s.replace(ch,"-")
  return s.strip() if strip_ws else s
_nc=normalize_cell_text
def detect_mojibake(text:str)->list[str]:return[m for m in MOJIBAKE_MARKERS if m in text]
def repair_mojibake_cell(text:str)->tuple[str,bool]:
  if not text or not any(m in text for m in UTF8_AS_LATIN_MARKERS):return text,False
  def _try(seg:str):
    for cd in("cp1252","latin1"):
      try:
        c=seg.encode(cd).decode("utf-8")
        if c!=seg and "\ufffd" not in c:return c
      except (UnicodeEncodeError,UnicodeDecodeError):pass
    return None
  if(w:=_try(text)) is not None:return w,True
  parts,buf,chg=[],[],False
  def _fl():
    nonlocal chg
    if not buf:return
    seg="".join(buf);buf.clear();rep=_try(seg) if any(m in seg for m in UTF8_AS_LATIN_MARKERS) else None
    parts.append(rep if rep is not None else seg);chg=chg or(rep is not None)
  for ch in text:
    try:ch.encode("cp1252");buf.append(ch)
    except UnicodeEncodeError:_fl();parts.append(ch)
  _fl()
  return("".join(parts),True) if chg else (text,False)
def audit_decoded_text(text:str,encoding:str,bom:str|None=None)->dict[str,Any]:
  nul_n,rep_n,nonch,ctrl=text.count("\x00"),text.count("\ufffd"),0,{}
  for ch in text:
    cp=ord(ch)
    if cp and ((1 <= cp <= 0x1F and cp not in (9, 10, 13)) or cp == 0x7F or 0x80 <= cp <= 0x9F): k = f"U+{cp:04X}"; ctrl[k] = ctrl.get(k, 0) + 1
    elif 0xD800<=cp<=0xDFFF or cp in(0xFFFE,0xFFFF):nonch+=1
  bom_n=text.count("\ufeff")
  bom_lns=[i for i,ln in enumerate(text.splitlines(),1) if "\ufeff" in ln][:10] if bom_n else []
  bh,prb,ncr=(1 in bom_lns),text[:40000],text.replace("\r\n","")
  mj,meol,cn=detect_mojibake(prb),(sum(["\r\n" in text,"\n" in ncr,"\r" in ncr])>1),sum(ctrl.values())
  cs=",".join(sorted(ctrl)[:6]);ms=",".join(mj[:6])
  iss = [x for x in (f"residual_nul_chars:{nul_n}" if nul_n else "", f"replacement_chars:{rep_n}" if rep_n else "", f"illegal_control_chars:{cn}({cs})" if cn else "", f"surrogate_or_nonchar:{nonch}" if nonch else "", f"residual_bom:{bom_n}(header={bh})" if bom_n else "", f"mojibake_fragments:{ms}" if mj else "", "mixed_line_endings" if meol else "") if x]
  return{"encoding":encoding,"bom":bom,"healthy":(nul_n==rep_n==cn==nonch==bom_n==0 and not mj),"nul_char_count":nul_n,"replacement_char_count":rep_n,"illegal_control_char_count":cn,"illegal_control_chars":dict(sorted(ctrl.items())[:12]),"surrogate_or_nonchar_count":nonch,"residual_bom_count":bom_n,"residual_bom_in_header":bh,"residual_bom_lines":bom_lns,"mojibake_markers":mj[:10],"mojibake_hit_count":sum(prb.count(m) for m in mj),"mixed_line_endings":meol,"issues":iss}
def detect_encoding_with_audit(raw:bytes,preferred:str|None=None)->tuple[str,str,list[str],dict[str,Any]]:
  ws:list[str]=[]
  if not raw:return "utf-8","",["empty_file_bytes"],audit_decoded_text("","utf-8")
  def _fin(e:str,t:str,b:str|None=None):
    a=audit_decoded_text(t,e,b);ws.extend(i for i in a["issues"] if i not in ws);return e,t,ws,a
  if preferred:
    try:
      t=raw.decode(preferred)
      if preferred.lower() not in ("utf-8", "utf-8-sig", "utf8"): ws.append(f"non_utf8_source_encoding:{preferred}")
      return _fin(preferred,t)
    except (UnicodeDecodeError, LookupError): ws.append(f"preferred_encoding_failed:{preferred}")
  for sig,cd,lbl,wt in((b"\xff\xfe\x00\x00","utf-32-le","utf-32-le","utf32_bom"),(b"\x00\x00\xfe\xff","utf-32-be","utf-32-be","utf32_bom"),(b"\xef\xbb\xbf","utf-8","utf-8-sig","utf8_bom"),(b"\xff\xfe","utf-16-le","utf-16-le","utf16_bom"),(b"\xfe\xff","utf-16-be","utf-16-be","utf16_bom")):
    if raw.startswith(sig):
      pay=raw[len(sig):]
      if cd.startswith("utf-16") and len(pay)%2:ws.append("utf16_odd_byte_length");pay=pay[:-1]
      try:
        t = pay.decode(cd); ws.append("utf8_bom_detected" if cd == "utf-8" else f"{wt}_detected:{lbl}")
        if cd != "utf-8": ws.append(f"non_utf8_source_encoding:{lbl}")
        return _fin(lbl,t,lbl)
      except UnicodeDecodeError:
        if cd.startswith("utf-16"): ws.extend([f"utf16_bom_with_invalid_bytes:{lbl}", f"non_utf8_source_encoding:{lbl}"]); return _fin(lbl, pay.decode(cd, errors="replace"), lbl)
        ws.append(f"{wt}_with_invalid_bytes")
  smp=raw[:8192];el=len(smp)-(len(smp)%2)
  if b"\x00" in smp and el>=4:
    se,half=smp[:el],el//2
    ev,od=sum(1 for i in range(0,el,2) if se[i]==0),sum(1 for i in range(1,el,2) if se[i]==0)
    lnl=any(se[i] in(10,13) and se[i+1]==0 for i in range(0,el,2))
    bnl=any(se[i]==0 and se[i+1] in(10,13) for i in range(0,el,2))
    c16="utf-16-le" if((od>=max(2,int(half*0.2)) and od>=max(4,ev*4)) or(lnl and not bnl and od>=2 and od>ev*3)) else ("utf-16-be" if((ev>=max(2,int(half*0.2)) and ev>=max(4,od*4)) or(bnl and not lnl and ev>=2 and ev>od*3)) else None)
    if c16:
      pay=raw[:-1] if len(raw)%2 else raw
      if len(raw)%2:ws.append("utf16_odd_byte_length")
      ws.extend([f"utf16_bomless_detected:{c16}", f"non_utf8_source_encoding:{c16}"])
      try:return _fin(c16,pay.decode(c16))
      except UnicodeDecodeError: ws.append(f"utf16_bomless_with_invalid_bytes:{c16}"); return _fin(c16, pay.decode(c16, errors="replace"))
    nc = raw.count(b"\x00"); ws.append(f"nul_bytes_detected:{nc}")
  try:return _fin("utf-8",raw.decode("utf-8"))
  except UnicodeDecodeError:pass
  try:raw.decode("gb2312");ws.append("non_utf8_source_encoding:gb18030");return _fin("gb18030",raw.decode("gb18030"))
  except UnicodeDecodeError:pass
  gb=we=wt=None
  try:gb=raw.decode("gb18030")
  except UnicodeDecodeError:pass
  for enc in("cp1252","latin1"):
    try:wt,we=raw.decode(enc),enc;break
    except UnicodeDecodeError:pass
  if gb is not None and wt is not None and we:
    okg=extg=0
    for ch in gb[:10000]:
      if ord(ch)>127:
        try:ch.encode("gb2312");okg+=1
        except UnicodeEncodeError:extg+=1
    ce, ct = (we, wt) if extg > okg else ("gb18030", gb); ws.append(f"non_utf8_source_encoding:{ce}"); return _fin(ce, ct)
  if wt is not None and we: ws.append(f"non_utf8_source_encoding:{we}"); return _fin(we, wt)
  if gb is not None:ws.append("non_utf8_source_encoding:gb18030");return _fin("gb18030",gb)
  ws.append("decode_fallback_with_replacement_chars");return _fin("utf-8-replace",raw.decode("utf-8",errors="replace"))
def detect_encoding(raw:bytes,preferred:str|None=None)->tuple[str,str,list[str]]:return detect_encoding_with_audit(raw,preferred)[:3]
def _dec_places(d:D)->int:e=d.as_tuple().exponent;return max(0,-e) if isinstance(e,int) else 0
def _valid_sfx(u:str)->bool:return(not u) or(not(u[0] in "-/:." and len(u)>1 and u[1].isdigit()) and len(u)<=28 and len(u.split())<=3 and bool(re.match(r"^[(\[]?[A-Za-zμµ%°℃℉‰Å\u4e00-\u9fff][A-Za-zμµ%°℃℉‰Å\u4e00-\u9fff0-9/·•⋅\*\^\-\s()\[\]]*$",u)))
def _iters(eu:bool):return[(_P_EU,True),(_P_STD,False)] if eu else [(_P_STD,False)]
def _pnum(s:str,eu:bool=False,sth:bool=True)->D|None:
  s=s.strip()
  if(m:=re.match(r"^([+-]?[\d.,]+)\s*[xX×\*]\s*10(?:\s*\^\s*([+-]?\d+)|\s*([+-]\d+))$",s)):
    mt,ex=m.group(1),(m.group(2) if m.group(2) is not None else m.group(3))
    s = f"{(mt.replace('.', '').replace(',', '.') if eu else (mt.replace(',', '') if sth else mt))}e{ex}"
  else:s=s.replace(".","").replace(",",".") if eu else (s.replace(",","") if sth else s)
  try:return D(s)
  except InvalidOperation:return None
def canonicalize_unit(unit:str|None)->str:
  if not unit:return ""
  u=_nc(unit).replace("µ","μ")
  if len(u)>=2 and(u[0],u[-1]) in(("(",")"),("[","]")):u=u[1:-1].strip()
  if not u:return ""
  if u.replace(" ","") in CASE_SENSITIVE_UNITS:return CASE_SENSITIVE_UNITS[u.replace(" ","")]
  ue=re.sub(r"\^","",re.sub(r"\s*[·•⋅\*]\s*"," ",u))
  mn=re.match(r"^([A-Za-zμ%°0-9]+)\s+([A-Za-zμ%°]+)-([123])$",ue)
  ue = (f"{mn.group(1)}/{mn.group(2)}" + ("" if mn.group(3) == "1" else mn.group(3))) if mn else ue.replace(" ", "")
  if ue in CASE_SENSITIVE_UNITS:return CASE_SENSITIVE_UNITS[ue]
  low=ue.lower().replace("μ","u")
  return UNIT_ALIASES.get(low,UNIT_ALIASES.get(ue.lower(),low))
def is_known_unit(unit:str|None)->bool:c=canonicalize_unit(unit);return bool(c) and(c in UNIT_DIMENSIONS or c in("degc","kelvin","degf"))
def resolve_affine_transform(fu:str|None,tu:str|None):
  f,t=canonicalize_unit(fu),canonicalize_unit(tu)
  if not f or not t:return None
  if f==t:return _Z,_O,_O,_Z
  if(f,t) in _TEMP_AFFINE:return _TEMP_AFFINE[(f,t)]
  return next(((_Z,mf,mt,_Z) for df,mf in UNIT_DIMENSIONS.get(f,()) for dt,mt in UNIT_DIMENSIONS.get(t,()) if df==dt),None)
def apply_affine_scalar(x:D,tr)->D:return(x+tr[0])*tr[1]/tr[2]+tr[3]
def apply_affine_delta(dx:D,tr)->D:return abs(dx*tr[1]/tr[2])
def resolve_unit_transform(fu:str|None,tu:str|None):
  tr=resolve_affine_transform(fu,tu);return None if tr is None else (tr[1]/tr[2],tr[0]*tr[1]/tr[2]+tr[3])
def format_decimal(dec:D,prec:int|None=None)->str:
  if prec is not None and prec>=0:
    q=_O if prec==0 else D("1."+"0"*prec)
    try:dec=dec.quantize(q,rounding=ROUND_HALF_UP)
    except InvalidOperation:
      with localcontext() as ctx:ctx.prec=max(28,abs(dec.adjusted() if not dec.is_zero() else 0)+prec+6);dec=dec.quantize(q,rounding=ROUND_HALF_UP)
    return format(_Z.quantize(q) if dec==0 else dec,"f")
  if dec==0:return "0"
  s=format(dec,"f")
  if "." in s:s=s.rstrip("0").rstrip(".")
  return "0" if s in("-0","-0.0","") else s
def is_zero_literal_text(raw:str)->bool:return bool(ZERO_LIT_RE.match(_nc(raw)))
def parse_censored_value(raw:str,decimal_comma:bool=False):
  s=_nc(raw)
  if not s or s[0] not in "<≤>≥":return None
  for pats,eu in _iters(decimal_comma):
    if(m:=pats[0].match(s)) and _valid_sfx(m.group(3).strip()) and(d:=_pnum(m.group(2),eu)) is not None:
      return("below_lod" if m.group(1) in "<≤" else "above_uloq"),m.group(1),d,m.group(3).strip()
  return None
def parse_mean_sd(raw:str,decimal_comma:bool=False):
  s=_nc(raw)
  if not s or not any(t in s for t in("±","+/-","+-")):return None
  for pats,eu in _iters(decimal_comma):
    for idx,isp in((1,True),(2,False)):
      if not(m:=pats[idx].match(s)):continue
      ms,u1,es,tl=(m.group(1),"",m.group(2),m.group(3).strip()) if isp else (m.group(1),(m.group(2) or "").strip(),m.group(3),m.group(4).strip())
      ql=""
      if(mq:=ERR_QUAL_RE.match(tl)) and not is_known_unit(tl):tl,ql=(mq.group(1) or "").strip(),mq.group(2).strip()
      if _valid_sfx(u1) and _valid_sfx(tl) and(md:=_pnum(ms,eu)) is not None and(ed:=_pnum(es,eu)) is not None and ed>=0:
        return{"mean":md,"error":ed,"unit_mean":u1 or tl,"unit_err":tl or u1,"qualifier":ql}
  return None
def parse_interval(raw:str,decimal_comma:bool=False):
  s=_nc(raw)
  if not s or any(t in s for t in("±","+/-")) or s[0] in "<>≤≥" or re.match(r"^\d{4}-\d{1,2}-\d{1,2}",s) or SCI_T10_RE.match(s):return None
  for pats,eu in _iters(decimal_comma):
    for idx,isb in((3,True),(4,False)):
      if not(m:=pats[idx].match(s)):continue
      ls,u1,hs,u2=(m.group(1),"",m.group(2),m.group(3).strip()) if isb else (m.group(1),(m.group(2) or "").strip(),m.group(7),m.group(8).strip())
      if _valid_sfx(u1) and _valid_sfx(u2) and(ld:=_pnum(ls,eu)) is not None and(hd:=_pnum(hs,eu)) is not None:
        return{"low":ld,"high":hd,"unit_low":u1 or u2,"unit_high":u2 or u1,"bracket":isb}
  return None
def parse_number_and_unit(raw:str,strip_thousand_sep:bool=True,decimal_comma:bool=False,require_known_unit:bool=False):
  s=_nc(raw)
  if not s or s[0] in "<>≤≥" or "±" in s or "+/-" in s:return None,"",None
  if s.startswith(("–","—")) and len(s)>1 and(s[1].isdigit() or s[1]=="."):s="-"+s[1:]
  ok_u=lambda us:_valid_sfx(us) and(not require_known_unit or not us or is_known_unit(us))
  if(ms:=SCI_T10_RE.match(s)) and ok_u(us:=ms.group(4).strip()):
    if (d := _pnum(f"{ms.group(1)}e{ms.group(2) if ms.group(2) is not None else ms.group(3)}", False, strip_thousand_sep)) is not None: return d, us, _dec_places(d)
  if decimal_comma and (me := re.match(rf"^({_EN})\s*(.*)$", s)) and ok_u(us := me.group(2).strip()):
    if(d:=_pnum(me.group(1),True)) is not None:return d,us,_dec_places(d)
  if not (m := re.match(rf"^({_SN})(\s*)(.*)$", s)): return None, "", None
  ns,ws,us=m.group(1),m.group(2),m.group(3).strip()
  if not ok_u(us) or(require_known_unit and us and not ws and len(us)==1 and us.isalpha()):return None,"",None
  return(d,us,_dec_places(d)) if(d:=_pnum(ns,False,strip_thousand_sep)) is not None else (None,"",None)
def _resolve_rule_affine(iu:str,ru:str,hu:str,rule:dict[str,Any]):
  tu,exp_u=str(rule.get("target_unit") or ""),(iu if bool(rule.get("extract_inline_unit",True)) else "") or ru
  esrc=exp_u or str(rule.get("source_unit") or "") or hu or ""
  cs,ds=canonicalize_unit(esrc),canonicalize_unit(rule.get("source_unit"))
  md,ho=(not exp_u) or(bool(ds) and cs==ds),rule.get("offset") is not None
  ov=D(str(rule["offset"])) if ho else _Z
  if esrc:
    for k,fv in(rule.get("inline_unit_factors") or{}).items():
      if canonicalize_unit(k) == cs: o2 = ov if md else _Z; return (_Z, D(str(fv)), _O, o2), f"{esrc}->{tu}(x{fv}" + (f"+{o2})" if o2 else ")"), None
  if md and(rule.get("factor") is not None or(ho and(not esrc or(ds and cs==ds)))):
    fac=D(str(rule["factor"])) if rule.get("factor") is not None else _O
    return (_Z, fac, _O, ov), f"{esrc or 'implicit'}->{tu}(x{fac}" + (f"+{ov})" if ov else ")"), None
  if esrc and tu:
    if (tr := resolve_affine_transform(esrc, tu)) is not None: return tr, (f"{esrc}->{tu}(affine)" if (tr[0] or tr[3]) else f"{esrc}->{tu}(x{format_decimal(tr[1] / tr[2])})"), None
    if canonicalize_unit(tu) == cs: return (_Z, _O, _O, _Z), f"{esrc}->{tu}(x1)", None
  return None, "", f"unit_conversion_unresolved:{esrc}->{tu}"
def convert_unit_value(dec:D,iu:str,ru:str,hu:str,rule:dict[str,Any]):
  tr,n,e=_resolve_rule_affine(iu,ru,hu,rule);return(dec,"",e) if(e or tr is None) else (apply_affine_scalar(dec,tr),n,None)
def convert_unit_text(raw:str,target_unit:str="",source_unit:str|None=None,unit_column_val:str|None=None,header_unit:str|None=None,precision_digits:int|None=None,append_unit:bool=False,factor:Any=None,offset:Any=None,inline_unit_factors:dict[str,Any]|None=None,decimal_comma:bool=False,extract_inline_unit:bool=True,rule:dict[str,Any]|None=None)->dict[str,Any]:
  rl=dict(rule) if rule else {"target_unit":target_unit,"source_unit":source_unit,"precision_digits":precision_digits,"factor":factor,"offset":offset,"inline_unit_factors":inline_unit_factors or{},"extract_inline_unit":extract_inline_unit,"append_target_unit":append_unit}
  tu,prec,ru,hu,norm=str(rl.get("target_unit") or ""),rl.get("precision_digits"),unit_column_val or "",header_unit or "",_nc(raw)
  sfx = f" {tu}" if rl.get("append_target_unit") and tu else ""
  bad=lambda k,e,**kw:{"ok":False,"kind":k,"value":norm,"error":e,**kw}
  ok=lambda k,v,n,**kw:{"ok":True,"kind":k,"value":v,"note":n,"error":None,**kw}
  if(cs:=parse_censored_value(raw,decimal_comma)):
    sem,op,d,iu=cs;cd,n,e=convert_unit_value(d,iu,ru,hu,rl)
    return bad("censored", e, semantic=sem) if e else ok("censored", f"{op}{format_decimal(cd, prec)}{sfx}", n, semantic=sem, decimal=cd)
  if(msd:=parse_mean_sd(raw,decimal_comma)):
    tm,nm,em=_resolve_rule_affine(msd["unit_mean"],ru,hu,rl);te,_,ee=_resolve_rule_affine(msd["unit_err"],ru,hu,rl)
    if em or ee or tm is None or te is None:return bad("mean_sd",em or ee)
    mv,ev=apply_affine_scalar(msd["mean"],tm),apply_affine_delta(msd["error"],te)
    q = f" {msd['qualifier']}" if msd["qualifier"] else ""
    return ok("mean_sd", f"{format_decimal(mv, prec)} ± {format_decimal(ev, prec)}{sfx}{q}", f"{nm}[delta_scale_only]", mean=mv, error_val=ev)
  if(iv:=parse_interval(raw,decimal_comma)):
    tl,nl,el=_resolve_rule_affine(iv["unit_low"],ru,hu,rl);th,_,eh=_resolve_rule_affine(iv["unit_high"],ru,hu,rl)
    if el or eh or tl is None or th is None:return bad("interval",el or eh)
    v1,v2=apply_affine_scalar(iv["low"],tl),apply_affine_scalar(iv["high"],th)
    lo,hi=(v1,v2) if v1<=v2 else (v2,v1);ls,hs=format_decimal(lo,prec),format_decimal(hi,prec)
    return ok("interval", f"[{ls}, {hs}]{sfx}" if iv["bracket"] else f"{ls}–{hs}{sfx}", f"{nl}[interval_both_bounds]", low=lo, high=hi)
  d,iu,_=parse_number_and_unit(raw,decimal_comma=decimal_comma)
  if d is not None:
    cd,n,e=convert_unit_value(d,iu,ru,hu,rl)
    return bad("scalar", e, decimal=d, inline_unit=iu) if e else ok("scalar", f"{format_decimal(cd, prec)}{sfx}", n, decimal=cd)
  return bad("non_numeric","non_numeric_value")
def sniff_delimiter(text:str,preferred:str|None=None):
  if preferred:return preferred,[]
  lns=[ln for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")][:25]
  if not lns:return ",",["delimiter_uncertain_default_comma"]
  bd,bs=None,(-1.0,0)
  for d in ",\t;|":
    if not(m:=[w for w in(len(next(csv.reader([ln],delimiter=d))) for ln in lns) if w>1]):continue
    fr:dict[int,int]={}
    for w in m:fr[w]=fr.get(w,0)+1
    mw,mc=max(fr.items(),key=lambda kv:(kv[1],kv[0]))
    if(mc/len(lns),mw)>bs:bs,bd=(mc/len(lns),mw),d
  if bd and bs[0]>=0.4:return bd,[]
  try:return csv.Sniffer().sniff("\n".join(lns),delimiters=",\t;|").delimiter,[]
  except csv.Error:
    c={d:"\n".join(lns).count(d) for d in ",\t;|"};b=max(c,key=c.get)
    return(b,[]) if c[b] else (",",["delimiter_uncertain_default_comma"])
def looks_like_units_row(row:list[str])->bool:
  ne=[_nc(c) for c in row if _nc(c)]
  if len(ne)<2:return False
  num=lambda x:bool(re.match(r"^[+-]?\d+(?:\.\d+)?$",x))
  hits=sum(1 for c in ne if(st:=c.strip("()[] ")) and not num(st) and(is_known_unit(st) or(len(st)<=14 and((c[0],c[-1]) in(("(",")"),("[","]")) or any(x in st for x in "/°%μµ^·")))))
  return hits>=max(2,(len(ne)+1)//2) and not any(num(c.strip("()[] ")) for c in ne)
def load_table(path:Path,sheet_name:str|None=None,encoding:str|None=None,delimiter:str|None=None,header_row:int|None=None,skip_rows:int=0,combine_header_rows:list[int]|None=None,units_row:int|None=None,fix_header_mojibake:bool=False,skip_blank_rows:bool=True)->dict[str,Any]:
  sfx,ws,shs,eaud=path.suffix.lower(),[],[],{}
  if sfx in(".xlsx",".xlsm"):
    try:import openpyxl
    except ImportError as exc: raise RuntimeError(f"openpyxl required for {path.name}: {exc}") from exc
    wb=openpyxl.load_workbook(path,read_only=True,data_only=True);shs=list(wb.sheetnames)
    if sheet_name and sheet_name not in shs: ws.append(f"requested_sheet_not_found:{sheet_name};fallback={shs[0]}")
    ch=sheet_name if(sheet_name and sheet_name in shs) else shs[0]
    rr=[["" if c is None else str(c) for c in r] for r in wb[ch].iter_rows(values_only=True)];wb.close()
    enc, delim, eaud = f"xlsx:{ch}", "xlsx", {"encoding": f"xlsx:{ch}", "bom": None, "healthy": True, "issues": []}
  elif sfx==".json":
    enc,txt,ew,eaud=detect_encoding_with_audit(path.read_bytes(),encoding);ws.extend(ew);pay=json.loads(txt)
    recs=next((pay[k] for k in("rows","records","data","items","table") if isinstance(pay,dict) and isinstance(pay.get(k),list)),pay)
    if not isinstance(recs, list): raise ValueError(f"Unsupported JSON table in {path.name}")
    if recs and isinstance(recs[0],dict):
      dr=[r for r in recs if isinstance(r,dict)];rks=list(dict.fromkeys(k for r in dr for k in r))
      hdrs=[_nc(repair_mojibake_cell(str(k))[0] if fix_header_mojibake else str(k)) for k in rks]
      rows=[["" if r.get(rk) is None else str(r.get(rk)) for rk in rks] for r in dr]
      return{"headers":hdrs,"rows":rows,"source_lines":list(range(1,len(rows)+1)),"encoding":enc,"encoding_audit":eaud,"delimiter":"json","ragged_rows":[],"warnings":ws,"sheet_names":[],"skipped_preamble_rows":[],"units_by_header":{}}
    rr,delim=[["" if c is None else str(c) for c in r] for r in recs if isinstance(r,list)],"json"
  else:
    enc,txt,ew,eaud=detect_encoding_with_audit(path.read_bytes(),encoding);ws.extend(ew)
    delim,dw=sniff_delimiter(txt,delimiter or("\t" if sfx==".tsv" else None));ws.extend(dw)
    rr=list(csv.reader(io.StringIO(txt.replace("\x00","") if "\x00" in txt else txt,newline=""),delimiter=delim))
  ir,skp=[(i+1,r) for i,r in enumerate(rr)],[]
  ret=lambda h,rs,sl,rg,uh,w:{"headers":h,"rows":rs,"source_lines":sl,"encoding":enc,"encoding_audit":eaud,"delimiter":delim,"ragged_rows":rg,"warnings":w,"sheet_names":shs,"skipped_preamble_rows":skp,"units_by_header":uh}
  if not ir:return ret([],[],[],[],{},ws+["empty_table"])
  hrep=0
  def _ch(v:str):
    nonlocal hrep
    if fix_header_mojibake and v:
      rv,ok=repair_mojibake_cell(v)
      if ok:hrep+=1;v=rv
    return _nc(v)
  if combine_header_rows:
    hi=sorted({int(x) for x in combine_header_rows if int(x)>=1});hr=[r for ln,r in ir if ln in hi]
    if not hr:return ret([],[],[],[],{},ws+["empty_table"])
    rh=[" ".join(dict.fromkeys(_ch(r[c]) for r in hr if c<len(r) and _ch(r[c]))) for c in range(max(len(r) for r in hr))]
    skp,didx=[{"source_line":ln,"preview":" | ".join(r[:3])[:80]} for ln,r in ir if ln<min(hi)],[(ln,r) for ln,r in ir if ln>max(hi)]
  else:
    sk=(header_row-1) if(header_row and header_row>=1) else skip_rows
    if not header_row and sk<=0 and len(rr)>=2 and any(sum(1 for c in r if _nc(c))>=2 for r in rr[:25]):
      for i,r in enumerate(rr[:10]):
        ne=[_nc(c) for c in r if _nc(c)]
        if not ne or ne[0].startswith("#") or(len(ne)==1 and any(sum(1 for c in rr[j] if _nc(c))>=2 for j in range(i+1,min(i+3,len(rr))))):sk+=1
        else:break
      if sk: ws.append(f"preamble_rows_skipped:{sk}")
    skp,rem=[{"source_line":ln,"preview":" | ".join(r[:3])[:80]} for ln,r in ir[:sk]],ir[sk:]
    if not rem:return ret([],[],[],[],{},ws+["empty_table"])
    rh,didx=[_ch(h) for h in rem[0][1]],rem[1:]
  if hrep: ws.append(f"header_mojibake_repaired:{hrep}")
  mne=len(rh)
  while mne>0 and not rh[mne-1] and not any(mne-1<len(r) and _nc(r[mne-1]) for _,r in didx):mne-=1
  if 0<mne<len(rh):
    trm=len(rh)-mne;rh=rh[:mne]
    didx=[(ln,r[:mne] if len(r)<=mne+trm and all(not _nc(c) for c in r[mne:]) else r) for ln,r in didx]
    ws.append(f"trailing_empty_cols_trimmed:{trm}")
  sh,headers={},[]
  for i,h in enumerate(rh):
    b = h or f"unnamed_col_{i}"; sh[b] = sh.get(b, 0) + 1; headers.append(f"{b}__{sh[b]}" if sh[b] > 1 else b)
    if sh[b] > 1: ws.append(f"duplicate_header_disambiguated:{b}")
  uhdr:dict[str,str]={}
  if units_row is not None:
    nd=[]
    for ln,r in didx:
      if ln == units_row: uhdr.update({h: _ch(r[i]).strip("()[] ") for i, h in enumerate(headers) if i < len(r) and _ch(r[i])}); ws.append(f"units_row_extracted:line_{ln}")
      else:nd.append((ln,r))
    didx=nd
  elif didx and looks_like_units_row(didx[0][1]): ws.append(f"possible_units_row_at_line:{didx[0][0]}")
  nc,rows,slns,rag,blk=len(headers),[],[],[],0
  for sln,r in didx:
    if skip_blank_rows and all(not _nc(c) for c in r):blk+=1;continue
    if len(r)!=nc:
      rg:dict[str,Any]={"source_line":sln,"expected_cols":nc,"actual_cols":len(r)}
      if len(r)<nc:r=list(r)+[""]*(nc-len(r))
      else:rg["extra_cells"]=[_nc(c) for c in r[nc:]];r=list(r[:nc])
      rag.append(rg)
    rows.append(r);slns.append(sln)
  if blk: ws.append(f"blank_data_lines_skipped:{blk}")
  if rag: ws.append(f"ragged_row_count:{len(rag)}")
  return ret(headers,rows,slns,rag,uhdr,ws)
def build_missing_policy(rules:dict[str,Any])->dict[str,Any]:
  mc=rules.get("missing_semantics") or{};pz,ws=bool(mc.get("preserve_zero_literal",True)),[]
  base={k.lower():v for k,v in DEFAULT_MISSING_TOKENS.items()} if bool(mc.get("use_default_tokens",True)) else {"":"missing_entry"}
  def _ins(dst,src,ctx):
    for k,v in src.items():
      kn=_nc(k).lower()
      if pz and is_zero_literal_text(kn): ws.append(f"zero_literal_sentinel_blocked:{ctx}[{k!r}]")
      else:dst[kn]=str(v)
  _ins(base,mc.get("token_map") or{},"token_map")
  cov:dict[str,dict[str,str]]={}
  for ck,cm in(mc.get("column_token_map") or{}).items():
    if isinstance(cm, dict): cov[ck] = {}; _ins(cov[ck], cm, f"column_token_map[{ck!r}]")
  uprot={str(u["unit_column"]) for u in(rules.get("unit_conversions") or{}).values() if isinstance(u,dict) and u.get("unit_column")}
  return{"base":base,"col_ov":cov,"preserve_zero":pz,"warnings":ws,"apply_cols":set(mc["apply_to_columns"]) if mc.get("apply_to_columns") is not None else None,"exclude_cols":set(mc.get("exclude_columns") or[]),"unit_prot":uprot,"pk_set":set(rules.get("primary_keys") or[]),"keep_raw":bool(mc.get("keep_raw_in_value",False)),"std_blank":str(mc.get("standardized_blank_for_missing","")),"emit_flags":bool(mc.get("emit_flag_columns",False)),"flag_sfx":str(mc.get("emit_flag_column_suffix") or "__qc_flag")}
def col_missing_map(pol:dict[str,Any],col:str):
  prot=col in pol["exclude_cols"] or col in pol["unit_prot"] or col in pol["pk_set"]
  sc=(pol["apply_cols"] is None or col in pol["apply_cols"]) and col not in pol["exclude_cols"]
  em={"":"missing_entry"}
  if col in pol["col_ov"]:
    if sc and col not in pol["unit_prot"]:em.update(pol["base"])
    em.update(pol["col_ov"][col])
  elif sc and col not in pol["unit_prot"] and(not prot or(pol["apply_cols"] is not None and col in pol["apply_cols"])):em.update(pol["base"])
  return em,prot
def assert_no_forbidden_imputation(rules:dict[str,Any])->None:
  mc,bad=rules.get("missing_semantics") or{},lambda x:any(b in str(x).lower() for b in FORBIDDEN_IMPUTE_WORDS)
  if isinstance(mc,dict) and(any(bad(v) for v in(mc.get("token_map") or{}).values()) or any(isinstance(cm,dict) and any(bad(v) for v in cm.values()) for cm in(mc.get("column_token_map") or{}).values()) or any(mc.get(k) and bad(mc[k]) for k in("strategy","fill_method","imputation","impute"))):
    raise ValueError("Forbidden statistical imputation in missing_semantics")
  if any(rules.get(k) for k in("imputation","impute","fill_strategy")) or any(isinstance(q,dict) and bad(q.get("action") or "") for q in(rules.get("qc_rules") or{}).values()):
    raise ValueError("Forbidden statistical imputation configuration")
def parse_date_iso(raw:str,target_fmt:str="%Y-%m-%d",extra_formats:list[str]|None=None,target_tz:str|None=None,parse_excel_serial:bool=False):
  s=_nc(raw)
  if not s:return None,None
  tzo=None
  if target_tz:
    up=target_tz.strip().upper()
    if up in("UTC","Z","GMT"):tzo=timezone.utc
    elif(mt:=TZ_RE.match(up)):sg=1 if mt.group(1)=="+" else -1;tzo=timezone(timedelta(hours=sg*int(mt.group(2)),minutes=sg*int(mt.group(3))))
  for fmt in(extra_formats or[]):
    try:dt=datetime.strptime(s,fmt);return(dt.astimezone(tzo) if tzo and dt.tzinfo else dt).strftime(target_fmt),fmt
    except ValueError:pass
  if "T" in s or s.endswith("Z") or re.search(r"[+-]\d{2}:?\d{2}$",s):
    try:dt=datetime.fromisoformat(NO_COLON_TZ_RE.sub(r"\1:\2",s[:-1]+"+00:00" if s.endswith("Z") else s));return(dt.astimezone(tzo) if tzo and dt.tzinfo else dt).strftime(target_fmt),"iso8601"
    except ValueError:pass
  for fmt in DATE_INPUT_FORMATS:
    try:return datetime.strptime(s,fmt).strftime(target_fmt),fmt
    except ValueError:pass
  if(ma:=AMBIG_DATE_RE.match(s)):
    p1,p2,yr=int(ma.group(1)),int(ma.group(2)),int(ma.group(3))
    if p1<=12 and p2<=12:return None,"ambiguous_date_format"
    try:return(datetime(yr,p2,p1).strftime(target_fmt),"unambiguous_dmy") if p1>12 else (datetime(yr,p1,p2).strftime(target_fmt),"unambiguous_mdy")
    except ValueError:pass
  if parse_excel_serial and re.match(r"^\d{5}(?:\.\d+)?$",s) and 20000<=float(s)<=80000:return(EXCEL_EPOCH+timedelta(days=float(s))).strftime(target_fmt),"excel_serial"
  return None,"unparseable_date"
def normalize_dup_token(val:str,modes:list[str])->str:
  s=_nc(val,"nfkc" in modes,True,"strip" in modes,True)
  if "lower" in modes:s=s.lower()
  if "collapse_spaces" in modes:s=re.sub(r"\s+"," ",s)
  if "strip_punct" in modes or "strip_unit_punct" in modes:s=re.sub(r"[\s_\-/·\.]+","",s)
  return s
def canonical_row_tuple(d:dict[str,str],headers:list[str])->tuple[str,...]:return tuple(_nc(d.get(h,"")) for h in headers)
def canonical_row_sha256(d:dict[str,str],headers:list[str])->str:return hashlib.sha256(json.dumps([_nc(d.get(h,"")) for h in headers],ensure_ascii=False,separators=(",",":")).encode("utf-8")).hexdigest()
def deduplicate_rows(processed,headers:list[str],key_cols:list[str],raw_key_cols:list[str],norm_modes:list[str],dup_action:str="deduplicate",tie_breaker:str="keep_most_complete",on_conflict:str="apply_tie_breaker",ts_col:str|None=None,ts_order:str="desc",sort_output:bool=False):
  dgrps,dconfs,dropped,dids=[],[],[],set()
  if not key_cols:return list(processed),dgrps,dconfs,dropped,dids
  bkt:dict[tuple[str,...],list[Any]]={}
  for it in processed:
    kt=tuple(normalize_dup_token(it["d"].get(k,""),norm_modes) for k in key_cols)
    if not any(kt):it["fl"].append("blank_primary_key")
    elif raw_key_cols!=["*"] and any(not p for p in kt):it["fl"].append("missing_primary_key_component")
    else:bkt.setdefault(kt,[]).append(it)
  hts,hfn,tfn=bool(ts_col and ts_col in headers),canonical_row_sha256,canonical_row_tuple
  def _ck(x):
    d,ms=x["d"],x["ms"]
    vne,ane=sum(1 for h in headers if d.get(h,"")!="" and h not in ms),sum(1 for h in headers if d.get(h,"")!="")
    nt,rh=tfn(d,headers),hfn(d,headers)
    tv=_nc(d.get(ts_col,"")) if hts else "";te=0 if tv else 1
    if tie_breaker=="keep_latest_timestamp" and hts:return(te,_Rev(tv),-vne,-ane,nt,rh)
    if tie_breaker=="keep_earliest_timestamp" and hts:return(te,tv,-vne,-ane,nt,rh)
    return(-vne,-ane,te,(_Rev(tv) if ts_order!="asc" else tv),nt,rh) if hts else (-vne,-ane,nt,rh)
  for kt in sorted(bkt):
    grp=bkt[kt]
    if len(grp)<=1:continue
    kd,ccols,cdet=dict(zip(key_cols,kt)),[],{}
    for h in headers:
      if h not in key_cols and len({_nc(x["d"].get(h,"")) for x in grp if _nc(x["d"].get(h,""))})>1:
        ccols.append(h);cdet[h]=[{"source_row":x["r"],"value":x["d"].get(h,"")} for x in sorted(grp,key=lambda r:(_nc(r["d"].get(h,"")),hfn(r["d"],headers)))]
    win=grp[0] if tie_breaker=="keep_first" else (grp[-1] if tie_breaker=="keep_last" else min(grp,key=_ck))
    los=[x for x in grp if x["r"]!=win["r"]];lids=[x["r"] for x in los]
    dok=dup_action=="deduplicate" and tie_breaker!="flag_conflict" and not(ccols and on_conflict in("flag_only","keep_all_and_flag"))
    if dok:
      dids.update(lids)
      if ccols: win["fl"].append(f"duplicate_value_conflict(cols={','.join(ccols)})")
      for l in los: l["fl"].append(f"duplicate_dropped_in_favor_of_row_{win['r']}"); dropped.append({"source_row": l["r"], "source_line": l["ln"], "reason": f"duplicate_of_row_{win['r']}", "key": kd})
    else:
      for x in grp:x["fl"].append("duplicate_conflict_kept_all" if ccols else "duplicate_flagged_kept")
    gr={"normalized_key":kd,"source_rows":[x["r"] for x in grp],"kept_source_row":win["r"] if dok else None,"kept_row_sha256":hfn(win["d"],headers) if dok else None,"dropped_source_rows":lids if dok else [],"conflict_columns":ccols,"conflict_details":cdet,"tie_breaker":tie_breaker,"on_conflict":on_conflict,"action":dup_action if dok else "flag_only"}
    dgrps.append(gr)
    if ccols: dconfs.append({"normalized_key": kd, "conflict_columns": ccols, "distinct_values": {c: sorted({_nc(x["d"].get(c, "")) for x in grp if _nc(x["d"].get(c, ""))}) for c in ccols}, "resolution": "flag_only_kept_all" if not dok else f"deduplicated_via_{tie_breaker}", "kept_source_row": gr["kept_source_row"], "kept_row_sha256": gr["kept_row_sha256"], "source_rows": gr["source_rows"]})
  final=[x for x in processed if x["r"] not in dids]
  if sort_output:final.sort(key=lambda x:(tuple(normalize_dup_token(x["d"].get(k,""),norm_modes) for k in key_cols),tfn(x["d"],headers),hfn(x["d"],headers)))
  return final,dgrps,dconfs,dropped,dids
def _quantile(sv:list[D],q:D)->D:
  if len(sv)==1:return sv[0]
  p=D(len(sv)-1)*q;lo,hi=int(p),min(int(p)+1,len(sv)-1)
  return sv[lo]+(sv[hi]-sv[lo])*(p-D(lo))
def _run_dist_qc(rows,col:str,qc:dict[str,Any],evs)->None:
  m=str(qc.get("distribution_method") or "none").lower()
  pairs=[(it,it["nv"][col]) for it in rows if col in it["nv"]] if m in("iqr","mad") else []
  if len(pairs)<4:return
  vals=sorted(d for _,d in pairs)
  if m=="iqr":
    k=D(str(qc.get("distribution_threshold") or "1.5"));q1,q3=_quantile(vals,D("0.25")),_quantile(vals,D("0.75"))
    if q3==q1:return
    lo,hi=q1-k*(q3-q1),q3+k*(q3-q1)
    hits = [(it, f"qc_dist_outlier_iqr(k={k})", f"bounds=[{format_decimal(lo, 4)}, {format_decimal(hi, 4)}]") for it, d in pairs if d < lo or d > hi]
  else:
    th,med=D(str(qc.get("distribution_threshold") or "3.5")),_quantile(vals,D("0.5"))
    mad=_quantile(sorted(abs(v-med) for v in vals),D("0.5"))
    if mad==0:return
    hits = [(it, f"qc_dist_outlier_mad(z>{th})", f"mod_z={format_decimal(D('0.6745') * abs(d - med) / mad, 3)}") for it, d in pairs if D("0.6745") * abs(d - med) / mad > th]
  for it,tag,det in hits:
    it["fl"].append(f"{col}:{tag}"); it["cf"].setdefault(col, []).append(tag); it["qf"].setdefault(col, []).append(tag)
    evs.append({"source_row": it["r"], "column": col, "raw": it["d"].get(col, ""), "cleaned": it["d"].get(col, ""), "action": "qc_distribution_flag_only", "rule": f"{tag}; {det}"})
def _agg_stats(rows,headers:list[str]):
  out={h:{"missing_counts":{},"unit_conversions":0,"qc_flags":{},"literal_zeros":0} for h in headers}
  for it in rows:
    for h in headers:
      st=out[h]
      if h in it["ms"]:s=it["ms"][h];st["missing_counts"][s]=st["missing_counts"].get(s,0)+1
      if h in it["uc"]:st["unit_conversions"]+=1
      if h in it["zc"]:st["literal_zeros"]+=1
      for qf in it["qf"].get(h,[]):st["qc_flags"][qf]=st["qc_flags"].get(qf,0)+1
  return out
def _wcsv(p:Path,fns:list[str],rows)->None:
  p.parent.mkdir(parents=True,exist_ok=True)
  with p.open("w",encoding="utf-8",newline="") as f:w=csv.DictWriter(f,fieldnames=fns);w.writeheader();w.writerows(rows)
def _apply_qc(col:str,ov:str,fdec,sb,qc:dict[str,Any],prec,mpol,fl,rnv,rms,log,ri:int)->str:
  qmin,qmax,act,rsn=qc.get("min"),qc.get("max"),qc.get("action","flag_only"),qc.get("reason","")
  if qc.get("allowed_values") is not None and ov and ov not in qc["allowed_values"]:fl("qc_invalid_category");log(ri,col,ov,ov,"qc_flag_only","qc_invalid_category")
  if qc.get("regex") and ov and not re.match(qc["regex"], ov): fl("qc_regex_mismatch"); log(ri, col, ov, ov, "qc_flag_only", f"qc_regex_mismatch:{qc['regex']}")
  if fdec is not None:
    viol = "qc_zero_disallowed" if (not bool(qc.get("allow_zero", True)) and fdec == 0) else (f"qc_below_min({qmin})" if (qmin is not None and fdec < D(str(qmin))) else (f"qc_above_max({qmax})" if (qmax is not None and fdec > D(str(qmax))) else None))
    if viol:
      fl(viol);pq,aa=ov,act
      if act=="nullify_with_audit":ov=mpol["std_blank"];rnv.pop(col,None);rms[col]="invalid_token"
      elif act=="cap_with_audit":
        cap=(D(str(qmin)) if(qmin is not None and D(str(qmin))>0) else None) if viol=="qc_zero_disallowed" else (D(str(qmin)) if(viol.startswith("qc_below_min") and qmin is not None) else (D(str(qmax)) if(viol.startswith("qc_above_max") and qmax is not None) else None))
        if cap is not None:ov=format_decimal(cap,prec);rnv[col]=cap
        elif viol=="qc_zero_disallowed":aa="flag_only_zero_cap_skipped";fl("qc_zero_cap_skipped_no_positive_min")
      log(ri, col, pq, ov, f"qc_{aa}", f"{viol}; {rsn}".strip("; "))
  elif sb is not None:
    viol = f"qc_below_min({qmin})" if (qmin is not None and sb[0] < D(str(qmin))) else (f"qc_above_max({qmax})" if (qmax is not None and sb[1] > D(str(qmax))) else None)
    if viol: fl(viol); log(ri, col, ov, ov, "qc_flag_only", f"{viol}; {rsn}".strip("; "))
  return ov
def run_cleaning(rules:dict[str,Any],work_dir:Path,out_dir:Path,tag:str="")->dict[str,Any]:
  work_dir.mkdir(parents=True,exist_ok=True);out_dir.mkdir(parents=True,exist_ok=True)
  pfx = f"{tag.strip()}_" if tag.strip() else ""
  assert_no_forbidden_imputation(rules)
  src_p,snap=Path(rules["primary_source"]),work_dir/"snapshots"
  if(sps:=str(src_p).replace("\\","/")).startswith("/input/") and(snap/sps[7:]).exists():src_p=snap/sps[7:]
  if not src_p.exists():src_p=next((a for a in(snap/src_p,snap/src_p.name) if a.exists()),src_p)
  if not src_p.exists(): raise FileNotFoundError(f"primary_source not found: {rules['primary_source']}")
  fmt=rules.get("format_rules") or{};fix_m=bool(fmt.get("fix_mojibake",True))
  tbl=load_table(src_p,rules.get("sheet_name"),rules.get("encoding"),rules.get("delimiter"),rules.get("header_row"),int(rules.get("skip_rows") or 0),rules.get("combine_header_rows"),rules.get("units_row"),fix_m)
  oh0,ren,mpol=tbl["headers"],rules.get("column_renames") or{},build_missing_policy(rules)
  rwarns,hdrs,sr=list(mpol["warnings"]),[],{}
  for h in oh0:
    t=ren.get(h,h);sr[t]=sr.get(t,0)+1
    if sr[t] > 1: d = f"{t}__{sr[t]}"; hdrs.append(d); rwarns.append(f"column_rename_collision:{t}->{d}")
    else:hdrs.append(t)
  hset,uhdr,slns=set(hdrs),{ren.get(k,k):v for k,v in(tbl.get("units_by_header") or{}).items()},(tbl.get("source_lines") or list(range(2,len(tbl["rows"])+2)))
  nfkc,sinv,nmin,sth,dcom,nsci=bool(fmt.get("normalize_unicode_nfkc",True)),bool(fmt.get("strip_invisible_chars",True)),bool(fmt.get("normalize_minus",True)),bool(fmt.get("strip_thousand_sep",True)),bool(fmt.get("decimal_comma",False)),bool(fmt.get("normalize_scientific",True))
  dcols,edf,tdf,ttz,xls=set(fmt.get("date_columns") or[]),list(fmt.get("input_date_formats") or[]),str(fmt.get("target_date_format") or "%Y-%m-%d"),fmt.get("target_timezone"),bool(fmt.get("parse_excel_serial_dates",False))
  urules,qrules,dcfg=rules.get("unit_conversions") or{},rules.get("qc_rules") or{},rules.get("duplicate_policy") or{}
  frxs=[re.compile(p,re.I) for p in(rules.get("drop_footer_patterns") or[])]
  unm = [f"column_renames:{k}" for k in ren if k not in set(oh0)]
  for gn,cit in(("date_columns",dcols),("column_token_map",mpol["col_ov"]),("apply_to_columns",mpol["apply_cols"] or[]),("exclude_columns",mpol["exclude_cols"]),("primary_keys",mpol["pk_set"]),("unit_conversions",urules),("qc_rules",qrules),("duplicate_policy.key_columns",[c for c in(dcfg.get("key_columns") or[]) if c!="*"]),("output_column_order",rules.get("output_column_order") or[])):
    for cn in cit:
      if cn not in hset: unm.append(f"{gn}:{cn}" + (f" (renamed to '{ren[cn]}')" if cn in ren else ""))
  unm.extend(f"unit_conversions.{k}.unit_column:{u['unit_column']}" for k, u in urules.items() if isinstance(u, dict) and u.get("unit_column") and u["unit_column"] not in hset)
  if dcfg.get("timestamp_column") and dcfg["timestamp_column"] not in hset: unm.append(f"duplicate_policy.timestamp_column:{dcfg['timestamp_column']}")
  evs,proc,dropped,cpols=[],[],[],{h:col_missing_map(mpol,h) for h in hdrs}
  log=lambda r,c,rw,cl,a,rl:evs.append({"source_row":r,"column":c,"raw":rw,"cleaned":cl,"action":a,"rule":rl})
  for ri,rrow in enumerate(tbl["rows"],1):
    sln=slns[ri-1] if ri-1<len(slns) else ri+1
    if frxs and(mp:=next((rx.pattern for rx in frxs if rx.search(j:=" ".join(_nc(c) for c in rrow if _nc(c)))),None)) is not None:
      dropped.append({"source_row": ri, "source_line": sln, "reason": f"footer_pattern:{mp}"}); log(ri, "__row__", j[:160], "", "footer_row_dropped", f"drop_footer_patterns:{mp}"); continue
    rd,rfl,cfm,rms,rqf,rnv,ruc,rzc,uupd={},[],{},{},{},{},set(),set(),{}
    onorm={hdrs[i]:_nc(repair_mojibake_cell(rrow[i])[0] if(fix_m and i<len(rrow)) else (rrow[i] if i<len(rrow) else ""),nfkc,sinv,True,nmin) for i in range(len(hdrs))}
    for ci,col in enumerate(hdrs):
      raw=rrow[ci] if ci<len(rrow) else "";wv,cf=raw,[]
      def _fl(t:str):cf.append(t);rqf.setdefault(col,[]).append(t)
      if fix_m:
        rv,ok=repair_mojibake_cell(wv)
        if ok:wv=rv;log(ri,col,raw,wv,"mojibake_repaired","format_rules.fix_mojibake")
      nv=_nc(wv,nfkc,sinv,True,nmin)
      if nv!=wv:log(ri,col,wv,nv,"unicode_cleanup","format_rules.normalize_unicode_nfkc")
      eff_m,is_prot=cpols[col];ov,fdec,sb,unz=nv,None,None,False
      if nv.lower() in eff_m and not(mpol["preserve_zero"] and is_zero_literal_text(nv)):
        sem = eff_m[nv.lower()]; rms[col] = sem; ov = nv if (mpol["keep_raw"] and nv) else mpol["std_blank"]; cf.append(f"missing:{sem}")
        if col in qrules and bool(qrules[col].get("required",False)):_fl("qc_missing_required")
        if ov != nv or nv: log(ri, col, raw, ov, f"missing_semantic:{sem}", "missing_semantics.token_map")
      elif col in dcols:
        isod,err=parse_date_iso(nv,tdf,edf,ttz,xls)
        if isod is not None:
          if isod != nv: log(ri, col, raw, isod, "date_normalized", f"{err}->{tdf}")
          ov=isod
        elif err:_fl(err)
      elif col in urules and not(is_prot and parse_censored_value(nv,dcom)):
        uc=urules[col];ucol=uc.get("unit_column")
        res=convert_unit_text(nv,unit_column_val=(onorm.get(ucol,"") if ucol else ""),header_unit=uhdr.get(col,""),decimal_comma=dcom,rule=uc)
        su=lambda:(uupd.setdefault(ucol,[]).append(str(uc.get("target_unit",""))) if(ucol and bool(uc.get("update_unit_column",True))) else None)
        if res["kind"]=="censored":
          sem = res["semantic"]; rms[col] = sem; cf.append(f"missing:{sem}")
          if not res["ok"]: _fl(str(res["error"])); log(ri, col, raw, ov, f"{sem}_preserved", f"{sem}_pattern")
          else:
            ov=res["value"];su()
            if ov != nv: ruc.add(col); log(ri, col, raw, ov, f"{sem}_unit_conversion", res["note"])
            else: log(ri, col, raw, ov, f"{sem}_preserved", f"{sem}_pattern")
        elif res["ok"]:
          ov=res["value"];su()
          if res["kind"]=="scalar":fdec=res["decimal"];rnv[col]=fdec
          elif res["kind"]=="mean_sd":sb=(res["mean"],res["mean"])
          elif res["kind"]=="interval":sb=(res["low"],res["high"])
          if ov != nv: ruc.add(col); log(ri, col, raw, ov, "unit_conversion" if res["kind"] == "scalar" else f"unit_conversion_{res['kind']}", res["note"])
        elif res["kind"]=="non_numeric":
          if nv:_fl("qc_non_numeric_value");log(ri,col,raw,ov,"qc_flag_only","qc_non_numeric_value")
        else:
          if res["kind"]=="scalar" and res.get("decimal")==0 and(not res.get("inline_unit") or is_known_unit(res.get("inline_unit"))):unz=True
          _fl(str(res["error"]));log(ri,col,raw,ov,"unit_conversion_unresolved",str(res["error"]))
        if col in qrules and res["kind"]!="censored":ov=_apply_qc(col,ov,fdec,sb,qrules[col],uc.get("precision_digits"),mpol,_fl,rnv,rms,log,ri)
      elif not is_prot and(cs:=parse_censored_value(nv,dcom)):
        sem, cop, td, iu = cs; rms[col] = sem; cf.append(f"missing:{sem}")
        if dcom or re.search(r"[xX×\*]\s*10", nv): ov = f"{cop}{format_decimal(td)}" + (f" {iu}" if iu else "")
        log(ri, col, raw, ov, f"{sem}_preserved", f"{sem}_pattern")
      else:
        if col in qrules and(mps:=parse_mean_sd(nv,dcom)):sb=(mps["mean"],mps["mean"])
        elif col in qrules and(ivs:=parse_interval(nv,dcom)):sb=(min(ivs["low"],ivs["high"]),max(ivs["low"],ivs["high"]))
        else:
          dec,iu,rdecs=parse_number_and_unit(nv,sth,dcom,require_known_unit=True);fdec=dec
          if dec is not None:
            if not iu and(("," in nv and(sth or dcom)) or(nsci and bool(re.search(r"[eE][+-]?\d+|[xX×\*]\s*10(?:\s*\^|\s*[+-]\d)",nv))) or nv.startswith(("–","—"))):
              ov=format_decimal(dec,rdecs)
              if ov!=nv:log(ri,col,raw,ov,"numeric_format_normalized","format_rules.numeric_normalization")
            rnv[col]=dec
          elif nv and col in qrules and(qrules[col].get("min") is not None or qrules[col].get("max") is not None):
            _fl("qc_non_numeric_value");log(ri,col,raw,ov,"qc_flag_only","qc_non_numeric_value")
        if col in qrules:ov=_apply_qc(col,ov,fdec,sb,qrules[col],None,mpol,_fl,rnv,rms,log,ri)
      if mpol["preserve_zero"] and((col in rnv and rnv[col]==0) or unz):rzc.add(col)
      rd[col],cfm[col]=ov,cf
      if cf: rfl.append(f"{col}:{'|'.join(cf)}")
    for ucol,tgts in uupd.items():
      uniq=sorted({t for t in tgts if t})
      if ucol in rd and len(uniq)==1 and rd[ucol]!=uniq[0]:
        oldu = rd[ucol]; rd[ucol] = uniq[0]; ruc.add(ucol); log(ri, ucol, oldu, uniq[0], "unit_column_synced", f"unit_column_update:{oldu}->{uniq[0]}")
    proc.append({"r":ri,"ln":sln,"d":rd,"fl":rfl,"cf":cfm,"ms":rms,"uc":ruc,"zc":rzc,"qf":rqf,"nv":rnv})
  rkc=dcfg.get("key_columns") or rules.get("primary_keys") or[]
  kcols=list(hdrs) if rkc==["*"] else [c for c in rkc if c in hdrs]
  nmodes=list(dcfg["normalize"]) if("normalize" in dcfg and dcfg["normalize"] is not None) else ["strip","lower","collapse_spaces","nfkc"]
  final_r,dgrps,dconfs,ddrop,dids=deduplicate_rows(proc,hdrs,kcols,rkc,nmodes,dcfg.get("action","deduplicate"),dcfg.get("tie_breaker","keep_most_complete"),dcfg.get("on_conflict","apply_tie_breaker"),dcfg.get("timestamp_column"),str(dcfg.get("timestamp_order") or "desc").lower(),bool(dcfg.get("sort_output",False)))
  dropped.extend(ddrop)
  for col,qc in qrules.items():
    if col in hdrs and isinstance(qc,dict):_run_dist_qc(final_r,col,qc,evs)
  ro=rules.get("output_column_order")
  oh=([c for c in ro if c in hdrs]+[c for c in hdrs if c not in ro]) if(isinstance(ro,list) and ro) else list(hdrs)
  ph = [x for h in oh for x in ([h, f"{h}{mpol['flag_sfx']}"] if mpol["emit_flags"] else [h])]
  rawo=rules.get("output_path")
  ocsv = (Path(rawo) if Path(rawo).is_absolute() else (out_dir / rawo)) if rawo else (out_dir / f"{pfx}cleaned_table.csv")
  _wcsv(ocsv, ph, [{**{h: it["d"].get(h, "") for h in oh}, **({f"{h}{mpol['flag_sfx']}": "|".join(it["cf"].get(h, [])) for h in oh} if mpol["emit_flags"] else {})} for it in final_r])
  fcsv = out_dir / f"{pfx}cleaned_table_with_flags.csv"
  _wcsv(fcsv,["_source_row","_source_line"]+oh+["_qc_flags"],[{"_source_row":it["r"],"_source_line":it["ln"],**{h:it["d"].get(h,"") for h in oh},"_qc_flags":"; ".join(it["fl"])} for it in final_r])
  ajl, mpj, rj, dgj = work_dir / f"{pfx}cell_audit.jsonl", out_dir / f"{pfx}cleaning_mapping_tables.json", out_dir / f"{pfx}cleaning_rules_applied.json", work_dir / f"{pfx}duplicate_groups.json"
  atomic_write_text(ajl,("\n".join(json.dumps(e,ensure_ascii=False,allow_nan=False) for e in evs)+"\n") if evs else "")
  atomic_write_json(dgj,dgrps);atomic_write_json(rj,rules)
  atomic_write_json(mpj,{"source_encoding":tbl["encoding"],"encoding_audit":tbl.get("encoding_audit"),"target_encoding":"utf-8","source_delimiter":tbl["delimiter"],"target_delimiter":",","column_renames":ren,"units_row_extracted":uhdr,"protected_unit_columns":sorted(mpol["unit_prot"]),"missing_token_semantics":mpol["base"],"column_missing_overrides":mpol["col_ov"],"unit_conversions":urules,"qc_rules":qrules})
  ac:dict[str,int]={}
  for e in evs:a=str(e.get("action") or "unknown");ac[a]=ac.get(a,0)+1
  summary={"case_id":rules.get("case_id"),"tag":tag.strip(),"source_file":str(src_p),"source_encoding":tbl["encoding"],"encoding_audit":tbl.get("encoding_audit"),"source_delimiter":tbl["delimiter"],"input_rows":len(tbl["rows"]),"footer_rows_dropped":sum(1 for d in dropped if str(d.get("reason","")).startswith("footer_pattern:")),"output_rows":len(final_r),"dropped_duplicate_rows":len(dids),"duplicate_group_count":len(dgrps),"duplicate_conflicts":dconfs,"duplicate_conflict_count":len(dconfs),"cell_audit_events":len(evs),"action_counts":ac,"headers":ph,"base_headers":oh,"skipped_preamble_rows":tbl.get("skipped_preamble_rows") or[],"ragged_rows_total":len(tbl["ragged_rows"]),"source_warnings":tbl["warnings"][:50],"rule_warnings":rwarns,"unmatched_rule_columns":unm,"dropped_rows_total":len(dropped),"post_dedup_column_stats":_agg_stats(final_r,hdrs),"output_csv":str(ocsv),"flagged_csv":str(fcsv),"mapping_tables_json":str(mpj),"rules_applied_json":str(rj),"cell_audit_jsonl":str(ajl),"duplicate_groups_json":str(dgj)}
  atomic_write_json(work_dir / f"{pfx}cleaning_summary.json", summary)
  return summary
def main()->int:
  ap=argparse.ArgumentParser(description="Deterministic scientific table cleaning engine (CLI + library).")
  ap.add_argument("--rules",required=True);ap.add_argument("--work-dir",default="/app/work");ap.add_argument("--out-dir",default="/app/output");ap.add_argument("--tag",default="")
  args=ap.parse_args()
  try:s=run_cleaning(read_json_safe(Path(args.rules)),Path(args.work_dir),Path(args.out_dir),args.tag)
  except Exception as exc: print(f"ERROR: {exc}", file=sys.stderr); return 1
  print(f"Cleaned {Path(s['source_file']).name}: in={s['input_rows']} -> out={s['output_rows']}, dup_groups={s['duplicate_group_count']}, conflicts={s['duplicate_conflict_count']}, dropped_dups={s['dropped_duplicate_rows']}, events={s['cell_audit_events']}")
  if s["unmatched_rule_columns"]: print(f"  WARN unmatched_rule_columns: {s['unmatched_rule_columns'][:10]}")
  if s["rule_warnings"]: print(f"  WARN rule_warnings: {s['rule_warnings'][:10]}")
  return 0
if __name__=="__main__":
  raise SystemExit(main())
