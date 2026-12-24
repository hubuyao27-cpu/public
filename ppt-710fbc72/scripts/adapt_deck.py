#!/usr/bin/env python3
"""Step 2: Build template-faithful editable PPTX with WCAG contrast, decor-safe layout, 0%-stretch figures, tables, and native OOXML charts."""
from __future__ import annotations

import sys
sys.dont_write_bytecode = True

import argparse, hashlib, io, json, math, re, shutil, subprocess, zipfile
from pathlib import Path
from typing import Any

from PIL import Image  # type: ignore
from pptx import Presentation  # type: ignore
from pptx.chart.data import CategoryChartData, XyChartData  # type: ignore
from pptx.dml.color import RGBColor  # type: ignore
from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION  # type: ignore
from pptx.enum.shapes import PP_PLACEHOLDER  # type: ignore
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN  # type: ignore
from pptx.oxml.ns import qn  # type: ignore
from pptx.oxml.xmlchemy import OxmlElement  # type: ignore
from pptx.util import Inches, Pt  # type: ignore

EMU = 914400.0
CJK_RE = re.compile(r"[\u3400-\u9fff\uf900-\ufaff\u3000-\u303f\uff00-\uffef]")
SUB_M, SUP_M = str.maketrans("₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎", "0123456789+-=()"), str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾", "0123456789+-=()")
SCR_RE = re.compile(r"([₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎]+|[⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾]+)")
CH_MAP = {
  "COLUMN_CLUSTERED": XL_CHART_TYPE.COLUMN_CLUSTERED, "COLUMN_STACKED": XL_CHART_TYPE.COLUMN_STACKED, "COLUMN_STACKED_100": XL_CHART_TYPE.COLUMN_STACKED_100,
  "BAR_CLUSTERED": XL_CHART_TYPE.BAR_CLUSTERED, "BAR_STACKED": XL_CHART_TYPE.BAR_STACKED, "BAR_STACKED_100": XL_CHART_TYPE.BAR_STACKED_100,
  "LINE": XL_CHART_TYPE.LINE, "LINE_MARKERS": XL_CHART_TYPE.LINE_MARKERS, "LINE_STACKED": XL_CHART_TYPE.LINE_STACKED,
  "AREA": XL_CHART_TYPE.AREA, "AREA_STACKED": XL_CHART_TYPE.AREA_STACKED, "PIE": XL_CHART_TYPE.PIE, "DOUGHNUT": XL_CHART_TYPE.DOUGHNUT,
  "XY_SCATTER": XL_CHART_TYPE.XY_SCATTER, "XY_SCATTER_LINES": XL_CHART_TYPE.XY_SCATTER_LINES,
  "XY_SCATTER_LINES_NO_MARKERS": XL_CHART_TYPE.XY_SCATTER_LINES_NO_MARKERS, "XY_SCATTER_SMOOTH": XL_CHART_TYPE.XY_SCATTER_SMOOTH,
}
CH_ALIAS = {"COLUMN": "COLUMN_CLUSTERED", "BAR": "BAR_CLUSTERED", "SCATTER": "XY_SCATTER", "SCATTER_LINES": "XY_SCATTER_LINES"}


def load_prs(p: Path) -> Any:
  if p.suffix.lower() != ".potx":
    return Presentation(str(p))
  buf = io.BytesIO()
  with zipfile.ZipFile(p) as zi, zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zo:
    for it in zi.infolist():
      d = zi.read(it.filename)
      if it.filename == "[Content_Types].xml":
        d = d.decode("utf-8", errors="replace").replace("presentationml.template.main+xml", "presentationml.presentation.main+xml").encode("utf-8")
      zo.writestr(it, d)
  buf.seek(0)
  return Presentation(buf)


def hrgb(hs: str | None, fb: tuple[int, int, int]) -> RGBColor:
  s = (hs or "").strip().lstrip("#")
  return RGBColor(int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)) if len(s) == 6 and all(c in "0123456789abcdefABCDEF" for c in s) else RGBColor(*fb)


def lum(c: RGBColor) -> float:
  l = [(v / 255.0) / 12.92 if (v / 255.0) <= 0.03928 else (((v / 255.0) + 0.055) / 1.055) ** 2.4 for v in (c[0], c[1], c[2])]
  return 0.2126 * l[0] + 0.7152 * l[1] + 0.0722 * l[2]


def cr(a: RGBColor, b: RGBColor) -> float:
  l1, l2 = lum(a), lum(b)
  return round((max(l1, l2) + 0.05) / (min(l1, l2) + 0.05), 2)


def mix(a: RGBColor, b: RGBColor, w: float) -> RGBColor:
  w = max(0.0, min(1.0, w))
  return RGBColor(*(max(0, min(255, int(round(a[i] * (1 - w) + b[i] * w)))) for i in range(3)))


def ensure_cr(fg: RGBColor, bg: RGBColor, mn: float = 4.6) -> RGBColor:
  if cr(fg, bg) >= mn:
    return fg
  t = RGBColor(248, 250, 252) if lum(bg) < 0.35 else RGBColor(15, 23, 42)
  for s in (0.25, 0.45, 0.65, 0.85, 1.0):
    c = mix(fg, t, s)
    if cr(c, bg) >= mn:
      return c
  return t


def palette(bg_h: str | None, cols: dict[str, str]) -> dict[str, Any]:
  bg = hrgb(bg_h or cols.get("lt1"), (255, 255, 255))
  dk = lum(bg) < 0.32
  a1, a2, a3 = hrgb(cols.get("accent1"), (27, 79, 138)), hrgb(cols.get("accent2"), (217, 119, 6)), hrgb(cols.get("accent3"), (16, 124, 108))
  w, b = RGBColor(255, 255, 255), RGBColor(15, 23, 42)
  if dk:
    txt, acc, cap = ensure_cr(hrgb(cols.get("lt1"), (241, 245, 249)), bg, 7.0), ensure_cr(a1, bg, 4.8), ensure_cr(RGBColor(203, 213, 225), bg, 4.6)
    co_bg = mix(bg, a1, 0.25) if cr(mix(bg, a1, 0.25), bg) >= 1.15 else mix(bg, w, 0.14)
    th_bg = a1 if cr(a1, bg) >= 1.4 else mix(bg, w, 0.22)
    th_fg = w if cr(w, th_bg) >= cr(b, th_bg) else b
    tr_bg, tz_bg = mix(bg, w, 0.08), mix(bg, w, 0.15)
    sc = [ensure_cr(a1, bg, 3.8), ensure_cr(a2, bg, 3.8), ensure_cr(a3, bg, 3.8), RGBColor(167, 139, 250), RGBColor(251, 113, 133)]
  else:
    txt, acc, cap = ensure_cr(hrgb(cols.get("dk1"), (31, 41, 55)), bg, 7.0), ensure_cr(a1, bg, 4.7), ensure_cr(RGBColor(82, 92, 108), bg, 4.6)
    co_bg, th_bg = mix(a1, w, 0.88), a1
    if lum(th_bg) < 0.35:
      th_bg = next((mix(a1, RGBColor(0, 0, 0), fr) for fr in (0.0, 0.18, 0.35) if cr(w, mix(a1, RGBColor(0, 0, 0), fr)) >= 5.0), th_bg)
      th_fg = w
    else:
      th_fg = b
    tr_bg, tz_bg = w, mix(a1, w, 0.91)
    sc = [ensure_cr(a1, bg, 3.2), ensure_cr(a2, bg, 3.2), ensure_cr(a3, bg, 3.2), RGBColor(124, 58, 237), RGBColor(220, 38, 38)]
  return {"bg": bg, "bg_hex": f"#{bg[0]:02X}{bg[1]:02X}{bg[2]:02X}", "is_dark": dk, "text": txt, "accent": acc, "caption": cap, "co_bg": co_bg, "co_fg": ensure_cr(txt if dk else acc, co_bg, 4.8), "th_bg": th_bg, "th_fg": th_fg, "tr_bg": tr_bg, "tz_bg": tz_bg, "tc_fg": ensure_cr(txt, tz_bg, 5.5), "series": sc}


