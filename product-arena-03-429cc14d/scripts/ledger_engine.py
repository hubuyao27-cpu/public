#!/usr/bin/env python3
"""Deep deterministic reference parser, explainable dedup graph, and clause-scoped claim-evidence ledger."""

import argparse
import json
import math
import re
import sys
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple


STOPWORDS = {
    "the", "a", "an", "and", "or", "of", "in", "on", "at", "to", "for", "with",
    "by", "from", "as", "is", "are", "was", "were", "be", "been", "that", "this",
    "these", "those", "it", "its", "we", "our", "their", "via", "using", "under",
    "over", "into", "during", "due", "more", "than", "also", "however", "recent",
    "studies", "study", "shown", "show", "demonstrated", "confirmed", "remains",
    "reported", "achieves", "achieved", "offer", "offers", "remain", "requires",
}

EMPIRICAL_TRIGGER_RE = re.compile(
    r"(\d+(?:\.\d+)?\s*(?:%|°C|MPa|kPa|K|nm|mA|V|h|min|mmol|g)|"
    r"\b(?:demonstrated|confirmed|increased|decreased|achieved|optimal|suppressed|enhanced|observed|reported)\b)",
    re.I,
)

MARKER_RE = re.compile(
    r"\[(\d+|@[A-Za-z0-9_:-]+)\]|\(([A-Z][A-Za-z]+(?:\s+et\s+al\.)?,\s*\d{4}[a-z]?)\)"
)

DOI_VALID_RE = re.compile(r"^10\.\d{4,9}/[-._;()/:A-Za-z0-9]+$")


def norm_text(s: str) -> str:
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", " ", (s or "").lower()).strip()


def norm_doi(doi: str) -> str:
    d = (doi or "").strip().lower()
    d = re.sub(r"^https?://(dx\.)?doi\.org/", "", d)
    return d.rstrip(".,;")


def tokenize(text: str) -> List[str]:
    toks = re.findall(r"[a-z0-9]{2,}|[\u4e00-\u9fff]{2,}", (text or "").lower())
    return [t for t in toks if t not in STOPWORDS]


def split_authors(raw: str) -> List[str]:
    if not raw:
        return []
    if " and " in raw:
        return [p.strip() for p in raw.split(" and ") if p.strip()]
    if ";" in raw:
        return [p.strip() for p in raw.split(";") if p.strip()]
    return [raw.strip()]


def first_author_surname(authors: List[str]) -> str:
    if not authors:
        return "unknown"
    a0 = authors[0].strip()
    if "," in a0:
        return norm_text(a0.split(",")[0])
    parts = a0.split()
    return norm_text(parts[0]) if parts else "unknown"


