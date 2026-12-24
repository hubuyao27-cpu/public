#!/usr/bin/env python3
"""Step 1: Inspect case contract, target PPTX/POTX template, starting deck (+ native charts), and papers."""
from __future__ import annotations
import sys
sys.dont_write_bytecode = True
import argparse, contextlib, hashlib, io, json, os, re, shutil, subprocess, zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

EMU = 914400.0
NS = {"a": "http://schemas.openxmlformats.org/drawingml/2006/main", "p": "http://schemas.openxmlformats.org/presentationml/2006/main", "c": "http://schemas.openxmlformats.org/drawingml/2006/chart"}
TPL_H = ("template", "master", "theme", "target", "模版", "模板", "母版", "标准")
SRC_H = ("draft", "old", "origin", "start", "existing", "starting", "source_deck", "input_deck", "初稿", "原稿", "旧", "待改")
SKIP_K = {"inputs", "input", "input_files", "files", "artifacts", "sources", "materials", "assets", "data"}
SCHEM_RE = re.compile(r"(?:schematic|architecture|overview|pipeline|workflow|framework|diagram|illustration|mechanism|setup|原理图|示意图|结构图|流程图|架构图)", re.I)
EXP_RE = re.compile(r"(?:curve|plot|efficiency|performance|comparison|benchmark|distribution|spectrum|sem\b|tem\b|xrd\b|xps\b|accuracy|loss|yield|stability|rate|latency|bar\s+chart|scatter|实验|曲线|对比|性能|分布|光谱|表征|准确率|稳定性|结果)", re.I)
RECON_T = {"COLUMN_CLUSTERED", "COLUMN_STACKED", "COLUMN_STACKED_100", "BAR_CLUSTERED", "BAR_STACKED", "BAR_STACKED_100", "LINE", "LINE_MARKERS", "LINE_STACKED", "AREA", "AREA_STACKED", "PIE", "DOUGHNUT", "XY_SCATTER", "XY_SCATTER_LINES", "XY_SCATTER_LINES_NO_MARKERS", "XY_SCATTER_SMOOTH"}
ein = lambda v: round((v or 0) / EMU, 3)
wjson = lambda p, d: p.write_text(json.dumps(d, ensure_ascii=False, indent=2), "utf-8")


def rjson(p: Path) -> Any:
  try:
    return json.loads(p.read_text("utf-8", errors="replace")) if p.is_file() else None
  except Exception:
    return None


def load_prs(p: Path) -> Any:
  from pptx import Presentation  # type: ignore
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


def hex_lum(h: str | None) -> float:
  s = (h or "").strip().lstrip("#")
  if len(s) != 6:
    return 1.0
  try:
    l = [v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in (int(s[i : i + 2], 16) / 255 for i in (0, 2, 4))]
    return 0.2126 * l[0] + 0.7152 * l[1] + 0.0722 * l[2]
  except ValueError:
    return 1.0


def _fhex(nd, cols: dict, cm: dict) -> str | None:
  for e in (nd.iter() if nd is not None else []):
    t = e.tag.split("}")[-1] if isinstance(e.tag, str) else ""
    if t == "srgbClr" and e.attrib.get("val"):
      return "#" + e.attrib["val"].upper()
    if t == "schemeClr" and (k := cm.get(e.attrib.get("val", ""), e.attrib.get("val", ""))) in cols:
      return cols[k]
  return None


def _bg_hex(xb: bytes, ct, wi: float, hi: float, cols: dict, cm: dict) -> str | None:
  try:
    if c := _fhex(ET.fromstring(xb).find(".//p:cSld/p:bg", NS), cols, cm):
      return c
  except Exception:
    pass
  for sh in ct.shapes:
    if not getattr(sh, "is_placeholder", False) and ein(sh.width) >= wi * 0.9 and ein(sh.height) >= hi * 0.9:
      try:
        if c := _fhex(ET.fromstring(ET.tostring(sh._element, encoding="utf-8")).find(".//p:spPr", NS), cols, cm):
          return c
      except Exception:
        pass
  return None


