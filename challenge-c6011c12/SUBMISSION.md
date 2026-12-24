# SUBMISSION — 科研绘图｜G01 系列图的素材与风格统一（`challenge-c6011c12`）

## 好任务

本 Skill 面向论文与科研汇报中**多张关联科研插图（系列图）的素材复用、视觉风格统一与增量增补/替换维护**任务：

- **适用对象与场景**：同一研究工作中的多张实验流程图、验证路线图、体系架构图等系列图稿（涵盖可编辑 SVG 系列图、外部矢量图标库与术语表，以及需调用运行环境生图模型处理的栅格原图/图标场景），支持跨图统一配色、字体、线宽、圆角、箭头与复用素材，并在**新增或替换部分图稿**时完整继承既有样式与整套映射。
- **典型输入与期望产出**：
  - 输入：`/input/case.json`、`task.md`、`environment/resources.yaml`，以及系列图稿、样式规范（`style.json` 或既往冻结 `style_config.json`）、素材库与映射表（`assets_map.json` / `asset_mapping.json` + 图标 `.svg`）、术语表（`terms.csv`）或栅格原图（`.png`/`.jpg`）。
  - 产出：风格统一后的可编辑 `.svg` 系列图稿（未改旧图原样保留）、高分辨率 `.png` 预览图、可复用的冻结 `style_config.json` 与含逐图/逐类/全套对象汇总的 `asset_mapping.json`，以及满足动态顶层及嵌套 `output_contract` 的 `/app/output/result.json`。
- **明确不处理的情况**：
  - 不凭空编造或篡改原始科学内容、实验数值、单位、坐标刻度、科学节点数量或流程方向；
  - 不将整张位图通过 `<image>` 套壳进 `.svg` 冒充可编辑矢量图，也不在缺少生图工具时捏造生图结果；
  - 不替代统计建模或原始谱图拟合等数据分析任务。
- **为什么值得做**：系列科研插图往往由多位作者在不同阶段完成，后期一旦新增或替换某一张图，人工逐项对齐配色、字体、线宽与图标极易漂移或遗漏映射。将其工程化为“确定性样式/素材引擎 + 整套配置继承 + 生图闭环规范 + 建议式审计”的 Skill，可显著降低返工并维持长期一致。

## 好作品

本 Skill 以 `/skills/weekly-skill/SKILL.md`（精简至 51 行，降低 64 步预算下的阅读与调度开销）为统一入口，核心细节下沉至 `resources/` 与 5 个轻量脚本（全部内置 `sys.dont_write_bytecode = True`）：

- **入口与规则资源**：
  - `SKILL.md`：直击 5 步标准执行路径（检视契约与环境能力 → 统一初始系列并冻结配置 → 增补/替换整套复用继承 → 栅格/外置生图闭环入口 → 预览渲染与建议式审计）。
  - `resources/style_and_asset_rules.md`：定义科学保真不变式、矢量统一规范、整套继承规则，以及面向外部生图模型的**可填空结构化 Prompt 模板**（锁定轮廓/参考图、精确对象数量与方向、视角/线宽/色值/圆角、仅开放许可编辑区、锁定不可变文字/坐标/刻度/连接与保护层、禁止额外文字/图标/图例/水印）、**回读检验清单**（轮廓/数量/方向/边缘与严禁位图套壳 SVG）和无工具/失败时的诚实降级规范。
  - `resources/output_contract_guide.md`：说明动态嵌套 `output_contract` 适配、v2 配置文件结构以及 `status: "partial"` + `limitations` 诚实报告格式。
- **脚本分工**：
  - `scripts/inspect_case.py`：单步扫描 `/input/case.json`、`task.md`、`environment/resources.yaml` 与输入文件，自动排除图例/背景装饰识别真实科学节点，检测嵌入式栅格与 `image_gen_capabilities`（区分启用/禁用生图配置）。
  - `scripts/unify_series.py`：核心确定性引擎，包含 `unify` 与 `add-figure` 子命令：
    - 统一字体/3 级字号/WCAG 对比度、线宽、圆角与语义色板，通过 `<defs><symbol>` + `<use>` 绑定外部图标，按 `terms.csv` 做边界安全术语规范化，并将图例与背景装饰排除在科学节点计数之外；
    - 支持 `--reuse <prev_style_config.json>`、`--previous-map <prev_asset_mapping.json>`、`--carry` 与 `--add-spec`：增补或替换图稿时，未改旧图按字节原样复制并完整继承映射（无映射旧图仍显式登记 `[]`），被替换旧图的同名映射彻底剔除，新/替图严格复用冻结色槽、字体、线宽与术语规则，并在 `asset_mapping.json` 输出逐图、逐类、全套 `object_summary` 与 `inheritance` 追踪。
  - `scripts/render_preview.py`：多后端 SVG 转 PNG 预览器（`cairosvg → rsvg-convert → resvg → inkscape → magick/convert → Pillow 2x 超采样`，支持 CJK 字体回退）。
  - `scripts/audit_series.py`：纯非阻塞建议式审计器（恒定 `exit 0`），检查跨图字体/线宽/圆角/色板一致、输入输出科学节点数与数值保留、继承映射一致性与全套总数核对、禁止位图套壳 SVG、PNG 非空白完整性，以及动态解析 `/input/case.json` 顶层与嵌套 `output_contract` 必填字段与文件存在性。
  - `scripts/preflight.py`：提交前合规预检（文本后缀白名单、零 `__pycache__`、大小/文件数上限、UTF-8、无密钥、`SKILL.md` frontmatter、`SUBMISSION.md` 与 `GITHUB_URL.txt`）。

