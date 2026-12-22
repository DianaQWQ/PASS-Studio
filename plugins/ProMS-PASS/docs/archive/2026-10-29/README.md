# ProMS PASS


面向蛋白质组、乙酰化组和乙酰化位点分析的可扩展批量出图项目。

## 当前状态

**原始结果整理**是通用上游入口，按来源和数据类型注册适配器；界面、设置和后续按钮从注册信息生成。现已接入 MaxQuant 蛋白质组、乙酰化组，具体逻辑仍使用已验证实现。入口位于数据预处理上游，将 `proteinGroups.txt` 的LFQ和 `Acetyl (K)Sites.txt` 的样本总强度整理为 `pro.xlsx`、`ace.xlsx` 与样本设计。支持分组、筛选明细、本次FASTA和同版NCBI注释精确匹配，不复用旧实验表；不运行归一化、差异分析或蛋白丰度矫正。可单独使用或加入预设自动衔接后续预处理。详见 [MaxQuant整理](docs/maxquant-import.md)。

当前界面按「数据预处理 → 绘图工作台」组织。预处理页先选择数据处理方式；绘图工作台先选数据集及已有结果目录，再勾选火山图、PCA、Pearson、RSD 或差异热图，可一次运行多张图。每种数据保留自己的选择和绘图参数；联合、GO/KEGG 与外部表格放在独立专项页签。预设批处理也将处理阶段和图形选择分开。使用方式与扩展接口见 [数据与图形组合](docs/data-workbench.md)。

软件按「数据预处理 → 图形绘制」组织。**蛋白组预处理**读取 Excel、样本设计和分析参数，输出中心化表、差异表及可重复绘图的数据；**蛋白组火山图**在统一的「图形绘制」页面读取已完成的蛋白组预处理结果，按当前样式生成新的 PNG/PDF。修改图题、配色或图幅无需重新处理 Excel。2026-10-14 用原有 pro.xlsx 试运行：输入 6693 行，筛选保留 5215 行，上调 55 行，下调 407 行。数值回归详情见 docs/validation.md。

**乙酰化组预处理**读取 `ace.xlsx` 和蛋白组 `pro_centered.xlsx`，按基因汇总位点、匹配丰度最高的蛋白异构体、计算矫正值和差异结果。每次运行新建 任务内 `完整结果/acetyl-*`；输出的 FC、P 值是 Excel 数值或空值，并分别记录乙酰化来源 accession 与实际用于矫正的蛋白 accession。**乙酰化组火山图**也在「图形绘制」页面选择，从已完成的乙酰化组预处理结果独立绘图，使用其原始 P 值和固定差异阈值；调整样式不重新计算矫正数据。该预处理流程按提供的 2026-10-14 修正版脚本迁移；核对数据与结果见 docs/validation.md。

底层保留 25 个图形与统计运行器，界面将两组重复的单组图合并为六种通用图形；联合九象限、Venn、组成/差异柱图、位点统计、乙酰化酶图和 GO/KEGG 等放在专项页签。模块输入、计算口径与文件清单见 [图形模块说明](docs/graph-modules.md)。侧栏“DAVID 富集分析”可从预处理结果准备基因列表，并用已注册的机构邮箱获取 GO/KEGG Chart 后进入专项绘图。在线接口已通过模拟服务测试，真实账号联调仍待完成。实验设计图、Figure 拼版、PDB 模型和代谢通路图按用户要求先跳过。

上述模块均可加入「预设批处理」并对多组输入逐条运行。组合时先运行蛋白组和乙酰化组预处理，再选择 DAVID 富集分析与各自、联合绘图；蛋白组中心化结果会自动传给乙酰化组预处理，DAVID 生成的 GO/KEGG Chart 自动传给对应绘图模块。DAVID 注册邮箱只在本次运行时填写，不写入预设。每个预设目前选择一类数据的一个差异方向。config/plot-starter.csv 是原有火山图的起始预设，后续可以继续调整论文风格。