def parse_theme(prs) -> dict:
  r: dict = {"theme_name": None, "colors": {}, "clr_map": {}, "master_bg_hex": "#FFFFFF", "fonts": {"major_latin": None, "major_ea": None, "minor_latin": None, "minor_ea": None}}
  try:
    m = prs.slide_masters[0]
    if (cm := ET.fromstring(m.part.blob).find(".//p:clrMap", NS)) is not None:
      r["clr_map"] = dict(cm.attrib)
    for rel in m.part.rels.values():
      if "theme" in str(rel.reltype).lower():
        tr = ET.fromstring(rel.target_part.blob); r["theme_name"] = tr.attrib.get("name")
        for ch in tr.find(".//a:clrScheme", NS) or []:
          sr, sc = ch.find("a:srgbClr", NS), ch.find("a:sysClr", NS)
          v = sr.attrib.get("val") if sr is not None else (sc.attrib.get("lastClr") or sc.attrib.get("val") if sc is not None else None)
          if v:
            r["colors"][ch.tag.split("}")[-1]] = ("#" + v.upper()) if len(v) == 6 else v
        fs = tr.find(".//a:fontScheme", NS)
        for grp, pf in (("majorFont", "major"), ("minorFont", "minor")):
          if (nd := fs.find(f"a:{grp}", NS) if fs is not None else None) is not None:
            for tg, sf in (("a:latin", "latin"), ("a:ea", "ea")):
              if (e := nd.find(tg, NS)) is not None and e.attrib.get("typeface"):
                r["fonts"][f"{pf}_{sf}"] = e.attrib["typeface"]
            if not r["fonts"][f"{pf}_ea"]:
              r["fonts"][f"{pf}_ea"] = next((fn.attrib["typeface"] for fn in nd.findall("a:font", NS) if fn.attrib.get("script") in ("Hans", "Hant") and fn.attrib.get("typeface")), None)
        break
    r["master_bg_hex"] = _bg_hex(m.part.blob, m, ein(prs.slide_width), ein(prs.slide_height), r["colors"], r["clr_map"]) or r["colors"].get(r["clr_map"].get("bg1", "lt1")) or r["colors"].get("lt1") or "#FFFFFF"
  except Exception:
    pass
  return r


def get_decor(ct, wi: float, hi: float) -> list:
  out = []
  for sh in ct.shapes:
    if not getattr(sh, "is_placeholder", False):
      l, t, w, h = ein(sh.left), ein(sh.top), ein(sh.width), ein(sh.height)
      if w > 0.02 and h > 0.02 and not (w >= wi * 0.9 and h >= hi * 0.9):
        z = "header" if t + h <= hi * 0.2 else ("footer" if t >= hi * 0.82 else ("left_rail" if l + w <= wi * 0.16 else ("right_rail" if l >= wi * 0.84 else "body")))
        out.append({"name": sh.name, "zone": z, "box_in": [l, t, w, h]})
  return out


def role_of(name: str, phs: list) -> str:
  nl, ts = name.lower(), [p["type"] for p in phs]
  bdy = [p for p in phs if p["type"] in ("BODY", "OBJECT", "CHART", "TABLE")]
  ht, hs, hp = any(t in ("TITLE", "CENTER_TITLE") for t in ts), "SUBTITLE" in ts, "PICTURE" in ts
  if any(k in nl for k in ("title slide", "cover", "封面", "首页", "标题幻灯片")) or ("CENTER_TITLE" in ts and hs) or (ht and hs and not bdy):
    return "cover"
  if any(k in nl for k in ("section", "divider", "章节", "过渡", "节标题", "目录", "thank", "致谢")):
    return "section"
  if hp and ht and len(bdy) <= 1:
    return "picture_caption"
  if any(k in nl for k in ("two content", "comparison", "two column", "两栏", "双栏", "对比")) or (ht and len(bdy) >= 2):
    return "two_column"
  return "title_content" if (ht and len(bdy) == 1) else ("title_only" if (ht and not bdy) else ("blank" if ("blank" in nl or "空白" in nl or not (ht or bdy or hp)) else "title_content"))


