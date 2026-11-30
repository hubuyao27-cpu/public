# Six-Element Rubric for Methods & Experiments

1. **Method Steps**: Ordered sequence (Input -> Operation -> Output -> Stopping/Decision Condition). Do not collapse multi-step pipelines into one vague sentence.
2. **Experimental Setup**: Separate Train / Validation / Test flows. State hardware (GPU/CPU/RAM), software versions (Python, PyTorch, domain libraries), random seeds, and repetition count.
3. **Parameters & Provenance**: Every hyperparameter/setting must appear in `parameter_table.md` with Name, Value, Unit, Target, and Source (`config.yaml`, `train.log`, or `[NEEDS_AUTHOR_CONFIRMATION]`). Prose numbers must match the table.
4. **Datasets & Splits**: Dataset name, version, total size, preprocessing steps, split strategy, split ratios/counts, and subset roles.
5. **Controlled Baselines & Statistics**: Baseline names/versions, whether budget/splits are matched, evaluation metrics, and statistical summary (mean ± std across seeds; do not claim significance for N=1).
6. **Reproducibility & Concrete Limitations**: Exact run commands, code/environment pointers, and concrete failure modes/scope limits rather than generic boilerplate.
