#!/usr/bin/env python3
"""Step 3 (Advisory exit 0): Render PDF/PNG, audit XML/WCAG/decor/charts/notes, emit result.json + logs."""
from __future__ import annotations
import sys
sys.dont_write_bytecode = True
import argparse, io, json, os, re, shutil, subprocess, tempfile, zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageStat  # type: ignore
from pptx import Presentation  # type: ignore
from pptx.dml.color import RGBColor  # type: ignore
from pptx.enum.dml import MSO_COLOR_TYPE, MSO_FILL  # type: ignore
from pptx.enum.shapes import MSO_SHAPE_TYPE  # type: ignore

EMU = 914400.0
NS = {"a": "http://schemas.openxmlformats.org/drawingml/2006/main", "p": "http://schemas.openxmlformats.org/presentationml/2006/main"}
CJK_RE, LAT_RE = re.compile(r"[\u3400-\u9fff\uf900-\ufaff\u3000-\u303f\uff00-\uffef]"), re.compile(r"[A-Za-z0-9]")
STUB_RE = re.compile(r"^(click to add|单击此处添加|点击添加)", re.I)
FORBID_RE = re.compile(r"(?:\b(?:TODO|TBD|FIXME|XXX)\b|(?:\[|<)\s*placeholder\s*(?:\]|>)|^\s*placeholder\s*$|\bplaceholder\s+(?:text|figure|image|title|content)\b|\blorem\s+ipsum\b|\[insert\s+[^\]]+\]|click\s+to\s+add|单击此处添加|点击添加)", re.I)
s_msp = lambda l: ET.fromstring(l.part.blob).attrib.get("showMasterSp", "1") != "0" if l is not None else True
srun = lambda cmd, **kw: subprocess.run(cmd, capture_output=True, text=True, check=False, **kw)
wjson = lambda p, d: p.write_text(json.dumps(d, ensure_ascii=False, indent=2), "utf-8")


def crgb(c, sig: dict | None = None):
  try:
    if c is None or c.type is None:
      return None
    if c.type == MSO_COLOR_TYPE.RGB and c.rgb is not None:
      return tuple(c.rgb)
    if c.type == MSO_COLOR_TYPE.SCHEME and sig:
      el = getattr(c, "_color", None)
      el = getattr(el, "_xClr", None)
      v = el.attrib.get("val", "") if el is not None else ""
      k = sig.get("clr_map", {}).get(v, v)
      if k in sig.get("colors", {}):
        return tuple(hrgb(sig["colors"][k]))
  except Exception:
    pass
  return None


def srgb(f, sig: dict | None = None):
  try:
    return crgb(f.fore_color, sig) if (f and getattr(f, "type", None) == MSO_FILL.SOLID) else None
  except Exception:
    return None


def rjson(p: Path | None) -> dict:
  try:
    d = json.loads(p.read_text("utf-8", errors="replace")) if (p and p.is_file()) else {}
    return d if isinstance(d, dict) else {}
  except Exception:
    return {}


def parg(s: str | None) -> dict:
  return {} if not s else (rjson(Path(s)) if Path(s).is_file() else (json.loads(s) if s.strip().startswith("{") else {}))


def load_prs(p: Path):
  if p.suffix.lower() != ".potx":
    return Presentation(str(p))
  b = io.BytesIO()
  with zipfile.ZipFile(p) as zi, zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as zo:
    for it in zi.infolist():
      d = zi.read(it.filename)
      if it.filename == "[Content_Types].xml":
        d = d.decode("utf-8", "replace").replace("presentationml.template.main+xml", "presentationml.presentation.main+xml").encode()
      zo.writestr(it, d)
  b.seek(0)
  return Presentation(b)


def hrgb(h: str | None, fb=(255, 255, 255)) -> RGBColor:
  s = (h or "").strip().lstrip("#")
  return RGBColor(int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)) if len(s) == 6 and all(c in "0123456789abcdefABCDEF" for c in s) else RGBColor(*fb)


def cr(a, b) -> float:
  L = lambda c: sum(w * ((v / 255) / 12.92 if (v / 255) <= 0.03928 else (((v / 255) + 0.055) / 1.055) ** 2.4) for w, v in zip((0.2126, 0.7152, 0.0722), c[:3]))
  x, y = L(a), L(b)
  return round((max(x, y) + 0.05) / (min(x, y) + 0.05), 2)


def tsig(prs) -> dict:
  s = {"colors": {}, "clr_map": {}}
  try:
    m = prs.slide_masters[0]
    if (cm := ET.fromstring(m.part.blob).find(".//p:clrMap", NS)) is not None:
      s["clr_map"] = dict(cm.attrib)
    for r in m.part.rels.values():
      if "theme" in str(r.reltype).lower():
        for ch in ET.fromstring(r.target_part.blob).find(".//a:clrScheme", NS) or []:
          sr, sc = ch.find("a:srgbClr", NS), ch.find("a:sysClr", NS)
          v = sr.attrib.get("val") if sr is not None else (sc.attrib.get("lastClr") or sc.attrib.get("val") if sc is not None else None)
          v and s["colors"].__setitem__(ch.tag.split("}")[-1], ("#" + v.upper()) if len(v) == 6 else v)
        break
  except Exception:
    pass
  return s