def inspect_template(tp: Path, mdir: Path) -> dict:
  prs = load_prs(tp); wi, hi = ein(prs.slide_width), ein(prs.slide_height); ar = wi / hi if hi else 0
  rlbl = "16:9" if abs(ar - 16 / 9) < 0.08 else ("4:3" if abs(ar - 4 / 3) < 0.08 else f"{wi}x{hi}")
  th, mdec = parse_theme(prs), (get_decor(prs.slide_masters[0], wi, hi) if prs.slide_masters else [])
  lays, rmap, pb, fb, tb = [], {}, [], [], []
  for i, lay in enumerate(prs.slide_layouts):
    phs = [{"idx": p.placeholder_format.idx, "type": str(p.placeholder_format.type).split("(")[0].strip().split(".")[-1], "name": p.name, "left_in": ein(p.left), "top_in": ein(p.top), "width_in": ein(p.width), "height_in": ein(p.height)} for p in lay.placeholders]
    role = role_of(lay.name, phs); rmap.setdefault(role, []).append(i)
    if role not in ("cover", "section"):
      for p in phs:
        b = (p["left_in"], p["top_in"], p["width_in"], p["height_in"])
        p["type"] == "TITLE" and b[2] > wi * 0.4 and tb.append(b)
        p["type"] in ("BODY", "OBJECT") and b[2] > wi * 0.45 and b[3] > hi * 0.35 and (pb if role == "title_content" else fb).append(b)
    cm, smsp = dict(th["clr_map"]), True
    try:
      lrt = ET.fromstring(lay.part.blob); smsp = lrt.attrib.get("showMasterSp", "1") != "0"
      if (ov := lrt.find(".//p:clrMapOvr/a:overrideClrMapping", NS)) is not None:
        cm.update(ov.attrib)
    except Exception:
      pass
    ebg = _bg_hex(lay.part.blob, lay, wi, hi, th["colors"], cm) or (th["colors"].get(cm.get("bg1", "lt1")) if cm != th["clr_map"] else None) or th["master_bg_hex"] or "#FFFFFF"
    dk = hex_lum(ebg) < 0.32
    lays.append({"layout_idx": i, "name": lay.name, "role": role, "effective_bg_hex": ebg, "polarity": "dark" if dk else "light", "is_dark_bg": dk, "show_master_sp": smsp, "decor_shapes": get_decor(lay, wi, hi), "placeholders": phs})
  hc, fc, lc, rc, ftop = 0.0, 0.48, 0.0, 0.0, None
  for d in mdec:
    dl, dt, dw, dh = d["box_in"]
    if d["zone"] == "header":
      hc = max(hc, dt + dh + 0.1)
    elif d["zone"] == "footer":
      fc = max(fc, (hi - dt) + 0.1)
      if dw > wi * 0.35 and dt >= hi * 0.85:
        ftop = dt if ftop is None else min(ftop, dt)
    elif d["zone"] == "left_rail":
      lc = max(lc, dl + dw + 0.12)
    elif d["zone"] == "right_rail":
      rc = max(rc, (wi - dl) + 0.12)
  ml, mr = max(round(wi * 0.055, 3), round(lc, 3)), max(round(wi * 0.055, 3), round(rc, 3))
  st = {"left_in": round(max(tb[0][0], ml), 3), "top_in": round(max(tb[0][1], hc), 3), "width_in": round(max(3.0, min(tb[0][0] + tb[0][2], wi - mr) - max(tb[0][0], ml)), 3), "height_in": round(tb[0][3], 3)} if tb else {"left_in": ml, "top_in": round(max(hi * 0.04, hc), 3), "width_in": round(wi - ml - mr, 3), "height_in": round(hi * 0.105, 3)}
  tbot, pool = st["top_in"] + st["height_in"] + 0.12, pb or fb
  if pool:
    bb = max(pool, key=lambda b: b[2] * b[3]); cl, ct = max(bb[0], ml), max(bb[1], hc, tbot)
    sc = {"left_in": round(cl, 3), "top_in": round(ct, 3), "width_in": round(max(3.0, min(bb[0] + bb[2], wi - mr) - cl), 3), "height_in": round(max(1.8, min(bb[1] + bb[3], hi - fc) - ct), 3)}
  else:
    ct = max(hi * 0.17, hc, tbot); sc = {"left_in": ml, "top_in": round(ct, 3), "width_in": round(wi - ml - mr, 3), "height_in": round(max(1.8, hi - max(hi * 0.09, fc) - ct), 3)}
  prof = {"template_path": str(tp), "template_name": tp.name, "slide_width_in": wi, "slide_height_in": hi, "aspect_label": rlbl, "master_count": len(prs.slide_masters), "layout_count": len(lays), "sample_slide_count": len(prs.slides), "theme": th, "master_decor_shapes": mdec, "header_clearance_in": round(hc, 3), "footer_clearance_in": round(fc, 3), "footer_bar_top_in": round(ftop, 3) if ftop is not None else None, "role_to_layout_indices": rmap, "safe_title_box": st, "safe_content_box": sc, "layouts": lays}
  wjson(mdir / "template_profile.json", prof)
  return prof