两组 PCA 的输入筛选、主成分计算和成图均由 Python 完成。图像采用 `figure/PCA/redraw_pca.py` 精修版的颜色、字体、填充椭圆和散点样式，输出 PNG/PDF/SVG，并保留本次得分 CSV；新运行不生成 R 版 PCA 图，也不覆盖原始文件或已有运行结果。详见 [图形模块说明](docs/graph-modules.md)。

两组 RSD 的逐行计算和箱线图也由 Python 完成。默认复刻 `figure/box plots` 中无标题的双面板参考图：蓝色 SCRaV、红色 Con、样本数与四分位数标注；每次独立生成一套 PNG/PDF/SVG、逐行 RSD CSV 和来源校验记录。原始参考脚本及图片保持只读。

两组 Pearson 相关系数及热图由 Python 计算和绘制。默认依照 `figure/pearson hot/pearson_heatmap.R` 的 8×7 cm、600 DPI 无标题参考图，保留分组色条、格内相关系数与色标；每次生成独立 PNG/PDF/SVG、36 行成对相关数据和来源校验记录。原始参考文件只读。

GO 和 KEGG 气泡图统一使用 R/ggplot2，复用原 GO/KEGG R 代码的样式，输出 PNG/PDF/SVG。Python 继续负责 DAVID Chart 的只读解析和条目筛选，默认 `Benjamini ≤ 0.05`、每类最多 10 项。手工导入的单个 Chart、GO 的 BP/CC/MF 文件夹、在线结果与预设批处理共用同一 R 成图流程；新版 Chart 的 `Full Term` 列用于保留条目 ID。界面保留标题、图幅、DPI 与字号设置，GO/KEGG 基准字号默认 12 pt，可调 4–36 pt。2026-10-21 已完成 RefSeq 去版本号、默认背景及用户授权的 DEP 自定义背景真实联调，正式预设可连续完成分析与 GO/KEGG 成图；已有 Chart 的导入绘图无需在线认证。

两种预处理完成后，结果页会显示 Python 上下调柱状图：上调红色、下调蓝色，可在预处理页面设置字体大小。统计量直接读取已完成预处理的运行记录，图像和 CSV 保存到新的 任务内 `完整结果/summary-bar-*` 目录；预处理表和原始输入保持不变。「图形绘制」中每种出图模块都有“字体大小（pt）”设置，修改后重新出图即可，不必重新预处理。预处理页不再提供旧版直接绘制火山图的按钮，火山图与其他图统一从「图形绘制」选择。

图形完成后，可在预览区使用放大、缩小和适合窗口按钮，也可用鼠标滚轮缩放、按住鼠标拖动画面；预处理结果页的上下调柱图支持相同操作。缩放只影响界面预览，导出的图像保持原尺寸。

## 结果保存与历史

侧栏设置“当前项目”，页面顶部选择“结果保存位置”。新 GUI 任务直接在“所选目录 → 项目 → 数据集 → 时间与任务 → 完整结果 → 模块”中保存图片、表格、参数、输入快照和日志。概览页的“最近结果”显示当前项目最近10项任务，可预览图片或打开文件夹；完整检索和旧记录整理在“高级”菜单。历史记录引用同一份文件，软件 `runs` 不再另存一套。单次预处理及柱图、组合绘图或预设批处理各自归入同一个任务目录。位置不可写时提示错误，不回退到软件目录。

打包版默认位置为 `%USERPROFILE%\Documents\ProMS PASS 结果`，设置保存在 `%LOCALAPPDATA%\ProMS PASS\workspace-settings.json`。源码界面默认使用 `RUNS_DIR` 上级目录的 `项目结果/`。切换只影响后续任务，不自动搬动旧文件。旧 `runs` 和旧分类副本保留，可从“结果与历史”导入原位索引；新版完整任务可整体迁移后继续选择预处理目录绘图。详见 [结果保存与历史](docs/results-library.md)。

## 运行打包版（Windows）