def slide_bg(sl, sig: dict, sw: float, sh: float) -> RGBColor:
  cols, cm = sig["colors"], dict(sig["clr_map"])
  for o in (sl.slide_layout, sl):
    try:
      if (ov := ET.fromstring(o.part.blob).find(".//p:clrMapOvr/a:overrideClrMapping", NS)) is not None:
        cm.update(ov.attrib)
    except Exception:
      pass
  def fc(nd):
    for e in (nd.iter() if nd is not None else []):
      t = e.tag.split("}")[-1] if isinstance(e.tag, str) else ""
      if t == "srgbClr" and e.attrib.get("val"):
        return hrgb(e.attrib["val"])
      if t == "schemeClr" and (k := cm.get(e.attrib.get("val", ""), e.attrib.get("val", ""))) in cols:
        return hrgb(cols[k])
    return None
  for o in (sl, sl.slide_layout, sl.slide_layout.slide_master):
    try:
      if (c := fc(ET.fromstring(o.part.blob).find(".//p:cSld/p:bg", NS))) is not None:
        return c
    except Exception:
      pass
    for sp in getattr(o, "shapes", []):
      if not getattr(sp, "is_placeholder", False) and (sp.width or 0) / EMU >= sw * 0.9 and (sp.height or 0) / EMU >= sh * 0.9:
        try:
          if (c := fc(ET.fromstring(ET.tostring(sp._element, encoding="utf-8")).find(".//p:spPr", NS))) is not None:
            return c
        except Exception:
          pass
  return hrgb(cols.get(cm.get("bg1", "lt1")) or cols.get("lt1"))


def binter(a, b):
  ix, iy = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
  ia = ix * iy if (ix > 0 and iy > 0) else 0.0
  ma = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
  return ia, (ia / ma if ia and ma > 0 else 0.0)


def check_zip(pp: Path) -> list:
  es, add = [], lambda c, m: es.append({"slide": 0, "severity": "error", "code": c, "message": m})
  try:
    with zipfile.ZipFile(pp) as zf:
      ns = set(zf.namelist())
      for n in sorted(x for x in ns if x.endswith((".xml", ".rels"))):
        try:
          ET.fromstring(zf.read(n))
        except Exception as e:
          add("corrupt_xml_part", f"{n}:{e}")
      for n in sorted(x for x in ns if x.startswith("ppt/charts/_rels/chart") and x.endswith(".rels")):
        for r in ET.fromstring(zf.read(n)):
          if (t := r.attrib.get("Target", "")).endswith(".xlsx"):
            p = t.lstrip("/") if t.startswith("/") else os.path.normpath(os.path.join("ppt/charts", t)).replace("\\", "/").lstrip("/")
            (p not in ns or zipfile.ZipFile(io.BytesIO(zf.read(p))).testzip() is not None) and add("corrupt_chart_xlsx", p)
      if "ppt/presentation.xml" in ns:
        pr = ET.fromstring(zf.read("ppt/presentation.xml"))
        vids = {e.attrib.get("id") for e in pr.findall(".//p:sldIdLst/p:sldId", NS)}
        [add("dangling_section_sld_id", str(e.attrib["id"])) for e in pr.iter() if e.tag.endswith("}sldId") and e.attrib.get("id") and e.attrib["id"] not in vids]
  except Exception as e:
    add("corrupt_pptx_zip", str(e))
  return es


def notes_dup(body: str, notes: str) -> bool:
  cl = lambda s: re.sub(r"[\s•◦▪\-–—:;,.!?()\[\]\"'，。；：！？（）【】]+", "", s.lower())
  b, n = cl(body), cl(notes)
  if len(b) < 20 or len(n) < 20:
    return False
  gb, gn = {b[i : i + 3] for i in range(len(b) - 2)}, {n[i : i + 3] for i in range(len(n) - 2)}
  return len(gb & gn) / max(1, len(gb | gn)) >= 0.65 or (len(gb & gn) / max(1, len(gb)) >= 0.82 and len(n) <= len(b) * 1.35)


def pdf_to_pngs(pdf_p: Path, pdir: Path, dpi: int):
  pdir.mkdir(parents=True, exist_ok=True)
  [o.unlink(missing_ok=True) for o in list(pdir.glob("slide_*.png")) + list(pdir.glob("slide-*.png"))]
  pf, pgs, pngs, bk = set(), 0, [], "none"
  try:
    import pymupdf as fitz  # type: ignore
    doc = fitz.open(str(pdf_p)); pgs = len(doc)
    for i, pg in enumerate(doc, 1):
      pf.update(re.sub(r"^[A-Z]{6}\+", "", str(f[3] or "")).strip() for f in pg.get_fonts(full=True) if f[3])
      pg.get_pixmap(dpi=dpi, alpha=False).save(str(o := pdir / f"slide_{i:02d}.png")); pngs.append(str(o))
    doc.close(); bk = "pymupdf"
  except Exception:
    if (b := shutil.which("pdftoppm")) and srun([b, "-png", "-r", str(dpi), str(pdf_p), str(pdir / "slide")]).returncode == 0:
      for i, p in enumerate(sorted(pdir.glob("slide-*.png"), key=lambda x: int(m.group(1)) if (m := re.search(r"(\d+)$", x.stem)) else 0), 1):
        p.replace(t := pdir / f"slide_{i:02d}.png"); pngs.append(str(t))
      bk = "pdftoppm"
  if not pf and (b := shutil.which("pdffonts")):
    pf.update(re.sub(r"^[A-Z]{6}\+", "", l.split()[0]).strip() for l in srun([b, str(pdf_p)]).stdout.splitlines()[2:] if l.split())
  if not pgs and (b := shutil.which("pdfinfo")):
    m = re.search(r"^Pages:\s+(\d+)", srun([b, str(pdf_p)]).stdout, re.M); pgs = int(m.group(1)) if m else 0
  return pngs, bk, (pgs or len(pngs)), sorted(pf)