def _ext_chart(sh, sn: int, ci: int) -> dict:
  d = {"chart_id": f"deck_s{sn:02d}_ch{ci:02d}", "slide_number": sn, "shape_name": sh.name, "chart_type": None, "reconstructable": False, "title": "", "has_legend": False, "category_axis_title": "", "value_axis_title": "", "categories": [], "series": []}
  try:
    ch = sh.chart; ct = str(ch.chart_type).split("(")[0].strip().split(".")[-1]
    d.update({"chart_type": ct, "has_legend": bool(ch.has_legend), "title": ch.chart_title.text_frame.text.strip() if (ch.has_title and ch.chart_title.has_text_frame) else ""})
    for a, k in (("category_axis", "category_axis_title"), ("value_axis", "value_axis_title")):
      if (ax := getattr(ch, a, None)) is not None and getattr(ax, "has_title", False) and ax.axis_title.has_text_frame:
        d[k] = ax.axis_title.text_frame.text.strip()
    rt = ET.fromstring(ch.part.blob)
    if ct.startswith("XY_SCATTER"):
      for se in rt.findall(".//c:ser", NS):
        nm = se.find(".//c:tx//c:v", NS)
        xs = [float(v.text) for v in se.findall(".//c:xVal//c:numCache//c:pt/c:v", NS) if v.text]
        ys = [float(v.text) for v in se.findall(".//c:yVal//c:numCache//c:pt/c:v", NS) if v.text]
        if xs and ys:
          d["series"].append({"name": (nm.text or "").strip() if nm is not None else f"S{len(d['series'])+1}", "x_values": xs[:60], "y_values": ys[:60]})
    elif ch.plots:
      pl = ch.plots[0]
      try:
        d["categories"] = [str(c) for c in pl.categories][:60]
      except Exception:
        d["categories"] = [v.text for v in (rt.findall(".//c:cat//c:strCache//c:pt/c:v", NS) or rt.findall(".//c:cat//c:numCache//c:pt/c:v", NS)) if v.text][:60]
      d["series"] = [{"name": str(s.name or ""), "values": [float(v) if v is not None else None for v in list(s.values)[:60]]} for s in pl.series]
    d["reconstructable"] = bool(ct in RECON_T and d["series"] and ((ct.startswith("XY_SCATTER") and any(s.get("x_values") for s in d["series"])) or (d["categories"] and any(s.get("values") for s in d["series"]))))
    not d["reconstructable"] and d.__setitem__("unsupported_reason", f"chart_type={ct} unsupported/empty")
  except Exception as e:
    d["unsupported_reason"] = str(e)
  return d


def inspect_deck(dp: Path, mdir: Path, adir: Path):
  from pptx.enum.shapes import MSO_SHAPE_TYPE  # type: ignore
  prs, sout, all_c = load_prs(dp), [], []
  md = [f"# Source Deck: `{dp.name}` ({ein(prs.slide_width)}x{ein(prs.slide_height)}in, {len(prs.slides)} slides)", ""]
  for sn, sl in enumerate(prs.slides, 1):
    title = sl.shapes.title.text_frame.text.strip() if (sl.shapes.title and sl.shapes.title.has_text_frame) else ""
    tbs, tbls, imgs, chs, ic, cc = [], [], [], [], [0], [0]
    def vis(sh, grp=False):
      if sh.shape_type == MSO_SHAPE_TYPE.GROUP:
        [vis(cs, True) for cs in sh.shapes]
      elif sh.shape_type == MSO_SHAPE_TYPE.PICTURE or (getattr(sh, "is_placeholder", False) and hasattr(sh, "image")):
        ic[0] += 1
        try:
          fp = adir / f"deck_s{sn:02d}_img{ic[0]:02d}.{sh.image.ext or 'png'}"; fp.write_bytes(sh.image.blob)
          nw, nh = sh.image.size; cg = lambda k: float(getattr(sh, f"crop_{k}", 0) or 0)
          vw, vh = max(1.0, nw * max(0.05, 1 - cg("left") - cg("right"))), max(1.0, nh * max(0.05, 1 - cg("top") - cg("bottom")))
          rw, rh = ein(sh.width), ein(sh.height)
          imgs.append({"asset_path": str(fp), "shape_name": sh.name, "natural_px": [nw, nh], "source_distortion_pct": round(abs((rw / rh if rh else 1.0) - (vw / vh)) / (vw / vh) * 100, 2)})
        except Exception as e:
          imgs.append({"shape_name": sh.name, "error": str(e)})
      elif sh.has_table:
        tbls.append({"shape_name": sh.name, "rows": [[c.text.strip().replace("\n", " ") for c in r.cells] for r in sh.table.rows]})
      elif sh.has_chart:
        cc[0] += 1; ci = _ext_chart(sh, sn, cc[0]); chs.append(ci); all_c.append(ci)
      elif sh.has_text_frame:
        if ps := [{"text": p.text.strip(), "level": p.level} for p in sh.text_frame.paragraphs if p.text.strip()]:
          tbs.append({"shape_name": sh.name, "is_title": (not grp and sh == sl.shapes.title), "paragraphs": ps})
    [vis(sh) for sh in sl.shapes]
    notes = sl.notes_slide.notes_text_frame.text.strip() if (sl.has_notes_slide and sl.notes_slide.notes_text_frame) else ""
    sout.append({"slide_number": sn, "source_id": f"deck:s{sn:02d}", "layout_name": sl.slide_layout.name, "title": title, "text_blocks": tbs, "tables": tbls, "images": imgs, "charts": chs, "notes": notes})
    md.append(f"## [deck:s{sn:02d}] {title or '(untitled)'}")
    md.extend("  " * min(p["level"], 2) + f"- {p['text']}" for b in tbs if not b["is_title"] for p in b["paragraphs"])
    md.extend(f"- [Table {ti}] {len(t['rows'])}x{len(t['rows'][0])}: " + " | ".join(t["rows"][0][:5]) for ti, t in enumerate(tbls, 1) if t["rows"])
    md.extend(f"- [NativeChart `{c['chart_id']}` {c['chart_type']} recon={c['reconstructable']}] {c['title']}" for c in chs)
    md.extend(f"- [Image] `{im['asset_path']}` ({im['natural_px'][0]}x{im['natural_px'][1]}px, dist={im['source_distortion_pct']}%)" for im in imgs if "asset_path" in im)
    notes and md.append(f"- [Notes] {notes[:200]}"); md.append("")
  obj = {"source_deck_path": str(dp), "dimensions_in": [ein(prs.slide_width), ein(prs.slide_height)], "slide_count": len(sout), "slides": sout}
  wjson(mdir / "source_deck.json", obj); (mdir / "source_deck.md").write_text("\n".join(md), "utf-8")
  return obj, all_c


