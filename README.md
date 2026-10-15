# ProMS PASS

面向蛋白质组、乙酰化组和乙酰化位点分析的可扩展批量出图项目。

## 当前状态

软件按「数据预处理 → 图形绘制」组织。**蛋白组预处理**读取 Excel、样本设计和分析参数，输出中心化表、差异表及可重复绘图的数据；**蛋白组火山图**在统一的「图形绘制」页面读取已完成的蛋白组预处理结果，按当前样式生成新的 PNG/PDF。修改图题、配色或图幅无需重新处理 Excel。2026-10-14 用原有 pro.xlsx 试运行：输入 6693 行，筛选保留 5215 行，上调 55 行，下调 407 行。数值回归详情见 docs/validation.md。

**乙酰化组预处理**读取 `ace.xlsx` 和蛋白组 `pro_centered.xlsx`，按基因汇总位点、匹配丰度最高的蛋白异构体、计算矫正值和差异结果。每次运行新建 `runs/acetyl-*`；输出的 FC、P 值是 Excel 数值或空值，并分别记录乙酰化来源 accession 与实际用于矫正的蛋白 accession。**乙酰化组火山图**也在「图形绘制」页面选择，从已完成的乙酰化组预处理结果独立绘图，使用其原始 P 值和固定差异阈值；调整样式不重新计算矫正数据。该预处理流程按提供的 2026-10-14 修正版脚本迁移；核对数据与结果见 docs/validation.md。

「图形绘制」统一列出 23 个图形与统计模块：原有的蛋白组、乙酰化组火山图；两组各自的 PCA、Pearson 相关热图、RSD 箱线图、六样本差异热图、组均值差异热图；两组联合九象限图、基因 Venn、数据组成柱图、差异上下调柱图、差异基因 Venn；乙酰化位点数量统计与火山图；两份外部鉴定表的蛋白 Venn；乙酰化酶家族覆盖柱图及两种表达散点图。选择模块后再填写它需要的结果目录或外部文件，设置参数并运行。模块输入、计算口径与文件清单见 [图形模块说明](docs/graph-modules.md)。本轮不包含 GO/KEGG，以及用户指定先跳过的实验设计图、Figure 拼版、PDB 模型和代谢通路图。

上述模块均可加入「预设批处理」并对多组输入逐条运行。组合时先运行蛋白组和乙酰化组预处理，再进入各自和联合绘图；蛋白组中心化结果会自动传给乙酰化组预处理。config/plot-starter.csv 是原有火山图的起始预设，后续可以继续调整论文风格。

## 运行打包版（Windows）

打包完成后，双击 [dist/ProMS PASS/ProMS PASS.exe](dist/ProMS%20PASS/ProMS%20PASS.exe) 打开桌面界面。它是便携的**单目录程序**：复制或移动时须保留整个 dist/ProMS PASS/ 文件夹，不能只取出 EXE。随包的 _internal/ 包含 Python 运行环境、R 运行环境、所需 R 包、分析脚本和默认配置；运行打包版不需要另外安装 Python 或 R。请将整个文件夹放在有写入权限的位置。

交付用压缩包为 dist/ProMS-PASS-portable.zip，解压后双击文件夹内的 EXE。需要重新生成压缩包时运行 `python packaging/make_portable_zip.py`；压缩包不包含本机的 runs/ 结果和 logs/ 诊断文件。

在「数据预处理 → 蛋白组预处理」中选取蛋白组 .xlsx，保留默认样本设计或选择自己的 .csv，调整分析阈值后运行。完成后进入「图形绘制」，选择「蛋白组火山图」并使用本次结果，或选择已有的 `preprocess-*` 文件夹。每次处理生成独立的 `runs/preprocess-*`，每次绘图生成独立的 `runs/volcano-*`。改 FC/P 阈值需要重新前处理，改标题、颜色、尺寸等只需重新绘图。界面提供结果文件入口、运行日志、图形预览和取消按钮。若启动失败，可查看 EXE 同级 `logs/startup-*.txt`。

在「数据预处理 → 乙酰化组预处理」选择乙酰化原始表和蛋白组中心化表，运行后得到 `ace_pro_merged.xlsx` 与 `acetyl_results.csv`。可在「图形绘制」选择「乙酰化组火山图」并使用本次结果，或选择已有的 `acetyl-*` 文件夹重新调整图形样式。蛋白组和乙酰化组各有独立的火山图参数。

在同一「图形绘制」页面选择任一模块、已有预处理结果目录或外部文件，并调整可用的图题、阈值和图幅等参数；每次运行生成新的结果目录。位点数量统计从原始 `ace.xlsx` 单独运行，完成后可直接接位点数火山图。联合图需要互相匹配的一份蛋白组和一份乙酰化组预处理结果。「预设批处理」也在同一模块清单中勾选火山图和其他图形，保存组合并批量执行；可通过 CSV 导入/导出列表，格式见 [config/batch-template.csv](config/batch-template.csv) 和 [批处理说明](docs/preset-batch.md)。

## 从源码运行与重新打包

在项目根目录双击 [Start-ProMS-PASS.cmd](Start-ProMS-PASS.cmd) 是源码运行方式，需要 Python 3（含 Tkinter）以及 R、readxl、writexl、ggplot2、ggrepel、pheatmap、gtable。项目 .Rlib/ 中的 writexl 不纳入 Git；源码入口会将该目录加入 R 包搜索路径。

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

- `runs/preprocess-*/`：`pro_centered.xlsx`、`pro_DE.xlsx`、`volcano_input.csv`、实际使用的设计及分析配置副本、`run_info.tsv`。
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
- tests/fixtures/：经授权的小型样例或合成数据。
- runs/：源码运行的独立结果目录，不纳入 Git。
- packaging/：便携 Windows 程序的构建脚本与配置。

## 原始材料与后续计划

现有 C:\Users\dianaqwq\OneDrive\shiyan\毕设\figure 只作为读取和核对的材料。迁移功能时在本项目新增实现，不覆盖原始脚本、表格或图片。请阅读 AGENTS.md。

后续可继续加入新模块、调整个人论文出图预设，并按需扩展依赖图与缓存；当前每个模块都单独保存输入快照与运行结果。
