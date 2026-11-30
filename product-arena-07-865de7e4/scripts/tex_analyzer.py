#!/usr/bin/env python3
"""Deep structural LaTeX AST, tabular, math, bib, float, and package conflict analyzer."""

from __future__ import annotations

import hashlib
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any


CJK_RE = re.compile(r"[\u4e00-\u9fff]")
DOC_CLASS_RE = re.compile(r"\\documentclass(?:\[[^\]]*\])?\{([^}]+)\}")
USEPKG_RE = re.compile(r"\\usepackage(?:\[([^\]]*)\])?\{([^}]+)\}")
ENV_TOKEN_RE = re.compile(r"\\(begin|end)\{([A-Za-z0-9_*]+)\}")
INPUT_RE = re.compile(r"\\(?:input|include)\{([^}]+)\}")
CITE_RE = re.compile(r"\\(?:cite|citep|citet|parencite|textcite|autocite|nocite)\*?(?:\[[^\]]*\])*\{([^}]+)\}")
LABEL_RE = re.compile(r"\\label\{([^}]+)\}")
REF_RE = re.compile(r"\\(?:ref|eqref|autoref|cref|Cref|pageref)\{([^}]+)\}")
CAPTION_RE = re.compile(r"\\caption(?:\[[^\]]*\])?\{")
TABULAR_START_RE = re.compile(r"\\begin\{(tabular|tabularx|longtable|array)\}(?:\[[^\]]*\])?(?:\{[^}]*\})?\{([^}]*)\}")
MULTICOL_RE = re.compile(r"\\multicolumn\{(\d+)\}")
BIB_ENTRY_RE = re.compile(r"@([A-Za-z]+)\s*\{\s*([^,\s]+)\s*,", re.MULTILINE)


def strip_comment(line: str) -> str:
    """Remove unescaped % comments from a single TeX line."""
    out: list[str] = []
    escaped = False
    for ch in line:
        if escaped:
            out.append(ch)
            escaped = False
        elif ch == "\\":
            out.append(ch)
            escaped = True
        elif ch == "%":
            break
        else:
            out.append(ch)
    return "".join(out)


def count_tabular_cols(spec: str) -> int:
    """Count logical columns in a LaTeX tabular column specification."""
    # Remove >{...}, <{...}, @{...}, !{...}, p{...}, m{...}, b{...} braced arguments cleanly
    cleaned = re.sub(r"[><@!pmb]\{[^{}]*\}", lambda m: "P" if m.group(0)[0] in "pmb" else "", spec)
    cleaned = re.sub(r"\*\{(\d+)\}\{([^{}]*)\}", lambda m: m.group(2) * int(m.group(1)), cleaned)
    return sum(1 for ch in cleaned if ch in "lcrXSP")


def split_unescaped_amp(row: str) -> int:
    """Count unescaped & separators in a tabular row."""
    count = 0
    escaped = False
    for ch in row:
        if escaped:
            escaped = False
        elif ch == "\\":
            escaped = True
        elif ch == "&":
            count += 1
    return count


def audit_tabulars(rel: str, lines: list[str]) -> list[dict[str, Any]]:
    """Audit tabular environments for column arity mismatches and resizebox masking."""
    issues: list[dict[str, Any]] = []
    in_tab = False
    expected_cols = 0
    tab_start = 0
    row_buf: list[str] = []
    row_start = 0

    for idx, raw in enumerate(lines, start=1):
        clean = strip_comment(raw)
        if "\\resizebox" in clean and "tabular" in clean:
            issues.append({
                "severity": "warning",
                "category": "tabular",
                "code": "RESIZEBOX_TABLE",
                "file": rel,
                "line": idx,
                "message": "Table wrapped in \\resizebox; prefer tabularx/booktabs/p{width} instead of scaling font size.",
            })
        if not in_tab:
            m = TABULAR_START_RE.search(clean)
            if m:
                spec = m.group(2)
                expected_cols = count_tabular_cols(spec)
                if expected_cols > 0:
                    in_tab = True
                    tab_start = idx
                    row_buf = [clean[m.end():]]
                    row_start = idx
        else:
            if re.search(r"\\end\{(?:tabular|tabularx|longtable|array)\}", clean):
                in_tab = False
                row_buf = []
                continue
            row_buf.append(clean)
            joined = " ".join(row_buf)
            if "\\\\" in joined:
                segments = joined.split("\\\\")
                for seg in segments[:-1]:
                    s = seg.strip()
                    if not s or s in ("\\hline", "\\toprule", "\\midrule", "\\bottomrule"):
                        continue
                    s_no_rules = re.sub(r"\\(?:hline|toprule|midrule|bottomrule|cline\{[^}]+\})", "", s).strip()
                    if not s_no_rules:
                        continue
                    amps = split_unescaped_amp(s_no_rules)
                    extra_span = sum(max(0, int(mc) - 1) for mc in MULTICOL_RE.findall(s_no_rules))
                    actual_cols = amps + 1 + extra_span
                    if actual_cols != expected_cols:
                        issues.append({
                            "severity": "error",
                            "category": "tabular",
                            "code": "TABULAR_COL_MISMATCH",
                            "file": rel,
                            "line": row_start,
                            "message": f"Tabular started at line {tab_start} expects {expected_cols} columns, but row has {actual_cols}.",
                        })
                row_buf = [segments[-1]]
                row_start = idx
    return issues