便携版请双击交付目录 `dist/ProMS PASS/ProMS PASS.exe` 打开桌面界面，具体交付目录以本次任务提供的链接为准。它是便携的**单目录程序**：复制或移动时须保留整个 `ProMS PASS` 文件夹，不能只取出 EXE。随包的 `_internal/` 包含 Python 运行环境、R 运行环境、所需 R 包、分析脚本和默认配置；运行打包版不需要另外安装 Python 或 R。请将整个文件夹放在有写入权限的位置。

交付压缩包名称以本次任务提供的链接为准，解压后双击文件夹内的 EXE；压缩包不包含本机的 `runs/` 结果和 `logs/` 诊断文件。项目自带的 `python packaging/make_portable_zip.py` 针对项目默认 `dist/ProMS PASS` 路径，适用于按 `packaging/build.ps1` 进行常规重打包。

在「数据预处理」中选择「蛋白组」，选取 .xlsx 和样本设计 CSV，调整分析阈值后运行。完成后点击「用本次结果选择图形」，或从侧栏进入「绘图工作台」，选择蛋白组及已有 `preprocess-*` 文件夹，勾选火山图、PCA 等所需图形。每次处理直接在所选位置的任务内创建 `完整结果/preprocess-*`，组合绘图包含 `plot-batch-*` 索引及各图模块目录；“结果与历史”引用这些原位文件。改 FC/P 阈值需要重新前处理，改标题、颜色、尺寸等只需重新绘图。若启动失败，可查看 EXE 同级 `logs/startup-*.txt`。

在「数据预处理」中选择「乙酰化组」，输入乙酰化原始表和蛋白组中心化表，运行后得到 `ace_pro_merged.xlsx` 与 `acetyl_results.csv`。在「绘图工作台」选择乙酰化组及已有 `acetyl-*` 文件夹，再勾选所需图形。蛋白组和乙酰化组的选择、字体与其他绘图参数分别保存。

在绘图工作台中先选择数据集，再勾选通用图形；联合、富集与外部表格在专项页签中选择，并填写对应来源。位点数量统计从原始 `ace.xlsx` 单独运行，完成后可接位点数火山图。联合图需要互相匹配的一份蛋白组和一份乙酰化组预处理结果。「预设批处理」分别选择处理阶段、各数据集的通用图形及专项图，保存组合并批量执行；CSV 格式见 [config/batch-template.csv](config/batch-template.csv) 和 [批处理说明](docs/preset-batch.md)。

## 从源码运行与重新打包

在项目根目录双击 [Start-ProMS-PASS.cmd](Start-ProMS-PASS.cmd) 是源码运行方式，需要 Python 3（含 Tkinter、Pillow、NumPy、openpyxl、Matplotlib）以及 R、readxl、writexl、ggplot2、ggrepel、pheatmap、gtable。项目 .Rlib/ 中的 writexl 不纳入 Git；源码入口会将该目录加入 R 包搜索路径。

重新构建 Windows 便携包时，构建机需要 Python 3、已安装且包含上述 R 包的 64 位 R，以及项目 .Rlib/ 中的 writexl。在 PowerShell 中执行：

    Set-Location 'D:\ProMS PASS'
    python -m venv .venv
    & '.\.venv\Scripts\python.exe' -m pip install -r '.\packaging\requirements-build.txt'
    & '.\packaging\build.ps1'

构建脚本会将找到的 R 安装目录复制进包内；如需指定 R 安装目录，先设置环境变量 PROMS_PASS_R_HOME。产物位于 dist/ProMS PASS/。为保护已有结果，若该产物目录已经存在，脚本会停止；先将整个旧目录移至备份位置，再重新执行构建。

也可分别使用 R 命令行入口（把输入路径和结果目录替换为自己的）：

    & 'C:\Users\dianaqwq\AppData\Local\Programs\R\R-4.6.1\bin\x64\Rscript.exe' --vanilla 'D:\ProMS PASS\scripts\run_preprocess.R' --input 'C:\Users\dianaqwq\OneDrive\shiyan\毕设\figure\蛋白质组\pro.xlsx'
    & 'C:\Users\dianaqwq\AppData\Local\Programs\R\R-4.6.1\bin\x64\Rscript.exe' --vanilla 'D:\ProMS PASS\scripts\run_volcano.R' --preprocess-dir 'D:\ProMS PASS\runs\preprocess-实际运行目录'

