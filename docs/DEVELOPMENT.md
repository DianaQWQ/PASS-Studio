# 开发与项目交接

返回[使用入口](../README.md)；算法与筛选见[方法文档](METHODS.md)；变更见[版本记录](../CHANGELOG.md)。修改前先读[AGENTS.md](../AGENTS.md)。本文合并原开发目录说明、架构、扩展接口、结果管理、路线与验证入口。

## 接手项目先看什么

1. 确认工作目录是 `D:\ProMS PASS\workspace`，而非只读参考 `C:\Users\dianaqwq\OneDrive\shiyan\毕设\figure`。
2. 读取 AGENTS、README，再按任务查本文或 METHODS。历史文档和实验脚本不能代替当前需求。
3. 查看本地 Git 改动及用户正在进行的工作，不覆盖其他对话的未提交内容。修改前备份要改的文件。
4. 明确改的是输入适配、统计、绘图还是界面；只改视觉不改 FC/P、样本筛选或基因集合。
5. 用对应测试验证，保留来源和输出校验。需要打包、切换软件入口、推送或发布时，应在用户授权范围内进行。

## 版本与本地位置

本版为 `v2026.11.03.4`，目录 `2026-11-03-david-timing`；验证后才切换固定入口。源码基线与工作区逐文件校验见随包 `RELEASE.json`、`verification/source-sha256.json`，未提交改动如实记录。版本以 `current-release.txt` 和验证证据为准。

| 位置 | 用途 |
| --- | --- |
| `D:\ProMS PASS\workspace` | 唯一日常源码/Git 仓库，远程为私有 `DianaQWQ/ProMS-PASS` |
| `D:\ProMS PASS\.venv` | 保留的开发环境；workspace 的 `.venv` 指向此处 |
| `D:\ProMS PASS\releases` | 每版独立程序、便携/源码 ZIP 和验证记录；本版目录为 `2026-11-03-david-timing` |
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
| 桌面状态和导航 | `app/main.py`、`workspace_ui.py`、`project_files.py` |
| 通用上游整理 | `app/preparation.py`、`preparation_builtins.py`、`preparation_ui.py` |
| MaxQuant 解析、参考及肽段明细 | `app/maxquant_import.py`、`maxquant_reference.py`、`maxquant_peptides.py` |
| 导入和运行前检查 | `app/input_import.py`、`input_ui.py`、`preflight.py`、`sample_display.py` |
| 两类预处理 | `app/proteomics.py`、`acetylation.py` → `scripts/` → `R/proteomics.R`、`acetylation.R` |
| 模块契约和数据接口 | `app/module_contracts.py`、`analysis_data.py`、`result_sources.py`、`xlsx_reader.py` |
| 图形目录与数据能力 | `app/graphs.py`、`data_workflow.py`、`graph_ui.py` |
| Python 矩阵计算/绘图 | `app/pca_compute.py`、`rsd_compute.py`、`pearson_compute.py` 及对应 style 文件、`pca_vector.py` |
| R 图形桥接 | `app/graph_matrix.py`、`graph_joint.py`、`graph_site.py`、`graph_external_venn.py`、`graph_enzyme.py`、`enrichment_r.py` |
| DAVID | `app/david_custom.py`、`david_custom_ui.py`、`app/david_analysis.py`、`david_timing.py`、`david_inputs.py`、`david_pair.py`、`david_connection.py`、`david_email_settings.py` |
| 预设和续跑 | `app/presets.py`、`preset_ui.py`、`resume_store.py` |
| 统一流程与预设管理 | `workflow_config.py` 编译唯一依赖计划；`workflow_editor.py`、`workflow_inputs.py`、`preset_management.py` 管理界面与配方 |
| 蛋白组复用与反馈 | `protein_reuse.py` / `_ui.py` 核对样本身份；`batch_feedback.py` 提供运行/最近任务/HTML反馈 |
| 论文样式 | `app/paper_style.py`、`paper_style_ui.py`、`R/paper_style.R` |
| 结果、预览、帮助 | `app/results_library.py`、`output_paths.py`、`recent_results_ui.py`、`results_history_ui.py`、`zoom_preview.py`、`module_help.py`、`help_ui.py` |

