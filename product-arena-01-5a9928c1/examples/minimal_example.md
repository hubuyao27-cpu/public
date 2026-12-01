# 最小调用示例（示意示例，非正式测试案例结果）

> **声明**：以下输入、命令与输出仅为说明 Skill 接口与完整流程的**示意示例**，不代表平台正式测试案例的运行结果。

## 1. 示例输入 (`sample_paper.txt`)

```text
Abstract

We measured a specific surface area (SSA) of 42.5 m2/g using N2 adsorption at 77 K [1]. No significant degradation was observed after 100 cycles (Fig. 2).
```

## 2. 执行命令

```bash
python3 scripts/extract_and_segment.py --input sample_paper.txt --out-dir work/extracted
# Agent 构建 work/glossary.json 与 work/translated_segments.json
python3 scripts/verify_translation.py \
  --segments work/extracted/segments.json \
  --translated work/translated_segments.json \
  --glossary work/glossary.json \
  --out work/audit_report.json
python3 scripts/assemble_output.py \
  --translated work/translated_segments.json \
  --glossary work/glossary.json \
  --audit work/audit_report.json \
  --extraction work/extracted/extraction_report.json \
  --out-dir output
```

## 3. 示意输出 (`output/bilingual_translation.md` 片段)

```markdown
### [P002] (Page 1)
**原文 (Source)**: We measured a specific surface area (SSA) of 42.5 m2/g using N2 adsorption at 77 K [1]. No significant degradation was observed after 100 cycles (Fig. 2).

**译文 (Translation)**: 我们在 77 K 下利用 N2 吸附测得比表面积（specific surface area, SSA）为 42.5 m2/g [1]。经过 100 次循环后未观察到显著衰减（Fig. 2）。
- *译法依据*: 锁定术语“比表面积”；保留数值 42.5、77、100、引用 [1]、图号 Fig. 2 与否定词“未”。
```