def clear_slides(prs: Presentation) -> int:
  lst, rids, n = prs.slides._sldIdLst, set(), 0
  for el in list(lst):
    if el.get("id"):
      rids.add(str(el.get("id")))
    rid = el.get(qn("r:id"))
    if rid:
      try:
        prs.part.drop_rel(rid)
      except Exception:
        pass
    lst.remove(el)
    n += 1
  for el in list(prs._element.iter()) if rids else []:
    tl, par = (el.tag.split("}")[-1] if isinstance(el.tag, str) else ""), el.getparent()
    if par is not None and ((tl == "sldId" and par is not lst and str(el.get("id") or "") in rids) or (tl == "sld" and par.tag.split("}")[-1] == "sldLst" and el.get(qn("r:id")))):
      par.remove(el)
  return n


def resolve_fonts(tf: dict[str, Any], spec: dict[str, Any], rules: dict[str, Any], chg: list[dict[str, Any]]) -> dict[str, str]:
  inst: set[str] = set()
  fc = shutil.which("fc-list")
  if fc:
    try:
      inst = {p.strip() for ln in subprocess.run([fc, ":", "family"], capture_output=True, text=True, timeout=10, check=False).stdout.splitlines() for p in ln.split(",") if p.strip()}
    except Exception:
      pass
  fb = rules.get("font_fallbacks", {})
  eq = fb.get("metric_equivalents", {})
  def pk(pref: str | None, cands: list[str], lbl: str) -> str:
    if pref and (not inst or pref in inst):
      return pref
    for e in eq.get(pref or "", []):
      if e in inst:
        chg.append({"slide_number": 0, "category": "font_fallback", "action": f"{lbl} '{pref}'->'{e}'"})
        return e
    for c in cands:
      if not inst or c in inst:
        if pref and pref != c:
          chg.append({"slide_number": 0, "category": "font_fallback", "action": f"{lbl} '{pref}'->'{c}'"})
        return c
    return pref or (cands[0] if cands else "DejaVu Sans")
  kp = spec.get("preserve_theme_fonts", True)
  rl, rc = spec.get("preferred_latin_font") or (tf.get("minor_latin") if kp else None), spec.get("preferred_cjk_font") or (tf.get("minor_ea") if kp else None)
  lf, cf = fb.get("latin_sans", ["Carlito", "Liberation Sans", "DejaVu Sans"]), fb.get("cjk_sans", ["Noto Sans CJK SC", "WenQuanYi Zen Hei", "Microsoft YaHei"])
  return {"t_lat": pk(spec.get("preferred_latin_font") or (tf.get("major_latin") if kp else None) or rl, lf, "t_lat"), "b_lat": pk(rl, lf, "b_lat"), "t_cjk": pk(spec.get("preferred_cjk_font") or (tf.get("major_ea") if kp else None) or rc, cf, "t_cjk"), "b_cjk": pk(rc, cf, "b_cjk")}


def srun(r: Any, lat: str, cjk: str, pt: float, col: RGBColor, b: bool = False, base: int = 0) -> None:
  r.font.name, r.font.size, r.font.bold, r.font.color.rgb = lat, Pt(pt), b, col
  rPr = r._r.get_or_add_rPr()
  if base:
    rPr.set("baseline", str(base))
  for tg, tf in (("a:latin", lat), ("a:ea", cjk), ("a:cs", lat)):
    nd = rPr.find(qn(tg))
    if nd is None:
      nd = OxmlElement(tg)
      rPr.append(nd)
    nd.set("typeface", tf)


def atxt(p: Any, t: str, lat: str, cjk: str, pt: float, col: RGBColor, b: bool = False) -> None:
  for part in SCR_RE.split(t or ""):
    if not part:
      continue
    r = p.add_run()
    if part[0] in "₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎":
      r.text = part.translate(SUB_M)
      srun(r, lat, cjk, pt, col, b, -25000)
    elif part[0] in "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾":
      r.text = part.translate(SUP_M)
      srun(r, lat, cjk, pt, col, b, 30000)
    else:
      r.text = part
      srun(r, lat, cjk, pt, col, b, 0)


def nobul(p: Any, lvl: int = 0, cust: bool = False) -> None:
  pPr = p._p.get_or_add_pPr()
  for t in ("a:buChar", "a:buAutoNum", "a:buBlip", "a:buFont", "a:buNone"):
    ex = pPr.find(qn(t))
    if ex is not None:
      pPr.remove(ex)
  pPr.append(OxmlElement("a:buNone"))
  pPr.set("marL", str(int((0.18 + lvl * 0.22) * EMU)) if cust else "0")
  pPr.set("indent", str(int(-0.16 * EMU)) if cust else "0")


def cu(t: str, b: bool = False) -> float:
  return sum(1.04 if CJK_RE.match(c) else (0.28 if c.isspace() else (0.32 if c in "ilI1.,;:'|!" else (0.78 if c in "WMmw@#%&" else (0.65 if c.isupper() else 0.53)))) for c in t) * (1.06 if b else 1.0)


def fit_pt(items: list[dict[str, Any]], bw: float, bh: float, lad: list[float], mn: float, ls: float = 1.16, sa: float = 4.5, ball: bool = False) -> tuple[float, bool]:
  uw, uh = max(36.0, (bw - 0.16) * 72.0), max(22.0, (bh - 0.10) * 72.0)
  cnt, best = sum(1 for it in items if (it.get("text") or it.get("bold_prefix") or "").strip()), mn
  for pt in lad:
    if pt < mn:
      continue
    lns = sum(sum(max(1, math.ceil((cu(s, ball or bool(it.get("_h"))) * pt) / max(36.0, uw - int(it.get("level", 0)) * 15.0 - (0.0 if it.get("_h") else 12.0)))) for s in (f"{(it.get('bold_prefix') or '').strip()} {(it.get('text') or '').strip()}".strip().splitlines() or [""])) for it in items if (it.get("text") or it.get("bold_prefix") or "").strip())
    best = float(pt)
    if lns * pt * ls + max(0, cnt - 1) * sa <= uh:
      return best, False
  return float(max(mn, best)), True