`R/` 主要放统计和 R 绘图，`scripts/` 是命令行入口，`config/` 放默认配置与参考登记，`tests/` 放隔离测试/回归工具，`packaging/` 放 PyInstaller 配置和构建入口。旧 `maxquant_ui.py` 为兼容代码，新整理功能维护通用 preparation 界面。

## 环境与源码运行

本机从源码启动：

```powershell
Set-Location 'D:\ProMS PASS\workspace'
& '.\.venv\Scripts\python.exe' -m app.main
```

开发机需要带 Tkinter 的 Python 和 64 位 R。Python 构建依赖以 `packaging/requirements-build.txt` 为准；R 用到 readxl、writexl、ggplot2、ggrepel、pheatmap、gtable。`.Rlib` 为本地 R 包，不纳入 Git。需要时使用 `PROMS_PASS_RSCRIPT` 指定 Rscript，`PROMS_PASS_R_HOME` 指定打包用 R 安装根目录。

新机器在自己的源码目录建立环境，不覆盖本机共享 `.venv`：

```powershell
python -m venv .venv
& '.\.venv\Scripts\python.exe' -m pip install -r '.\packaging\requirements-build.txt'
```

不要仅靠文档中的旧绝对路径推断本机已安装位置。配置模板中，sample-design.csv 管分组，analysis-defaults.csv 管蛋白组统计，plot-starter.csv 是原有火山图起始样式；新图形参数来自共享目录。分析配置和视觉配置分开使用。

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

一键批处理完成登记后，“查看结果网页总览”只打开当前 batch_entry.folder 内的 `结果说明.html`，不回退到软件目录、技术runs或其他预览位置；打开动作在Tk主线程执行。可勾选结束后自动打开，此选项只影响查看，不进入分析预设或续跑参数。新运行开始清空旧入口，网页缺失或登记失败时禁用按钮并保留计算结果；全部失败但已写出批次CSV时仍可登记失败总览，不能显示成成功。取消并关闭软件时不自动打开浏览器。

`RunResult` 包含 run_dir、metrics、files、log。只有阶段、状态、必需输出和来源校验满足要求，才可交给下游。`run_info.tsv` 记录阶段/状态及来源哈希；`module.json` 保存模块契约与有效参数；preflight/quality 报告、输入快照、审核表和图形导出记录随实际任务保存。

结果定位器允许选择唯一匹配的任务根、完整结果或模块目录；有多个同阶段候选时要求用户明确选择，不猜最新一项。新运行启动后清除本阶段旧界面结果，失败时不让“本次结果”误用上一次产物。

便携版位置偏好：`%LOCALAPPDATA%\ProMS PASS\workspace-settings.json`。DAVID 邮箱独立保存在同目录的 user-preferences.json，只供本机使用，不能进入预设、项目或发布包。源码版偏好和默认项目结果位于 RUNS_DIR 的上级位置，具体遵循当前代码。

`.proms.json` 保存界面状态和文件引用，不等于包含所有数据。`.promspack` 项目包可选择包含输入，收集当前项目实际引用的文件并逐文件校验；导入创建新目录，拒绝越界、重复和链接，限制 8 GiB / 100000 文件。relocation.csv / path_relocation 负责迁移后的路径解析，不改写旧统计表和 run_info。

最近结果只显示当前项目最近 10 项，无自动过期清理。高级管理的旧记录导入是显式动作；原位索引仍依赖原路径。复制图片不能替代完整运行目录备份。换结果根目录只影响后续任务。

## 数据接口与失败续跑

独立基因集由 `david_custom` 本地读取和声明式条件筛选，`david_custom_ui` 提供DAVID页与批次行共用的选表/选列/预览。`analysis_mode=preprocessed` 保留原来源校验；`custom` 不调用预处理定位器，直接合法编号不要求映射。转换可用已验证结果或同Taxonomy ID且校验通过的本地参考，歧义不猜测。`run_david_analysis` 只在输入选择阶段分支，随后共享原SOAP请求、背景核对、Chart解析、FDR单位、Excel导出及GO/KEGG渲染。集合名称通过set_name传递，direction=custom，不作为上下调结果。