def parse_bibtex_fault_tolerant(text: str, source_file: str) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    entries: List[Dict[str, Any]] = []
    diagnostics: List[Dict[str, Any]] = []
    starts = [m.start() for m in re.finditer(r"@\w+\s*\{", text)]
    for idx, start in enumerate(starts):
        line_no = text[:start].count("\n") + 1
        end_limit = starts[idx + 1] if idx + 1 < len(starts) else len(text)
        block = text[start:end_limit].strip()
        depth = 0
        closed_at = -1
        for i, ch in enumerate(block):
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    closed_at = i
                    break
        if closed_at == -1:
            key_m = re.match(r"@\w+\s*\{\s*([^,\s]+)", block)
            bad_key = key_m.group(1) if key_m else f"block_{idx}"
            diagnostics.append({
                "severity": "PARSE_CORRUPT",
                "file": source_file,
                "line": line_no,
                "key": bad_key,
                "message": f"Unclosed BibTeX brace in '{bad_key}' at {source_file}:{line_no}; entry isolated and skipped.",
            })
            continue

        clean_block = block[: closed_at + 1]
        head_m = re.match(r"@(\w+)\s*\{\s*([^,]+)\s*,", clean_block)
        if not head_m:
            continue
        entry_type = head_m.group(1).lower()
        cite_key = head_m.group(2).strip()
        body = clean_block[head_m.end() : -1]
        fields: Dict[str, str] = {}
        pos = 0
        while pos < len(body):
            fm = re.search(r"([A-Za-z_][A-Za-z0-9_-]*)\s*=\s*", body[pos:])
            if not fm:
                break
            fkey = fm.group(1).lower()
            vstart = pos + fm.end()
            if vstart >= len(body):
                break
            ch = body[vstart]
            if ch == "{":
                d = 0
                vend = vstart
                while vend < len(body):
                    if body[vend] == "{":
                        d += 1
                    elif body[vend] == "}":
                        d -= 1
                        if d == 0:
                            break
                    vend += 1
                val = body[vstart + 1 : vend]
                pos = vend + 1
            elif ch == '"':
                vend = body.find('"', vstart + 1)
                if vend == -1:
                    vend = len(body)
                val = body[vstart + 1 : vend]
                pos = vend + 1
            else:
                cm = re.search(r"[,}\n]", body[vstart:])
                vend = vstart + cm.start() if cm else len(body)
                val = body[vstart:vend]
                pos = vend + 1
            fields[fkey] = re.sub(r"\s+", " ", val).strip()

        entries.append({
            "source_file": source_file,
            "source_line": line_no,
            "source_format": "bibtex",
            "raw_key": cite_key,
            "entry_type": entry_type,
            "authors": split_authors(fields.get("author", "")),
            "title": fields.get("title", ""),
            "journal": fields.get("journal", fields.get("booktitle", "")),
            "year": fields.get("year", ""),
            "volume": fields.get("volume", ""),
            "number": fields.get("number", ""),
            "pages": fields.get("pages", ""),
            "doi": norm_doi(fields.get("doi", "")),
            "abstract": fields.get("abstract", ""),
        })
    return entries, diagnostics


def parse_ris(text: str, source_file: str) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    entries: List[Dict[str, Any]] = []
    current: Dict[str, Any] = {}
    for line_no, line in enumerate(text.splitlines(), start=1):
        m = re.match(r"^([A-Z0-9]{2})\s{1,2}-\s?(.*)$", line.strip())
        if not m:
            continue
        tag, val = m.group(1), m.group(2).strip()
        if tag == "TY":
            current = {"authors": [], "source_file": source_file, "source_line": line_no, "source_format": "ris"}
        elif tag == "ER":
            if current:
                for k in ("title", "journal", "year", "volume", "number", "pages", "doi", "abstract"):
                    current.setdefault(k, "")
                current["raw_key"] = f"ris_{len(entries)+1}"
                entries.append(current)
                current = {}
        elif current:
            if tag in ("AU", "A1"):
                current["authors"].append(val)
            elif tag in ("TI", "T1"):
                current["title"] = val
            elif tag in ("JO", "JF", "T2"):
                current["journal"] = val
            elif tag in ("PY", "Y1"):
                ym = re.search(r"\d{4}", val)
                current["year"] = ym.group(0) if ym else val
            elif tag == "VL":
                current["volume"] = val
            elif tag == "IS":
                current["number"] = val
            elif tag == "SP":
                current["pages"] = val
            elif tag == "DO":
                current["doi"] = norm_doi(val)
            elif tag == "AB":
                current["abstract"] = val
    return entries, []


def parse_plain_refs(text: str, source_file: str) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    entries: List[Dict[str, Any]] = []
    for line_no, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.strip()
        m = re.match(r"^\[(\d+)\]\s*(.+)$", line)
        if not m:
            continue
        idx, body = m.group(1), m.group(2)
        doi_m = re.search(r"DOI:\s*([^\s]+)", body, re.I)
        year_m = re.search(r"\b(19|20)\d{2}\b", body)
        parts = [p.strip() for p in re.split(r"\.\s+|\[J\]\.\s*", body) if p.strip()]
        authors = [a.strip() for a in parts[0].split(",") if a.strip()] if parts else []
        title = parts[1] if len(parts) > 1 else body
        journal = parts[2].split(",")[0].strip() if len(parts) > 2 else ""
        entries.append({
            "source_file": source_file,
            "source_line": line_no,
            "source_format": "plain_text",
            "raw_key": f"ref_{idx}",
            "authors": authors,
            "title": title,
            "journal": journal,
            "year": year_m.group(0) if year_m else "",
            "volume": "",
            "number": "",
            "pages": "",
            "doi": norm_doi(doi_m.group(1)) if doi_m else "",
            "abstract": "",
        })
    return entries, []


