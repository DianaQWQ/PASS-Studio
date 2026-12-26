# 开发与项目交接

返回[使用入口](../README.md)；算法与筛选见[方法文档](METHODS.md)；变更见[版本记录](../CHANGELOG.md)。修改前先读[AGENTS.md](../AGENTS.md)。本文合并原开发目录说明、架构、扩展接口、结果管理、路线与验证入口。

## 接手项目先看什么

1. 在 `DianaQWQ/PASS-Studio` 的 `plugins/ProMS-PASS` 开发。先同步统一仓库主线，旧独立工作区和发行目录仅供追溯。
2. 读取 AGENTS、README，再按任务查本文或 METHODS。历史文档和实验脚本不能代替当前需求。
3. 查看本地 Git 改动及用户正在进行的工作，不覆盖其他对话的未提交内容。修改前备份要改的文件。
4. 明确改的是输入适配、统计、绘图还是界面；只改视觉不改 FC/P、样本筛选或基因集合。
5. 用对应测试验证，保留来源和输出校验。需要打包、切换软件入口、推送或发布时，应在用户授权范围内进行。

## 版本与本地位置

版本从 `app/version.py` 读取。统一仓库已补齐 v2026.12.03.1 的源码、前端和测试。正式包清单覆盖 `app`、`R`、`scripts`、`config`。核对历史包时先比较原文件哈希，再排除 Git 换行差异并单独核对前端构建产物。该版发布后，`app/proteomics.py` 增加了 `PASS_R_EXE` 兼容，查找顺序为手动指定、内置 R、Studio 配置、系统环境。