BatchItem新增 gene_set_name、foreground_file、background_file、gene_set_inputs；最后一项为每行JSON导入设置，可含粘贴数据。预设 david_settings.custom_rules 只保存选表选列、条件、转换方式等规则，不保存路径、粘贴内容或集合名称。导入/导出、项目收集、路径映射及输入快照识别该行设置；严格续跑仍核对输入、配置、软件与成功输出，补图复用已有富集而不再提交。import-preview.json、前景/背景导入审计和提交CSV保存在本次富集目录，预览确认指纹用于发现后续文件或转换内容变化，不把外部列表绑定至某个预处理来源。

自定义模式完成原有编号识别、物种和背景确认后，直接设置分类并执行富集。映射比例及物种识别数量继续记录，本地导入/转换审计保留，不把上传编号数当成基因数。认证邮箱只由本机偏好/显式参数传入。打包验证入口支持显式回环SOAP夹具，并在verification.json标注offline-local-fixture；公开示例真实在线验证单独标记real-online-public-demo，认证不写入请求清单。两者不得混称。

`david_timing` 只观察现有调用：接口计时包围 `DavidSOAPClient.call`，不改顺序、超时、重试、取消检查或参数；单调时钟计算秒数，本地带时区时间只作起止标记。每个新DAVID目录写 `david-timing.log`，双方向及批次父任务聚合本次实际执行记录；复用的成功步骤不重写、不重计。日志完成后才进入输出哈希/检查点，失败仍保留已刷盘的起止和汇总。侧栏用主线程250ms刷新等待秒数、请求结束状态，不估算完成百分比。异常仅记录类型，不复制响应或参数；原有详细错误处理保留。

DAVID 的 `connection_mode` 取 `system` 或 `direct`，由单次和批处理界面显式传入共享 SOAP 客户端。直连仅给该客户端安装空 ProxyHandler，保留 cookie 会话和默认 TLS 证书校验，不改全局 opener、环境变量或 Windows 代理。参数进入模块记录、预设及检查点；旧配置缺项默认 system。续跑恢复记录中的方式，严格缓存校验规则保持不变。测试接口和正式分析共用客户端；测试仅验证有效编号类型，不上传实验列表，也不把 Authentication Failed 当成成功的类型列表。

