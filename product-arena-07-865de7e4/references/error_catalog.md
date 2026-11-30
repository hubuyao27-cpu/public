# LaTeX Error & Structural Anti-Pattern Catalog

| Code | Root Cause | Deterministic Fix |
|---|---|---|
| `TABULAR_COL_MISMATCH` | Row `&` count (+ `\multicolumn`) != column spec count | Align cells to spec or wrap spanning headers in `\multicolumn{N}{c}{...}` |
| `LABEL_BEFORE_CAPTION` | `\label` placed before `\caption` in `table`/`figure` | Move `\label{...}` immediately after `\caption{...}` |
| `RESIZEBOX_TABLE` | `\resizebox{\textwidth}{!}{\begin{tabular}...}` shrinks font | Replace with `tabularx` (`X` columns), `booktabs`, or `p{width}` |
| `MISSING_BOOKTABS` | `\toprule`/`\midrule`/`\bottomrule` used without `booktabs` | Add `\usepackage{booktabs}` in preamble |
| `HYPERREF_ORDER` | `cleveref` loaded before `hyperref` | Load `hyperref` first, then `cleveref` |
| `NATBIB_BIBLATEX_CONFLICT` | Both `natbib` and `biblatex` loaded | Use one bibliography system (`biblatex`+`biber` or `natbib`+`bibtex`) |
| `UNDEFINED_CITE` | `\cite{key}` absent from `.bib` | Verify key spelling or flag missing reference in `uncertainty` |
| `FONT_OR_ENGINE_MISMATCH` | CJK / `ctex` / `fontspec` compiled with `pdflatex` | Switch engine to `xelatex` or `lualatex` |