def inspect_paper(p: Path, adir: Path, multi: bool = False):
  stem, cap_re = re.sub(r"[^A-Za-z0-9_-]+", "_", p.stem), re.compile(r"^\s*((?:Fig(?:ure)?|Table|图|表)\.?\s*[S]?\d+[A-Za-z]?)\s*[:.：\-]?\s*(.+)", re.I)
  pref = f"{stem}:" if multi else ""
  ck = lambda t: "[Schematic]" if (SCHEM_RE.search(t) and not EXP_RE.search(t)) else ("[Experimental Data]" if EXP_RE.search(t) else ("[Schematic]" if SCHEM_RE.search(t) else "[Figure]"))
  if p.suffix.lower() != ".pdf":
    caps, md = [], [f"# Source: `{p.name}`", "", "## Page 1"]
    for bi, ch in enumerate([c.strip() for c in re.split(r"\n{2,}", p.read_text("utf-8", errors="replace")) if c.strip()][:120], 1):
      bid, one = f"{pref}p01_b{bi:03d}", ch.replace("\n", " "); md.append(f"[{bid}] {one}")
      if m := cap_re.match(one):
        caps.append({"page": 1, "block_id": bid, "label": m.group(1), "kind": ck(one), "caption": one[:200]})
    return {"paper_path": str(p), "backend": "text", "page_count": 1, "ocr_recommended_pages": [], "captions": caps, "extracted_tables": [], "extracted_images": []}, md + [""]
  pages, caps, tbls, imgs, ocr, md, bk = [], [], [], [], [], [f"# Paper: `{p.name}`", ""], "pymupdf"
  try:
    import pymupdf as fitz  # type: ignore
    doc, seen_h = fitz.open(str(p)), set()
    for pi, pg in enumerate(doc):
      pnum, pw = pi + 1, float(pg.rect.width)
      rb = [(float(b[0]), float(b[1]), float(b[2]), float(b[3]), re.sub(r"-\n([a-z])", r"\1", re.sub(r"[ \t]+", " ", b[4].strip()))) for b in pg.get_text("blocks") if len(b) >= 5 and isinstance(b[4], str) and b[4].strip()]
      lb, rc = [b for b in rb if (b[2] - b[0]) < pw * 0.52 and (b[0] + b[2]) < pw], [b for b in rb if (b[2] - b[0]) < pw * 0.52 and (b[0] + b[2]) >= pw]
      ob = (sorted([b for b in rb if b not in lb and b not in rc], key=lambda x: (x[1], x[0])) + sorted(lb, key=lambda x: (x[1], x[0])) + sorted(rc, key=lambda x: (x[1], x[0]))) if (len(lb) >= 2 and len(rc) >= 2) else sorted(rb, key=lambda x: (round(x[1], 1), round(x[0], 1)))
      chars = 0; md.append(f"## Page {pnum}")
      for bi, (_, _, _, _, txt) in enumerate(ob, 1):
        bid, one = f"{pref}p{pnum:02d}_b{bi:03d}", txt.replace("\n", " "); chars += len(txt); md.append(f"[{bid}] {one}")
        if m := cap_re.match(one):
          caps.append({"page": pnum, "block_id": bid, "label": m.group(1), "kind": ck(one), "caption": one[:200]})
      chars < 40 and ocr.append(pnum); pages.append({"page": pnum, "char_count": chars})
      if hasattr(pg, "find_tables"):
        try:
          with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            for ti, tb in enumerate(getattr(pg.find_tables(), "tables", []) or [], 1):
              rows = [[(c or "").replace("\n", " ").strip() for c in r] for r in tb.extract()]
              len(rows) >= 2 and any(any(x for x in r) for r in rows) and tbls.append({"page": pnum, "table_idx": ti, "rows": rows[:12]})
        except Exception:
          pass
      ik = 0
      for imf in pg.get_images(full=True):
        try:
          base = doc.extract_image(imf[0])
          if int(base.get("width", 0)) >= 100 and int(base.get("height", 0)) >= 80 and (dg := hashlib.md5(base["image"]).hexdigest()) not in seen_h:
            seen_h.add(dg); ik += 1
            fp = adir / f"pdf_{stem + '_' if multi else ''}p{pnum:02d}_img{ik:02d}.{base.get('ext', 'png')}"; fp.write_bytes(base["image"])
            imgs.append({"page": pnum, "asset_path": str(fp), "natural_px": [int(base["width"]), int(base["height"])]})
        except Exception:
          pass
      md.append("")
    doc.close()
  except Exception as e:
    if p2t := shutil.which("pdftotext"):
      bk = "pdftotext"
      for pi, pt in enumerate(subprocess.run([p2t, "-layout", str(p), "-"], capture_output=True, text=True, check=False).stdout.split("\f"), 1):
        if pt.strip():
          pages.append({"page": pi, "char_count": len(pt.strip())}); md.append(f"## Page {pi}\n[{pref}p{pi:02d}_b001] {pt.strip()}\n")
    else:
      bk = f"unavailable({e})"
  return {"paper_path": str(p), "backend": bk, "page_count": len(pages), "ocr_recommended_pages": ocr, "captions": caps, "extracted_tables": tbls, "extracted_images": imgs}, md