前处理入口可通过 `--design`、`--analysis` 指定样本设计与分析参数；绘图入口可通过 `--plot` 指定图形预设。旧的一键命令 `scripts/run_proteomics.R` 仍可使用。运行前阅读 [config/README.md](config/README.md)。本版要求输入是一个 .xlsx：前四列依次为 Protein accession、Protein description、Gene name、Unique peptides，后续样本列与样本设计文件逐列同名、同序。缺失强度在计算时按 0 处理；非数字文本会报告具体 Excel 行并拒绝运行；原始表格不会被改写。

乙酰化组入口要求 `ace.xlsx` 第一行为标题、第二行为 12 列表头，其中第 5 列为 Gene name，第 7–12 列依次是 `Intensity SCRaV_1/2/3`、`Intensity Con_1/2/3`。第二份工作簿须含 `Normalized_FC_Pval` 工作表，与蛋白组中心化结果的列名、顺序一致。该模块拒绝缺失基因、缺失或非数字的乙酰化强度；蛋白组强度空值按 0 处理。方法固定为 SCRaV 对 Con：每组至少 2 个有效矫正值，FC ≥ 1.5 判上调、0 < FC ≤ 0.667 判下调，且两者均需原始 P < 0.05；P 值来自 log2 矫正值的双侧等方差 t 检验，未做多重检验校正。可用以下命令运行，第三个参数必须是预先创建的空目录：

    New-Item -ItemType Directory 'D:\ProMS PASS\runs\acetyl-manual-001'
    & 'C:\Users\dianaqwq\AppData\Local\Programs\R\R-4.6.1\bin\x64\Rscript.exe' --vanilla 'D:\ProMS PASS\scripts\run_acetyl_preprocess.R' 'C:\Users\dianaqwq\OneDrive\shiyan\毕设\+++数据分析\乙酰化组\ME\ace.xlsx' 'C:\Users\dianaqwq\OneDrive\shiyan\毕设\+++数据分析\乙酰化组\ME\pro_centered.xlsx' 'D:\ProMS PASS\runs\acetyl-manual-001'

源码运行时，各模块和批次各自新建运行目录：

以下列出模块文件夹；新版 GUI 中这些文件夹位于所选任务的 `完整结果/` 下，独立 API/CLI 未绑定输出上下文时仍使用 `runs/`。

- `runs/preprocess-*/`：`pro_centered.xlsx`、`pro_DE.xlsx`、实际使用的设计及分析配置副本、`run_info.tsv`。
- `runs/volcano-*/`：`protein_volcano.pdf`、`protein_volcano.png`、`volcano_data.csv`、绘图配置副本、来源与文件哈希记录 `run_info.tsv`。
- `runs/acetyl-*/`：`ace_pro_merged.xlsx`、`acetyl_results.csv`、输入及文件哈希记录 `run_info.tsv`。
- `runs/acetyl-volcano-*/`：乙酰化组火山图 PNG/PDF、绘图数据、样式副本和来源记录。
- `runs/graph-*/`：矩阵图或联合图 PNG/PDF、绘图数据、参数副本和输入/输出校验记录。
- `runs/site-count-*/`、`runs/site-volcano-*/`：位点数量统计 CSV，以及读取其结果单独生成的火山图。
- `runs/external-venn-*/`、`runs/enzyme-*/`：外部表 Venn 和酶图，每次保留 PNG/PDF、绘图数据与来源记录。
- `runs/batch-*/`：本次预设快照、批次结果索引和运行记录；各条目的模块结果仍在上述独立目录中。
- 历史 `runs/protein-*/`：旧一键流程的结果，保持原样。

## 项目结构