def nbuls(raw: Any) -> list[dict[str, Any]]:
  if not raw:
    return []
  raw = [ln.strip() for ln in raw.splitlines() if ln.strip()] if isinstance(raw, str) else raw
  return [({"text": it.strip(), "level": 0, "bold_prefix": ""} if isinstance(it, str) else {"text": str(it.get("text", "")).strip(), "level": int(it.get("level", 0)), "bold_prefix": str(it.get("bold_prefix", "")).strip()}) for it in raw if (isinstance(it, str) and it.strip()) or (isinstance(it, dict) and (str(it.get("text", "")).strip() or str(it.get("bold_prefix", "")).strip()))]


def fill_tf(tf: Any, items: list[dict[str, Any]], bw: float, bh: float, f: dict[str, str], pal: dict[str, Any], lad: list[float], mn: float, hd: str | None = None, align: Any = PP_ALIGN.LEFT, smin: float = 11.0) -> tuple[float, bool]:
  tf.clear()
  tf.word_wrap = True
  tf.margin_left = tf.margin_right = Inches(0.08)
  tf.margin_top = tf.margin_bottom = Inches(0.05)
  all_it = ([{"text": hd, "level": 0, "bold_prefix": "", "_h": True}] if hd else []) + list(items)
  pt, ov = fit_pt(all_it, bw, bh, lad, mn)
  for i, it in enumerate(all_it):
    p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
    lvl = max(0, min(2, int(it.get("level", 0))))
    p.alignment, p.level, p.line_spacing, p.space_after = align, lvl, (1.08 if ov else 1.16), Pt(4.5 if lvl == 0 else 2.5)
    ih = bool(it.get("_h"))
    pti = min(pt + 1.5, lad[0] + 1.0) if ih else (max(mn, pt) if lvl == 0 else max(smin, pt - lvl * 1.5))
    mk = "" if (ih or align == PP_ALIGN.CENTER) else ("• " if lvl == 0 else ("◦ " if lvl == 1 else "▪ "))
    nobul(p, lvl, bool(mk))
    if ih:
      atxt(p, it["text"], f["t_lat"], f["t_cjk"], pti, pal["accent"], True)
    else:
      if mk:
        atxt(p, mk, f["b_lat"], f["b_cjk"], pti, pal["accent"], True)
      if it.get("bold_prefix"):
        atxt(p, it["bold_prefix"] + (" " if it.get("text") else ""), f["b_lat"], f["b_cjk"], pti, pal["text"], True)
      if it.get("text"):
        atxt(p, it["text"], f["b_lat"], f["b_cjk"], pti, pal["text"], False)
  return pt, ov


def add_cap(sl: Any, t: str, bx: float, by: float, bw: float, bh: float, f: dict[str, str], pal: dict[str, Any], pt: float = 10.0) -> None:
  tf = sl.shapes.add_textbox(Inches(bx), Inches(by), Inches(bw), Inches(max(0.24, bh))).text_frame
  tf.word_wrap = True
  tf.margin_left = tf.margin_right = Inches(0.03)
  tf.margin_top = tf.margin_bottom = Inches(0.01)
  p = tf.paragraphs[0]
  p.alignment = PP_ALIGN.CENTER
  nobul(p, 0, False)
  atxt(p, t, f["b_lat"], f["b_cjk"], pt, pal["caption"], False)


def caph(t: str, bw: float, pt: float = 10.0) -> float:
  return round(max(0.28, (min(3, max(1, math.ceil((cu(t) * pt) / max(48.0, (bw - 0.08) * 72.0)))) * pt * 1.24 + 6.0) / 72.0), 3) if t else 0.0


def raster(src: Path, rd: Path, pg: int, crop: Any, chg: list[dict[str, Any]], sn: int) -> tuple[Path | None, str | None]:
  if not src.is_file():
    return None, f"figure_not_found:{src}"
  ext = src.suffix.lower()
  if ext in (".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff"):
    if crop:
      chg.append({"slide_number": sn, "category": "crop_bbox_ignored_non_pdf", "action": src.name})
    return src, None
  rd.mkdir(parents=True, exist_ok=True)
  uid = hashlib.md5(json.dumps([str(src.resolve()), pg, crop], sort_keys=True).encode()).hexdigest()[:8]
  if ext == ".pdf":
    try:
      import pymupdf as fitz  # type: ignore

      doc = fitz.open(str(src))
      pi = max(0, min(len(doc) - 1, pg - 1))
      out = rd / f"{src.stem}_p{pi+1}_{uid}.png"
      doc[pi].get_pixmap(dpi=240, clip=(fitz.Rect(*[float(v) for v in crop]) if isinstance(crop, list) and len(crop) == 4 else None), alpha=False).save(str(out))
      doc.close()
      return out, None
    except Exception as e:
      return None, f"pdf_raster_err:{e}"
  if ext == ".svg":
    out = rd / f"{src.stem}_{uid}.png"
    for b, cmd in (("rsvg-convert", lambda x: [x, "-d", "240", "-p", "240", "-o", str(out), str(src)]), ("inkscape", lambda x: [x, str(src), "--export-type=png", f"--export-filename={out}", "--export-dpi=240"])):
      bn = shutil.which(b)
      if bn and subprocess.run(cmd(bn), capture_output=True, check=False).returncode == 0 and out.is_file():
        return out, None
    return None, f"svg_unavailable:{src}"
  if ext == ".webp":
    out = rd / f"{src.stem}_{uid}.png"
    with Image.open(src) as im:
      im.convert("RGBA").save(out)
    return out, None
  return None, f"unsupported:{ext}"