def parse_ckeys(cd: Any) -> list[str]:
  oc = cd.get("output_contract") if isinstance(cd, dict) else None
  if isinstance(oc, list):
    return [str(x) for x in oc if isinstance(x, str)]
  if isinstance(oc, dict):
    for k in ("required_fields", "fields", "required", "properties"):
      if isinstance(oc.get(k), (list, dict)) and oc[k]:
        return [str(x) for x in (oc[k].keys() if isinstance(oc[k], dict) else oc[k])]
    if isinstance(oc.get("schema"), dict) and isinstance((rq := oc["schema"].get("required") or oc["schema"].get("properties")), (list, dict)):
      return [str(x) for x in (rq.keys() if isinstance(rq, dict) else rq)]
    return [str(k) for k in oc.keys() if k not in {"description", "format", "version", "type", "additionalProperties", "$schema", "title", "definitions", "$defs"}]
  return []


def classify_inputs(in_d: Path, cd, wo) -> dict:
  pm, pdfs, imgs, txts, all_p = [], [], [], [], []
  for root, dirs, files in (os.walk(in_d) if in_d.is_dir() else []):
    dirs[:] = sorted(d for d in dirs if not d.startswith("."))
    for fn in sorted(f for f in files if not f.startswith(".")):
      fp = (Path(root) / fn).resolve(); all_p.append(fp); ext = fp.suffix.lower()
      if ext in (".pptx", ".potx"):
        m = {"path": str(fp)}
        try:
          pr = load_prs(fp); m["slides"], m["chars"] = len(pr.slides), sum(len(s.text_frame.text.strip()) for sl in pr.slides for s in sl.shapes if s.has_text_frame)
        except Exception:
          pass
        pm.append(m)
      elif ext == ".pdf":
        pdfs.append(str(fp))
      elif ext in (".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp", ".svg"):
        imgs.append(str(fp))
      elif ext in (".md", ".txt", ".json", ".yaml", ".yml", ".csv") and fn not in ("case.json", "task.md"):
        txts.append(str(fp))
  refs = []
  def wk(o, pf=""):
    if isinstance(o, dict):
      [wk(v, f"{pf}.{k}" if pf else str(k)) for k, v in o.items()]
    elif isinstance(o, list):
      [wk(v, f"{pf}[{i}]") for i, v in enumerate(o)]
    elif isinstance(o, str) and len(o) < 300 and re.search(r"\.(pptx|potx)$", o, re.I):
      refs.append((pf, o))
  wk(cd); wk(wo); tpls, srcs = [], []
  for kp, val in refs:
    pv = Path(val)
    res = str(pv.resolve()) if (pv.is_absolute() and pv.exists()) else next((str((b / val).resolve()) for b in (in_d, in_d / "artifacts") if (b / val).exists()), next((str(a) for a in all_p if a.name.lower() == pv.name.lower()), None))
    if not res:
      continue
    fl, lk = Path(res).name.lower(), re.sub(r"\[\d+\]$", "", kp.split(".")[-1]).lower()
    if fl.endswith(".potx") or any(h in fl for h in TPL_H) or (lk not in SKIP_K and any(h in lk for h in TPL_H)):
      res not in tpls and tpls.append(res)
    elif (any(h in fl for h in SRC_H) or (lk not in SKIP_K and any(h in lk for h in SRC_H))) and res not in srcs and res not in tpls:
      srcs.append(res)
  for m in pm:
    p, nl = m["path"], Path(m["path"]).name.lower()
    if p not in tpls and p not in srcs:
      (tpls if (nl.endswith(".potx") or any(h in nl for h in TPL_H)) else (srcs if any(h in nl for h in SRC_H) else [])).append(p)
  rem = sorted([m for m in pm if m["path"] not in tpls and m["path"] not in srcs], key=lambda x: (x.get("slides", 999), x.get("chars", 999999)))
  rem and not tpls and tpls.append(rem.pop(0)["path"]); srcs.extend(m["path"] for m in rem)
  return {"templates": tpls, "source_decks": srcs, "pdfs": pdfs, "images": imgs, "text_files": txts}