def is_preprint(entry: Dict[str, Any]) -> bool:
    j = (entry.get("journal") or "").lower()
    d = (entry.get("doi") or "").lower()
    return any(x in j or x in d for x in ("arxiv", "chemrxiv", "biorxiv", "preprint"))


def deduplicate_with_explainability(
    entries: List[Dict[str, Any]],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
    canonical: List[Dict[str, Any]] = []
    decisions: List[Dict[str, Any]] = []
    near_misses: List[Dict[str, Any]] = []

    for e in entries:
        e_doi = norm_doi(e.get("doi", ""))
        e_title = norm_text(e.get("title", ""))
        e_auth = first_author_surname(e.get("authors", []))
        e_year = e.get("year", "")
        e_toks = set(tokenize(e.get("title", "")))

        matched_idx = -1
        reason = ""
        confidence = 0.0

        for idx, c in enumerate(canonical):
            c_doi = norm_doi(c.get("doi", ""))
            c_title = norm_text(c.get("title", ""))
            c_auth = first_author_surname(c.get("authors", []))
            c_year = c.get("year", "")
            c_toks = set(tokenize(c.get("title", "")))

            if e_doi and c_doi and e_doi == c_doi:
                matched_idx = idx
                reason = f"Exact normalized DOI match ({e_doi})"
                confidence = 1.0
                break

            if e_title and c_title and e_title == c_title and e_auth == c_auth and e_year == c_year:
                matched_idx = idx
                reason = "Exact normalized title + first author surname + year match (preprint/journal or multi-export)"
                confidence = 0.96
                break

            if e_auth == c_auth and e_year and e_year == c_year:
                jacc = len(e_toks & c_toks) / max(1, len(e_toks | c_toks))
                if jacc < 0.5:
                    near_misses.append({
                        "action": "kept_separate",
                        "entry_a": c["raw_key"],
                        "entry_b": e["raw_key"],
                        "basis": f"Same first author ({e_auth}) & year ({e_year}), but low title Jaccard ({jacc:.2f}) and distinct DOIs.",
                    })

        if matched_idx == -1:
            c_copy = dict(e)
            c_copy["aliases"] = [e["raw_key"]]
            canonical.append(c_copy)
        else:
            existing = canonical[matched_idx]
            existing["aliases"].append(e["raw_key"])
            if is_preprint(existing) and not is_preprint(e):
                merged_key = existing["raw_key"]
                merged = dict(e)
                merged["aliases"] = existing["aliases"]
                if not merged.get("abstract") and existing.get("abstract"):
                    merged["abstract"] = existing["abstract"]
                canonical[matched_idx] = merged
                kept_key = merged["raw_key"]
            else:
                kept_key = existing["raw_key"]
                merged_key = e["raw_key"]
                for k in ("journal", "volume", "number", "pages", "doi", "abstract", "year"):
                    if not existing.get(k) and e.get(k):
                        existing[k] = e[k]
            decisions.append({
                "action": "merged",
                "kept_key": kept_key,
                "merged_key": merged_key,
                "confidence": confidence,
                "basis": reason,
            })

    return canonical, decisions, near_misses


def build_idf(canonical: List[Dict[str, Any]]) -> Dict[str, float]:
    df: Counter = Counter()
    n = max(1, len(canonical))
    for c in canonical:
        toks = set(tokenize(c.get("title", "") + " " + c.get("abstract", "")))
        for t in toks:
            df[t] += 1
    return {t: math.log((n + 1) / (cnt + 1)) + 1.0 for t, cnt in df.items()}


def weighted_overlap(sent_toks: Set[str], cand_toks: Set[str], idf: Dict[str, float]) -> Tuple[float, List[str]]:
    shared = sorted(sent_toks & cand_toks)
    score = sum(idf.get(t, 1.0) for t in shared)
    return score, shared


def format_gbt(entry: Dict[str, Any], num: int) -> str:
    authors = entry.get("authors", [])
    auth_str = ", ".join(authors[:3]) + (", et al" if len(authors) > 3 else "")
    if not auth_str:
        auth_str = "[Author Unknown]"
    title = entry.get("title") or "[Title Unknown]"
    journal = entry.get("journal") or "[Journal Unknown]"
    year = entry.get("year") or "[Year Unknown]"
    vol = entry.get("volume", "")
    issue = entry.get("number", "")
    pages = entry.get("pages", "")
    doi = entry.get("doi", "")
    vp = f"{vol}({issue})" if vol and issue else vol
    tail = year
    if vp:
        tail += f", {vp}"
    if pages:
        tail += f": {pages}"
    doi_part = f" DOI: {doi}." if doi else ""
    return f"[{num}] {auth_str}. {title}[J]. {journal}, {tail}.{doi_part}"


def format_apa(entry: Dict[str, Any], suffix: str = "") -> str:
    authors = entry.get("authors", [])
    auth_str = ", & ".join(authors[:2]) if len(authors) <= 2 else ", ".join(authors[:3])
    if not auth_str:
        auth_str = "[Author Unknown]"
    year = (entry.get("year") or "n.d.") + suffix
    title = entry.get("title") or "[Title Unknown]"
    journal = entry.get("journal") or "[Journal Unknown]"
    vol = entry.get("volume", "")
    pages = entry.get("pages", "")
    doi = f" https://doi.org/{entry['doi']}" if entry.get("doi") else ""
    vp = f", {vol}" if vol else ""
    pp = f", {pages}" if pages else ""
    return f"{auth_str} ({year}). {title}. *{journal}*{vp}{pp}.{doi}"


def apa_intext(entry: Dict[str, Any], suffix: str = "") -> str:
    authors = entry.get("authors", [])
    if not authors:
        lead = "Unknown"
    elif len(authors) == 1:
        lead = authors[0].split(",")[0].strip()
    elif len(authors) == 2:
        lead = f"{authors[0].split(',')[0].strip()} & {authors[1].split(',')[0].strip()}"
    else:
        lead = f"{authors[0].split(',')[0].strip()} et al."
    year = (entry.get("year") or "n.d.") + suffix
    return f"({lead}, {year})"


def run_audit(case_dir: Path, work_dir: Path, output_dir: Path) -> Dict[str, Any]:
    work_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)

    case_json = json.loads((case_dir / "case.json").read_text(encoding="utf-8"))
    case_id = case_json.get("case_id", case_dir.name)
    target_style = case_json.get("target_style", "GB/T 7714-2015")
    ms_path = case_dir / case_json.get("manuscript_path", "manuscript.md")
    manuscript = ms_path.read_text(encoding="utf-8") if ms_path.exists() else ""

    raw_entries: List[Dict[str, Any]] = []
    diagnostics: List[Dict[str, Any]] = []
    for rel in case_json.get("library_paths", []):
        p = case_dir / rel
        if not p.exists():
            diagnostics.append({"severity": "MISSING_FILE", "file": rel, "message": f"Library file not found: {rel}"})
            continue
        txt = p.read_text(encoding="utf-8", errors="replace")
        suf = p.suffix.lower()
        if suf == ".bib":
            e, d = parse_bibtex_fault_tolerant(txt, rel)
        elif suf == ".ris":
            e, d = parse_ris(txt, rel)
        else:
            e, d = parse_plain_refs(txt, rel)
        raw_entries.extend(e)
        diagnostics.extend(d)

    canonical, dedup_decisions, near_misses = deduplicate_with_explainability(raw_entries)
    idf = build_idf(canonical)

    ms_body = re.split(r"\n##\s+References\b", manuscript, flags=re.I)[0].rstrip()
    old_ref_map: Dict[str, str] = {}
    ref_sec_m = re.search(r"\n##\s+References\b(.+)$", manuscript, flags=re.I | re.S)
    if ref_sec_m:
        for rm in re.finditer(r"^\[(\d+)\]\s*(.+)$", ref_sec_m.group(1), flags=re.M):
            old_ref_map[rm.group(1)] = rm.group(2).strip()

    ay_counts: Dict[Tuple[str, str], List[int]] = {}
    for idx, c in enumerate(canonical):
        k = (first_author_surname(c.get("authors", [])), c.get("year", ""))
        ay_counts.setdefault(k, []).append(idx)
    apa_suffixes: Dict[int, str] = {}
    for k, idxs in ay_counts.items():
        if len(idxs) > 1:
            for pos, idx in enumerate(idxs):
                apa_suffixes[idx] = chr(ord("a") + pos)

    def resolve_token(tok: str) -> Optional[int]:
        if tok.startswith("@"):
            k = tok[1:]
            for idx, c in enumerate(canonical):
                if k == c["raw_key"] or k in c.get("aliases", []):
                    return idx
        elif tok.isdigit():
            old_txt = old_ref_map.get(tok, "")
            if old_txt:
                old_toks = set(tokenize(old_txt))
                best_i, best_ov = -1, 0
                for idx, c in enumerate(canonical):
                    ov = len(old_toks & set(tokenize(c.get("title", ""))))
                    if ov > best_ov:
                        best_ov = ov
                        best_i = idx
                if best_ov >= 2:
                    return best_i
            for idx, c in enumerate(canonical):
                if f"ref_{tok}" in c.get("aliases", []) or c["raw_key"] == f"ref_{tok}":
                    return idx
            num = int(tok)
            if 1 <= num <= len(canonical):
                return num - 1
        return None

    uncertainties: List[str] = [d["message"] for d in diagnostics]
    change_log: List[str] = []
    claim_checks: List[Dict[str, Any]] = []
    citation_order: List[int] = []

    def fmt_marker(idx: int) -> str:
        if idx not in citation_order:
            citation_order.append(idx)
        if "APA" in target_style.upper():
            return apa_intext(canonical[idx], apa_suffixes.get(idx, ""))
        return f"[{citation_order.index(idx) + 1}]"

    lines_out: List[str] = []
    for line in ms_body.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            lines_out.append(line)
            continue
        sentences = re.split(r"(?<=[.!?])\s+", line)
        new_sents: List[str] = []
        for sent in sentences:
            if not sent.strip():
                continue
            matches = list(MARKER_RE.finditer(sent))
            if matches:
                out_parts: List[str] = []
                prev_end = 0
                for m in matches:
                    clause_text = sent[prev_end : m.start()]
                    clause_toks = set(tokenize(clause_text))
                    m_br, m_ay = m.group(1), m.group(2)
                    resolved_idx: Optional[int] = None
                    if m_br:
                        resolved_idx = resolve_token(m_br)
                        if resolved_idx is None:
                            uncertainties.append(f"DANGLING_KEY: Unresolved citation [{m_br}] in clause: '{clause_text.strip()[:80]}'")
                            claim_checks.append({
                                "clause": clause_text.strip(),
                                "cited_key": f"[{m_br}]",
                                "verdict": "DANGLING_KEY",
                                "aligned": False,
                                "overlap_terms": [],
                            })
                    elif m_ay:
                        ym = re.search(r"(\d{4})", m_ay)
                        auth = norm_text(m_ay.split(",")[0].replace("et al.", ""))
                        yr = ym.group(1) if ym else ""
                        best_i, best_sc = None, -1.0
                        for idx, c in enumerate(canonical):
                            if first_author_surname(c.get("authors", [])) == auth and c.get("year", "") == yr:
                                sc, _ = weighted_overlap(clause_toks, set(tokenize(c.get("title", "") + " " + c.get("abstract", ""))), idf)
                                if sc > best_sc:
                                    best_sc = sc
                                    best_i = idx
                        if best_i is not None:
                            resolved_idx = best_i
                        else:
                            uncertainties.append(f"DANGLING_KEY: Unresolved author-year ({m_ay}).")

                    out_parts.append(clause_text)
                    if resolved_idx is not None:
                        c = canonical[resolved_idx]
                        cand_toks = set(tokenize(c.get("title", "") + " " + c.get("abstract", "")))
                        sc, sh = weighted_overlap(clause_toks, cand_toks, idf)
                        verdict = "SUPPORTED" if len(sh) >= 2 else "MISMATCH"
                        claim_checks.append({
                            "clause": clause_text.strip(),
                            "cited_key": c["raw_key"],
                            "verdict": verdict,
                            "aligned": verdict == "SUPPORTED",
                            "weighted_score": round(sc, 2),
                            "overlap_terms": sh[:8],
                        })
                        if verdict == "MISMATCH":
                            uncertainties.append(
                                f"CLAIM_MISMATCH: '{c['raw_key']}' ('{c.get('title','')}') does not support clause '{clause_text.strip()[:70]}...'."
                            )
                        out_parts.append(fmt_marker(resolved_idx))
                    else:
                        out_parts.append(m.group(0))
                    prev_end = m.end()
                out_parts.append(sent[prev_end:])
                new_sents.append("".join(out_parts))
            else:
                if EMPIRICAL_TRIGGER_RE.search(sent):
                    sent_toks = set(tokenize(sent))
                    best_i, best_sc, best_sh = -1, 0.0, []
                    for idx, c in enumerate(canonical):
                        cand_toks = set(tokenize(c.get("title", "") + " " + c.get("abstract", "")))
                        sc, sh = weighted_overlap(sent_toks, cand_toks, idf)
                        if sc > best_sc and len(sh) >= 3:
                            best_sc = sc
                            best_i = idx
                            best_sh = sh
                    if best_i != -1:
                        c = canonical[best_i]
                        claim_checks.append({
                            "clause": sent,
                            "cited_key": c["raw_key"],
                            "verdict": "SUPPORTED",
                            "aligned": True,
                            "weighted_score": round(best_sc, 2),
                            "overlap_terms": best_sh[:8],
                        })
                        change_log.append(f"Anchored '{c['raw_key']}' (score={best_sc:.2f}, terms={best_sh[:4]}) to: '{sent[:70]}...'")
                        clean_s = sent.rstrip()
                        punct = clean_s[-1] if clean_s and clean_s[-1] in ".!?" else ""
                        if punct:
                            clean_s = clean_s[:-1].rstrip()
                        new_sents.append(f"{clean_s} {fmt_marker(best_i)}{punct}")
                        continue
                new_sents.append(sent)
        lines_out.append(" ".join(new_sents))

    for idx in citation_order:
        c = canonical[idx]
        missing = [f for f in ("year", "journal", "doi") if not c.get(f)]
        if missing:
            uncertainties.append(f"MISSING_METADATA: '{c['raw_key']}' lacks {', '.join(missing)}.")
        elif c.get("doi") and not DOI_VALID_RE.match(c["doi"]):
            uncertainties.append(f"INVALID_DOI_FORMAT: '{c['raw_key']}' has malformed DOI '{c['doi']}'.")

    bib_lines: List[str] = []
    if "APA" in target_style.upper():
        for idx in citation_order:
            bib_lines.append(format_apa(canonical[idx], apa_suffixes.get(idx, "")))
    else:
        for pos, idx in enumerate(citation_order, start=1):
            bib_lines.append(format_gbt(canonical[idx], pos))

    edited_manuscript = "\n".join(lines_out).rstrip() + "\n\n## References\n\n" + "\n".join(bib_lines) + "\n"
    status = "partial" if uncertainties else "success"

    result = {
        "case_id": case_id,
        "status": status,
        "target_style": target_style,
        "edited_manuscript": edited_manuscript,
        "formatted_bibliography": bib_lines,
        "citation_map": [
            {
                "number": pos,
                "key": canonical[idx]["raw_key"],
                "aliases": canonical[idx].get("aliases", []),
                "title": canonical[idx].get("title", ""),
                "doi": canonical[idx].get("doi", ""),
            }
            for pos, idx in enumerate(citation_order, start=1)
        ],
        "dedup_decisions": dedup_decisions,
        "claim_evidence_checks": claim_checks,
        "change_log": change_log,
        "uncertainties_and_manual_review": uncertainties,
    }

    ledger = {
        "case_id": case_id,
        "parse_diagnostics": diagnostics,
        "dedup_decisions": dedup_decisions,
        "near_miss_kept_separate": near_misses,
        "claim_evidence_checks": claim_checks,
        "uncertainties_and_manual_review": uncertainties,
    }

    (output_dir / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    (output_dir / "manuscript_edited.md").write_text(edited_manuscript, encoding="utf-8")
    (output_dir / "bibliography.md").write_text("\n".join(bib_lines) + "\n", encoding="utf-8")
    (output_dir / "audit_ledger.json").write_text(json.dumps(ledger, ensure_ascii=False, indent=2), encoding="utf-8")
    return result


def self_test() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        cdir = Path(tmp) / "input"
        wdir = Path(tmp) / "work"
        odir = Path(tmp) / "output"
        cdir.mkdir()
        (cdir / "case.json").write_text(json.dumps({
            "case_id": "fused_smoke",
            "target_style": "APA 7th",
            "manuscript_path": "ms.md",
            "library_paths": ["lib.bib"],
        }), encoding="utf-8")
        (cdir / "ms.md").write_text(
            "Solid-state batteries need polymer electrolytes [@w1], whereas perovskite membranes achieve 98% CO2-to-ethylene [@w1].\n",
            encoding="utf-8",
        )
        (cdir / "lib.bib").write_text(
            '@misc{w1_pre, author={Wang, T}, title={Solid-state batteries polymer electrolytes}, journal={ChemRxiv}, year={2023}}\n'
            '@article{w1, author={Wang, T}, title={Solid-state batteries polymer electrolytes}, journal={AEM}, year={2023}, doi={10.1002/aenm.1}}\n',
            encoding="utf-8",
        )
        res = run_audit(cdir, wdir, odir)
        assert res["status"] == "partial"
        assert res["dedup_decisions"][0]["kept_key"] == "w1"
        assert res["dedup_decisions"][0]["merged_key"] == "w1_pre"
        verdicts = [c["verdict"] for c in res["claim_evidence_checks"]]
        assert verdicts == ["SUPPORTED", "MISMATCH"], f"Expected ['SUPPORTED', 'MISMATCH'], got {verdicts}"
        assert (odir / "audit_ledger.json").exists()
    print("ledger_engine.py self-test PASSED")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Deep deterministic citation ledger & auditor CLI.")
    parser.add_argument("--self-test", action="store_true", help="Run built-in unit tests and exit.")
    sub = parser.add_subparsers(dest="cmd")
    ap = sub.add_parser("audit", help="Audit manuscript & library and emit result.json + audit_ledger.json.")
    ap.add_argument("--case-dir", required=True, help="Input directory containing case.json")
    ap.add_argument("--work-dir", default="/app/work", help="Working directory")
    ap.add_argument("--output-dir", required=True, help="Output directory")

    args = parser.parse_args()
    if args.self_test:
        return self_test()
    if args.cmd == "audit":
        run_audit(Path(args.case_dir), Path(args.work_dir), Path(args.output_dir))
        return 0
    parser.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