def _chart_img(ch, w: int, h: int, bg: tuple, dk: bool):
  try:
    import matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
    plt.rcParams.update({"font.sans-serif": ["Microsoft YaHei", "Noto Sans CJK SC", "DejaVu Sans", "Arial"], "axes.unicode_minus": False})
    fg, cs, ct, pl = ("#F1F5F9" if dk else "#1E293B"), ["#2563EB", "#D97706", "#0D9488", "#7C3AED", "#DC2626"], str(ch.chart_type), ch.plots[0]
    fig, ax = plt.subplots(figsize=(max(2.0, w / 120), max(1.5, h / 120)), dpi=120)
    fig.patch.set_facecolor(f"#{bg[0]:02x}{bg[1]:02x}{bg[2]:02x}"); ax.set_facecolor("#1E293B" if dk else "#F8FAFC")
    cats = [str(c) for c in pl.categories] if hasattr(pl, "categories") else []
    sers, xs = [(str(s.name or ""), [float(v or 0) for v in s.values]) for s in pl.series], list(range(len(cats)))
    if "PIE" in ct or "DOUGHNUT" in ct:
      ax.pie(sers[0][1], labels=cats, autopct="%1.0f%%", colors=cs[: len(cats)], textprops={"color": fg, "fontsize": 8})
    elif "LINE" in ct:
      [ax.plot(xs[: len(v)], v, "o-", lw=2, label=n, color=cs[i % 5]) for i, (n, v) in enumerate(sers)]; ax.set_xticks(xs, cats, fontsize=8, color=fg)
    else:
      bw, fn = 0.72 / max(1, len(sers)), (ax.barh if "BAR" in ct else ax.bar)
      [fn([x - 0.36 + bw * (i + 0.5) for x in xs[: len(v)]], v, bw * 0.9, label=n, color=cs[i % 5]) for i, (n, v) in enumerate(sers)]
      (ax.set_yticks if "BAR" in ct else ax.set_xticks)(xs, cats, fontsize=8, color=fg)
    ch.has_title and ch.chart_title.has_text_frame and ax.set_title(ch.chart_title.text_frame.text.strip(), fontsize=10, fontweight="bold", color=fg, pad=6)
    for attr, fn in (("category_axis", ax.set_xlabel), ("value_axis", ax.set_ylabel)):
      ax_o = getattr(ch, attr, None)
      ax_o is not None and getattr(ax_o, "has_title", False) and ax_o.axis_title.has_text_frame and fn(ax_o.axis_title.text_frame.text.strip(), fontsize=8, color=fg)
    ax.tick_params(colors=fg, labelsize=8); [ax.spines[s].set_visible(False) for s in ("top", "right")]; ax.grid(axis="y", ls="--", alpha=0.28, color="#94A3B8")
    ch.has_legend and sers and "PIE" not in ct and ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.18), ncol=min(3, len(sers)), frameon=False, fontsize=8, labelcolor=fg)
    b = io.BytesIO(); fig.tight_layout(pad=0.6); fig.savefig(b, format="png", facecolor=fig.get_facecolor(), bbox_inches="tight", pad_inches=0.08); plt.close(fig); b.seek(0)
    return Image.open(b).convert("RGB").resize((max(1, w), max(1, h)), Image.Resampling.LANCZOS)
  except Exception:
    return None