以下旧版本的路径和验证数字仅用于追溯。日常操作见[环境与源码运行](#环境与源码运行)、[测试](#测试)和[构建与发布](#构建与发布)。

### 统一结果总览（v2026.11.25.1）

`app/result_figures.py` 的常规导出入口复用 `app/overview_report.py` 生成 `结果说明.html`，单项、批处理和结果库归档使用同一版式。模板读取任务清单中的图件、已声明结果表和实际筛选参数，依据已生成的内容显示章节。归档临时目录中的本地链接在任务发布后仍使用相对路径。续跑引用及遗留任务保留原始路径，运行详情和图表清单集中在运行与留档。

图表数据通过图件的登记记录和原模块子目录定位，再使用登记的文件路径生成链接。这样归档重命名后，成对导出的上调、下调图仍各自对应同一方向的数据。通路富集列表收录 DAVID 富集模块直接生成的结果表，绘图输入快照继续留在完整结果中。

报告旁的 `报告表格` 目录保存按中文描述命名的表格副本。文件名包含可用的比较信息、图名或结果名称和表格用途，扩展名沿用原格式。导出时校验副本内容，复用已匹配的副本。链接通过相对路径打开副本，`data-source` 保留原表的路径。

结果库「网页总览」按 HTML 模板版本打开报告。历史任务首次打开新版式时，在同一目录生成 `结果说明（图表浏览）.html`。相对链接以原任务目录为基准。报告用页内锚点连接图表浏览、数据下载、运行与留档三个视图。浏览器禁用 JavaScript 时，各视图仍可顺序阅读，锚点继续有效。

## React 完整工作区（v2026.11.12.1）

当时的源码为 `D:\xukaiqi\ProMS-PASS`。本轮在 v2026.11.11.5 候选上继续完成，备份在 `.work/backups/react-complete-20261112-files`（包括此前未提交的候选改动与 DAVID 名称修复）。下文 v5/v4 及旧固定入口均为历史记录，不能替代本版的路径与验证。

主布局是应用导航、紧凑模块列表、配置、预览、全局性能栏。配置与预览分别滚动，拖动分隔线或用左右方向键调整宽度；窄窗默认折叠模块和性能栏。绘图按探索性、通用、富集结果、专项分组，同名原组学图合并到图形菜单，来源继续调用各自原运行器。工作台、结果库、固定左下设置和独立批处理保留，无旧 Tk 跳转或嵌入。

普通表单复用 `CustomInputForm`／`GenericPlotForm`，批处理逐组逐图也使用它们。`TablePreviewContext` 将选表、表头、字段激活与分页原表联动，`WorkspacePanes` 管理拖动和输入／检查／结果页签。有效列选择保留；重复列用明确的位置和表头校验，旧唯一名称仍兼容。固定格式专项只提供预览视图设置，不能将它伪装成任意列适配器。所有正式校验仍读取全文件，不以 50 行预览代替。

草稿位于 settings 同级 `*-workflow-modules.json`、`*-separated-analysis.json`、`*-separated-plot.json`，均按项目与结果根目录分区。新任务的 `analysis-job.json`／`custom-job.json` 绑定运行身份；切页切模块不重启任务或监控，完成状态写入所属来源而非当前可见模块，失败／取消不会用旧成功结果回填。旧绘图主流程草稿首次载入、图形预设和历史任务参数可恢复到统一绘图表单；位置不一致的候选分析草稿按原执行模式重新归位，冲突则停止并保留原文。损坏草稿不得自动覆盖；显式重建先备份，转换时保留源文件。旧批次、预设和严格缓存契约沿用原引擎，跨版本签名不一致时仍拒绝不安全复用，不跳过检查。

DAVID 自定义与原结果来源分别保存；原结果预览沿用 `select_table/apply_file`，展示全部实际列表与过滤计数。邮箱不写入草稿、预设或任务配置，需本地预览有效并明确确认才联网。结果优先显示 `DAVID_results.xlsx`，分别传递 GO/KEGG 的库来源表单；位点统计传递位点火山图，预处理传递原结果 PCA／火山图，MaxQuant 可传递标准输入至预处理。传递只更改明确目标来源，保留其已有图形参数。

批处理「DAVID 在线 GO/KEGG 分析 → 预处理结果 → 指定背景文件」复用基因集选表选列控件。背景文件及其工作表、表头行、编号列位置随预设保存。选列后运行读取该列的全部编号，沿用预处理背景的编号匹配和前景包含校验。旧预设未保存选列配置时沿用原来的自动识别。单向和双向运行在各自的 DAVID 记录中保存实际背景工作表和编号列。

性能栏由 App 唯一的 progress 轮询驱动。`desktop_resources` 用 Windows 只读进程 API 采样 Python 主进程和其 R 后代，唯一 PID 去重并核对进程创建时间，CPU 100% 表示一个逻辑核。内存为 RSS，包含共享页，不是任务独占物理内存；峰值是本任务期间的采样峰值，未捕获短进程显示“—”，结束后保留末次采样。阶段及 DAVID 等待时间来自原运行事件；已知步骤显示真实数量，未知进度不估算百分比／剩余时间。全局取消仍使用原事件与运行器取消机制。环境路径、依赖及开发诊断只在设置，便携版固定使用随包环境。

### 完整模块对应与验收状态

以下 38 条对应原登记阶段；同类菜单合并，未增加组学或统计方法。源码与冻结 EXE 状态分别记录。通用“库文件”与外部文件共用同一适配器；固定专项的库目录选择共用同一选择器，不把额外来源标签当作另一套算法。DAVID 所有通过均指明确离线 SOAP 夹具，真实在线验证未执行。

| 原登记模块 | 新入口 | 数据来源／保留契约 | 原运行器 | 源码表单 | 冻结 EXE 表单 |
| --- | --- | --- | --- | --- | --- |
| maxquant_import | 数据分析 → MaxQuant 数据整理 | MaxQuant proteinGroups / Acetyl (K)Sites，分别验证两种类型 | preparation.run_preparation → maxquant_import.run_maxquant_import | 通过 | 通过 |
| preprocess | 数据分析 → 蛋白组预处理 | 标准 pro.xlsx＋样本设计；原可选 GeneID 保留 | proteomics.run_preprocess | 通过 | 通过 |
| acetyl | 数据分析 → 乙酰化组预处理 | 标准 ace.xlsx＋对应 pro_centered.xlsx | acetylation.run_acetyl_preprocess | 通过 | 通过 |
| volcano | 绘图 → 火山图 | 原结果目录／独立 FC/P 表 | graph_custom_volcano.run_custom_volcano；proteomics.run_volcano → 原 R | 通过 | 通过 |
| protein_pca | 绘图 → PCA | 两类原结果目录／明确六样本外部矩阵 | graph_matrix.run_matrix_graph | 通过 | 通过 |
| protein_pearson | 绘图 → Pearson | 两类原结果目录／明确六样本外部矩阵 | graph_matrix.run_matrix_graph | 通过 | 通过 |
| protein_rsd | 绘图 → RSD | 两类原结果目录／明确六样本外部矩阵 | graph_matrix.run_matrix_graph | 通过 | 通过 |
| protein_heatmap_six | 绘图 → 矩阵热图 | 两类原结果目录／明确六样本外部矩阵 | graph_matrix.run_matrix_graph | 通过 | 通过 |
| protein_heatmap_mean | 绘图 → 分组均值热图 | 两类原结果目录／明确六样本外部矩阵 | graph_matrix.run_matrix_graph | 通过 | 通过 |
| acetyl_volcano | 绘图 → 火山图 | 原结果目录／独立 FC/P 表 | graph_custom_volcano.run_custom_volcano；acetylation.run_acetyl_volcano → 原 R | 通过 | 通过 |
| acetyl_pca | 绘图 → PCA | 两类原结果目录／明确六样本外部矩阵 | graph_matrix.run_matrix_graph | 通过 | 通过 |
| acetyl_pearson | 绘图 → Pearson | 两类原结果目录／明确六样本外部矩阵 | graph_matrix.run_matrix_graph | 通过 | 通过 |
| acetyl_rsd | 绘图 → RSD | 两类原结果目录／明确六样本外部矩阵 | graph_matrix.run_matrix_graph | 通过 | 通过 |
| acetyl_heatmap_six | 绘图 → 矩阵热图 | 两类原结果目录／明确六样本外部矩阵 | graph_matrix.run_matrix_graph | 通过 | 通过 |
| acetyl_heatmap_mean | 绘图 → 分组均值热图 | 两类原结果目录／明确六样本外部矩阵 | graph_matrix.run_matrix_graph | 通过 | 通过 |
| go_bubble | 绘图 → GO 富集气泡图 | DAVID 输出／外部富集表，原方向及通路选择 | enrichment.run_enrichment_graph | 通过 | 通过 |
| kegg_bubble | 绘图 → KEGG 富集气泡图 | DAVID 输出／外部富集表，原方向及通路选择 | enrichment.run_enrichment_graph | 通过 | 通过 |
| nine_quadrant | 绘图 → 蛋白 × 乙酰化 · 九象限散点 | 两份结果目录；原固定表／列与编号契约 | graph_joint.run_joint_graph | 通过 | 通过 |
| gene_venn | 绘图 → 蛋白 × 乙酰化 · 基因 Venn | 两份结果目录；原固定表／列与编号契约 | graph_joint.run_joint_graph | 通过 | 通过 |
| composition | 绘图 → 蛋白 × 乙酰化 · 数据组成柱图 | 两份结果目录；原固定表／列与编号契约 | graph_joint.run_joint_graph | 通过 | 通过 |
| de_bar | 绘图 → 蛋白 × 乙酰化 · 差异上下调柱图 | 两份结果目录；原固定表／列与编号契约 | graph_joint.run_joint_graph | 通过 | 通过 |
| de_venn | 绘图 → 蛋白 × 乙酰化 · 差异基因 Venn | 两份结果目录；原固定表／列与编号契约 | graph_joint.run_joint_graph | 通过 | 通过 |
| site_count | 数据分析 → 位点数量统计 | 原始位点 Excel，原固定格式 | graph_site.run_site_count | 通过 | 通过 |
| site_volcano | 绘图 → 乙酰化位点数量火山图 | 已完成的位点统计目录 | graph_site.run_site_volcano | 通过 | 通过 |
| external_venn | 绘图 → Venn | 两份鉴定 XLSX；原 R 编号规则 | graph_external_venn.run_external_venn | 通过 | 通过 |
| enzyme_coverage | 绘图 → 乙酰化酶 · 家族覆盖柱图 | 人工 class/family/detected CSV | graph_enzyme.run_enzyme_graph | 通过 | 通过 |
| enzyme_scatter_protein | 绘图 → 乙酰化酶 · 蛋白表达散点 | 原人工酶散点工作簿（16 列契约） | graph_enzyme.run_enzyme_graph | 通过 | 通过 |
| enzyme_scatter_acetyl | 绘图 → 乙酰化酶 · 乙酰化散点 | 原人工酶散点工作簿（16 列契约） | graph_enzyme.run_enzyme_graph | 通过 | 通过 |
| david_enrichment | 数据分析 → DAVID 富集分析 | 独立前景／背景文件或粘贴；结果库原编号集合 | david_analysis.run_david_analysis | 通过 | 通过 |
| generic_pca | 绘图 → PCA | 外部通用表／库中同格式文件（同一通用契约） | generic_plots.run | 通过 | 通过 |
| generic_pearson | 绘图 → Pearson | 外部通用表／库中同格式文件（同一通用契约） | generic_plots.run | 通过 | 通过 |
| generic_rsd | 绘图 → RSD | 外部通用表／库中同格式文件（同一通用契约） | generic_plots.run | 通过 | 通过 |
| generic_heatmap | 绘图 → 矩阵热图 | 外部通用表／库中同格式文件（同一通用契约） | generic_plots.run | 通过 | 通过 |
| generic_mean_heatmap | 绘图 → 分组均值热图 | 外部通用表／库中同格式文件（同一通用契约） | generic_plots.run | 通过 | 通过 |
| generic_volcano | 绘图 → 火山图 | 外部通用表／库中同格式文件（同一通用契约） | generic_plots.run | 通过 | 通过 |
| generic_venn | 绘图 → Venn | 外部通用表／库中同格式文件（同一通用契约） | generic_plots.run | 通过 | 通过 |
| generic_scatter | 绘图 → 散点图 | 外部通用表／库中同格式文件（同一通用契约） | generic_plots.run | 通过 | 通过 |
| generic_bar | 绘图 → 柱状图 | 外部通用表／库中同格式文件（同一通用契约） | generic_plots.run | 通过 | 通过 |

### 本轮验证与构建

本轮源码和隔离 Python 3.13 构建环境分别通过 118 项相关检查，前端 TypeScript／Vite 构建通过。冻结 EXE 另经真实 React 表单逐项验证，原生 .NET／WebView2 窗口及版本号核对通过；实际调用随包 writexl 的 xl_sheet／xl_col_spec 写出中文工作表，并读回核对 GeneID 空值和原 N/A 规则。`workspace_restore_e2e.cjs` 验证旧任务参数恢复、位点结果传递、隐藏任务完成后正确回显及工作台快捷入口，未调用旧窗口。

源码合成验收：`D:\xukaiqi\output\ProMS-PASS-workspace-20261112`。`workspace_specialist_e2e.cjs` 覆盖原 26 项，`workspace_general_e2e.cjs` 覆盖 9 项通用绘图及逐组逐图复制、失败续跑、补图、取消，`workspace_interactions_e2e.cjs` 覆盖 MaxQuant、两类 R 预处理、12 个原结果来源、重复列和表头变化、大表分页、DAVID 双来源、明确结果传递和跨页 Python/R 监控。`workspace_david_batch_e2e.cjs` 另验收批量 DAVID 后接 GO，仍为离线接口夹具。原绘图风格和火山图原 R 对照在 `test_generic_plot_style`，输入未改写由每次 SHA256 清单核对。准确运行记录见这些目录中的 JSON 与日志；不沿用历史测试数量冒充本轮验证。

便携构建复用 `packaging` 锁定的隔离 `D:\xukaiqi\output\ProMS-PASS-portable-20261111/build-env` 与缓存运行时，只将本次前端 dist 指定给 `build_portable.py`，构建输出到新的 `D:\xukaiqi\output\ProMS-PASS-portable-20261112-v6`。隔离前端目录需保留 `dist/`、`node_modules/`、`*.tsbuildinfo` 的 `.gitignore`，避免 Tailwind 自动扫描旧构建产物；重复构建已核对资源逐字节一致。`--frontend-info` 核对前端实际工具版本和资源 SHA256；`finalize_portable.py --workspace-forms` 只接受完整的已观察证据，ZIP 阶段再次排除所有 workspace 私有草稿。旧包、真实数据、预设和历史结果不覆盖、不打包。构建阶段不自动提交／推送；后经用户明确授权，将本版源码发布到 [`codex/react-workspace-v2026.11.12.1`](https://github.com/DianaQWQ/ProMS-PASS/tree/codex/react-workspace-v2026.11.12.1)，便携软件、SHA256 及脱敏验收摘要发布到 [GitHub 预发布 v2026.11.12.1](https://github.com/DianaQWQ/ProMS-PASS/releases/tag/v2026.11.12.1)，不新增便携 ZIP 的 Git LFS 提交。仓库可见性保持私有，下载仍要求仓库访问权限。

源码本机入口：`D:\xukaiqi\ProMS-PASS/.work/Start-Latest-Source.cmd`；通用源码入口 `D:\xukaiqi\ProMS-PASS/Start-ProMS-PASS.cmd`。便携 EXE：`D:\xukaiqi\output\ProMS-PASS-portable-20261112-v6/release/ProMS PASS/ProMS PASS.exe`。ZIP：`D:\xukaiqi\output\ProMS-PASS-portable-20261112-v6/ProMS-PASS-2026.11.12.1-win64-portable-candidate.zip`。完整解压后双击 EXE，保留 `_internal`。

运行时沿用锁定 Python 3.13.17、R 4.6.1、writexl 2.0.1、pywebview 6.2.1、.NET 8.0.34、WebView2 Fixed 157.0.4341.46 和随包 R 库；确切 Python/R 包清单、EXE/ZIP 大小和 SHA256 以包内 RELEASE、verification 和相邻校验文件为准。Node 仅为构建工具，不随包启动。**没有可用 Windows Sandbox 或外部干净验收机，本轮 clean_windows=NOT_RUN；真实在线 DAVID=NOT_RUN；EXE 未签名。** 本机受限 PATH、非开发环境路径及重新解压测试不能标记为干净系统验收通过，包始终区分为本机验证候选。

## 自定义 DAVID 成员名称修复（2026.11.12，源码）

原自定义运行把空结果目录传入 `pathway_gene_names.write_chart_workbook`，只剩可选本地参考映射，遗漏输入表内的明确名称。`david_custom.preview_list` 现于同一次只读表格导入收集名称映射和歧义标记；`david_analysis` 将该预览传到共享 Excel 导出器，使用输入映射补全名称。预览新增 `member_name_columns`、`member_name_mapping` 和 `member_name_ambiguous`，均随原导入记录保存；原编号清单、审计决定和确认指纹算法不变。清洗与冲突检查复用原名称注释函数，详见 [METHODS](METHODS.md#david-go和kegg)。预处理结果单向／联合导出的原行为保留。

新增 `tests/test_david_custom_member_names.py`，用合成 XLSX（非首工作表、非首表头、非首编号列）、CSV/TSV/TXT、重复／缺失／冲突名称、前景／背景及参考补充验证。离线 SOAP 夹具分别生成修复前注释路径与修复后 Excel，逐格核对全部原 `CHART_FIELDS`、逐字节核对 GO/KEGG CSV 和提交列表，并检查 SOAP 参数、原输入 SHA256 及旧确认指纹一致；不代表真实在线 DAVID 验证。已有结果、旧包和此前未完成的 UI 重构保留，本次未重新打包或推送。

2026.11.12 本次检查：`test_david_custom_member_names`、`test_david_custom`、`test_pathway_gene_names`、`test_single_direction_excel`、`test_david_native_geneid`、`test_david_pair`、`test_david_analysis`、`test_david_direct_only`、`test_desktop_custom`、`test_presets_david` 共 92 项通过（Python unittest，测试目录加入 PYTHONPATH）。历史 Tk 兼容测试销毁控件时输出非致命的 ThemeChanged／after 回调警告；不作为新版界面或便携版验收。

## 历史分析／绘图分离候选（v2026.11.11.5，当时尚未整体验收）

本轮备份：`.work/backups/analysis-plot-separation-20261111`。已新增独立工作区草稿、统一图形菜单及来源表单、直接 DAVID 分析与位点统计入口，复用原运行器；新草稿读取旧自定义工作区的模块值，旧文件不覆盖。分析与绘图分别保存，无法读取时停止自动保存。

| 现有模块 | 新入口 |
| --- | --- |
| maxquant_import（原始结果整理） | 数据分析 |
| preprocess（蛋白组预处理） | 数据分析 |
| acetyl（乙酰化组预处理） | 数据分析 |
| david_enrichment（DAVID 在线 GO/KEGG 分析） | 数据分析 |
| volcano（蛋白组火山图） | 绘图 → 火山图 |
| acetyl_volcano（乙酰化组火山图） | 绘图 → 火山图 |
| protein_pca（蛋白组 · PCA 主成分图） | 绘图 → PCA |
| protein_pearson（蛋白组 · Pearson 相关热图） | 绘图 → Pearson |
| protein_rsd（蛋白组 · RSD 箱线图） | 绘图 → RSD |
| protein_intensity_boxplot、acetyl_intensity_boxplot | 绘图 → 样本强度箱线图 |
| protein_sample_detection、acetyl_sample_detection | 绘图 → 样本检出数柱状图 |
| protein_heatmap_six（蛋白组 · 差异热图 · 六样本） | 绘图 → 矩阵热图 |
| protein_heatmap_mean（蛋白组 · 差异热图 · 组均值） | 绘图 → 分组均值热图 |
| acetyl_pca（乙酰化组 · PCA 主成分图） | 绘图 → PCA |
| acetyl_pearson（乙酰化组 · Pearson 相关热图） | 绘图 → Pearson |
| acetyl_rsd（乙酰化组 · RSD 箱线图） | 绘图 → RSD |
| acetyl_heatmap_six（乙酰化组 · 差异热图 · 六样本） | 绘图 → 矩阵热图 |
| acetyl_heatmap_mean（乙酰化组 · 差异热图 · 组均值） | 绘图 → 分组均值热图 |
| go_bubble（GO 富集气泡图） | 绘图 → GO 富集气泡图 |
| kegg_bubble（KEGG 富集气泡图） | 绘图 → KEGG 富集气泡图 |
| nine_quadrant（蛋白 × 乙酰化 · 九象限散点） | 绘图 → 蛋白 × 乙酰化 · 九象限散点 |
| gene_venn（蛋白 × 乙酰化 · 基因 Venn） | 绘图 → 蛋白 × 乙酰化 · 基因 Venn |
| composition（蛋白 × 乙酰化 · 数据组成柱图） | 绘图 → 蛋白 × 乙酰化 · 数据组成柱图 |
| de_bar（蛋白 × 乙酰化 · 差异上下调柱图） | 绘图 → 蛋白 × 乙酰化 · 差异上下调柱图 |
| de_venn（蛋白 × 乙酰化 · 差异基因 Venn） | 绘图 → 蛋白 × 乙酰化 · 差异基因 Venn |
| site_count（乙酰化位点数量统计） | 数据分析 |
| site_volcano（乙酰化位点数量火山图） | 绘图 → 乙酰化位点数量火山图 |
| external_venn（两份鉴定表 · 蛋白 Venn） | 绘图 → Venn |
| enzyme_coverage（乙酰化酶 · 家族覆盖柱图） | 绘图 → 乙酰化酶 · 家族覆盖柱图 |
| enzyme_scatter_protein（乙酰化酶 · 蛋白表达散点） | 绘图 → 乙酰化酶 · 蛋白表达散点 |
| enzyme_scatter_acetyl（乙酰化酶 · 乙酰化散点） | 绘图 → 乙酰化酶 · 乙酰化散点 |
| generic_pca（PCA 主成分图） | 绘图 → PCA |
| generic_pearson（Pearson 相关图） | 绘图 → Pearson |
| generic_rsd（RSD 分布图） | 绘图 → RSD |
| generic_heatmap（矩阵热图） | 绘图 → 矩阵热图 |
| generic_mean_heatmap（分组均值热图） | 绘图 → 分组均值热图 |
| generic_volcano（火山图） | 绘图 → 火山图 |
| generic_venn（集合 Venn 图） | 绘图 → Venn |
| generic_scatter（散点图） | 绘图 → 散点图 |
| generic_bar（柱状图） | 绘图 → 柱状图 |

已通过前端 TypeScript/Vite 构建、46 项 DAVID/批次/旧契约检查，以及新版表单的 DAVID 自定义编号导入、实际列表确认、离线 SOAP 夹具分析、结果表展示及传递到 GO 绘图表单。记录：`D:\xukaiqi\output\ProMS-PASS-separation-20261111`。不代表真实在线 DAVID 验证。

**尚未达到用户要求的整体验收**：DAVID 本软件结果来源尚未做实际表单端到端验证；统一绘图的全部来源尚未逐项出图；预处理三栏布局尚未完全统一；新版来源表单与独立批处理尚未完全共用；旧主流程图形草稿迁移、任务参数复制及来源切换仍需完整复核；取消、续跑、补图与新工作区的组合验证未完成。Windows x64 EXE 仅构建到新的 `ProMS-PASS-portable-20261111-v5-candidate` 候选目录，不替换或上传已发布的 v4，不宣称通过便携验收。


## 旁侧预览与原绘图样式（v2026.11.11.4）

CustomInlineResults 在新版表单右侧自动展示本模块结果，复用已登记的 PNG/SVG 和 PlotPreview；从 tasks API 按项目、结果目录、scope、custom_module 精确匹配，不用文件夹扫描猜测。开始新运行时清除旧图片，完成后按 task_id 加载；失败/取消显示本次空结果，不把前次成功图当作本次结果。模块切换和刷新可恢复各自最后任务，支持图形切换、缩放及可选图集/文件入口，无需先点开结果页。紧凑窗口将预览放到同页下方，未增加独立窗口。

generic_plot_style 只适配已准备的数据，火山图直接调用原 scripts/run_custom_volcano.R（make_split_volcano → make_protein_volcano），保留 theme_bw、颜色、阈值线、图例、ggrepel 标签及原 P=0 显示下限。PCA、RSD、Pearson 调用原 Python render_*_style；增加可选 group_order 扩展到通用任意分组，原调用默认参数和两组输出不变。热图抽取原 gm_render_heatmap 样式给两个入口共享，通用模式仍不筛选/聚类或重算数据，按原样式横向显示条目；Venn 调用原 draw_external_venn，但继续使用通用精确编号集合。普通散点/柱状图采用原 R 专项图的 theme_classic、尺寸和配色体系。

原 R 绘制器记录保留在 renderer-run-info.tsv，通用 run_info 单独记录实际 style_renderer；输入快照、参数、图形导出、输出登记与取消仍使用原任务机制。单组均值的行 Z-score 因自由度不足明确拒绝，不输出无定义的空白图。tests/test_generic_plot_style.py 对火山图与原 R 运行器逐像素比较，并逐字节比较 volcano_data.csv；原 Python 两组模板的默认调用与通用调用逐像素一致。general_desktop_e2e 在进入结果图集之前，逐图断言右侧图片已自动加载且 task_id 与本次执行一致，并核对刷新、切换和取消清图。

Windows R 的临时目录不能含字面空格。_run_cli 仅为 R 子进程选择可写的无空格临时路径：优先当前私有临时目录的 NTFS 短路径，无法使用时采用 LocalAppData 下 ProMS-PASS-Runtime/r-temp；不改全局 TEMP、PATH、用户配置或结果位置。冻结验收将整个测试 profile 放在中文/空格目录，实际运行九类图以覆盖此问题。此项为运行环境适配，不涉及筛选或统计。

本轮备份在 `.work/backups/inline-preview-reference-style-20261111`。构建、验收与新便携包使用新的独立目录，已有包和原输入不覆盖。当前单元/回归检查见本轮日志；历史版本的测试数量不作为本轮新检查。源码和便携版继续同步至原 `codex/react-general-v2026.11.11.3` 工作分支，main 不变；后续章节的 v2026.11.11.3 为此前版本记录。

本轮最终回归 **182 项通过**，前端构建通过；原 R 火山图 PNG 逐像素、绘图 CSV 逐字节对照及三个原 Python 模板的两组 PNG 对照通过。最终便携候选在 `D:\xukaiqi\output\ProMS-PASS-portable-20261111-v4`；之前 inline-v4/inline-v4-final 是保留的中间构建，不作为交付入口。最终 EXE 的九类表单、旁侧自动显示、刷新/切换恢复、取消清图、批处理续跑补图与 1080 像素布局均通过；仅系统 PATH、中文空格 profile 下的原生 GUI、原 Python/R 全流程及 writexl 两接口读回通过，输入哈希保持不变。确切状态见随包 verification；干净 Windows 和真实在线 DAVID 本轮未执行。

当时的源码和便携候选版为 `2026.11.11.3`，本次修改与前端构建在 `D:\xukaiqi\ProMS-PASS` 完成。按用户后续授权构建新的独立便携包，并将源码及 ZIP 一并上传 `codex/react-general-v2026.11.11.3` 分支，不修改 main。下文 `2026.11.11.1` 为此前便携候选版，旧安装位置和发布记录继续留存。

## 通用绘图（源码 v2026.11.11.3）

交付复核还覆盖了移到组学文件页的原 **26 项**：本轮源码 React 表单调用实际 Python/R 运行器，出图、登记与查看全部通过；逐组/逐图复制、失败续跑、补图和原 R 热图取消通过。DAVID 单次与批处理仅使用离线接口夹具。记录位于 `D:\xukaiqi\output\ProMS-PASS-omics-forms-20261111-v3`。便携 ZIP 已真正解压至另一中文/空格路径，8759 个文件的清单哈希逐一通过，非管理员、仅系统 PATH 下原生 GUI 和冻结 Python/R 流程通过。分支 `artifacts/windows/verification-2026.11.11.3.json` 汇总这些交付复核，PACKAGE_VALIDATION 保存 ZIP 校验和重定位证据；仍不等同于干净 Windows 验收。

纠正前一源码版将组学外部输入全部放入自定义入口的划分。自定义入口仅列出 9 个 `generic_*` 通用模块，合并重复组学版本；PCA/Pearson/RSD/矩阵热图/分组均值热图可配置实际样本数和任意分组。FC/P、Venn、散点和柱状图使用普通表格字段，不展示组学分类、特定编号、DAVID 或富集配置。旧 26 项文件/专项表单完整放入“组学数据分析 → 文件与专项绘图”，仍为 React 表单；整理与分析流程、新版独立批处理保持可用。按用户追加要求移除所有产品中的旧窗口通道，历史源文件保留于仓库，便携版排除 `app.main`、`*_ui`、Tk、PIL.ImageTk 等模块，不分发旧窗口启动脚本。

`generic_plots.py` 复用表格读取、Pearson 内核及 FC/P 适配，提供通用绘图数据准备与 Matplotlib 渲染；不改变原矩阵/组学运行器。新阶段注册到原 `presets.STAGES`（原 29 项加 9 项），不加入旧 Tk 图形目录。CustomInputForm 分派到 GenericPlotForm，批处理逐组逐图直接复用；内部样本 JSON 仅供存储，界面使用复选框、下拉和样本表格。配置转换失败明确报错，原值保留。

通用草稿独立保存于 settings 同级 `*-plotting.json`；旧 `*-custom.json` 原样供组学文件页使用，`*-analysis.json` 仍是组学流程草稿，`*-batch.json` 仍是独立批处理。以项目和结果根目录分区。API 的 scope=general/omics 区分页面；省略 scope 沿用旧 omics 契约，scope=all 供批处理合并目录使用。旧 custom-config 任务复制自动回到组学文件页，新 generic 任务回到通用页；不重写历史任务。任务状态也按 scope 隔离。

本轮备份在 `.work/backups/general-plotting-20261111`。合成数据验收使用 `tests/test_generic_plots.py`、`tests/verify_general_desktop.py` 和 `tests/general_desktop_e2e.cjs`，输出到新的 `D:\xukaiqi\output\ProMS-PASS-general-plotting-20261111`；准确状态见其中 `general-verification.json`。原 26 项的前一轮验证记录仍留在旧目录，不能代替本轮通用表单验收。完整计算边界见 METHODS“通用绘图”。源码启动使用根目录 Start-ProMS-PASS.cmd；本机 `.work/Start-Latest-Source.cmd` 绑定已有隔离运行时。新便携包输出到 `D:\xukaiqi\output\ProMS-PASS-portable-20261111-general-v3`，复用锁定隔离构建环境，通过 build_portable.py 的 --frontend 指定本次产物，避免沿用旧前端。冻结 EXE 提供显式 --verify-general-server 合成验收入口，复用同一 React 表单测试，断言 Tk/旧工作台模块未打包。用户配置、邮箱、实验数据和历史结果不进入包。

本轮源码回归 **173 项通过**，前端 TypeScript/Vite 构建通过。实际冻结 EXE 的 9 项通用表单逐项完成选文件/工作表/表头/列、4/8 样本及三分组、预览、绘图、登记与查看，检查入口隔离及刷新恢复；独立批处理验证显式复制、单步受控失败后的严格续跑和仅修改绘图参数的补图，受控等待点测试共享事件取消。另以冻结 EXE 实际运行原 R 蛋白/乙酰预处理、R 火山与热图、Python PCA、失败续跑/补图及真实 R 子进程取消。全部合成输入哈希不变。原生 WebView2 GUI 确认版本、无 R 入口/诊断、无旧工具按钮/空卡片，`--legacy` 退出码 2；正式 R 4.6.1/writexl 2.0.1 完成两个实际接口的中文与数值写入读回。所有这些是本机受限 PATH 验证，**干净 Windows 和真实在线 DAVID 未执行**。完整原历史项目包迁移界面尚未重做，新版没有旧窗口回退。

此前便携候选源码为 `2026.11.11.1`，工作目录为 `D:\xukaiqi\ProMS-PASS`，GitHub 分支为 `codex/portable-v2026.11.11.1`。`artifacts/windows/` 仅保存本地便携 ZIP 的 SHA256 和经过脱敏的本机验收摘要，不含 ZIP 实体、开发环境、用户偏好、实验输入或历史任务。便携候选包保留在本地，此前分支只上传源码、构建配置和验证记录；`.gitattributes` 保留未来便携 ZIP 的 Git LFS 规则，当前不需要拉取 LFS 资产。此前上传没有修改 main 或创建 Release；下面的固定安装路径和 `v2026.11.09.3` 记录属于此前正式发布版。

本版为 `v2026.11.09.3`，目录 `2026-11-09-enrichment-sources`；验证后才切换固定入口。源码基线与工作区逐文件校验见随包 `RELEASE.json`、`verification/source-sha256.json`，未提交改动如实记录。版本以 `current-release.txt` 和验证证据为准。

| 位置 | 用途 |
| --- | --- |
| `D:\ProMS PASS\workspace` | 历史独立源码仓库，原远程为 `DianaQWQ/ProMS-PASS` |
| `D:\ProMS PASS\.venv` | 保留的开发环境；workspace 的 `.venv` 指向此处 |
| `D:\ProMS PASS\releases` | 每版独立程序、便携/源码 ZIP 和验证记录；本版目录为 `2026-11-09-enrichment-sources` |
| `D:\ProMS PASS\ProMS PASS.lnk`、`启动最新版.cmd` | 固定日常启动入口 |
| `D:\ProMS PASS\current-release.txt` | 固定入口使用的版本目录指针 |
| `workspace/.work` | 临时脚本、备份、构建和验证产物；不作为第二套源码，也不提交 Git |
| 根目录 `runs`、`presets` | 与开发/固定安装共享的旧技术结果、用户预设；不要破坏已有链接 |
| 根目录 `archive` | 历次软件/源码整理的留存资料 |
| `docs/archive/2026-10-29` | 本次合并前的 Markdown 原文快照，路径与哈希见其中 MANIFEST.json |

文档归档仅供追溯，其中的版本、旧入口、命令和链接不作为当前操作指引。已有 `releases` 不因本次更新而重写。

## 架构与数据流

```text
MaxQuant txt + 本次 FASTA/同版参考
  → 原始结果整理（protein / acetyl 两类可独立选择）
  → pro.xlsx / ace.xlsx / sample-design.csv
  → 蛋白组预处理 → pro_centered.xlsx + pro_DE.xlsx
  → 乙酰化组预处理（ace + 对应 pro_centered）→ ace_pro_merged.xlsx
  → 数据集绘图 / 联合专项图 / DAVID 上下调分析 → GO/KEGG 绘图
```

预设批处理调度上述运行器，自己不实现另一套统计方法。来源、数据集和图形能力必须显式注册；泛素化等不能按名称套用乙酰化算法。

| 职责 | 主要代码入口 |
| --- | --- |
| 桌面状态和导航 | `frontend/src/App.tsx`、`app/desktop.py`、`app/desktop_api.py`、`app/desktop_workspace.py` |
| 通用上游整理 | `app/preparation.py`、`app/preparation_builtins.py`、`app/desktop_separated.py` |
| MaxQuant 解析、参考及肽段明细 | `app/maxquant_import.py`、`maxquant_reference.py`、`maxquant_peptides.py` |
| 导入和运行前检查 | `app/input_import.py`、`app/preflight.py`、`app/sample_display.py`、`app/desktop_tables.py` |
| 两类预处理 | `app/proteomics.py`、`acetylation.py` → `scripts/` → `R/proteomics.R`、`acetylation.R` |
| 模块契约和数据接口 | `app/module_contracts.py`、`analysis_data.py`、`result_sources.py`、`xlsx_reader.py` |
| 图形目录与数据能力 | `app/graphs.py`、`app/data_workflow.py`、`app/desktop_custom.py` |
| Python 矩阵计算/绘图 | `app/pca_compute.py`、`rsd_compute.py`、`pearson_compute.py` 及对应 style 文件、`pca_vector.py` |
| R 图形桥接 | `app/graph_matrix.py`、`graph_joint.py`、`graph_site.py`、`graph_external_venn.py`、`graph_enzyme.py`、`enrichment_r.py` |
| DAVID | `app/david_custom.py`、`app/david_analysis.py`、`app/david_timing.py`、`app/david_inputs.py`、`app/david_pair.py`、`app/david_connection.py`、`app/david_email_settings.py` |
| 预设和续跑 | `app/presets.py`、`app/desktop_batch.py`、`app/resume_store.py` |
| 统一流程与预设管理 | `app/workflow_config.py` 编译依赖计划，`app/preset_management.py` 管理预设 |
| 蛋白组复用与反馈 | `app/protein_reuse.py` 核对样本身份，`app/batch_feedback.py` 生成运行反馈 |
| 论文样式 | `app/paper_style.py`、`R/paper_style.R` |
| 结果、预览、帮助 | `app/results_library.py`、`app/output_paths.py`、`app/result_figures.py`、`app/overview_report.py`、`app/module_help.py` |

`R/` 主要放统计和 R 绘图，`scripts/` 是命令行入口，`config/` 放默认配置与参考登记，`tests/` 放隔离测试与回归工具，`packaging/` 放 PyInstaller 配置和构建入口。

## 环境与源码运行

当前桌面界面由 `frontend/src/` 开发，使用 `app/desktop.py` 启动 WebView2 窗口。源码启动脚本优先使用本目录 `.venv`。修改界面后检查导航、项目恢复、结果浏览和图像缩放，视觉验收在实际 Windows 窗口查看宽窄布局。

本机从源码启动：

```powershell
Set-Location (Join-Path (git rev-parse --show-toplevel) 'plugins/ProMS-PASS')
& '.\.venv\Scripts\python.exe' -m app.desktop
```

开发机需要 Python 和 64 位 R。Python 构建依赖以 `packaging/requirements-build.txt` 为准。R 用到 readxl、writexl、ggplot2、ggrepel、pheatmap、gtable。`.Rlib` 为本地 R 包，不纳入 Git。需要时使用 `PROMS_PASS_RSCRIPT` 指定 Rscript，`PROMS_PASS_R_HOME` 指定打包用 R 安装根目录。

新机器在自己的源码目录建立环境，不覆盖本机共享 `.venv`：

```powershell
python -m venv .venv
& '.\.venv\Scripts\python.exe' -m pip install -r '.\packaging\requirements-build.txt'
```

不要仅靠文档中的旧绝对路径推断本机已安装位置。配置模板中，sample-design.csv 管分组，analysis-defaults.csv 管蛋白组统计，plot-starter.csv 是原有火山图起始样式；新图形参数来自共享目录。分析配置和视觉配置分开使用。

## HeroUI 桌面界面

`frontend/` 使用 React 19、HeroUI 3.2.7、Tailwind CSS 4、Vite 和 TypeScript，依赖精确解析保存在 `package-lock.json`。页面通过 `app/desktop_api.py` 调用原有整理、预处理和绘图接口；`app/desktop.py` 提供 pywebview / WebView2 桌面壳。科学计算、来源校验、输出路径、图形渲染及阈值仍由原模块负责。

界面默认使用白色内容区、浅灰工作区和低饱和蓝色选中状态；主题变量在 `frontend/src/styles.css` 维护，页面色彩模式与桌面壳背景同步设为浅色。采用紧凑桌面布局：工具栏和页签、平直分区、标签和值对齐的属性行、真实任务表格及并排的图形选择/参数编辑器；不用装饰性色块、头像卡片、大圆角或悬浮任务气泡。执行记录默认展开且可折叠，底部状态栏显示保存路径、任务数量、实际运行状态和软件版本；源码开发模式另提供 R 环境入口，便携版不显示 R 配置和诊断。状态栏入口可返回对应工作区。页面内容独立滚动，顶部工具栏与底部状态栏保持可见。界面文案保持专业、简洁：页面名称只在顶部出现一次，保留功能名称、参数标签、必要输入规则及真实状态；不加入宣传标语、装饰性英文、大幅插画或重复引导。科学图表的标题、图例与导出标签按其原参数处理，不属于界面文案精简范围。

新机器在已有 Python 环境基础上安装桌面依赖并构建（需要 Node.js 与 npm）：

```powershell
& '.\.venv\Scripts\python.exe' -m pip install -r '.\packaging\requirements-build.txt' -r '.\packaging\requirements-desktop.txt'
Set-Location frontend
npm ci
npm run build
Set-Location ..
& '.\.venv\Scripts\python.exe' -m app.desktop
```

Windows 桌面壳使用 WebView2。构建前端后，`Start-ProMS-PASS.cmd` 启动桌面界面。左侧“批处理”进入独立页面，`Start-Batch.cmd` 或 `python -m app.batch` 也可直接打开。浏览器调试可执行 `python -m app.desktop --browser --page batch`，使用终端输出的本次会话链接。按 Ctrl+C 停止浏览器调试服务。关闭桌面窗口时，运行中的任务会先请求取消并等待当前步骤退出。

组学数据分析保留 MaxQuant 蛋白组或乙酰化组整理（含分组与参考文件配置）、两组学预处理、本软件结果的六类通用图形、输入预览与标准样本列分组、分析草稿和原预设。独立文件另在下节自定义数据分析中操作。基于预处理结果的单次 DAVID、复杂上游元数据映射及完整项目包迁移仍保留原工作台入口；自定义 DAVID 已迁移。原组学单任务多图不新增检查点；自定义任务和批处理使用原批处理引擎的检查点。

### 组学文件表单（v2026.11.11.2 迁移记录）

以下原 26 项表单从 v2026.11.11.3 起位于“组学数据分析 → 文件与专项绘图”，不再是通用自定义绘图目录。该节保留原迁移核对信息；当前产品已关闭旧工作台通道。

迁移前逐项核对 `graphs.catalog`、`presets.STAGES`、`graph_ui.GraphPanel/LegacyGraphPanel`、`matrix_input_ui`、`david_custom_ui` 和实际 Python/R 运行器；范围不局限于名称含“自定义”的模块。以下 25 个图形/统计入口和 1 个 DAVID 入口均在 React 中通过普通表单完成导入、配置、检查、执行和结果查看。

| 模块标识 | 输入/表单 | 原运行器 |
| --- | --- | --- |
| protein_pca、acetyl_pca | 独立矩阵，选表/表头/编号/标签/六样本/分组/顺序/尺度 | graph_matrix.run_matrix_graph → Python PCA |
| protein_pearson、acetyl_pearson | 同上；保留非负线性强度规则 | graph_matrix.run_matrix_graph → Python Pearson |
| protein_rsd、acetyl_rsd | 同上；两组各 3 重复，可选公司报告对照，保存检出覆盖和 RSD 值 | graph_matrix.run_matrix_graph → Python RSD |
| protein_intensity_boxplot、acetyl_intensity_boxplot | 预处理目录或显式映射的六样本线性强度 | graph_matrix.run_matrix_graph → sample_qc |
| protein_sample_detection、acetyl_sample_detection | 同上；逐列导出正值、零值、缺失和总数 | graph_matrix.run_matrix_graph → sample_qc |
| protein_heatmap_six、acetyl_heatmap_six | 矩阵加 FC/P 列、尺度、比较方向及阈值 | graph_matrix.run_matrix_graph → 原 R 热图 |
| protein_heatmap_mean、acetyl_heatmap_mean | 同上；所选尺度的组均值 | graph_matrix.run_matrix_graph → 原 R 组均值热图 |
| volcano、acetyl_volcano | 独立 FC/P 表，选表/表头/编号/标签/FC/P/方向及原阈值 | graph_custom_volcano.run_custom_volcano |
| david_enrichment | 文件或粘贴的独立前景/背景；物种、编号类型、审计与实际提交列表 | david_analysis.run_david_analysis，analysis_mode=custom |
| go_bubble、kegg_bubble | 标准 DAVID Chart；工作表、Up/Down 或集合、阈值/前 N/勾选通路 ID | enrichment.run_enrichment_graph |
| nine_quadrant | 两份结果目录的既有 Excel | graph_joint.run_joint_graph |
| gene_venn | 同上，直接读取所需工作表 | graph_joint.run_joint_graph |
| composition | 结果表和乙酰化目录中的 ace.xlsx | graph_joint.run_joint_graph |
| de_bar | 两份结果目录、原 FC/P 参数 | graph_joint.run_joint_graph |
| de_venn | 同上 | graph_joint.run_joint_graph |
| site_count | 原固定格式乙酰化位点 Excel | graph_site.run_site_count |
| site_volcano | 经原完成状态及校验值验证的位点统计目录 | graph_site.run_site_volcano |
| external_venn | 两份 Excel 分别选工作表、表头、编号列 | graph_external_venn.run_external_venn |
| enzyme_coverage | 原 class,family,detected 注释 CSV | graph_enzyme.run_enzyme_graph |
| enzyme_scatter_protein、enzyme_scatter_acetyl | 原固定 16 列人工注释工作簿 | graph_enzyme.run_enzyme_graph |

`app/desktop_custom.py` 提供模块清单、只读表格/提交列表预览和自定义草稿 API；`frontend/src/CustomWorkbench.tsx` 提供同级入口，`CustomInputForm.tsx` 为单次和批处理共用的表单。不启动或嵌入 Tk。固定格式专项图明确显示其契约，不提供运行器没有实现的任意列映射。GO/KEGG 的表头仍由原解析器在前 25 行识别，工作表选择只限制输入来源，不合并独立 Up/Down 的富集统计。指定通路 ID 模式可先读取候选，再勾选并重新检查，无需手写配置。

自定义草稿在 `web-workspace-settings-custom.json`，与组学 `-analysis.json`、批处理 `-batch.json` 分开，均按项目和结果根目录隔离；组学另外保存当前编辑图形，自定义保存当前模块及各模块独立输入。损坏或不能转换的草稿不会被自动保存的缺省值覆盖；显式重建会先逐字节备份到同级 draft-backups。旧矩阵、DAVID 规则先在表单解释，无法识别的设置明确提示，用户显式修正后才能运行，不自动清空有效值。

`app/custom_inputs.py` 为原 BatchItem 增加可选 `graph_inputs` 绑定，逐图保存输入及参数；原 matrix_inputs、matrix_files、gene_set_inputs 和原预设 schema 7 继续兼容。显式逐图绑定优先于旧行字段；复制到另一图/组必须主动操作。原工作台的 CSV 导入导出也保留新列，编辑新绑定使用 React。输入快照、项目路径重定位和检查点识别该字段。补图仅允许图形参数变化，文件绑定、分析与 DAVID 配置变化继续拒绝；不放松原引擎签名及输入/成功输出校验。

执行将当前模块转换成原 WorkflowPreset + BatchItem，经 `BatchWorkspace` 调用原运行器；共用运行锁、取消、输出上下文和 ResultsLibrary。每个自定义任务只记录当前模块的 custom-config.json；复制任务配置只恢复该模块，其他草稿不回退。DAVID 邮箱独立于草稿/预设/任务配置，在线执行还要求当前预览指纹和明确确认；批处理同样核对已预览的实际列表。输入改动会使旧确认失效。

本轮合成验收入口为 `tests/verify_custom_desktop.py`，浏览器检查为 `tests/custom_desktop_e2e.cjs`、`custom_batch_e2e.cjs`、`custom_david_batch_e2e.cjs`；需显式配置 Rscript 和 R 包目录，并在全新输出目录运行。DAVID 被替换成明确标注的离线接口夹具；这些检查不证明真实在线服务可用。已完成记录位于本机 `D:\xukaiqi\output\ProMS-PASS-custom-react-20261111-03`：26 个自定义入口的表单/真实运行器/结果查看、状态隔离和刷新、1080px 布局、双组逐图配置与显式复制、受控失败续跑、补图、React 取消 R 热图任务，以及输入哈希不变。Python 回归和最终构建记录以该目录的验收汇总为准；本轮没有干净 Windows 或新冻结 EXE 验收。

最终源码的 162 项 Python 回归通过，React 生产构建通过，10 个合成输入文件 SHA256 保持不变。本机 `.work/Start-Latest-Source.cmd` 为未纳入 Git 的源码辅助入口，复用既有隔离环境；`--check-only` 已实际检查源码版本、R 4.6.1 及所需包就绪。旧便携 ZIP 的 SHA256 仍为 `c6c8f44580d68fd7d48f204902f154d72fadc4a5a04ac6b1afc5cc5a3f47e6c2`。

`app/desktop_batch.py` 是 `presets.run_batch` 的界面适配层；`frontend/src/BatchWorkbench.tsx` 提供流程参数、批次表、逐组状态和结果，`BatchCustomInputs.tsx` 复用同一套自定义输入表单。`/api/batch/*` 与单任务共享会话认证、运行锁、取消信号、项目和结果保存位置。批处理草稿单独存于 `web-workspace-settings-batch.json`，按项目与保存根目录隔离；旧 CSV 全字段保持，隐藏输入仅保留为编辑草稿，实际依赖仍由 `compile_workflow` 判断。预设管理复用原格式、名称检查与备份规则。新任务根目录的 `batch-config.json` 用于复制配置；批处理结果的“复制参数”返回批处理页，自定义单任务则返回自定义页。

历史恢复仅从当前项目已登记的检查点选择，不接受任意客户端路径。续跑恢复检查点原配置，再由原引擎校验输入、引擎签名和成功输出；补图保留原输入及处理参数，仅允许绘图参数变化。已被续跑替代或已完成的批次不再提供续跑。DAVID 邮箱单独传给执行器，仅可显式保存到本机偏好，禁止进入草稿、预设、CSV 和批次配置。批处理的 DAVID 或 R 模块仍需要原有依赖与服务；本地合成 PCA/RSD 检查不能替代 R 数值回归或真实在线富集验证。

环境检查由 `app/desktop_runtime.py` 执行：选择的程序必须为现有 Rscript.exe / Rscript 绝对路径，使用固定参数和固定 R 表达式检查版本、readxl、writexl、ggplot2、ggrepel、pheatmap、gtable 及本项目 `.Rlib`。writexl 还须导出当前写表代码依赖的 xl_sheet / xl_col_spec。缺少 R 时将包标为未检查，不将其误报为全部缺失；Python 依赖单独检测。检查有 30 秒超时，不安装包。只有“保存 R 路径”会更改本机偏好和当前进程环境，候选路径的检查不切换实际运行器；运行中禁止切换环境。PROMS_PASS_RSCRIPT 的显式值优先于便携默认位置，保存后新任务即生效。

`app/desktop_tables.py` 通过共享只读 XLSX 读取器和 CSV/TSV 读取器提供预览、搜索与排序。输入预览前 50 条非空数据，样本正值/零值/缺失/无效数只描述这些预览行；Excel 公式按缓存值显示，不能以此取代完整校验。应用样本设计调用原 `ImportPlan` / `materialize_plan`，在所选成果根目录的 `.inputs/<项目标识>/` 新建规范输入、设计表和映射审计；不覆盖原表。标准样本列以 LFQ intensity / Intensity 前缀识别，任意元数据映射仍使用原工作台。蛋白组沿用实际组名与有效重复阈值；乙酰化保留 SCRaV/Con、两组各三重复的原约束。未应用的分组变更会阻止启动，样本设计可保存为独立 CSV 或按原设计路径读取。

结果表接口只能读取当前项目任务已登记的 XLSX、CSV、TSV 文件，复用与外部打开相同的权限边界；图形文件不因表格查询改变。每表最多浏览 100000 行、256 列、1000000 个单元格，文件大小上限 512 MiB；达到任一读取上限明确显示范围，筛选/排序只覆盖已读取数据。每页最多 200 行，界面默认 50 行；三份缓存按文件大小、修改时间、工作表和表头失效。宽屏图表并排，窄窗口上下排列并分别滚动，可随时打开完整原表。

`app/desktop_workspace.py` 用严格字段白名单保存草稿，并适配原 `WorkflowPreset`，不新造预设格式。保存命名预设时校验当前有效参数并写入图形缺省值；多阶段或跨组学预设保留原入口，不能静默截成单步骤。草稿位于 `web-workspace-settings-analysis.json`，按项目和成果根目录隔离，属于本机偏好，不进入 Git；损坏的草稿保留原文件并提示读取错误。新任务在独立任务目录写 `analysis-config.json` 记录实际提交配置；复制只恢复编辑内容，重新执行仍走新建任务，旧任务不会自动补写配置。该配置用于当前本机恢复，未宣称已接入完整项目包的路径重定位。

适配服务只监听 127.0.0.1，API 使用每次启动生成的随机会话令牌并检查 Origin。静态服务只暴露 frontend/dist；结果图片和外部打开只接受当前项目结果索引登记的文件。没有 CDN 或远程上传接口。Web 界面偏好独立保存在 web-workspace-settings.json；仅首次读取原工作台的项目和根目录偏好，不修改原预设和结果。

验证包含 `tests/test_desktop_api.py` 的本地接口、路径边界、取消和调用适配检查，以及 `tests/test_desktop_workflow.py` 的只读表格、蛋白/乙酰化设计应用、草稿隔离、原预设兼容、R 诊断及路径优先级检查。真实 Edge 验证预览、质量检查、刷新恢复、切换项目、配置复制、结果表浏览和 1080px 布局。此前源码界面阶段仅有 Python 合成绘图和模拟 R 诊断；这些历史结果不能替代下节本地便携候选包的真实 R 和冻结 EXE 验收。在线 DAVID 未在本轮重新提交验证。

多图任务中的同名数据表附带所属模块名称。图形切换通过任务已登记的原图路径关联同一运行的数据表，不根据图像内容或目录名称猜测；缺少关联元数据的旧任务仍可手动选表。前端在查询期间显示读取状态，连续筛选或切图时丢弃过期响应，避免旧表覆盖新选择。

## 文件与结果约定

界面启动的任务通过 `output_paths` / `ResultsLibrary.execution_scope` 绑定所选结果根目录。独立 API/CLI 未绑定上下文时仍使用 RUNS_DIR；不能把两者都写一份。

```text
所选结果根目录 / 项目 / 数据集 / 时间_任务_ID /
  图表 / 蛋白组_PCA主成分图 / 蛋白组_PCA主成分图.png、.pdf、.svg
  完整结果 / 比较名称 / 01_蛋白组数据整理、02_蛋白组预处理……
           / 运行记录 / 批处理记录、整理记录……
  task.json / 执行信息.json / 结果说明.html / 图表清单.csv
```

所有运行器在创建目录时调用 `output_paths.new_run_dir`，R桥接通过 `PROMS_PASS_RUN_DIR` 接收最终目录，不在生成文件后搬迁。`comparison_scope` 为每个实际执行的比较独占分配目录；同名比较追加 `_2` 等，模块按当前比较中实际启动的顺序编号。单次GUI使用项目名、独立API使用“本次比较”。批处理及整理协调记录放在 `运行记录`，不占分析步骤序号；模块父级的 `运行目录.json` 保存内部唯一编号、执行序号、模块和比较名称。DAVID双方向共用编号富集父目录，方向目录用“上调”“下调”，绘图亦然。未执行步骤不预建目录；重复模块占用下一序号，现有结果不覆盖。

旧目录保持原名只读兼容。续跑在新任务中引用缓存成功结果，仅为重新执行步骤创建新目录；索引和网页记录原路径，不复制一套成功结果到完整结果。路径重定位沿用项目迁移映射，包含跨任务缓存、九象限Excel及整理摘要。直接运行未接收软件输出上下文的历史R脚本仍保留原有备用命名，不作为GUI输出路径。

GUI新任务按中文图名生成同任务内的展示导出，PNG/PDF/SVG位于同一图表文件夹。`app/result_figures.py` 从模块、图形类型、数据集和方向记录识别图形并生成说明；不得根据图片内容或随机目录名称猜测。技术图像保留原文件名及哈希，供数据接口和续跑校验；展示导出与其逐字节校验一致。重复登记复用内容一致的导出，用户改过的展示文件不覆盖，后续导出使用新文件夹。

`task.json` 的 images 指向可读命名的展示导出，figures 保存同图三种格式、用途和原技术位置；records 保留技术产物和来源。完整成果库迁移时两套路径字段均重定位。旧任务在预览中只读识别，不补写旧清单、不重命名原图。独立API/CLI未绑定GUI上下文时，时间和任务编号保留在技术运行外层，内部同样采用比较名称和中文模块序号。

React 批处理的「网页总览」通过桌面接口打开当前任务目录中的 `结果说明.html`。报告使用本次任务已登记的文件，批次部分完成或失败时显示实际状态。

`RunResult` 包含 run_dir、metrics、files、log。只有阶段、状态、必需输出和来源校验满足要求，才可交给下游。`run_info.tsv` 记录阶段/状态及来源哈希；`module.json` 保存模块契约与有效参数；preflight/quality 报告、输入快照、审核表和图形导出记录随实际任务保存。

结果定位器允许选择唯一匹配的任务根、完整结果或模块目录；有多个同阶段候选时要求用户明确选择，不猜最新一项。新运行启动后清除本阶段旧界面结果，失败时不让“本次结果”误用上一次产物。

便携版位置偏好：`%LOCALAPPDATA%\ProMS PASS\workspace-settings.json`。DAVID 邮箱独立保存在同目录的 user-preferences.json，只供本机使用，不能进入预设、项目或发布包。源码版偏好和默认项目结果位于 RUNS_DIR 的上级位置，具体遵循当前代码。

`.proms.json` 保存界面状态和文件引用，不等于包含所有数据。`.promspack` 项目包可选择包含输入，收集当前项目实际引用的文件并逐文件校验；导入创建新目录，拒绝越界、重复和链接，限制 8 GiB / 100000 文件。relocation.csv / path_relocation 负责迁移后的路径解析，不改写旧统计表和 run_info。

最近结果只显示当前项目最近 10 项，无自动过期清理。高级管理的旧记录导入是显式动作；原位索引仍依赖原路径。复制图片不能替代完整运行目录备份。换结果根目录只影响后续任务。

## GeneID 元数据传递

maxquant_reference的include_geneid可选读取同条feature table/GFF显式GeneID，原三元组接口仍供通路名称注释器使用。maxquant_import按完整accession精确匹配；新主表在原样本列后追加NCBI GeneID文本，不改变PROTEIN_META/ACE_META或肽段结构。R预处理接受原布局及这一可选元数据，强度按原列名提取；蛋白复用/导入适配保留该列。乙酰化仅按实际位点来源的GeneID集合唯一且无缺项时填写；候选/来源行在现有preflight.json与module.json的geneid_annotation_audit中记录，参考记录问题继续见整理明细.csv。

DAVID主界面和预设提交类型只保留RefSeq和GeneID；旧Symbol预设只读载入保留原值并显示migration_note，运行/保存须重新选择，不改写历史。历史图形的原分析类型记录与通路成员名称导出仍可读。预处理结果模式直接读取NCBI GeneID列，不再要求历史注释阶段；原结果定位、完成状态、哈希、物种、有效性及去重校验保留，背景通过原table_for读取All/All_Filtered，不取上下调并集。旧历史注释来源仍保留原Annotation status规则；缺列不猜测或切换类型。自定义模式直接合法GeneID无需历史目录。

## 数据接口与失败续跑

独立基因集由 `david_custom` 本地直接读取全部所选编号，`david_custom_ui` 提供DAVID页与批次行共用的选表/选列/预览。`analysis_mode=preprocessed` 保留原来源校验；`custom` 不调用预处理定位器，直接合法编号不要求映射。编号类型转换和条件筛选已移除；格式检查、规范化和去重自动保留。含旧转换/非空条件的配置只保留阻止提示，须外部处理后重新提供并预览。`run_david_analysis` 只在输入选择阶段分支，随后共享原SOAP请求、背景核对、Chart解析、FDR单位、Excel导出及GO/KEGG渲染。集合名称通过set_name传递，direction=custom，不作为上下调结果。

BatchItem新增 gene_set_name、foreground_file、background_file、gene_set_inputs；最后一项为每行JSON导入设置，可含粘贴数据。预设 david_settings.custom_rules 只保存选表选列等导入缺省规则，不保存路径、粘贴内容或集合名称。导入/导出、项目收集、路径映射及输入快照识别该行设置；严格续跑仍核对输入、配置、软件与成功输出，补图复用已有富集而不再提交。import-preview.json、前景/背景导入审计和提交CSV保存在本次富集目录，预览确认指纹用于发现后续文件或转换内容变化，不把外部列表绑定至某个预处理来源。background_mode以行内明确值优先，预设仅提供缺省；项目恢复采用页面明确保存的背景方式，避免旧编辑器草稿覆盖实际选择；仅source背景使用专用source_dir/source_dataset并调用原select_table。UI前景/独立背景不含转换与条件控件；预览指纹与实际内容复核保留，粘贴从首条按无表头唯一列读取。

自定义模式完成原有编号识别、物种和背景确认后，直接设置分类并执行富集。映射比例及物种识别数量继续记录，本地导入/规范化审计保留，不把上传编号数当成基因数。认证邮箱只由本机偏好/显式参数传入。打包验证入口支持显式回环SOAP夹具，并在verification.json标注offline-local-fixture；公开示例真实在线验证单独标记real-online-public-demo，认证不写入请求清单。两者不得混称。

`david_timing` 只观察现有调用：接口计时包围 `DavidSOAPClient.call`，不改顺序、超时、重试、取消检查或参数；单调时钟计算秒数，本地带时区时间只作起止标记。每个新DAVID目录写 `david-timing.log`，双方向及批次父任务聚合本次实际执行记录；复用的成功步骤不重写、不重计。日志完成后才进入输出哈希/检查点，失败仍保留已刷盘的起止和汇总。侧栏用主线程250ms刷新等待秒数、请求结束状态，不估算完成百分比。异常仅记录类型，不复制响应或参数；原有详细错误处理保留。

DAVID 的 `connection_mode` 取 `system` 或 `direct`，由单次和批处理界面显式传入共享 SOAP 客户端。直连仅给该客户端安装空 ProxyHandler，保留 cookie 会话和默认 TLS 证书校验，不改全局 opener、环境变量或 Windows 代理。参数进入模块记录、预设及检查点；旧配置缺项默认 system。续跑恢复记录中的方式，严格缓存校验规则保持不变。测试接口和正式分析共用客户端；测试仅验证有效编号类型，不上传实验列表，也不把 Authentication Failed 当成成功的类型列表。

新预处理结果的 `analysis-data.json` 使用 schema_version=1，声明数据类型、逻辑用途、相对文件/工作表、表头和 SHA256。旧结果由版本零适配器只读载入；未知版本或文件变化应停止，不回写补齐旧结果。逻辑表映射见[方法文档](METHODS.md#标准结果接口)。

单次分析与批处理调用 `preprocess_summary.render_preprocess_summary` 生成预处理汇总图。它通过原矩阵绘图入口在本次汇总目录下输出两张样本质控图，批处理的图形输出归入现有汇总检查点并与统计结果独立记录。批处理仅在独立绘图使用同一输入和强度层级时跳过对应自动图。

`resume.json` 是预设批处理和 DAVID 双方向任务的检查点，每个完成步骤后原子保存。预设页从当前项目索引定位未完成批次，最近任务详情可以直接关联相应检查点。续跑恢复原输入、参数和任务模式，核对引擎签名、输入内容和成功输出，再复用通过校验的步骤。每次创建新运行目录。邮箱不进入检查点。

旧结果没有检查点、输入/参数/引擎改变、输出丢失或改变时，应开始新任务。新任务会引用旧成功结果，因此不得随意清理被引用目录。DAVID 只重试未完成方向，不自动重复上传；成功方向保持原分析时间，新方向采用当前响应，服务数据库更新可能带来时间差异。准备列表不算在线完成。

“修改参数并补图”是独立受限入口：读取批次检查点，要求批次行、模块和计算规则保持一致，只接受绘图参数变化；校验并复用成功预处理、富集及未改变的图形。该入口可读取旧版本完整结果，跳过原始整理及其原始文件扫描，不执行缺失的计算阶段、不提交 DAVID。每次输出新目录，旧记录不回写。严格“继续未完成”仍保留引擎、输入与配置一致性检查。

预设 schema 7 保留 1–6 版本读取和已移除注释阶段迁移；用户预设更新/删除只操作预设JSON，旧文件备份在 presets/.history。内置模板可隐藏并恢复，批次行与配方分开。新配方嵌入已有CSV分组规则；MaxQuant 各来源可带每行样本分组覆盖。所有任务写 preset.json、batch-details.json、运行详情.html 和原始详细日志，空筛选状态不写成异常。

独立绘图工作台的多图队列尚未接入检查点；需要续跑的组合可走预设。移动目录或更新软件也可能使既有检查点不再满足严格复用条件。

## 如何扩展模块

React 运行侧栏从桌面接口接收运行事件。计数进度用于已知实际总量的步骤，阶段事件用于显示当前位置。扩展运行器时应保留取消、错误与终止状态，并从可见日志中排除邮箱等认证信息。预处理柱图复用已完成统计的计数，预设中独立保存柱图检查点，补图不能重新计算或替换上游统计结果。

| 接入层 | 必须实现并注册的内容 |
| --- | --- |
| 原始结果来源 | PreparationSource：定位方式、输入类型、通用设置、分组及来源恢复 |
| 整理数据类型 | PreparationDataset / PreparationRunner：识别器、真实运行器、独立参数、SampleRule、PreparedOutput |
| 图形能力 | DatasetSpec / DatasetAdapter / ChartSpec：来源字段、实际 runner、真实支持的参数和图形集合 |
| 模块规范 | ModuleContract 的 InputSpec / OutputSpec / ParameterSpec：版本、方法、边界及依赖 |
| 预设自动衔接 | StageSpec 的 required_inputs、produced_inputs、执行器，并补齐批次字段和界面 |

整理注册入口在 `preparation_builtins.register_builtins`，由 default_registry 显式调用，不执行任意目录中的插件脚本。新来源/组学先验证实际运行器，再开放能力；仅添加标签不代表支持统计。

整理参数分别存放在 source_options 与 dataset_options[dataset_key]，同名参数不跨类型覆盖。PreparedOutput.role 声明用途，pipeline_input 将实际产物交给匹配下游。缺少文件、路径越界或输出冲突不得发布成功。

自定义图形运行器签名为 `runner(chart_key, source_dir, settings, cancel_event=None)`，返回 RunResult。当前共享图形类型可以复用控件，不能复用不适合新组学的算法。更新时同步模块帮助、方法说明及契约验证。

## 测试

先跑受影响模块的测试，再在涉及共享接口时跑完整集。测试 DAVID 使用模拟服务和本地 Chart；真实实验列表的上传范围须另行获准。

```powershell
Set-Location (Join-Path (git rev-parse --show-toplevel) 'plugins/ProMS-PASS')
$env:PROMS_PASS_USER_SETTINGS = Join-Path $env:TEMP ('proms-test-' + [guid]::NewGuid().ToString() + '.json')
& '.\.venv\Scripts\python.exe' -X utf8 -m unittest discover -s tests -v
```

Python 测试覆盖 React 桌面接口和后端工作流。实际桌面界面验收使用 WebView2 窗口，另行记录界面检查和程序退出结果。

R 边界测试直接用已配置的 Rscript 执行，如 `tests/test_proteomics_edges.R`、`test_acetyl_edges.R`。完整 Excel 数值回归工具为 `tests/check_reference.py`、`check_acetyl_reference.py`，需要其对应输入，不能拿别批数据的行数充当期望值。

测试样例应为合成或经授权的小数据；`tests/fixtures/plot-contrast.csv` 用于检查样式与统计分离，不是论文定稿。记录输入哈希、参数、实际输出和失败/取消状态；视觉修改检查 PNG 及渲染后的 PDF，而不只检查文件存在。

## 构建与发布

从已提交且干净的统一主线构建。先按上文用 `npm ci` 和 `npm run build` 在当前组件的 `frontend` 目录重建界面。复用已准备的隔离运行时，显式指定本次构建的前端和新的输出目录，避免沿用旧界面。首次准备环境见下文 `packaging/prepare_windows.py` 的说明。

```powershell
# 在组件目录运行，$BuildRoot 和 $OutputRoot 分别指向已准备的环境和新的输出位置
& (Join-Path $BuildRoot 'build-env/Scripts/python.exe') .\packaging\build_portable.py --root $BuildRoot --output-root $OutputRoot --frontend .\frontend\dist
```

核对 `release/ProMS PASS/RELEASE.json` 的版本与 `source_commit`，用独立的 `PROMS_PASS_DATA_DIR` 运行新 EXE 的 `--verify-portable` 和 `--verify-portable-ui`，检查退出码及验证记录。保留旧安装、历史记录和预设。禁止把用户偏好、邮箱、实验输入和结果打入发布包。

正式发布遵循仓库根目录 README 的“开发与正式发布”，使用 `scripts/release_tool.py proms-pass` 并传入 `--proms-package`。只在用户要求发版时发布。历史包和标签保持原样，不补写提交号。

## 验证基线与待办

### 2026.11.11 本地 Windows x64 便携候选包

`2026.11.11.1` 便携界面不显示 R 配置、环境检查或诊断控件，运行时自动使用随包 R；不启动额外环境诊断。已有自定义 R 路径仅在便携运行的内存配置中忽略，不回写原偏好。源码开发模式保留手动环境工具。右下角软件版本来自 `app/version.py` 的 `APP_VERSION`；同值写入 EXE 的 FileVersion/ProductVersion 及 RELEASE.json。可使用 `build.ps1 -BuildRoot <已准备目录> -OutputRoot <新的产物目录>` 复用锁定构建环境并保留旧包。

`packaging/prepare_windows.py --root <新的构建目录>` 在显式目录准备隔离解释器、构建虚拟环境、R、R 库、Node.js、前端和离线界面组件。`runtime-lock.json` 固定运行环境和全部 R 二进制/源码的 URL 与 SHA256；`python-windows-lock.json` 和 `requirements-windows.lock` 固定 Python 全部依赖及 PyPI SHA256。准备过程不使用现有 `.venv`、`.Rlib`、`node_modules` 或个人 R 库；源码默认配置及计算方法不改。

准备后运行 `packaging/build.ps1 -BuildRoot <同一目录>`。构建器使用该目录的 `build-env`，将前端 dist、应用模块、Python 依赖、R 与锁定的 R 包、.NET Desktop 和固定 WebView2 放入 `release/ProMS PASS`。现有 release 目录存在即停止。软件默认进入 React 桌面，`--page batch` 直接进入批处理页。

Python 3.13.17 的 pathlib 扫描会先字符串化目录，结果路径适配因此在 `__fspath__`、目录遍历及 glob/rglob 的 I/O 边界保留 Windows 扩展路径前缀；此变更不涉及统计计算。pywebview 6.2.1 使用随包 .NET 8，加载官方 .NET Core WebView2 SDK 1.0.4314.35 程序集；`pywebview_coreclr.py` 仅在隔离构建环境把旧私有反射目录选择改为公开 `FolderBrowserDialog` 单目录接口，符合本软件 `allow_multiple=False` 的调用契约。补丁及原许可随包保留。

EXE 启动时固定包内 R/.Rlib、.NET 和 WebView2 路径，禁用个人 R 启动配置及 Python 用户包目录。Windows 10 下仅对解压目录内 WebView2 授予要求的 AppContainer 读取执行权限。用户数据写入 `%LOCALAPPDATA%/ProMS PASS Portable`。前端仅使用本地资源。分发支持本机 Windows 10 22H2/Windows 11 x64、中文和空格路径，要求本机磁盘路径。

`--portable-self-test <输出JSON>` 检查包内真实版本、R 包及 writexl 接口；`--verify-portable <全新可写目录>` 生成专用合成蛋白/乙酰化数据，实际运行 R 预处理、R 火山/热图、Python PCA，并检查受控中断、只续跑失败步骤、补图、真实 R 子进程取消及原输入 SHA256。`--verify-portable-ui <输出JSON>` 用随包 .NET/WebView2 打开真实 React 批处理页，核对 DOM 后正常关闭。这些开关只在显式验收时使用，不参与日常分析。R 及 R 包精确对应源码和许可证随包携带，不分发实验输入、原结果、用户预设、缓存、邮箱或认证信息；示例仅包含空批次模板和公开的合成火山图模板。

本轮冻结 EXE 在清理开发 PATH/环境变量后的本机检查已通过：两组学 R 预处理、R/Python 绘图、批处理、取消、续跑、补图、原输入哈希不变，以及真实 GUI 初始化。另执行原 R 蛋白/乙酰化边界检查；Python 结果库的长路径测试在 3.12/3.13 均通过。ZIP 解压迁移、CRC、文件清单与校验值以随包 verification 和 RELEASE.json 为准。**无可用干净 Windows 虚拟机或 Sandbox，本轮干净系统验收为 NOT_RUN**；本机隔离测试不能替代该项。网络 DAVID 本轮未重做真实在线提交；数字签名/SmartScreen 的独立发行信任尚未配置。

独立基因集当前验收直接导入所选列全部编号、粘贴自动唯一列、三种独立背景及行内背景优先、问题提示和旧功能阻止。此前条件筛选/转换的验收仅属于旧版历史，不再是当前能力。真实在线仅使用官方公开示例GeneID 2919、6347、6348、6364；服务返回识别信息及GO/KEGG后复用原R绘图。离线SOAP夹具与真实在线记录分开，新EXE实际工作流、界面与固定入口及当前测试数以本版verification为准，不把模拟响应作为真实结果。

目录改版阶段的验收覆盖真实R单次分析、同名多比较完整流程、上下调富集及GO/KEGG绘图、失败续跑、项目包迁移；离线DAVID响应用于目录验收，不代表重新完成在线服务测试。旧成功结果逐文件哈希保持不变；九象限单表Excel及图集链接一并检查。新版EXE与源码逐模块校验并执行同名多比较流程，完整回归数字和界面/固定入口验收以本版 `verification` 为准。

`v2026.10.29.1` 已完成388项Python回归（无失败、错误或跳过）和5组R检查。Decoy修复已核对真实输出的1,194条诱饵明细及427,645条保留观测，原始输入校验不变；网页总览位于本次输出目录、中文命名和旧结果只读浏览均有针对性验证。EXE内嵌代码、数据文件与启动验收见本版随包verification和package_validation.json。没有据此重新声称全部真实图形或在线富集已验收。

`v2026.10.28.1` 的保存记录：364 项测试通过，61 个打包模块与 187 份源码核对，便携 EXE 启动/正常退出及 ZIP 校验通过。这些数字属于该发布，不代表本次文档整理重新做了全部测试。

核对代码目录有 24 类绘图加 1 项位点统计；该发布 `verification/real-plots.json` 实际记录 23 类图形，未包含 `acetyl_heatmap_six`。因此“23 类验证通过”不能写成“所有支持图形均已验证”。其他历史数字也只描述对应输入和版本。

| 后续事项 | 当前边界 |
| --- | --- |
| 补齐真实图形验收覆盖 | 补验 acetyl_heatmap_six，并比较图形目录与验证清单 |
| 样本数量通用化 | 蛋白组预处理支持两组设计；乙酰化和现有矩阵/联合图仍受六样本要求限制 |
| 新组学 | 泛素化未接入真实整理/统计；需分别实现并验证 |
| 固定发布流水线 | 将临时日期脚本转为可重复使用的版本/打包/校验流程 |
| 更多续跑范围 | 独立多图队列尚无检查点，迁移或升级后的缓存也不自动放宽复用 |

实验设计图、Figure 拼版、PDB 模型和代谢通路图此前按用户要求跳过。LOC 名称推断任务已移除，不能按旧路线图重新加入；MaxQuant 同版参考匹配和历史核验结果只读兼容仍保留。

## 文档维护

新功能更新对应核心文档和 CHANGELOG，不为每次迭代增加一份专题 MD。新增大型独立文档前先确认确有独立维护需要。历史数据、旧版测试和归档不能写成当前验收结论；统计规则以代码、方法文档和本次输出参数共同核对。文档合并后检查相对链接和打包引用。

本版计时验收使用受控延迟、超时/解析失败、取消和本地SOAP模拟响应，源码及新EXE验证与真实在线分析区分；此次未重新执行真实在线DAVID。固定响应Excel逐单元格、CSV逐字节与改前对照，验证计时不改变结果。回归数量及界面、包内源码和入口证据见当前发布包verification。

## 全模块运行计时

沿用`david_timing`的Session、span、单调时钟和runtime_progress事件队列，未另建计时框架。`output_session`覆盖全部已接入运行器；目录分配时绑定新日志；对原脚本要求空目录的R入口先缓冲记录，结束或失败后落盘，已存在的批次父日志仍实时接收子记录。输入验证失败也在本次独立运行记录中保留定位。DAVID旧装饰器与相同入口去重，保留请求顺序和原逐接口记录。Python计算、读取和导出只在实际函数边界计时；R启动/等待边界与现有PROMS_PROGRESS消息由原执行线程观察，接收消息的时间区间不是R内部函数的精确CPU耗时。没有细分信号的模块只记录整体，不估算完成百分比。

日志每条包含父记录、层级和包含耗时；自身耗时扣除直接子记录。模块、R进程、步骤和接口按类别汇总，包含耗时不跨层相加。批次按比较范围向下传递，GUI任务汇总还覆盖图集与网页导出。成功模块的计时在返回结果、生成检查点之前完成；续跑仅在新任务记录reused/skipped/blocked，执行耗时为0，原结果与原日志只读。

项目包导出使用独立技术运行记录，导出包内容及格式保持不变。计时仅存标识、受控阶段名称、状态和异常类型，不复制函数参数、请求正文或完整数据。测试与本地SOAP/R验收使用独立目录，模拟服务和真实在线服务明确区分；本版实际覆盖与数量以发布包verification为准。

## MaxQuant输入快照依赖

`resume_store.batch_input_snapshot`仅对已实现的MaxQuant内置蛋白组/乙酰化整理计划投影输入，复用当前流程的active_row和分源计划/覆盖设置。目录候选优先级与原读取器一致，记录更高优先级位置的关键表存在/缺失，以及所选txt目录中的两种表（已有另一组学表头仍参与样本/输入选择）、evidence.txt、peptides.txt。来源reference/source_manifest.json、实际FASTA候选、自动参考元数据/注释和显式参考路径进入依赖；无关质谱和中间文件不按扩展名排除，而是根本不属于当前读取依赖。显式选择任何扩展名的外部文件仍校验。非MaxQuant/扩展适配器及其它目录的递归快照保持原行为。

每次重新发现文件和选择路径，新增可选表、缺失有效输入、候选优先级或FASTA选择变化会改变快照；相关文件仍使用SHA256。来源路径保留在原配置及新增input-snapshot.json。配置、输入、引擎与成功输出检查点的严格相等/完整性规则不变，旧检查点只读，不自动降级或改写为新依赖集合；旧版本引擎仍不能直接严格续跑，新结果可按原入口读取或补图。

缓存只附着于现有执行会话，存文件身份/大小/mtime/ctime与已经计算的SHA256，命中前核对当前文件状态，哈希前后状态变化则报错。下一任务总是建立新缓存，因此即使有效输入被替换为相同大小和修改时间，跨任务校验仍重读内容并阻止错误复用。仅输入快照、自动参考初检和整理输入初检共用缓存；原始输入/副本收尾一致性复核、成功输出校验及引擎校验仍按原流程读取内容，不复用输入缓存。原始统计、Excel和绘图实现不变。

计时复用david_timing/runtime_progress：依赖发现、输入SHA256的文件数和字节数分步记录，具体哈希读取次数/字节/耗时及缓存命中写入input-snapshot.json，不含数据正文、编号列表或认证邮箱。历史pro1启动到整理约100.4秒的间隔没有独立哈希日志；发布证据将历史间隔与原版只读复测的哈希/遍历耗时分开。性能对照使用同一只读源，普通OS缓存条件，不承诺其它机器或完整分析同比提速，不重复提交DAVID。实际数值与EXE启动/分析/续跑证据以本版verification为准。


## 肽段明细导出与分段计时

`PeptideDetails.append_to`保持evidence逐行生成、逐行写入。使用单调的perf_counter累计每次next的“evidence读取及行处理”和每行单元格构造/append的“单元格构造及工作表写入”；两项互斥、包含于流式父步骤，不包含后续save。剩余控制和低频侧栏消息计入父步骤墙钟；不会逐行写日志。每万条观测更新真实已写数量和累计耗时，不估计百分比。`_workbook`单独记录“MaxQuant工作簿压缩保存”，包括流式工作表收尾、ZIP压缩及文件写入，不能解读为纯压缩CPU耗时。失败/取消也记录已累计阶段时间。

普通数值和已校验的普通字符串直接交给openpyxl原write-only绑定；所有字符串仍校验控制字符与32767长度。以等号开头或属于Excel错误标记的文本显式保持s类型，None保持原显式n类型空白节点，表头样式与其它格式不变。不复用带坐标的Cell。候选成员解析和确定性注释查询仅在本次PeptideDetails实例缓存，最多各1024项；候选原字符串超过4096字符不缓存，仍完整解析和校验。数字范围、缺失规则、代表蛋白和唯一性关联未变。

性能证据以同一只读MaxQuant输入、相同配置的本次原实现与新实现实际导出为准。两个进程分别测量Windows PeakWorkingSetSize（Python主进程峰值工作集，不包含R子进程），普通系统缓存条件；测量代码只累计阶段，不逐行刷日志。完整工作表XML及styles/workbook/关系元数据对照同时覆盖值、类型、坐标顺序、工作表名称和格式，下游预处理Excel另行比较。历史204.5秒不作为本次对照；本版未改变ZIP压缩参数，未重复提交DAVID。精确结果与EXE实际验收见verification。


## 通用矩阵图的文件适配

matrix_input / matrix_input_ui复用现有独立表格读取器与图形工作台，负责显式选表/列/分组和尺度校验。CustomMatrix是纯文件输入，不是RunResult，不带伪造的预处理完成状态。Python三个计算模块在输入边界分支，数值计算共用原实现；两类R热图将已校验文件映射为临时matrix/samples/source CSV，gm_read_custom只构造同一个gm_heatmap需要的source结构，gm_select_de/gm_heatmap/gm_save保留原算法。自定义来源只在新图形结果run_info中追加标记和来源SHA256，未写入任何输入目录。

GraphParameter新增matrix_source、matrix_import，后者只保存规则，不保存路径；批次新增protein_matrix_file、acetyl_matrix_file及matrix_inputs（按图形键逐图覆盖规则），编译依赖只要求当前来源需要的文件。旧配置默认本软件分析结果。文件路径在active_row解析为绝对路径以纳入既有输入快照，SHA256任务缓存与MaxQuant性能优化不变；matrix_inputs不含路径，项目包直接复用现有路径收集与迁移。

同一输入文件可用不同工作表/列分别提供PCA、质控和热图数据；乙酰化PCA、QC和热图的原数据宇宙不强行合并。实际导入快照保留原始编号、标签、所选样本、FC/P和原行号，plot_data.csv仍为实际绘图数据。计时通过原output_session/timed_step，图集/网页以source_mode标注自定义文件。失败续跑仍校验输入内容、规则、引擎与成功输出；旧结果不改写。发布验收覆盖两组学十项图的原目录模式数值与PNG像素对照、CSV/TSV/非首表、错误定位、批处理及续跑；准确数量与EXE/UI证据见本版verification，不将本地合成数据当作真实生物学分析。

## 绘图工作台的输入作用范围与任务状态

工作台以(dataset, chart, source_mode)保存具体文件/目录覆盖及各来源草稿；chart_settings只保存可复用规则，项目graphs.chart_sources保存路径。旧项目仍可继承原组学默认路径，并在摘要标明继承；用户单图编辑后不回写默认路径或其它图。顶部来源只作用于当前编辑图；批量导入先确认明确目标，替换文件、选表列映射、尺度/分组和适用的热图FC/P设置。data_workflow的chart_sources在输入边界按图传递，检查与运行记录使用同一份有效来源；计算和样式内核不变。

BatchItem.matrix_files是按阶段键保存的每图路径JSON，与matrix_inputs规则分开；未覆盖的旧行使用protein_matrix_file/acetyl_matrix_file。只有当前组合实际使用的覆盖进入active_row，全部被覆盖的默认文件不参与执行。现有输入快照仅增加对该路径JSON的发现，迁移/项目包/严格续跑同步解析，不改SHA256、任务缓存、输出校验或引擎规则。

专项页新任务清空result、result_entry、PNG和旧文件操作；异常只展示本次状态与可定位的任务目录、原因/日志。取消按共享事件显示“已取消”；正常empty outcome沿用后端成功计算状态，在UI显示无符合条件条目，记录筛选条件。部分结果保留原status及本次成功图片；旧结果不删除。附件用可滚动列表保留原文件访问，主预览不再为每个附件新增按钮。表单滚轮绑定限定于本表单，图片缩放保持原处理。

本轮证据分别记录修改前的受控回归复现、本地合成数据数值/图片对照和实际Windows EXE/GUI操作；测试数量和未覆盖范围以本版verification为准。不重复提交DAVID，不把受控失败或合成数据称为真实在线实验。

绘图结果区另保留不可被输入提示覆盖的本次任务标识。矩阵文件、选表或规则变更立即清空过期预览，必须重新校验后采用。

未完成批次入口按当前项目索引定位；多批次显示名称、时间与未完成步骤。恢复原检查点的输入和实际参数，不使用当前草稿；成功DAVID及GO/KEGG方向分别校验复用，续跑新建目录。引擎变化（包括旧版任务升级后）仍拒绝严格续跑，须保留原软件处理或开始新任务。结束摘要、最近任务与网页读取同一方向明细，网络超时不作为正常空结果。

中断补图续跑在预设加载后恢复原补图来源及布局；新任务先清除本次旧摘要和文件入口。启动校验失败使用本次任务的错误日志，未生成日志时禁用入口并说明，取消单独显示。