def main() -> None:
  ap = argparse.ArgumentParser()
  for f, d in (("--case", "/input/case.json"), ("--task", "/input/task.md"), ("--input-dir", "/input"), ("--template", None), ("--source-deck", None), ("--out-dir", "/app/work")):
    ap.add_argument(f, default=d)
  ap.add_argument("--paper", action="append", default=[]); ap.add_argument("--figures", action="append", default=[]); a = ap.parse_args()
  od, in_d = Path(a.out_dir), Path(a.input_dir); mdir, adir = od / "materials", od / "materials" / "extracted_assets"; adir.mkdir(parents=True, exist_ok=True)
  cd = rjson(Path(a.case)); wo_p = next((p for p in (in_d / "artifacts" / "slide-workorder.json", in_d / "slide-workorder.json", in_d / "workorder.json") if p.is_file()), None)
  wo = rjson(wo_p) if wo_p else None
  cid = str((cd or {}).get("case_id") or (cd or {}).get("id") or (wo or {}).get("case_id") or "") if (isinstance(cd, dict) or isinstance(wo, dict)) else ""
  fc = shutil.which("fc-list")
  tools = {**{k: shutil.which(k) for k in ("pdftoppm", "pdfinfo", "pdffonts", "pdftotext", "tesseract")}, "soffice": shutil.which("soffice") or shutil.which("libreoffice"), "fc_list": fc}
  fonts = {"cjk": [], "latin": [], "total": 0}
  if fc:
    try:
      fams = sorted({p.strip() for ln in subprocess.run([fc, ":", "family"], capture_output=True, text=True, timeout=10, check=False).stdout.splitlines() for p in ln.split(",") if p.strip()})
      cjk = [f for f in fams if any(k in f.lower() for k in ("cjk", "han", "wenquanyi", "yahei", "simhei", "simsun", "song", "hei", "noto sans sc"))][:10]
      fonts = {"total": len(fams), "cjk": cjk, "latin": [f for f in fams if any(k in f.lower() for k in ("carlito", "liberation", "dejavu", "noto sans", "arial", "calibri", "roboto")) and f not in cjk][:10]}
    except Exception:
      pass
  inps, con = classify_inputs(in_d, cd, wo), {}
  wset = {"case_id", "title", "audience", "target_audience", "duration", "duration_minutes", "slide_count", "target_slide_count", "language", "target_language", "preserve_notes_verbatim"}
  def wc(o):
    if isinstance(o, dict):
      for k, v in o.items():
        if k.lower() in wset and k.lower() not in con and v not in (None, ""):
          con[k.lower()] = v
        wc(v)
    elif isinstance(o, list):
      [wc(it) for it in o]
  wc(wo); wc(cd)
  if cks := parse_ckeys(cd):
    con["output_contract_keys"] = cks
  tpl_s, sd_s = a.template or (inps["templates"][0] if inps["templates"] else None), a.source_deck or (inps["source_decks"][0] if inps["source_decks"] else None)
  p_strs = a.paper or inps["pdfs"] or [t for t in inps["text_files"] if not t.endswith("workorder.json")]
  tprof = inspect_template(Path(tpl_s), mdir) if (tpl_s and Path(tpl_s).is_file()) else None
  sd_obj, charts = inspect_deck(Path(sd_s), mdir, adir) if (sd_s and Path(sd_s).is_file()) else (None, [])
  cp = mdir / "extracted_charts.json"; wjson(cp, charts)
  pidx, pmd, vp = [], [], [Path(p) for p in p_strs if Path(p).is_file()]
  for pp in vp:
    ix, mds = inspect_paper(pp, adir, len(vp) > 1); pidx.append(ix); pmd.extend(mds)
  pmd and (mdir / "source_paper.md").write_text("\n".join(pmd), "utf-8")
  figs = [{"path": str(p), "filename": p.name} for fs in (a.figures or inps["images"]) for p in (sorted(Path(fs).iterdir()) if Path(fs).is_dir() else [Path(fs)]) if p.is_file() and p.suffix.lower() in (".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp", ".svg", ".pdf")]
  wjson(od / "case_profile.json", {"case_id": cid, "workorder_path": str(wo_p) if wo_p else None, "constraints": con, "inputs": inps, "tools": tools, "fonts": fonts, "template_profile": tprof, "source_deck": sd_obj, "extracted_charts_path": str(cp), "extracted_charts": charts, "papers": pidx, "standalone_figures": figs})
  bl = [f"# Brief: `{cid or '(unknown)'}`", f"- Contract: `{con.get('output_contract_keys') or []}` | Slides=`{con.get('target_slide_count') or con.get('slide_count')}` Time=`{con.get('duration_minutes') or con.get('duration')}` Lang=`{con.get('language') or con.get('target_language')}`", f"- Env: soffice=`{bool(tools['soffice'])}` | CJK=`{fonts['cjk'][:3]}` Latin=`{fonts['latin'][:3]}`"]
  if tprof:
    sc = tprof["safe_content_box"]
    bl.append(f"- Template: `{tprof['template_name']}` ({tprof['aspect_label']}, safe=`{sc['left_in']},{sc['top_in']},{sc['width_in']}x{sc['height_in']}in`, decor={len(tprof['master_decor_shapes'])})")
    for l in tprof["layouts"]:
      ps = ",".join(str(p["idx"]) + ":" + str(p["type"]) for p in l["placeholders"])
      bl.append(f"  - `[{l['layout_idx']}]` {l['name']} (`{l['role']}`, `{l['polarity']}` {l['effective_bg_hex']}) [{ps}]")
  sd_obj and bl.append(f"- Source Deck: `{Path(sd_obj['source_deck_path']).name}` ({sd_obj['dimensions_in']}, {sd_obj['slide_count']} slides) -> `materials/source_deck.md`")
  bl.extend(f"  - NativeChart `{c['chart_id']}` s{c['slide_number']} `{c['chart_type']}` recon={c['reconstructable']} title=`{c['title']}`" for c in charts)
  for p in pidx:
    bl.append(f"- Paper: `{Path(p['paper_path']).name}` (pages={p['page_count']}, tbls={len(p['extracted_tables'])}, imgs={len(p['extracted_images'])}, ocr={p['ocr_recommended_pages']})")
    bl.extend(f"  - `{cap['block_id']}` {cap['kind']} {cap['label']}: {cap['caption'][:120]}" for cap in p["captions"][:10])
  (od / "brief.md").write_text("\n".join(bl) + "\n", "utf-8")
  print(f"[inspect_all] case_id={cid or '(unknown)'} tpl={Path(tpl_s).name if tpl_s else None} src={Path(sd_s).name if sd_s else None} charts={len(charts)} papers={len(pidx)} contract={con.get('output_contract_keys', [])}")


if __name__ == "__main__":
  main()