def place_figs(sl: Any, figs: list[dict[str, Any]], box: tuple[float, float, float, float], f: dict[str, str], pal: dict[str, Any], rd: Path, sn: int, recs: list[dict[str, Any]], chg: list[dict[str, Any]], gut: float = 0.20) -> None:
  if not figs:
    return
  bx, by, bw, bh = box
  res, ars = [], []
  for fg in figs:
    ip, err = raster(Path(str(fg.get("path", ""))), rd, int(fg.get("pdf_page", 1)), fg.get("crop_bbox"), chg, sn)
    sz = None
    if ip and not err:
      try:
        with Image.open(ip) as im:
          sz = im.size
      except Exception as e:
        err, ip = str(e), None
    ars.append((sz[0] / sz[1]) if (sz and sz[1] > 0) else 1.5)
    res.append((fg, ip, err, sz))
  grid, bs = (1, 1), -1.0
  for cols in range(1, min(len(res), 4) + 1):
    rows = math.ceil(len(res) / cols)
    cw, chi = (bw - gut * (cols - 1)) / cols, max(0.35, (bh - gut * (rows - 1)) / rows - 0.34)
    if cw > 0.4:
      sc = min((chi * ar * chi if cw / chi > ar else cw * (cw / ar)) for ar in ars)
      if sc > bs:
        bs, grid = sc, (cols, rows)
  cols, rows = grid
  cw, chi = (bw - gut * (cols - 1)) / cols, (bh - gut * (rows - 1)) / rows
  for i, (fg, ip, err, sz) in enumerate(res):
    cx, cy = bx + (i % cols) * (cw + gut), by + (i // cols) * (chi + gut)
    cap, cpt = str(fg.get("caption") or "").strip(), (10.0 if cols <= 2 else 9.5)
    chb = min(chi * 0.34, caph(cap, cw, cpt)) if cap else 0.0
    ibh = max(0.4, chi - chb - (0.05 if cap else 0.0))
    if err or not ip or not sz:
      tb = sl.shapes.add_textbox(Inches(cx), Inches(cy), Inches(cw), Inches(chi))
      tb.text_frame.word_wrap, tb.text_frame.vertical_anchor = True, MSO_ANCHOR.MIDDLE
      p = tb.text_frame.paragraphs[0]
      p.alignment = PP_ALIGN.CENTER
      nobul(p, 0, False)
      atxt(p, f"Source figure unavailable: {fg.get('fig_id') or Path(str(fg.get('path', ''))).name}", f["b_lat"], f["b_cjk"], 11.0, pal["caption"], True)
      chg.append({"slide_number": sn, "category": "figure_missing", "action": err or "missing"})
      continue
    nw, nh = sz
    sc = min(cw / nw, ibh / nh)
    rw, rh = nw * sc, nh * sc
    lx, ly = cx + (cw - rw) / 2.0, cy + (ibh - rh) / 2.0
    sl.shapes.add_picture(str(ip), Inches(lx), Inches(ly), width=Inches(rw), height=Inches(rh))
    recs.append({"slide_number": sn, "fig_id": fg.get("fig_id") or ip.stem, "natural_px": [nw, nh], "rendered_in": [round(rw, 3), round(rh, 3)], "distortion_pct": round(abs((rw / rh) - (nw / nh)) / (nw / nh) * 100.0, 3)})
    if cap:
      add_cap(sl, cap, cx, ly + rh + 0.04, cw, min(chb, max(0.24, cy + chi - (ly + rh + 0.04))), f, pal, cpt)


def place_table(sl: Any, sp: dict[str, Any], box: tuple[float, float, float, float], f: dict[str, str], pal: dict[str, Any], sn: int, ovs: list[dict[str, Any]]) -> None:
  hdrs, rows = [str(h) for h in (sp.get("headers") or [])], [[str(c) for c in (r or [])] for r in (sp.get("rows") or [])]
  nc = max(len(hdrs), max((len(r) for r in rows), default=0))
  if nc == 0:
    return
  nr, (bx, by, bw, bh), cap = (1 if hdrs else 0) + len(rows), box, str(sp.get("caption") or "").strip()
  chb = caph(cap, bw, 10.0) if cap else 0.0
  avh = max(0.65, bh - chb - (0.06 if cap else 0.0))
  wts = [min(28.0, max([4.0, cu(hdrs[ci], True) if ci < len(hdrs) else 4.0] + [cu(r[ci]) for r in rows if ci < len(r)])) for ci in range(nc)]
  avg = sum(wts) / nc
  cl = [max(avg * 0.58, min(avg * 2.1, w)) for w in wts]
  cws = [bw * (w / (sum(cl) or 1.0)) for w in cl]
  cpt = 12.0 if nr <= 6 and nc <= 5 else (11.0 if nr <= 9 and nc <= 6 else 10.0)
  all_r = ([hdrs] if hdrs else []) + rows
  erh = [max(0.28, (max(1, max(math.ceil((cu(rv[ci] if ci < len(rv) else "", bool(hdrs and ri == 0)) * (min(13.0, cpt + 0.5) if hdrs and ri == 0 else cpt)) / max(24.0, (cws[ci] - 0.12) * 72.0)) for ci in range(nc))) * (min(13.0, cpt + 0.5) if hdrs and ri == 0 else cpt) * 1.24 + 9.0) / 72.0) for ri, rv in enumerate(all_r)]
  if sum(erh) > avh + 0.10 and cpt > 10.0:
    cpt, erh = 10.0, [h * 0.88 for h in erh]
  if sum(erh) > avh + 0.15:
    ovs.append({"slide_number": sn, "slot": "table", "chosen_font_pt": cpt, "advice": "Condense table."})
  th = min(avh, max(0.65, sum(erh)))
  sh = sl.shapes.add_table(nr, nc, Inches(bx), Inches(by), Inches(bw), Inches(th))
  tbl = sh.table
  for ci, cw in enumerate(cws):
    tbl.columns[ci].width = Inches(cw)
  rf, sch = min(0.26, max(0.16, avh / max(1, nr))), th / max(0.01, sum(erh))
  for ri, eh in enumerate(erh):
    tbl.rows[ri].height = Inches(max(rf, eh * min(1.0, sch)))
  act_h = sum(r.height / EMU for r in tbl.rows)
  sh.height = Inches(act_h)
  for ri, rv in enumerate(all_r):
    ih = bool(hdrs and ri == 0)
    bg, fg, ptr = (pal["th_bg"], pal["th_fg"], min(13.0, cpt + 0.5)) if ih else (pal["tz_bg"] if (ri - (1 if hdrs else 0)) % 2 == 1 else pal["tr_bg"], pal["tc_fg"], cpt)
    for ci in range(nc):
      c = tbl.cell(ri, ci)
      c.vertical_anchor, c.text_frame.word_wrap = MSO_ANCHOR.MIDDLE, True
      c.margin_left = c.margin_right = Inches(0.06)
      c.margin_top = c.margin_bottom = Inches(0.025)
      c.fill.solid()
      c.fill.fore_color.rgb = bg
      p = c.text_frame.paragraphs[0]
      p.alignment = PP_ALIGN.CENTER if ci > 0 else PP_ALIGN.LEFT
      nobul(p, 0, False)
      atxt(p, rv[ci] if ci < len(rv) else "", f["t_lat" if ih else "b_lat"], f["t_cjk" if ih else "b_cjk"], ptr, fg, ih or ci == 0)
  if cap and by + act_h + 0.28 <= by + bh + 0.16:
    add_cap(sl, cap, bx, by + act_h + 0.05, bw, min(chb, max(0.24, by + bh - (by + act_h + 0.05))), f, pal, 10.0)


def place_chart(sl: Any, sp: dict[str, Any], box: tuple[float, float, float, float], f: dict[str, str], pal: dict[str, Any], db: dict[str, dict[str, Any]], sn: int, recs: list[dict[str, Any]], chg: list[dict[str, Any]], unc: list[dict[str, Any]]) -> None:
  m, cid = dict(sp), str(sp.get("chart_id") or "").strip()
  if cid and cid in db:
    b = db[cid]
    if not b.get("reconstructable", True):
      msg = f"Chart '{cid}' ({b.get('chart_type')}) not natively reconstructable: {b.get('unsupported_reason', 'unsupported')}."
      chg.append({"slide_number": sn, "category": "native_chart_unsupported", "action": msg})
      unc.append({"target": f"slide_{sn}_{cid}", "reason": "native_chart_unsupported", "details": msg})
      return
    for k in ("chart_type", "title", "categories", "series", "has_legend", "category_axis_title", "value_axis_title"):
      if not m.get(k) and b.get(k) is not None:
        m[k] = b[k]
  rt = str(m.get("chart_type") or "COLUMN_CLUSTERED").upper().split("(")[0].strip()
  rt = CH_ALIAS.get(rt, rt)
  xlt, sers, cats, is_xy = CH_MAP.get(rt), m.get("series") or [], m.get("categories") or [], rt.startswith("XY_SCATTER")
  if xlt is None or not sers or (not is_xy and not cats):
    msg = f"Unsupported/empty chart '{cid or rt}' on slide {sn}; logged in uncertainty."
    chg.append({"slide_number": sn, "category": "native_chart_unsupported", "action": msg})
    unc.append({"target": f"slide_{sn}_chart", "reason": "native_chart_unsupported", "details": msg})
    return
  bx, by, bw, bh = box
  cap = str(m.get("caption") or "").strip()
  chb = caph(cap, bw, 10.0) if cap else 0.0
  ch_h = max(1.4, bh - chb - (0.06 if cap else 0.0))
  if is_xy:
    cd: Any = XyChartData()
    for si, s in enumerate(sers):
      ser = cd.add_series(str(s.get("name") or f"S{si+1}"))
      for x, y in zip(s.get("x_values") or [], s.get("y_values") or []):
        ser.add_data_point(float(x), float(y))
  else:
    cd = CategoryChartData()
    cd.categories = [str(c) for c in cats]
    for si, s in enumerate(sers):
      vs = [float(v) if v is not None else 0.0 for v in (s.get("values") or [])]
      cd.add_series(str(s.get("name") or f"S{si+1}"), tuple((vs + [0.0] * len(cats))[: len(cats)]))
  ch = sl.shapes.add_chart(xlt, Inches(bx), Inches(by), Inches(bw), Inches(ch_h), cd).chart
  tt = str(m.get("title") or "").strip()
  ch.has_title = bool(tt)
  if tt:
    ch.chart_title.text_frame.text = tt
    for p in ch.chart_title.text_frame.paragraphs:
      for r in p.runs:
        srun(r, f["t_lat"], f["t_cjk"], 13.0, pal["text"], True)
  ch.has_legend = bool(m.get("has_legend", len(sers) > 1 or rt in ("PIE", "DOUGHNUT")))
  if ch.has_legend:
    ch.legend.position, ch.legend.include_in_layout = XL_LEGEND_POSITION.BOTTOM, False
    ch.legend.font.name, ch.legend.font.size, ch.legend.font.color.rgb = f["b_lat"], Pt(10.5), pal["text"]
  try:
    for si, ser in enumerate(ch.plots[0].series):
      col = pal["series"][si % len(pal["series"])]
      if "LINE" in rt or is_xy:
        ser.format.line.color.rgb, ser.format.line.width = col, Pt(2.2)
      elif rt not in ("PIE", "DOUGHNUT"):
        ser.format.fill.solid()
        ser.format.fill.fore_color.rgb = col
  except Exception:
    pass
  if rt not in ("PIE", "DOUGHNUT"):
    for attr, at in (("category_axis", m.get("category_axis_title")), ("value_axis", m.get("value_axis_title"))):
      try:
        ax = getattr(ch, attr, None)
        if ax is None:
          continue
        ax.tick_labels.font.name, ax.tick_labels.font.size, ax.tick_labels.font.color.rgb = f["b_lat"], Pt(10.0), pal["text"]
        if at:
          ax.has_title = True
          ax.axis_title.text_frame.text = str(at)
          for p in ax.axis_title.text_frame.paragraphs:
            for r in p.runs:
              srun(r, f["b_lat"], f["b_cjk"], 10.5, pal["caption"], True)
      except Exception:
        pass
  if cap:
    add_cap(sl, cap, bx, by + ch_h + 0.05, bw, chb, f, pal, 10.0)
  recs.append({"slide_number": sn, "chart_id": cid or f"inline_s{sn:02d}", "chart_type": rt, "title": tt, "series_count": len(sers)})
  chg.append({"slide_number": sn, "category": "native_chart_rebuilt", "action": f"Rebuilt {rt} '{tt or cid}' (+ embedded .xlsx)."})


def usable(ph: Any, mw: float = 0.45, mh: float = 0.18) -> bool:
  return bool(ph is not None and (ph.width / EMU) >= mw and (ph.height / EMU) >= mh)


def clamp(b: tuple[float, float, float, float], x0: float, y0: float, x1: float, y1: float) -> tuple[float, float, float, float]:
  nx0, ny0, nx1, ny1 = max(b[0], x0), max(b[1], y0), min(b[0] + b[2], x1), min(b[1] + b[3], y1)
  return (nx0, ny0, max(0.8, nx1 - nx0), max(0.6, ny1 - ny0))


def render_zone(sl: Any, box: tuple[float, float, float, float], ph: Any | None, buls: list[dict[str, Any]], figs: list[dict[str, Any]], tbl: Any, nch: Any, hd: str | None, ctx: dict[str, Any], sn: int, slot: str) -> int:
  bx, by, bw, bh = box
  f, pal = ctx["f"], ctx["pal"]
  def drop() -> None:
    if ph is not None and ph._element.getparent() is not None:
      ph._element.getparent().remove(ph._element)

  hb, hf, ht, hc = bool(buls), bool(figs), isinstance(tbl, dict), isinstance(nch, dict)
  if (hb or hd) and not (hf or ht or hc):
    if ph is not None and ph.has_text_frame and usable(ph, 0.8, 0.5):
      ph.left, ph.top, ph.width, ph.height = Inches(bx), Inches(by), Inches(bw), Inches(bh)
      tf, used = ph.text_frame, 1
    else:
      drop()
      tf, used = sl.shapes.add_textbox(Inches(bx), Inches(by), Inches(bw), Inches(bh)).text_frame, 0
    pt, ov = fill_tf(tf, buls, bw, bh, f, pal, ctx["b_lad"], ctx["b_min"], hd, smin=ctx["s_min"])
    if ov:
      ctx["ovfs"].append({"slide_number": sn, "slot": slot, "chosen_font_pt": pt, "advice": "Trim bullets."})
    return used

  cy, ch_h = by, bh
  if hd and not hb:
    htf = sl.shapes.add_textbox(Inches(bx), Inches(cy), Inches(bw), Inches(0.36)).text_frame
    htf.word_wrap = True
    nobul(htf.paragraphs[0], 0, False)
    atxt(htf.paragraphs[0], hd, f["t_lat"], f["t_cjk"], 14.5, pal["accent"], True)
    cy, ch_h = cy + 0.40, max(0.8, ch_h - 0.40)

  def dvis(vb: tuple[float, float, float, float]) -> None:
    ps = [k for k, ok in (("c", hc), ("f", hf), ("t", ht)) if ok]
    vx, vy, vw, vh = vb
    pw = (vw - 0.18 * (len(ps) - 1)) / max(1, len(ps))
    for i, k in enumerate(ps):
      sb = (vx + i * (pw + 0.18), vy, pw, vh)
      if k == "c":
        place_chart(sl, nch, sb, f, pal, ctx["cdb"], sn, ctx["c_recs"], ctx["chg"], ctx["unc"])
      elif k == "f":
        place_figs(sl, figs, sb, f, pal, ctx["rdir"], sn, ctx["f_recs"], ctx["chg"], ctx["gut"])
      else:
        place_table(sl, tbl, sb, f, pal, sn, ctx["ovfs"])

  if not hb:
    drop()
    dvis((bx, cy, bw, ch_h))
    return 0
  if bw >= 7.0:
    lw = bw * 0.42
    if ph is not None and ph.has_text_frame and usable(ph, 0.8, 0.5):
      ph.left, ph.top, ph.width, ph.height = Inches(bx), Inches(by), Inches(lw), Inches(bh)
      tf, used = ph.text_frame, 1
    else:
      drop()
      tf, used = sl.shapes.add_textbox(Inches(bx), Inches(by), Inches(lw), Inches(bh)).text_frame, 0
    pt, ov = fill_tf(tf, buls, lw, bh, f, pal, ctx["b_lad"], ctx["b_min"], hd, smin=ctx["s_min"])
    vb = (bx + lw + 0.20, by, bw - lw - 0.20, bh)
  else:
    th = max(0.65, min(bh * 0.36, bh - 1.2))
    drop()
    tf, used = sl.shapes.add_textbox(Inches(bx), Inches(by), Inches(bw), Inches(th)).text_frame, 0
    pt, ov = fill_tf(tf, buls, bw, th, f, pal, ctx["b_lad"], ctx["b_min"], hd, smin=ctx["s_min"])
    vb = (bx, by + th + 0.10, bw, max(0.8, bh - th - 0.10))
  if ov:
    ctx["ovfs"].append({"slide_number": sn, "slot": f"{slot}_bullets", "chosen_font_pt": pt, "advice": "Condense bullets."})
  dvis(vb)
  return used


def main() -> None:
  ap = argparse.ArgumentParser(description="Step 2: Build editable PPTX inheriting target template.")
  ap.add_argument("--template", default=None)
  ap.add_argument("--profile", default="/app/work/case_profile.json")
  ap.add_argument("--spec", required=True)
  ap.add_argument("--charts", default=None)
  ap.add_argument("--rules", default=None)
  ap.add_argument("--out", required=True)
  ap.add_argument("--manifest", default="/app/work/build_manifest.json")
  args = ap.parse_args()

  rp = json.loads(Path(args.profile).read_text(encoding="utf-8")) if args.profile and Path(args.profile).is_file() else {}
  tp = rp.get("template_profile") if isinstance(rp.get("template_profile"), dict) else rp
  spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
  rules = json.loads(Path(args.rules).read_text(encoding="utf-8")) if args.rules and Path(args.rules).is_file() else {}
  tpl_s = args.template or tp.get("template_path")
  if not tpl_s or not Path(tpl_s).is_file():
    raise SystemExit(f"Template not found: {tpl_s}")

  cp = Path(args.charts) if args.charts else (Path(rp["extracted_charts_path"]) if rp.get("extracted_charts_path") else None)
  cdb = {str(c["chart_id"]): c for c in json.loads(cp.read_text(encoding="utf-8")) if isinstance(c, dict) and c.get("chart_id")} if (cp and cp.is_file()) else {}
  snotes = {k: str(s["notes"]) for s in ((rp.get("source_deck") or {}).get("slides") or []) if s.get("notes") for k in (str(s.get("source_id") or f"deck:s{s.get('slide_number', 0):02d}"), str(s.get("slide_number", "")))}

  prs = load_prs(Path(tpl_s))
  sw, sh = prs.slide_width / EMU, prs.slide_height / EMU
  chg: list[dict[str, Any]] = []
  if rem := clear_slides(prs):
    chg.append({"slide_number": 0, "category": "template_cleanup", "action": f"Cleared {rem} sample slide(s) preserving masters/theme."})

  rmap = tp.get("role_to_layout_indices") or {("cover" if i == 0 else "title_content"): [i] for i in range(len(prs.slide_layouts))}
  th, lps, mdec = tp.get("theme") or {}, {int(l["layout_idx"]): l for l in (tp.get("layouts") or []) if "layout_idx" in l}, tp.get("master_decor_shapes") or []
  hc, fc, fbt = float(tp.get("header_clearance_in") or 0.0), float(tp.get("footer_clearance_in") or 0.48), tp.get("footer_bar_top_in")
  fb_ft = min(sh - 0.36, float(fbt) - 0.32) if fbt is not None else (sh - 0.36)
  fonts = resolve_fonts(th.get("fonts") or {}, spec, rules, chg)
  sc = tp.get("safe_content_box") or {"left_in": round(sw * 0.055, 3), "top_in": round(max(sh * 0.17, hc), 3), "width_in": round(sw * 0.89, 3), "height_in": round(sh * 0.72, 3)}
  st = tp.get("safe_title_box") or {"left_in": round(sw * 0.055, 3), "top_in": round(max(sh * 0.04, hc), 3), "width_in": round(sw * 0.89, 3), "height_in": round(sh * 0.105, 3)}
  lad = rules.get("typography_ladder_pt", {})
  b_lad, b_min, s_min = lad.get("body_l0", {}).get("steps", [17, 16, 15, 14, 13, 12]), float(lad.get("body_l0", {}).get("min", 12)), float(lad.get("body_l1", {}).get("min", 11))
  t_lad, t_min = lad.get("slide_title", {}).get("steps", [24, 22, 20, 18]), float(lad.get("slide_title", {}).get("min", 16))
  c_lad, c_min = lad.get("cover_title", {}).get("steps", [34, 30, 26, 24]), float(lad.get("cover_title", {}).get("min", 22))
  fpt, gut = float(lad.get("footer", {}).get("default", 9.5)), float(rules.get("spacing", {}).get("figure_gutter_in", 0.22))

  fl, fr = sc["left_in"], sc["left_in"] + sc["width_in"]
  for d in mdec:
    if d.get("zone") == "footer" and d["box_in"][2] < sw * 0.28:
      fl = max(fl, d["box_in"][0] + d["box_in"][2] + 0.12) if d["box_in"][0] < sw * 0.25 else fl
      fr = min(fr, d["box_in"][0] - 0.12) if d["box_in"][0] + d["box_in"][2] > sw * 0.75 else fr

  ss, s_recs, f_recs, c_recs, ovfs = spec.get("slides") or [], [], [], [], []
  unc = [u if isinstance(u, dict) else {"target": "deck", "reason": "reported", "details": str(u)} for u in (spec.get("uncertainty") or [])]
  chains = {"cover": ["cover", "section", "title_content", "blank"], "section": ["section", "cover", "title_only", "title_content"], "two_column": ["two_column", "title_content", "title_only", "blank"], "picture_caption": ["picture_caption", "two_column", "title_content", "blank"], "title_content": ["title_content", "two_column", "title_only", "blank"], "title_only": ["title_only", "title_content", "blank"], "blank": ["blank", "title_only", "title_content"]}

  for sn, sp in enumerate(ss, 1):
    ex, rr = sp.get("layout_idx"), str(sp.get("layout_role") or ("cover" if sn == 1 else "title_content")).lower()
    li = ex if (isinstance(ex, int) and 0 <= ex < len(prs.slide_layouts)) else next((rmap[r][0] for r in chains.get(rr, ["title_content", "blank"]) if rmap.get(r)), 0)
    lp = lps.get(li, {})
    role, lay = str(sp.get("layout_role") or lp.get("role") or rr).lower(), prs.slide_layouts[li]
    sl = prs.slides.add_slide(lay)
    uphs: set[int] = set()
    un_cnt = 0
    pal = palette(lp.get("effective_bg_hex") or th.get("master_bg_hex") or "#FFFFFF", th.get("colors") or {})
    sx0, sx1, sy0, sy1 = sc["left_in"], sc["left_in"] + sc["width_in"], max(sc["top_in"], hc), min(sc["top_in"] + sc["height_in"], fb_ft - 0.08, sh - max(0.46, fc))
    fph = lambda ts: next((p for p in sl.placeholders if p.placeholder_format.idx not in uphs and p.placeholder_format.type in ts), None)

    t_s, tt_i, tb_i = str(sp.get("title") or "").strip(), 0.0, 0.0
    if t_s:
      tph = fph((PP_PLACEHOLDER.CENTER_TITLE, PP_PLACEHOLDER.TITLE))
      if usable(tph, 1.5, 0.35):
        uphs.add(tph.placeholder_format.idx)
        un_cnt += 1
        tx, ty, tw, th_i = tph.left / EMU, tph.top / EMU, tph.width / EMU, tph.height / EMU
        if role not in ("cover", "section") and ty < hc:
          tx, ty, tw = max(tx, sx0), hc, min(tw, sx1 - max(tx, sx0))
          tph.left, tph.top, tph.width, tph.height = Inches(tx), Inches(ty), Inches(tw), Inches(th_i)
        tt_i, tb_i, ttf = ty, ty + th_i, tph.text_frame
      else:
        tw, th_i, tt_i = st["width_in"], st["height_in"], max(st["top_in"], hc)
        tb_i, ttf = tt_i + th_i, sl.shapes.add_textbox(Inches(st["left_in"]), Inches(tt_i), Inches(tw), Inches(th_i)).text_frame
      ttf.clear()
      ttf.word_wrap = True
      tpt, tov = fit_pt([{"text": t_s, "level": 0}], tw, th_i, c_lad if role == "cover" else t_lad, c_min if role == "cover" else t_min, 1.12, 0, True)
      p = ttf.paragraphs[0]
      p.alignment = PP_ALIGN.CENTER if role in ("cover", "section") else PP_ALIGN.LEFT
      nobul(p, 0, False)
      atxt(p, t_s, fonts["t_lat"], fonts["t_cjk"], tpt, pal["text"] if (pal["is_dark"] and role in ("cover", "section")) else pal["accent"], True)
      if tov:
        ovfs.append({"slide_number": sn, "slot": "title", "chosen_font_pt": tpt, "advice": "Shorten title."})

    if sub_s := str(sp.get("subtitle") or "").strip():
      sph = fph((PP_PLACEHOLDER.SUBTITLE, PP_PLACEHOLDER.BODY, PP_PLACEHOLDER.OBJECT))
      if usable(sph, 1.5, 0.35):
        uphs.add(sph.placeholder_format.idx)
        un_cnt += 1
        stf = sph.text_frame
      else:
        stf = sl.shapes.add_textbox(Inches(sx0 + (sx1 - sx0) * 0.075), Inches(min(sh - 1.4, max(sh * 0.54, tb_i + 0.22))), Inches((sx1 - sx0) * 0.85), Inches(1.1)).text_frame
      stf.clear()
      stf.word_wrap = True
      for i, ln in enumerate(sub_s.splitlines()):
        p = stf.paragraphs[0] if i == 0 else stf.add_paragraph()
        p.alignment, p.space_after = (PP_ALIGN.CENTER if role in ("cover", "section") else PP_ALIGN.LEFT), Pt(4)
        nobul(p, 0, False)
        atxt(p, ln.strip(), fonts["b_lat"], fonts["b_cjk"], 16.0 if i == 0 else 14.0, pal["text"], i == 0)

    co_s = str(sp.get("callout") or "").strip()
    co_h = 0.48 if (co_s and role != "cover") else 0.0
    ctop, cbot = (max(sy0, tb_i + 0.12) if (role not in ("cover", "section") and tb_i > 0 and tt_i < sh * 0.45) else sy0), (min(sy1, tt_i - 0.10) if (role not in ("cover", "section") and tb_i > 0 and tt_i >= sh * 0.45) else sy1)
    co_top, max_cb = (cbot - co_h if co_h > 0 else cbot), ((cbot - co_h - 0.12) if co_h > 0 else cbot)
    cw, ch_h = sx1 - sx0, max(0.8, max_cb - ctop)

    ctx = {"f": fonts, "pal": pal, "b_lad": b_lad, "b_min": b_min, "s_min": s_min, "rdir": Path(args.manifest).parent / "rasterized_figs", "cdb": cdb, "f_recs": f_recs, "c_recs": c_recs, "ovfs": ovfs, "chg": chg, "unc": unc, "gut": gut}
    lcol = dict(sp["left_column"]) if isinstance(sp.get("left_column"), dict) else None
    rcol = dict(sp["right_column"]) if isinstance(sp.get("right_column"), dict) else None
    buls, figs, tbl, nch, shd = nbuls(sp.get("bullets")), list(sp.get("figures") or []), sp.get("table"), sp.get("native_chart") or sp.get("chart"), str(sp.get("heading") or "").strip() or None
    if (lcol or rcol) and (buls or figs or tbl or nch or shd):
      if lcol and not rcol:
        rcol = {"heading": shd, "bullets": buls, "figures": figs, "table": tbl, "native_chart": nch}
      elif rcol and not lcol:
        lcol = {"heading": shd, "bullets": buls, "figures": figs, "table": tbl, "native_chart": nch}
      else:
        lcol["bullets"] = nbuls(lcol.get("bullets")) + buls  # type: ignore[index]
        rcol["figures"] = list(rcol.get("figures") or []) + figs  # type: ignore[index]
        rcol.setdefault("table", tbl)  # type: ignore[union-attr]
        rcol.setdefault("native_chart", nch)  # type: ignore[union-attr]
      buls, figs, tbl, nch, shd = [], [], None, None, None

    r_figs, r_tbls, r_chs = [], [], []
    if lcol or rcol:
      cands = sorted([p for p in sl.placeholders if p.placeholder_format.idx not in uphs and p.placeholder_format.type in (PP_PLACEHOLDER.BODY, PP_PLACEHOLDER.OBJECT, PP_PLACEHOLDER.PICTURE) and usable(p, 1.5, 1.0)], key=lambda p: (p.left, p.top))[:2]
      hw = (cw - max(0.22, gut)) / 2.0
      v2 = len(cands) >= 2 and (cands[0].width / EMU) <= cw * 0.58 and (cands[1].width / EMU) <= cw * 0.58 and ((cands[0].left + cands[0].width) / EMU) <= (cands[1].left / EMU) + 0.05
      both = bool(lcol and rcol)
      for cs, cph, fb_b, lbl in ((lcol, cands[0] if cands else None, (sx0, ctop, hw, ch_h), "left"), (rcol, cands[1] if v2 else None, (sx0 + hw + max(0.22, gut), ctop, hw, ch_h), "right")):
        if not cs:
          continue
        bx_u = clamp((cph.left / EMU, cph.top / EMU, cph.width / EMU, cph.height / EMU), sx0, ctop, sx1, max_cb) if (cph is not None and (not both or v2) and not (both and (cph.width / EMU) > cw * 0.58)) else fb_b
        cf, ct, cc = cs.get("figures") or [], cs.get("table"), cs.get("native_chart") or cs.get("chart")
        r_figs.extend(cf)
        r_tbls.extend([ct] if isinstance(ct, dict) else [])
        r_chs.extend([cc] if isinstance(cc, dict) else [])
        if (un := render_zone(sl, bx_u, cph, nbuls(cs.get("bullets")), cf, ct, cc, str(cs.get("heading") or "").strip() or None, ctx, sn, lbl)) and cph is not None:
          uphs.add(cph.placeholder_format.idx)
        un_cnt += un
    elif buls or figs or tbl or nch or shd:
      bph = fph((PP_PLACEHOLDER.PICTURE, PP_PLACEHOLDER.OBJECT, PP_PLACEHOLDER.BODY) if (figs and not (buls or tbl or nch)) else (PP_PLACEHOLDER.BODY, PP_PLACEHOLDER.OBJECT))
      bx_u = clamp((bph.left / EMU, bph.top / EMU, bph.width / EMU, bph.height / EMU), sx0, ctop, sx1, max_cb) if usable(bph, 1.5, 0.65) else (sx0, ctop, cw, ch_h)
      bph = bph if usable(bph, 1.5, 0.65) else None
      r_figs.extend(figs)
      r_tbls.extend([tbl] if isinstance(tbl, dict) else [])
      r_chs.extend([nch] if isinstance(nch, dict) else [])
      if (un := render_zone(sl, bx_u, bph, buls, figs, tbl, nch, shd, ctx, sn, "body")) and bph is not None:
        uphs.add(bph.placeholder_format.idx)
      un_cnt += un

    if co_h > 0:
      bar = sl.shapes.add_textbox(Inches(sx0), Inches(co_top), Inches(cw), Inches(co_h))
      bar.fill.solid()
      bar.fill.fore_color.rgb, bar.line.color.rgb, bar.line.width = pal["co_bg"], pal["accent"], Pt(1.0)
      bar.text_frame.word_wrap, bar.text_frame.vertical_anchor = True, MSO_ANCHOR.MIDDLE
      bar.text_frame.margin_left = bar.text_frame.margin_right = Inches(0.12)
      nobul(bar.text_frame.paragraphs[0], 0, False)
      atxt(bar.text_frame.paragraphs[0], co_s, fonts["b_lat"], fonts["b_cjk"], fit_pt([{"text": co_s, "level": 0}], cw - 0.16, co_h, [12.0, 11.5, 11.0], 11.0, 1.1, 0, True)[0], pal["co_fg"], True)

    if role != "cover":
      def _hits_dec(bx_f):
        fx0, fy0, fx1, fy1 = bx_f[0], bx_f[1], bx_f[0] + bx_f[2], bx_f[1] + bx_f[3]
        for d in mdec:
          dx0, dy0, dw, dh = d["box_in"]
          ix, iy = min(fx1, dx0 + dw) - max(fx0, dx0), min(fy1, dy0 + dh) - max(fy0, dy0)
          if ix > 0 and iy > 0 and (ix * iy) / max(1e-4, min(bx_f[2] * bx_f[3], dw * dh)) >= 0.12:
            return True
        return False
      for tv, pt_t, al_v, bf in ((str(spec.get("footer_text") or "").strip(), PP_PLACEHOLDER.FOOTER, PP_ALIGN.LEFT, (fl, fb_ft, max(2.0, fr - fl - 0.90), 0.28)), (f"{sn} / {len(ss)}" if spec.get("show_slide_numbers", True) else "", PP_PLACEHOLDER.SLIDE_NUMBER, PP_ALIGN.RIGHT, (fr - 0.78, fb_ft, 0.78, 0.28))):
        if not tv:
          continue
        ph_f = fph((pt_t,))
        if ph_f is not None and ph_f.has_text_frame and usable(ph_f, 0.4, 0.18):
          uphs.add(ph_f.placeholder_format.idx)
          if _hits_dec((ph_f.left / EMU, ph_f.top / EMU, ph_f.width / EMU, ph_f.height / EMU)):
            ph_f.left, ph_f.top, ph_f.width, ph_f.height = Inches(bf[0]), Inches(bf[1]), Inches(bf[2]), Inches(bf[3])
          ftf = ph_f.text_frame
        else:
          ftf = sl.shapes.add_textbox(Inches(bf[0]), Inches(bf[1]), Inches(bf[2]), Inches(bf[3])).text_frame
        ftf.clear()
        ftf.paragraphs[0].alignment = al_v
        nobul(ftf.paragraphs[0], 0, False)
        atxt(ftf.paragraphs[0], tv, fonts["b_lat"], fonts["b_cjk"], fpt, pal["caption"], False)

    for ph_r in list(sl.placeholders):
      if ph_r.placeholder_format.idx not in uphs and ph_r._element.getparent() is not None:
        ph_r._element.getparent().remove(ph_r._element)

    ns = str(sp.get("notes") or sp.get("speaker_notes") or "").strip()
    if bool(sp.get("preserve_notes_verbatim", spec.get("preserve_notes_verbatim", False))) and not ns:
      sk = str(sp.get("source_slide") or next((str(r) for r in (sp.get("source_refs") or []) if str(r).startswith("deck:s")), str(sn)))
      ns = snotes.get(sk) or snotes.get(str(sn)) or ""
    if ns and sl.notes_slide and sl.notes_slide.notes_text_frame:
      sl.notes_slide.notes_text_frame.text = ns

    s_recs.append({"slide_number": sn, "slide_id": sp.get("slide_id") or f"S{sn:02d}", "layout_idx": li, "layout_name": lay.name, "requested_role": role, "effective_bg_hex": pal["bg_hex"], "is_dark_bg": pal["is_dark"], "native_placeholders_used": un_cnt, "title": t_s, "claim": str(sp.get("claim") or t_s), "narrative_role": str(sp.get("narrative_role") or role), "figure_refs": [str(x.get("fig_id") or Path(str(x.get("path", ""))).stem) for x in r_figs if isinstance(x, dict)], "table_refs": [str(t.get("caption") or "Table") for t in r_tbls], "chart_refs": [str(c.get("chart_id") or c.get("title") or "Chart") for c in r_chs], "notes_present": bool(ns), "source_refs": sp.get("source_refs") or [], "source_quotes": sp.get("source_quotes") or []})

  out_p, mp = Path(args.out), Path(args.manifest)
  out_p.parent.mkdir(parents=True, exist_ok=True)
  mp.parent.mkdir(parents=True, exist_ok=True)
  prs.save(str(out_p))
  mp.write_text(json.dumps({"template_path": str(tpl_s), "output_pptx": str(out_p), "slide_dimensions_in": [round(sw, 3), round(sh, 3)], "total_slides": len(s_recs), "theme_name": th.get("theme_name"), "resolved_fonts": fonts, "slides": s_recs, "figures": f_recs, "charts_rebuilt": c_recs, "overflow_warnings": ovfs, "change_records": chg, "spec_uncertainty": unc}, ensure_ascii=False, indent=2), encoding="utf-8")
  print(f"[adapt_deck] slides={len(s_recs)} figs={len(f_recs)} native_charts={len(c_recs)} warns={len(ovfs)} -> {out_p}")


if __name__ == "__main__":
  main()