def render_pillow(pp: Path, pdir: Path, dpi: int = 120) -> list[str]:
  pdir.mkdir(parents=True, exist_ok=True); [o.unlink(missing_ok=True) for o in pdir.glob("slide_*.png")]
  try:
    prs = Presentation(str(pp))
  except Exception:
    return []
  sw, sh, sig = prs.slide_width / EMU, prs.slide_height / EMU, tsig(prs)
  W, H, outs = int(round(sw * dpi)), int(round(sh * dpi)), []
  fp = next((f for f in ("C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/arial.ttf", "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf") if Path(f).is_file()), None)
  pfn, dkc = (lambda px: ImageFont.truetype(fp, max(10, px)) if fp else ImageFont.load_default()), (lambda c: 0.21 * c[0] + 0.72 * c[1] + 0.07 * c[2] < 120)
  px4 = lambda s: (int((s.left or 0) / EMU * dpi), int((s.top or 0) / EMU * dpi), int(((s.left or 0) + max(9144, s.width or 0)) / EMU * dpi), int(((s.top or 0) + max(9144, s.height or 0)) / EMU * dpi))
  def dtf(dr, tf, x0, y0, x1, y1, bgc, dpt=13.0):
    y, mw = y0 + 4, max(24, x1 - x0 - 10)
    for p in tf.paragraphs:
      if not p.text.strip():
        continue
      r0 = next((r for r in p.runs if r.text.strip()), None)
      px = int((r0.font.size.pt if (r0 and r0.font.size) else dpt) * dpi / 72)
      fg = crgb(r0.font.color, sig) if r0 else None
      fg = fg or ((240, 244, 248) if dkc(bgc) else (30, 41, 59))
      al, fn, lh, lns, cur = str(p.alignment or ""), pfn(px), int(max(10, px) * 1.24), [], ""
      for c in p.text.strip():
        if c == "\n":
          lns.append(cur); cur = ""
        elif cur and dr.textlength(cur + c, font=fn) > mw:
          sp = cur.rfind(" ") if not CJK_RE.search(c) else -1
          lns.append(cur[:sp] if sp > len(cur) // 3 else cur); cur = (cur[sp + 1 :] + c) if sp > len(cur) // 3 else c
        else:
          cur += c
      for ln in lns + [cur]:
        if y + lh > y1 + 6:
          return
        tw = dr.textlength(ln, font=fn)
        dr.text((x0 + 5 + max(0, (mw - tw) / 2 if "CENTER" in al else (mw - tw if "RIGHT" in al else 0)), y), ln, fill=fg, font=fn); y += lh
      y += 3
  for idx, sl in enumerate(prs.slides, 1):
    bg = tuple(slide_bg(sl, sig, sw, sh)); im = Image.new("RGB", (W, H), bg); dr = ImageDraw.Draw(im)
    cts = ([sl.slide_layout.slide_master] if s_msp(sl.slide_layout) else []) + [sl.slide_layout]
    for sp in [s for ct in cts for s in ct.shapes if not getattr(s, "is_placeholder", False)] + list(sl.shapes):
      x0, y0, x1, y1 = px4(sp)
      if sp.shape_type == MSO_SHAPE_TYPE.PICTURE or (getattr(sp, "is_placeholder", False) and hasattr(sp, "image")):
        with Image.open(io.BytesIO(sp.image.blob)) as pim:
          im.paste(pim.convert("RGB").resize((max(1, x1 - x0), max(1, y1 - y0)), Image.Resampling.LANCZOS), (x0, y0))
      elif sp.has_chart:
        cim = _chart_img(sp.chart, x1 - x0, y1 - y0, bg, dkc(bg))
        im.paste(cim, (x0, y0)) if cim else dr.rectangle([x0, y0, x1, y1], fill=(30, 41, 59) if dkc(bg) else (248, 250, 252), outline=(148, 163, 184), width=2)
      elif sp.has_table:
        ry = y0
        for r in sp.table.rows:
          rh, cx = max(18, int((r.height or 0) / EMU * dpi)), x0
          for ci, cell in enumerate(r.cells):
            cw, cbg = max(24, int((sp.table.columns[ci].width or 0) / EMU * dpi)), (srgb(cell.fill, sig) or (255, 255, 255))
            dr.rectangle([cx, ry, cx + cw, ry + rh], fill=cbg, outline=(180, 190, 200)); dtf(dr, cell.text_frame, cx, ry, cx + cw, ry + rh, cbg, 10.5); cx += cw
          ry += rh
      elif sp.shape_type != MSO_SHAPE_TYPE.GROUP:
        csf = srgb(getattr(sp, "fill", None), sig)
        try:
          lnc = crgb(sp.line.color, sig) if (getattr(sp, "line", None) and getattr(sp.line.fill, "type", None) == MSO_FILL.SOLID) else None
        except Exception:
          lnc = None
        (csf or lnc) and dr.rectangle([x0, y0, x1, y1], fill=csf, outline=lnc, width=2 if lnc else 1)
        sp.has_text_frame and sp.text_frame.text.strip() and dtf(dr, sp.text_frame, x0, y0, x1, y1, csf or bg)
    im.save(str(op := pdir / f"slide_{idx:02d}.png")); outs.append(str(op))
  return outs


def run_render(pp: Path, pdf_p: Path, pdir: Path, dpi: int, fb_prev: bool) -> dict:
  uf = set()
  try:
    with zipfile.ZipFile(pp) as zf:
      for nm in (n for n in zf.namelist() if n.startswith("ppt/slides/slide") and n.endswith(".xml")):
        for rn in ET.fromstring(zf.read(nm)).findall(".//a:r", NS):
          t, rp = (rn.find("a:t", NS).text or "") if rn.find("a:t", NS) is not None else "", rn.find("a:rPr", NS)
          if t.strip() and rp is not None:
            hc = bool(CJK_RE.search(t))
            for cond, tg in ((bool(LAT_RE.search(t)) or not hc, "a:latin"), (hc, "a:ea")):
              if cond and (nd := rp.find(tg, NS)) is not None and (tf := nd.attrib.get("typeface")) and not tf.startswith("+"):
                uf.add(tf)
  except Exception:
    pass
  try:
    sc = len(Presentation(str(pp)).slides) if pp.is_file() else 0
  except Exception:
    sc = 0
  so = shutil.which("soffice") or shutil.which("libreoffice")
  rep = {"pptx_path": str(pp), "pdf_path": None, "pptx_slide_count": sc, "pptx_used_fonts": sorted(uf), "render_status": "skipped_missing_soffice", "pdf_page_count": 0, "page_count_match": False, "pdf_actual_fonts": [], "font_substitutions": [], "preview_pngs": [], "errors": []}
  if not pp.is_file():
    return {**rep, "render_status": "failed_missing_pptx", "errors": [f"Missing {pp}"]}
  if so:
    pdf_p.unlink(missing_ok=True); pdf_p.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="lo_") as td:
      pr = srun([so, f"-env:UserInstallation={Path(td).resolve().as_uri()}", "--headless", "--nologo", "--nodefault", "--nofirststartwizard", "--convert-to", "pdf", "--outdir", td, str(pp)], timeout=180, env=dict(os.environ, HOME=td))
      if pr.returncode == 0 and (exp := Path(td) / f"{pp.stem}.pdf").is_file():
        shutil.copy2(exp, pdf_p); pngs, bk, pc, pf = pdf_to_pngs(pdf_p, pdir, dpi)
        nm = lambda x: re.sub(r"[\s\-_,]+", "", x).lower(); an = [nm(x) for x in pf]
        subs = [{"declared_font": d} for d in sorted(uf) if pf and not any(nm(d) in x or x in nm(d) for x in an)]
        return {**rep, "pdf_path": str(pdf_p), "pdf_page_count": pc, "page_count_match": pc == sc, "pdf_actual_fonts": pf, "font_substitutions": subs, "preview_pngs": pngs, "png_backend": bk, "render_status": "completed" if pngs else "pdf_only"}
      return {**rep, "render_status": "failed_soffice", "errors": [(pr.stderr or pr.stdout).strip()[:120]]}
  if fb_prev:
    try:
      import win32com.client as wc  # type: ignore
      app = wc.Dispatch("PowerPoint.Application"); pr = app.Presentations.Open(str(pp.resolve()), WithWindow=False)
      pdf_p.parent.mkdir(parents=True, exist_ok=True); pr.SaveAs(str(pdf_p.resolve()), 32); pr.Close(); app.Quit()
      if pdf_p.is_file():
        pngs, bk, pc, pf = pdf_to_pngs(pdf_p, pdir, dpi)
        return {**rep, "pdf_path": str(pdf_p), "pdf_page_count": pc, "page_count_match": pc == sc, "pdf_actual_fonts": pf, "preview_pngs": pngs, "png_backend": f"com+{bk}", "render_status": "completed_com_pdf"}
    except Exception:
      pass
    return {**rep, "preview_pngs": render_pillow(pp, pdir, max(100, min(140, dpi))), "png_backend": "pillow_fallback", "render_status": "fallback_pillow_preview", "errors": ["No soffice; Pillow preview (no PDF)."]}
  return {**rep, "errors": ["soffice unavailable; PDF/PNG skipped."]}