新预处理结果的 `analysis-data.json` 使用 schema_version=1，声明数据类型、逻辑用途、相对文件/工作表、表头和 SHA256。旧结果由版本零适配器只读载入；未知版本或文件变化应停止，不回写补齐旧结果。逻辑表映射见[方法文档](METHODS.md#标准结果接口)。

`resume.json` 是预设批处理和 DAVID 双方向任务的检查点，每个完成步骤后原子保存。手动续跑恢复原输入和参数，核对引擎签名、输入内容和完成输出，再复用成功步骤；每次创建新运行目录。邮箱不进入检查点。

旧结果没有检查点、输入/参数/引擎改变、输出丢失或改变时，应开始新任务。新任务会引用旧成功结果，因此不得随意清理被引用目录。DAVID 只重试未完成方向，不自动重复上传；成功方向保持原分析时间，新方向采用当前响应，服务数据库更新可能带来时间差异。准备列表不算在线完成。

“修改参数并补图”是独立受限入口：读取批次检查点，要求批次行、模块和计算规则保持一致，只接受绘图参数变化；校验并复用成功预处理、富集及未改变的图形。该入口可读取旧版本完整结果，跳过原始整理及其原始文件扫描，不执行缺失的计算阶段、不提交 DAVID。每次输出新目录，旧记录不回写。严格“继续未完成”仍保留引擎、输入与配置一致性检查。

预设 schema 7 保留 1–6 版本读取和已移除注释阶段迁移；用户预设更新/删除只操作预设JSON，旧文件备份在 presets/.history。内置模板可隐藏并恢复，批次行与配方分开。新配方嵌入已有CSV分组规则；MaxQuant 各来源可带每行样本分组覆盖。所有任务写 preset.json、batch-details.json、运行详情.html 和原始详细日志，空筛选状态不写成异常。

独立绘图工作台的多图队列尚未接入检查点；需要续跑的组合可走预设。移动目录或更新软件也可能使既有检查点不再满足严格复用条件。

## 如何扩展模块

运行侧栏通过线程安全事件传递后端阶段及代码位置，界面在Tk主线程消费。计数进度只用于已知真实总量的步骤，阶段事件不代表整体完成百分比。扩展运行器时应保留取消、错误与终止状态，避免将邮箱等认证信息写入可见日志。预处理柱图复用已完成统计的计数，预设中独立保存柱图检查点，补图不能重新计算或替换上游统计结果。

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
Set-Location 'D:\ProMS PASS\workspace'
$env:PROMS_PASS_USER_SETTINGS = Join-Path $env:TEMP ('proms-test-' + [guid]::NewGuid().ToString() + '.json')
& '.\.venv\Scripts\python.exe' -X utf8 -m unittest discover -s tests -v
```

GUI 测试必须能创建 Tk 窗口；不能把显示环境不可用而跳过的测试算成界面验收。较多 Tk 测试后接线程池时，曾出现 Tk 变量被后台垃圾回收导致阻塞。最近发布的验证运行器在主线程的 TextTestResult.stopTest 中调用 gc.collect 清理；若复现，参考该做法，不能把未结束的测试记为通过。

R 边界测试直接用已配置的 Rscript 执行，如 `tests/test_proteomics_edges.R`、`test_acetyl_edges.R`。完整 Excel 数值回归工具为 `tests/check_reference.py`、`check_acetyl_reference.py`，需要其对应输入，不能拿别批数据的行数充当期望值。

测试样例应为合成或经授权的小数据；`tests/fixtures/plot-contrast.csv` 用于检查样式与统计分离，不是论文定稿。记录输入哈希、参数、实际输出和失败/取消状态；视觉修改检查 PNG 及渲染后的 PDF，而不只检查文件存在。

## 构建与发布

常规构建入口为 `packaging/build.ps1`，默认使用 workspace/dist 与 workspace/build，并拒绝覆盖已存在的程序目录。文档复制清单只携带五份核心文档，归档不进入正常使用包。

本机正式版本建议指定独立目录；版本名和工作目录应换成本次新的名称：

```powershell
Set-Location 'D:\ProMS PASS\workspace'
$env:PROMS_PASS_R_HOME = 'C:\Users\dianaqwq\AppData\Local\Programs\R\R-4.6.1'
& '.\.venv\Scripts\python.exe' -m PyInstaller '.\packaging\ProMS-PASS.spec' --distpath 'D:\ProMS PASS\releases\新版本目录' --workpath '.\.work\新版本构建'
```

直接调用 PyInstaller 只完成程序构建；还需复制用户说明、核心文档与示例，生成根目录启动入口及快捷方式，核对模块和数据文件，完成 ZIP、CRC/SHA256 及启动/正常退出检查。`packaging/make_portable_zip.py` 仅针对默认 dist 布局，不自动承担上述正式发布验收。

发布检查按顺序进行：

1. 确认源码范围与测试证据，保留源码哈希和变更清单；不要打包用户偏好、邮箱、预设、原始实验输入或运行结果。
2. 构建到新目录，核对 EXE 内嵌模块及 R/scripts/config 文件与冻结源码一致，检查图像和程序。
3. 输出 RELEASE.json、验证记录、源码/便携 ZIP 和 SHA256SUMS。实际交付程序要与记录的提交一致。
4. 在获得授权时提交、推送已有私有仓库并发布新标签；不强推，不改写旧发布。网络中断先查询草稿和已上传资产，不盲目重复上传。
5. 验证新包后备份并更新 current-release.txt 与固定入口。软件包根目录保留便捷启动入口；旧版本、预设和成果保留。

历次 `.work` 内的打包/发布脚本包含对应日期、测试数和哈希，只是该次操作记录，不是可直接复用的通用脚本。标准脚本还没有整合完整的正式发布流水线。

## 验证基线与待办

独立基因集验收覆盖非首表、任意编号列、九象限按所属象限选对应组学编号、文件/粘贴、重复/空值/无效、映射歧义、背景缺项、预设、同名批处理、续跑、补图及项目迁移。真实在线仅使用官方公开示例GeneID 2919、6347、6348、6364；服务返回识别信息及GO/KEGG后复用原R绘图。离线SOAP夹具与真实在线记录分开，新EXE实际工作流、界面与固定入口及当前测试数以本版verification为准，不把模拟响应作为真实结果。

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
