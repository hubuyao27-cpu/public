# Scientific Literature Translator Skill (`scientific-literature-translator`)

一个面向科研论文与技术文献的**术语锁定、段落对齐、关系可核验**双语翻译 Skill（适用于 Harbor DeepSeek Harness 及兼容 `SKILL.md` 的 Agent 环境）。

## 核心能力与设计

1. **段落全 (`extract_and_segment.py`)**
   - 自动调用 `pymupdf` / `pdfplumber` / `pypdf` / `pdftotext`（或纯文本/Markdown）抽取原文，修复跨行断词连字符（`-\n`），按页码与章节生成稳定段号（`P001`, `P002`, ...）。
   - 自动识别并标记无文本层或低文本量页面（`empty_or_scanned` / `low_text`），绝不编造缺失页面内容。
2. **术语稳 (`glossary.json`)**
   - 翻译正文前先锁定领域术语表，支持主译名与 `allowed_variants` 白名单，由校验脚本逐段机械检查术语一致性。
3. **关系准 (`verify_translation.py`)**
   - 机械核验：段落覆盖率、缺失/重复段号、数字与百分比保留、文献引用标记（`[1]` 等）、图表与公式编号（`Fig. 1`, `Table 2`, `Eq. (3)`）以及否定/限定词（`not`, `without`, `unless`, `no significant` 等）对齐提示。
4. **可核验 (`assemble_output.py`)**
   - 生成 `/app/output/result.json`（保留 `case.json` 中声明的 `output_contract` 字段与 `case_id`，含 `status`、`sources`、`uncertainty`、`audit_metrics`）、`bilingual_translation.md` 与 `glossary.md`。

## 目录结构

```text
submission/
├── SKILL.md                      # Skill 主体说明与 6 步标准执行流
├── README.md                     # 使用说明、依赖与限制
├── scripts/
│   ├── extract_and_segment.py    # 文本抽取、分块与线索提取
│   ├── verify_translation.py     # 术语、数值、引用、否定词机械核验
│   └── assemble_output.py        # 汇总 result.json、双语对照与术语表 Markdown
└── examples/
    └── minimal_example.md        # 最小调用与示意输出（标明为示例）
```

## 依赖与限制

- **Python**: Python 3.10+（标准库即可运行核验与汇总脚本；PDF 抽取按序尝试 `pymupdf`、`pdfplumber`、`pypdf` 或系统 `pdftotext`）。
- **限制**: 若 PDF 为纯扫描件且环境中未安装 OCR 工具，脚本会将对应页标记为 `unreadable_page` 并把整体状态设为 `partial`，交由人工复核。
