# Scientific Literature Parser & Structural Auditor (`sci-doc-parser`)

Harbor-ready Skill for reading-order-faithful scientific document parsing across PDF, XML/JATS, HTML, and LaTeX inputs.

## Files
- `SKILL.md`: Agent skill specification, Harbor runtime contract, and CLI flags.
- `scripts/parse_and_audit.py`: Multi-backend parser, adaptive two-column XY-Cut sorter, cross-page table Markdown builder, structural & cross-modal discrepancy auditor, and `--self-test` suite.
- `GITHUB_URL.txt`: Public repository pointer for submission.

## Quick Verification
```bash
python3 scripts/parse_and_audit.py --help
python3 scripts/parse_and_audit.py --self-test
```