## 好效果

以下均为本地黑盒测试实际运行并核验的结果（测试脚本与预览 PNG 均位于提交包外的 `local_tests/`，不含任何编造或未执行的平台评测数据）：

1. **v2 端到端黑盒测试 4 大场景全部通过**（运行 `python -B local_tests/run_v2_tests.py`，全部返回 `all_passed: true`）：
   - **场景 1（3 图混排 + 外部素材库 + 术语表 + 图例排除）**：`series_a.svg`（含 1 个图例框 + 2 个色块共 3 个非科学元素）、`series_b.svg`（竖排含 `PBS buffer`/`q-PCR`/`OD450`）与 `series_c.svg`（零素材匹配图）一键统一；`audit_series.py` 报告 `passed: true`（0 errors, 0 warnings），准确记录 `total_figures: 3`、`total_scientific_nodes: 8`、`total_excluded_non_scientific: 3`、`total_bound_assets: 6`，且 `series_c.svg` 显式登记空映射 `[]`。
   - **场景 2（增补第 4 张新图 `series_d.svg` + 替换第 2 张图 `series_b.svg`）**：通过 `--reuse` + `--previous-map` + `--carry` + `--add-spec` 实测验证：`series_a.svg` 与 `series_c.svg` 按字节原样保留且映射零漂移（`series_c.svg` 仍显式保留 `[]`）；旧版 3 节点 `series_b.svg` 映射被完全剔除并替换为新版 4 节点映射；整套 4 图字体统一为 `Arial, Helvetica, sans-serif`、节点线宽 `2.0`、圆角 `8.0`、`object_summary` 全套总数（`4 figs / 13 scientific nodes / 3 excluded / 11 bound assets`）与实际 SVG 精确一致；同步验证独立 `add-figure --reuse --previous-map --asset-map-out` 增补第 5 张图 `series_e.svg` 并完整继承前 4 图映射。
   - **场景 3（动态嵌套 `output_contract` + 缺生图工具诚实 `partial` + 位图套壳检测）**：实测 `audit_series.py` 对残缺嵌套 `result.json` 恒定 `exit 0` 并精准检出缺失的嵌套字段（如 `config.style_config_path`、`deliverables.summary`、`deliverables.figures[0].source_path`）；在 `resources.yaml` 禁用生图且输入为栅格 PNG 时，`inspect_case.py` 准确判定 `image_gen_available: false` 与 `raster_restricted_partial`，诚实 `status: "partial"` 交付通过审计；对 `<image href="data:image/png;base64,...">` 位图套壳 SVG 准确报错拦截；在 `resources.yaml` 启用生图模型时准确识别 `image_gen_available: true`。
   - **场景 4（提交包合规与卫生预检）**：`python -B submission/scripts/preflight.py submission` 返回 `passed: true`（0 errors, 0 warnings），10 个 UTF-8 纯文本文件，无 `__pycache__`/`.pyc`/二进制文件，全部脚本顶部均设置 `sys.dont_write_bytecode = True`，`SKILL.md` 为 51 行。
2. **PNG 预览目视验收**：对 `local_tests/previews_v2/` 下渲染的 `s1_series_a.png`、`s1_series_b.png`、`s2_series_b.png`、`s2_series_d.png` 逐张高分辨率查看，确认主副标题、图标与文字间距、图例色块、箭头与边界留白均清晰对齐，无截断、无重叠、无图标裁切。
3. **兼容回归检查**：同步运行历史 `local_test/run_local_tests.py` 验证 `01-01` ~ `01-04` 全部 0 errors / 0 warnings 通过（旧 `01-05` 未传 `--asset-map-out` 的漏图缺陷被新版审计器准确检出）。
4. **已知限制**：
   - 自动 SVG 引擎针对标准矢量节点与 `<text>` 优化；若输入 SVG 使用 `<foreignObject>`、复杂 CSS 级联或将文字转为 `<path>` 轮廓，仍需执行 Agent 在脚本产物上做局部手修。
   - `pillow-fallback` 渲染器不支持 SVG 滤镜、渐变与弧线命令 `A/a`（容器含 `cairosvg`/`rsvg-convert`/`resvg` 时自动优先使用原生渲染器）。
   - 栅格生图效果最终受限于运行环境 `environment/resources.yaml` 实际提供的生图模型能力；无生图工具时本 Skill 严格按诚实降级输出 `status: "partial"`。