- R/：蛋白组计算与绘图函数。
- scripts/：命令行入口；后续可由界面或批处理调度。
- config/：样本设计、分析参数、图形预设，分开管理。
- presets/：用户保存的模块组合预设，位于源码项目或便携版 EXE 旁边。
- app/：基础 Python Tkinter 桌面外壳与 R 流程桥接。
- docs/：需求、现有脚本映射、路线和验证记录。
- 项目结果/：源码运行默认成果库；打包版默认改用用户 Documents 下的固定成果库。
- tests/fixtures/：经授权的小型样例或合成数据。
- runs/：旧版运行或未使用输出上下文的独立 API/CLI 默认目录；新版 GUI 直接保存到所选结果位置，不纳入 Git。
- packaging/：便携 Windows 程序的构建脚本与配置。

## 原始材料与后续计划

现有 C:\Users\dianaqwq\OneDrive\shiyan\毕设\figure 只作为读取和核对的材料。迁移功能时在本项目新增实现，不覆盖原始脚本、表格或图片。请阅读 AGENTS.md。

后续可继续加入新模块、调整个人论文出图预设，并按需扩展依赖图与缓存；当前每个模块都单独保存输入快照与运行结果。

## 跨项目工作流

预处理页新增“导入与样本设计”和“运行前检查”；侧栏“项目文件 / 导入导出”支持保存恢复工作状态、可选输入的项目包及校验迁移。模块规范、参数约束与质量报告集中维护，详见 [跨项目工作流](docs/workspace-core.md)。

## 模块说明

各页面右上角的 **?** 可查看功能、输入要求、算法步骤、筛选条件和代码依据。通用图形每行、专项模块选择区以及预设图形参数窗口也提供问号。说明会读取当前参数；来源结果的差异阈值与当前表单参数分开显示。详见 [模块内帮助](docs/module-help.md)。


## 2026-10-21 DAVID 编号和背景更新

DAVID 页面新增 RefSeq Protein（自动去版本号），以及默认背景、DEP/DAP 全部可比较结果背景、导入背景文件三种方式；可导入 PNAD 等自定义前景，并对前景和背景使用一致 LOC 策略。结果保存实际背景名称、前景/背景审计及输入哈希。详细用法见 [GO/KEGG 说明](docs/go-kegg-integration.md)。


## 火山图输入更新

前处理不再生成旧的火山图输入CSV。火山图支持前处理结果目录或自定义XLSX/CSV/TSV文件，支持工作表/列映射、FC/log2FC和自定义表阈值，保留原始输入与审核。详见 docs/graph-modules.md。

原始结果整理：见 [使用说明](docs/raw-preparation.md) 和 [适配器扩展](docs/preparation-adapters.md)。其他组学需实现并验证对应整理器后注册；目前未宣称支持泛素化真实数据处理。


## 2026-10-23 MaxQuant 主表与肽段明细更新

- `pro.xlsx`、`ace.xlsx` 主表的反向库和污染物筛选统一只看本行 `Reverse = +` / `Potential contaminant = +`。没有标记时，不因候选编号含 `REV__` / `CON__` 而剔除，其他质量筛选继续生效。
- 第二表 `Peptide_quant` 保留31列，包括原始鉴定类型、中文鉴定方式、修饰序列空缺原因；原始修饰序列不补写。MATCH空白与MS/MS空白分别说明，报告汇总数量。
- 所有新分析创建独立结果；原始数据和已有结果不覆盖。详细规则见 [MaxQuant整理](docs/maxquant-import.md)。

LOC注释模块已移除；MaxQuant基因名匹配保留。旧结果和旧项目兼容规则见 docs/loc-module-removed.md。

## 论文出图样式与导出

绘图参数中的“论文样式与导出…”支持独立文字字号、统一字体、单栏/双栏尺寸与批量应用。所有绘图模块输出PNG/PDF/SVG，PCA PDF升级为矢量。详见[论文样式与导出](docs/paper-style-export.md)。

## 数据接口与失败续跑

新预处理结果带版本化数据说明；旧结果只读兼容。预设批处理和 DAVID 上下调支持手动恢复检查点并仅重试未完成步骤，详见 [数据接口与失败续跑](docs/data-contract-resume.md)。