def run_audit(pp: Path, tp: Path | None, prof: dict, rr: dict, rules: dict) -> dict:
  thr = rules.get("audit_thresholds") or {}
  oob, ar_l, m_cr, m_b = float(thr.get("out_of_bounds_tol_in", 0.06)), float(thr.get("aspect_distortion_warn_pct", 1.5)), float(thr.get("min_wcag_contrast_ratio", 4.5)), float(thr.get("min_body_font_pt", 11.0))
  iss = check_zip(pp); add = lambda s, sv, c, m: iss.append({"slide": s, "severity": sv, "code": c, "message": m})
  try:
    prs = Presentation(str(pp))
  except Exception as e:
    add(0, "error", "unreadable_pptx", str(e))
    return {"passed": False, "error_count": len(iss), "warning_count": 0, "flagged_slides": [{"slide": 0, "codes": sorted({x["code"] for x in iss})}], "summary": {"slide_count": 0, "slide_dimensions_in": [0, 0], "template_dimensions_match": False, "theme_inheritance_match": False, "master_inheritance_verified": False, "master_inherited_slides": 0, "layouts_used": {}, "notes_coverage": "0/0", "native_charts_in_output": 0, "source_reconstructable_charts": 0, "max_aspect_distortion_pct": 0.0, "render_status": rr["render_status"], "pdf_page_count_match": False}, "errors": iss, "warnings": []}
  sw, sh, sig = prs.slide_width / EMU, prs.slide_height / EMU, tsig(prs)
  b4 = lambda s: ((s.left or 0) / EMU, (s.top or 0) / EMU, (s.width or 0) / EMU, (s.height or 0) / EMU)
  decs = lambda ct: [(s.name, (x, y, x + w, y + h)) for s in ct.shapes if not getattr(s, "is_placeholder", False) for x, y, w, h in [b4(s)] if w > 0.02 and h > 0.02 and not (w >= sw * 0.9 and h >= sh * 0.9)]
  m_dec, l_dec = (decs(prs.slide_masters[0]) if prs.slide_masters else []), {l.name: decs(l) for l in prs.slide_layouts}
  tok, thok, tlays = True, True, set()
  if tp and tp.is_file():
    tpl = load_prs(tp); tw, th = tpl.slide_width / EMU, tpl.slide_height / EMU
    tok, tlays, ts = (abs(sw - tw) < 0.02 and abs(sh - th) < 0.02), {l.name for l in tpl.slide_layouts}, tsig(tpl)
    if ts["colors"] and sig["colors"] != ts["colors"]:
      thok = False; add(0, "error", "theme_inheritance_mismatch", "Theme differs")
    not tok and add(0, "error", "template_dimension_mismatch", f"{sw:.2f}x{sh:.2f}!={tw:.2f}x{th:.2f}")
  if isinstance(tn := (prof.get("constraints") or {}).get("target_slide_count") or (prof.get("constraints") or {}).get("slide_count"), int) and tn > 0 and len(prs.slides) != tn:
    add(0, "warning", "slide_count_mismatch", f"{len(prs.slides)}!={tn}")
  inh, ncnt, och, maxd, pbs, lused = 0, 0, 0, 0.0, [], {}
  for sn, sl in enumerate(prs.slides, 1):
    ln = sl.slide_layout.name; lused[ln] = lused.get(ln, 0) + 1; inh += int((not tlays or ln in tlays) and thok)
    sbg, dh = slide_bg(sl, sig, sw, sh), (m_dec if s_msp(sl.slide_layout) else []) + l_dec.get(ln, [])
    nt = sl.notes_slide.notes_text_frame.text.strip() if (sl.has_notes_slide and sl.notes_slide.notes_text_frame) else ""
    if nt:
      ncnt += 1; FORBID_RE.search(nt) and add(sn, "error", "placeholder_token_leak", "notes")
    boxes, bts = [], []
    for sp in sl.shapes:
      x0, y0, bw, bh = b4(sp); x1, y1 = x0 + bw, y0 + bh
      if bw >= sw * 0.95 and bh >= sh * 0.95:
        continue
      (x0 < -oob or y0 < -oob or x1 > sw + oob or y1 > sh + oob) and add(sn, "error", "shape_out_of_bounds", sp.name)
      next((add(sn, "error", "master_decor_occlusion", f"{sp.name}->{dn}") for dn, db in dh if binter((x0, y0, x1, y1), db)[1] >= 0.15 and binter((x0, y0, x1, y1), db)[0] >= 0.06), None)
      if sp.shape_type == MSO_SHAPE_TYPE.PICTURE or (getattr(sp, "is_placeholder", False) and hasattr(sp, "image")):
        try:
          nw, nh = sp.image.size; cg = lambda k: float(getattr(sp, f"crop_{k}", 0) or 0)
          vw, vh = max(1.0, nw * max(0.05, 1 - cg("left") - cg("right"))), max(1.0, nh * max(0.05, 1 - cg("top") - cg("bottom")))
          d = abs(((bw / bh) if bh else 1.0) - (vw / vh)) / (vw / vh) * 100; maxd = max(maxd, d)
          d > ar_l and add(sn, "error", "image_aspect_distortion", f"{sp.name}:{d:.2f}%")
        except Exception:
          pass
        pbs.append((sn, sp.name, x0 / sw, y0 / sh, x1 / sw, y1 / sh)); boxes.append((sp.name, (x0, y0, x1, y1)))
      elif sp.has_chart:
        och += 1; boxes.append((sp.name, (x0, y0, x1, y1)))
      elif sp.has_table:
        any(FORBID_RE.search(c.text.strip()) for r in sp.table.rows for c in r.cells if c.text.strip()) and add(sn, "error", "placeholder_token_leak", sp.name)
        boxes.append((sp.name, (x0, y0, x1, y1)))
      elif sp.has_text_frame:
        ft = sp.text_frame.text.strip()
        if not ft:
          getattr(sp, "is_placeholder", False) and add(sn, "warning", "empty_placeholder", sp.name); continue
        STUB_RE.match(ft) and add(sn, "error", "untouched_placeholder_stub", sp.name)
        (not STUB_RE.match(ft) and FORBID_RE.search(ft)) and add(sn, "error", "placeholder_token_leak", sp.name)
        isf = y0 > sh * 0.85 or (bh <= 0.42 and len(ft) < 160); (sp != sl.shapes.title and not isf) and bts.append(ft)
        ebg, lcr, mpt = (RGBColor(*c) if (c := srgb(getattr(sp, "fill", None), sig)) else sbg), False, None
        for p in sp.text_frame.paragraphs:
          for r in p.runs:
            if not r.text.strip():
              continue
            pt = r.font.size.pt if r.font.size else None; mpt = pt if (pt is not None and (mpt is None or pt < mpt)) else mpt
            if not lcr and (rc := crgb(r.font.color, sig)) is not None:
              ratio, req = cr(rc, ebg), (3.0 if (pt and pt >= 18.0) else m_cr)
              if ratio < req:
                add(sn, "error", "low_color_contrast", f"{sp.name}:{ratio}<{req}"); lcr = True
        (not isf and mpt is not None and mpt < m_b) and add(sn, "warning", "font_below_floor", f"{sp.name}:{mpt:.1f}pt")
        boxes.append((sp.name, (x0, y0, x1, y1)))
    (nt and bts and notes_dup(" ".join(bts), nt)) and add(sn, "warning", "notes_duplicate_slide_body", "Notes duplicate body")
    [add(sn, "error", "shape_overlap", f"{boxes[i][0]}~{boxes[j][0]}") for i in range(len(boxes)) for j in range(i + 1, len(boxes)) if binter(boxes[i][1], boxes[j][1])[1] >= 0.15]
  raw_ch = prof.get("extracted_charts") or (json.loads(Path(prof["extracted_charts_path"]).read_text("utf-8")) if prof.get("extracted_charts_path") and Path(prof["extracted_charts_path"]).is_file() else [])
  sch = [c for c in raw_ch if isinstance(c, dict) and c.get("reconstructable", True)]
  (sch and och < len(sch)) and add(0, "error", "UNMIGRATED_NATIVE_CHART", f"{och}<{len(sch)}")
  if rr["render_status"] in ("completed", "completed_com_pdf"):
    not rr["page_count_match"] and add(0, "error", "pdf_page_count_mismatch", f"{len(prs.slides)}!={rr['pdf_page_count']}")
    [add(0, "warning", "pdf_font_substitution", str(s.get("declared_font"))) for s in rr["font_substitutions"]]
    for idx, ps in enumerate(rr["preview_pngs"], 1):
      try:
        with Image.open(ps) as imr:
          im = imr.convert("RGB"); w, h = im.size
          [add(idx, "error", "possible_missing_rendered_image", nm) for s0, nm, x0, y0, x1, y1 in pbs if s0 == idx and sum(ImageStat.Stat(im.crop((max(0, int(x0 * w)), max(0, int(y0 * h)), min(w, max(2, int(x1 * w))), min(h, max(2, int(y1 * h)))))).stddev) / 3 < 2.0]
      except Exception:
        pass
  es, ws, fm = [x for x in iss if x["severity"] == "error"], [x for x in iss if x["severity"] != "error"], {}
  [fm.setdefault(int(x.get("slide", 0)), []).append(str(x["code"])) for x in iss]
  return {"passed": not es, "error_count": len(es), "warning_count": len(ws), "flagged_slides": [{"slide": k, "codes": sorted(set(v))} for k, v in sorted(fm.items())], "summary": {"slide_count": len(prs.slides), "slide_dimensions_in": [round(sw, 3), round(sh, 3)], "template_dimensions_match": tok, "theme_inheritance_match": thok, "master_inheritance_verified": bool(tok and thok and inh == len(prs.slides)), "master_inherited_slides": inh, "layouts_used": lused, "notes_coverage": f"{ncnt}/{len(prs.slides)}", "native_charts_in_output": och, "source_reconstructable_charts": len(sch), "max_aspect_distortion_pct": round(maxd, 2), "render_status": rr["render_status"], "pdf_page_count_match": rr["page_count_match"]}, "errors": es, "warnings": ws}