def audit_floats(rel: str, lines: list[str]) -> list[dict[str, Any]]:
    """Detect \\label placed before \\caption inside table/figure floats."""
    issues: list[dict[str, Any]] = []
    float_env: str | None = None
    saw_caption = False
    first_label_line: int | None = None

    for idx, raw in enumerate(lines, start=1):
        clean = strip_comment(raw)
        if float_env is None:
            m = re.search(r"\\begin\{(table|figure)\*?\}", clean)
            if m:
                float_env = m.group(1)
                saw_caption = False
                first_label_line = None
        else:
            if CAPTION_RE.search(clean):
                saw_caption = True
                if first_label_line is not None:
                    issues.append({
                        "severity": "error",
                        "category": "float",
                        "code": "LABEL_BEFORE_CAPTION",
                        "file": rel,
                        "line": first_label_line,
                        "message": f"\\label appears before \\caption in {float_env} (caption at line {idx}); numbering will be wrong.",
                    })
                    first_label_line = None
            if LABEL_RE.search(clean) and not saw_caption and first_label_line is None:
                first_label_line = idx
            if re.search(rf"\\end\{{{float_env}\*?\}}", clean):
                float_env = None
    return issues


def audit_bib_files(work_dir: Path, bib_files: list[Path]) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    """Parse .bib files for keys, duplicates, and missing required fields."""
    entries: dict[str, dict[str, Any]] = {}
    issues: list[dict[str, Any]] = []
    for bf in bib_files:
        rel = str(bf.relative_to(work_dir)).replace("\\", "/")
        txt = bf.read_text(encoding="utf-8", errors="replace")
        matches = list(BIB_ENTRY_RE.finditer(txt))
        for i, m in enumerate(matches):
            etype = m.group(1).lower()
            key = m.group(2).strip()
            start = m.end()
            end = matches[i + 1].start() if i + 1 < len(matches) else len(txt)
            body = txt[start:end]
            line_no = txt[: m.start()].count("\n") + 1
            if key in entries:
                issues.append({
                    "severity": "error",
                    "category": "bib",
                    "code": "DUP_BIB_KEY",
                    "file": rel,
                    "line": line_no,
                    "message": f"Duplicate BibTeX key '{key}'.",
                })
            has_title = bool(re.search(r"\btitle\s*=", body, re.IGNORECASE))
            has_year = bool(re.search(r"\byear\s*=", body, re.IGNORECASE))
            has_author = bool(re.search(r"\b(?:author|editor)\s*=", body, re.IGNORECASE))
            missing = [f for f, ok in (("title", has_title), ("year", has_year), ("author/editor", has_author)) if not ok]
            if missing and etype not in ("misc", "online"):
                issues.append({
                    "severity": "warning",
                    "category": "bib",
                    "code": "BIB_MISSING_FIELDS",
                    "file": rel,
                    "line": line_no,
                    "message": f"Bib entry '{key}' (@{etype}) missing fields: {', '.join(missing)}.",
                })
            entries[key] = {"type": etype, "file": rel, "line": line_no}
    return entries, issues