def main() -> None:
  ap = argparse.ArgumentParser(); ap.add_argument("--pptx", required=True)
  for f, d in (("--template", None), ("--case", "/input/case.json"), ("--profile", "/app/work/case_profile.json"), ("--spec", "/app/work/deck_spec.json"), ("--manifest", "/app/work/build_manifest.json"), ("--rules", None), ("--pdf", None), ("--previews-dir", None), ("--output-dir", "/app/output"), ("--work-dir", "/app/work"), ("--extra-json", None), ("--contract-map", None)):
    ap.add_argument(f, default=d)
  ap.add_argument("--dpi", type=int, default=150); ap.add_argument("--fallback-preview", action="store_true"); a = ap.parse_args()
  pp, od, wd = Path(a.pptx).resolve(), Path(a.output_dir).resolve(), Path(a.work_dir).resolve(); od.mkdir(parents=True, exist_ok=True); wd.mkdir(parents=True, exist_ok=True)
  cd, prof, spec, man, rules = rjson(Path(a.case)), rjson(Path(a.profile)), rjson(Path(a.spec)), rjson(Path(a.manifest)), rjson(Path(a.rules) if a.rules else None)
  if not man and pp.is_file():
    try:
      pr = Presentation(str(pp))
      man = {"output_pptx": str(pp), "total_slides": len(pr.slides), "resolved_fonts": {}, "change_records": [], "slides": [{"slide_number": i, "slide_id": f"S{i:02d}", "layout_name": s.slide_layout.name, "claim": (s.shapes.title.text_frame.text.strip() if (s.shapes.title and s.shapes.title.has_text_frame) else ""), "notes_present": bool(s.has_notes_slide and s.notes_slide.notes_text_frame and s.notes_slide.notes_text_frame.text.strip())} for i, s in enumerate(pr.slides, 1)]}
    except Exception:
      man = {"output_pptx": str(pp), "total_slides": 0, "resolved_fonts": {}, "change_records": [], "slides": []}
  tpl_s = a.template or man.get("template_path") or (prof.get("template_profile") or {}).get("template_path")
  rr = run_render(pp, Path(a.pdf).resolve() if a.pdf else od / f"{pp.stem}.pdf", Path(a.previews_dir).resolve() if a.previews_dir else od / "previews", a.dpi, a.fallback_preview)
  ar = run_audit(pp, Path(tpl_s) if tpl_s else None, prof, rr, rules)
  wjson(wd / "render_report.json", rr); wjson(wd / "audit_report.json", ar)
  cid, pok, pdf_s = str(cd.get("case_id") or cd.get("id") or prof.get("case_id") or "UNKNOWN_CASE"), (pp.is_file() and pp.stat().st_size > 0), rr["pdf_path"]
  pdf_ok, pngs = bool(pdf_s and Path(pdf_s).is_file() and Path(pdf_s).stat().st_size > 0), [str(p) for p in rr["preview_pngs"] if Path(p).is_file()]
  smap, nlist, srcs, seen, sp_sl = [], [], [], set(), spec.get("slides") or []
  for i, sl in enumerate(man.get("slides") or []):
    ssp = sp_sl[i] if i < len(sp_sl) and isinstance(sp_sl[i], dict) else {}
    nt, sid = str(ssp.get("notes") or ssp.get("speaker_notes") or sl.get("notes") or "").strip(), str(sl.get("slide_id") or f"S{sl.get('slide_number', i+1):02d}")
    smap.append({"slide_number": sl.get("slide_number"), "slide_id": sid, "layout_used": sl.get("layout_name"), "narrative_role": sl.get("narrative_role") or sl.get("requested_role"), "claim": sl.get("claim") or sl.get("title") or "", "figure_refs": sl.get("figure_refs") or [], "table_refs": sl.get("table_refs") or [], "chart_refs": sl.get("chart_refs") or [], "source_refs": sl.get("source_refs") or [], "notes_present": bool(sl.get("notes_present") or nt)})
    nlist.append({"slide_number": sl.get("slide_number"), "slide_id": sid, "notes": nt})
    for q in (sl.get("source_quotes") or []) + [{"source_file": str(r).split(":")[0] if ":" in str(r) else "source", "location": str(r), "quote": str(sl.get("claim") or "")[:140]} for r in (sl.get("source_refs") or [])]:
      if isinstance(q, dict) and (k := (sid, str(q.get("location", "")))) not in seen:
        seen.add(k); srcs.append({"claim_or_slide": sid, "source_file": q.get("source_file") or "source", "location": k[1], "quote": q.get("quote") or ""})
  unc = [u if isinstance(u, dict) else {"target": "deck", "reason": "reported", "details": str(u)} for u in (spec.get("uncertainty") or man.get("spec_uncertainty") or [])]
  rr["render_status"] not in ("completed", "completed_com_pdf") and unc.append({"target": "export_rendering", "reason": rr["render_status"], "details": "; ".join(rr["errors"])})
  unc.extend({"target": f"slide_{c.get('slide_number')}", "reason": "figure_missing", "details": str(c.get("action"))} for c in (man.get("change_records") or []) if c.get("category") == "figure_missing")
  ev, chg, cl = od / "evidence_map.md", od / "change_log.md", lambda x: str(x).replace("|", "/")
  ev.write_text("\n".join([f"# Evidence Map (`{cid}`)\n", "| Slide | Layout | Claim | Visuals | Sources | Notes |", "| :---: | :--- | :--- | :--- | :--- | :---: |"] + [f"| {s['slide_number']} (`{s['slide_id']}`) | {cl(s['layout_used'])} | {cl(s['claim'])} | {cl(', '.join(s['figure_refs']+s['table_refs']+s['chart_refs']) or '-')} | {', '.join(s['source_refs']) or '-'} | {'Yes' if s['notes_present'] else 'No'} |" for s in smap]) + "\n", "utf-8")
  chg.write_text("\n".join([f"# Change Log (`{cid}`)\n", f"- Template: `{man.get('template_path')}` | Output: `{pp}` | Render: `{rr['render_status']}` | Flagged: `{ar['flagged_slides']}`\n"] + [f"- s{c.get('slide_number', 0)} [`{c.get('category')}`]: {c.get('action')}" for c in (man.get("change_records") or [])]) + "\n", "utf-8")
  asum, stat = ar["summary"], ("failed" if not pok else ("completed" if (pdf_ok and pngs and rr["page_count_match"] and ar["passed"]) else "partial"))
  deliv = {"pptx_path": str(pp) if pok else None, "pdf_path": str(pdf_s) if pdf_ok else None, "preview_pngs": pngs, "evidence_map_md": str(ev), "change_log_md": str(chg)}
  tsum = {"template_file": Path(str(man.get("template_path") or "")).name if man.get("template_path") else None, "theme_name": man.get("theme_name"), "slide_dimensions_in": asum["slide_dimensions_in"], "total_slides": asum["slide_count"], "layouts_used": asum["layouts_used"], "master_inheritance_verified": asum["master_inheritance_verified"], "native_charts_in_output": asum["native_charts_in_output"], "fonts_declared": sorted(set((man.get("resolved_fonts") or {}).values())), "pdf_font_substitutions": [s.get("declared_font") for s in rr["font_substitutions"]]}
  res = {"case_id": cid, "status": stat, "deliverables": deliv, "template_adaptation_summary": tsum, "slide_evidence_map": smap, "sources": srcs, "uncertainty": unc, "change_records": man.get("change_records") or [], **parg(a.extra_json)}
  al = {"editable_source": {"path": deliv["pptx_path"], "exists": pok, "template_used": tsum["template_file"], "slide_count": tsum["total_slides"], "master_preserved": tsum["master_inheritance_verified"]}, "export_artifact": {"pdf_path": deliv["pdf_path"], "pdf_exists": pdf_ok, "pdf_pages": rr["pdf_page_count"], "preview_pngs": pngs, "render_status": rr["render_status"]}, "compliance_checks": asum, "exceptions": unc, "evidence_map": str(ev), "evidence": srcs, "change_log": str(chg), "render_report": rr, "audit_report": ar, "summary": tsum}
  [al.__setitem__(k, v) for ks, v in ((("pptx", "pptx_path", "output_pptx", "presentation"), deliv["pptx_path"]), (("pdf", "pdf_path", "output_pdf"), deliv["pdf_path"]), (("content_map", "slide_plan", "slide_map", "slides"), smap), (("speaker_notes", "notes"), nlist), (("preview_pngs", "previews"), pngs)) for k in ks]
  for ck, tgt in parg(a.contract_map).items():
    res[ck] = res.get(tgt, al.get(tgt, tgt)) if isinstance(tgt, str) else tgt
  ckeys = (prof.get("constraints") or {}).get("output_contract_keys") or []
  if not ckeys and isinstance(oc := cd.get("output_contract"), (list, dict)):
    v = oc if isinstance(oc, list) else next((oc[k] for k in ("required_fields", "fields", "required", "properties") if oc.get(k)), (oc.get("schema", {}).get("required") if isinstance(oc.get("schema"), dict) else None))
    ckeys = [str(x) for x in (v.keys() if isinstance(v, dict) else v)] if isinstance(v, (list, dict)) else [str(k) for k in oc if k not in {"description", "format", "version", "type", "$schema", "title"}]
  unm = [k for k in ckeys if k not in res and not (k.lower() in al and res.__setitem__(k, al[k.lower()]) is None)]
  wjson(od / "result.json", res)
  ci = ([f"unmapped={unm}"] if unm else []) + ([f"case_id:{cid}!={ec}"] if (ec := cd.get("case_id") or cd.get("id")) and cid != ec else [])
  def stok(o, pk=""):
    if isinstance(o, dict):
      [stok(vv, f"{pk}.{kk}" if pk else kk) for kk, vv in o.items() if kk != "category"]
    elif isinstance(o, list):
      [stok(vv, f"{pk}[{ii}]") for ii, vv in enumerate(o)]
    elif isinstance(o, str) and FORBID_RE.search(o):
      ci.append(f"token@{pk}")
  stok(res)
  print(f"[verify_and_emit] status={stat} render={rr['render_status']} slides={asum['slide_count']} charts={asum['native_charts_in_output']} master_ok={asum['master_inheritance_verified']} contract_ok={not ci} errors={ar['error_count']} warnings={ar['warning_count']}")
  print(f"  flagged_slides={json.dumps(ar['flagged_slides'], ensure_ascii=False)}")
  ci and print(f"  contract_warnings={ci}")


if __name__ == "__main__":
  main()