def collect_toolchain_manifest() -> dict[str, Any]:
    """Probe installed TeX/Bib/PDF binaries and versions for reproducibility."""
    tools = ("xelatex", "pdflatex", "lualatex", "latexmk", "bibtex", "biber", "pdftoppm", "gs")
    manifest: dict[str, Any] = {}
    for t in tools:
        path = shutil.which(t)
        if not path:
            manifest[t] = None
            continue
        ver = "installed"
        try:
            proc = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=5)
            first_line = (proc.stdout or proc.stderr or "").splitlines()
            if first_line:
                ver = first_line[0].strip()
        except Exception:
            pass
        manifest[t] = {"path": path, "version": ver}
    return manifest


def analyze_workspace(work_dir: Path, main_tex: str | None = None) -> dict[str, Any]:
    """Run full structural, tabular, math, float, bib, and package conflict audit."""
    tex_files = sorted(work_dir.rglob("*.tex"))
    bib_files = sorted(work_dir.rglob("*.bib"))
    issues: list[dict[str, Any]] = []

    if not tex_files:
        return {
            "status": "no_tex_found",
            "work_dir": str(work_dir),
            "tex_files": [],
            "bib_files": [str(b.relative_to(work_dir)).replace("\\", "/") for b in bib_files],
            "issues": [{"severity": "error", "category": "structure", "code": "NO_TEX", "message": "No .tex files found."}],
            "toolchain": collect_toolchain_manifest(),
        }

    labels: dict[str, tuple[str, int]] = {}
    refs: list[tuple[str, str, int]] = []
    cites: list[tuple[str, str, int]] = []
    packages: list[str] = []
    doc_classes: list[str] = []
    file_hashes: dict[str, str] = {}
    all_texts: list[str] = []

    for tf in tex_files:
        rel = str(tf.relative_to(work_dir)).replace("\\", "/")
        raw_bytes = tf.read_bytes()
        file_hashes[rel] = hashlib.sha256(raw_bytes).hexdigest()[:16]
        raw = raw_bytes.decode("utf-8", errors="replace")
        all_texts.append(raw)
        lines = raw.splitlines()

        if raw.startswith("\ufeff"):
            issues.append({"severity": "warning", "category": "encoding", "code": "UTF8_BOM", "file": rel, "line": 1, "message": "UTF-8 BOM present; strip before compilation."})

        env_stack: list[tuple[str, int]] = []
        for idx, line in enumerate(lines, start=1):
            clean = strip_comment(line)
            for dc in DOC_CLASS_RE.findall(clean):
                doc_classes.append(dc.strip())
            for _, pkg_grp in USEPKG_RE.findall(clean):
                for p in pkg_grp.split(","):
                    if p.strip():
                        packages.append(p.strip())
            for kind, name in ENV_TOKEN_RE.findall(clean):
                if kind == "begin":
                    env_stack.append((name, idx))
                else:
                    if not env_stack:
                        issues.append({"severity": "error", "category": "structure", "code": "UNMATCHED_END", "file": rel, "line": idx, "message": f"Unexpected \\end{{{name}}}."})
                    elif env_stack[-1][0] != name:
                        top_n, top_l = env_stack[-1]
                        issues.append({"severity": "error", "category": "structure", "code": "ENV_MISMATCH", "file": rel, "line": idx, "message": f"\\end{{{name}}} mismatches \\begin{{{top_n}}} at line {top_l}."})
                        env_stack.pop()
                    else:
                        env_stack.pop()
            for inc in INPUT_RE.findall(clean):
                inc_path = tf.parent / (inc if inc.endswith(".tex") else f"{inc}.tex")
                if not inc_path.exists():
                    issues.append({"severity": "error", "category": "structure", "code": "MISSING_INCLUDE", "file": rel, "line": idx, "message": f"Missing included file: {inc}"})
            for lbl in LABEL_RE.findall(clean):
                k = lbl.strip()
                if k in labels:
                    issues.append({"severity": "warning", "category": "xref", "code": "DUP_LABEL", "file": rel, "line": idx, "message": f"Duplicate \\label{{{k}}} (first at {labels[k][0]}:{labels[k][1]})."})
                else:
                    labels[k] = (rel, idx)
            for rf in REF_RE.findall(clean):
                refs.append((rf.strip(), rel, idx))
            for ct_grp in CITE_RE.findall(clean):
                for ct in ct_grp.split(","):
                    if ct.strip():
                        cites.append((ct.strip(), rel, idx))

        for name, ln in env_stack:
            issues.append({"severity": "error", "category": "structure", "code": "UNCLOSED_ENV", "file": rel, "line": ln, "message": f"Unclosed \\begin{{{name}}}."})

        issues.extend(audit_tabulars(rel, lines))
        issues.extend(audit_floats(rel, lines))

    bib_entries, bib_issues = audit_bib_files(work_dir, bib_files)
    issues.extend(bib_issues)

    for rf, rel, ln in refs:
        if rf not in labels:
            issues.append({"severity": "warning", "category": "xref", "code": "UNDEFINED_REF", "file": rel, "line": ln, "message": f"Undefined reference \\ref{{{rf}}}."})

    cited_keys: set[str] = set()
    for ct, rel, ln in cites:
        cited_keys.add(ct)
        if ct not in bib_entries:
            issues.append({"severity": "error", "category": "bib", "code": "UNDEFINED_CITE", "file": rel, "line": ln, "message": f"Undefined citation \\cite{{{ct}}}."})

    pkg_set = set(packages)
    if "natbib" in pkg_set and "biblatex" in pkg_set:
        issues.append({"severity": "error", "category": "package", "code": "NATBIB_BIBLATEX_CONFLICT", "file": "preamble", "line": 0, "message": "natbib and biblatex cannot be loaded together."})
    if "hyperref" in packages and "cleveref" in packages and packages.index("hyperref") > packages.index("cleveref"):
        issues.append({"severity": "warning", "category": "package", "code": "HYPERREF_ORDER", "file": "preamble", "line": 0, "message": "cleveref should be loaded AFTER hyperref."})

    joined = "\n".join(all_texts)
    if ("\\toprule" in joined or "\\midrule" in joined or "\\bottomrule" in joined) and "booktabs" not in pkg_set:
        issues.append({"severity": "error", "category": "package", "code": "MISSING_BOOKTABS", "file": "preamble", "line": 0, "message": "\\toprule/\\midrule/\\bottomrule used without \\usepackage{booktabs}."})
    if any(m in joined for m in ("\\begin{align", "\\begin{gather", "\\eqref{")) and "amsmath" not in pkg_set:
        issues.append({"severity": "warning", "category": "package", "code": "MISSING_AMSMATH", "file": "preamble", "line": 0, "message": "align/gather/\\eqref used without \\usepackage{amsmath}."})

    needs_xe = bool(pkg_set & {"ctex", "xeCJK", "fontspec", "polyglossia"} or any(dc.startswith("ctex") for dc in doc_classes) or CJK_RE.search(joined))
    rec_engine = "xelatex" if needs_xe else "pdflatex"
    rec_bib = ("biber" if "biblatex" in pkg_set else "bibtex") if (bib_files or cites) else None

    main_path: Path | None = None
    if main_tex and (work_dir / main_tex).exists():
        main_path = work_dir / main_tex
    else:
        for tf in tex_files:
            if "\\documentclass" in tf.read_text(encoding="utf-8", errors="replace"):
                main_path = tf
                break
        if main_path is None:
            main_path = tex_files[0]

    return {
        "status": "ok",
        "work_dir": str(work_dir),
        "main_tex": str(main_path.relative_to(work_dir)).replace("\\", "/"),
        "document_classes": sorted(set(doc_classes)),
        "packages": sorted(pkg_set),
        "recommended_engine": rec_engine,
        "recommended_bib_tool": rec_bib,
        "cjk_detected": bool(CJK_RE.search(joined)),
        "stats": {
            "tex_files": len(tex_files),
            "bib_files": len(bib_files),
            "labels": len(labels),
            "refs": len(refs),
            "bib_entries": len(bib_entries),
            "cites": len(cites),
            "uncited_bib_keys": sorted(set(bib_entries.keys()) - cited_keys),
        },
        "file_hashes_sha256_16": file_hashes,
        "toolchain": collect_toolchain_manifest(),
        "issues": issues,
        "error_count": sum(1 for i in issues if i["severity"] == "error"),
        "warning_count": sum(1 for i in issues if i["severity"] == "warning"),
    }
