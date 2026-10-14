# ProMS PASS

面向蛋白质组、乙酰化组和乙酰化位点分析的可扩展批量出图项目。

## 当前状态

已完成第一条蛋白组链路：Excel 定量表 → 输入校验 → 中心化、FC/P 值与差异筛选 → 火山图 → 独立运行目录。现已接入基础桌面外壳，可在界面中选择文件、修改阈值和火山图样式、运行并预览结果。2026-10-14 用原有 pro.xlsx 试运行：输入 6693 行，筛选保留 5215 行，上调 55 行，下调 407 行。数值回归详情见 docs/validation.md。

尚未实现乙酰化、GO/KEGG、多文件批处理及用户最终论文风格；config/plot-starter.csv 只是从现有火山图脚本整理出的起始示例，不代表最终预设。

## 运行打包版（Windows）

打包完成后，双击 [dist/ProMS PASS/ProMS PASS.exe](dist/ProMS%20PASS/ProMS%20PASS.exe) 打开桌面界面。它是便携的**单目录程序**：复制或移动时须保留整个 dist/ProMS PASS/ 文件夹，不能只取出 EXE。随包的 _internal/ 包含 Python 运行环境、R 运行环境、所需 R 包、分析脚本和默认配置；运行打包版不需要另外安装 Python 或 R。请将整个文件夹放在有写入权限的位置。

交付用压缩包为 dist/ProMS-PASS-portable.zip，解压后双击文件夹内的 EXE。需要重新生成压缩包时运行 `python packaging/make_portable_zip.py`；压缩包不包含本机的 runs/ 结果和 logs/ 诊断文件。

在界面中选取蛋白组 .xlsx，保留默认样本设计或选择自己的 .csv，按需调整分析阈值和火山图样式，然后点击「开始分析并出图」。界面显示行数、火山图预览、运行日志和结果文件入口；运行中可以取消。每次运行会在 **dist/ProMS PASS/runs/protein-时间-进程号-序号/** 新建结果目录，侧栏可打开全部历史运行目录。输入 Excel 只读。若启动失败，可查看同一文件夹下 logs/startup-*.txt。

当前界面一次处理一个文件；乙酰化、GO/KEGG、多文件批处理及最终论文风格尚未接入。

## 从源码运行与重新打包

在项目根目录双击 [Start-ProMS-PASS.cmd](Start-ProMS-PASS.cmd) 是源码运行方式，需要 Python 3（含 Tkinter）以及 R、readxl、writexl、ggplot2、ggrepel。项目 .Rlib/ 中的 writexl 不纳入 Git；源码入口会将该目录加入 R 包搜索路径。

重新构建 Windows 便携包时，构建机需要 Python 3、已安装且包含上述 R 包的 64 位 R，以及项目 .Rlib/ 中的 writexl。在 PowerShell 中执行：

    Set-Location 'D:\ProMS PASS'
    python -m venv .venv
    & '.\.venv\Scripts\python.exe' -m pip install -r '.\packaging\requirements-build.txt'
    & '.\packaging\build.ps1'

构建脚本会将找到的 R 安装目录复制进包内；如需指定 R 安装目录，先设置环境变量 PROMS_PASS_R_HOME。产物位于 dist/ProMS PASS/。为保护已有结果，若该产物目录已经存在，脚本会停止；先将整个旧目录移至备份位置，再重新执行构建。

也可继续使用 R 命令行入口（把输入路径替换为自己的表格）：

    & 'C:\Users\dianaqwq\AppData\Local\Programs\R\R-4.6.1\bin\x64\Rscript.exe' --vanilla 'D:\ProMS PASS\scripts\run_proteomics.R' --input 'C:\Users\dianaqwq\OneDrive\shiyan\毕设\figure\蛋白质组\pro.xlsx'

可通过 --design、--analysis、--plot 分别指定样本设计、分析参数和图形预设 CSV。运行前阅读 [config/README.md](config/README.md)。本版要求输入是一个 .xlsx：前四列依次为 Protein accession、Protein description、Gene name、Unique peptides，后续样本列与样本设计文件逐列同名、同序。缺失强度在计算时按 0 处理；非数字文本会报告具体 Excel 行并拒绝运行；原始表格不会被改写。

源码运行时，每次在 runs/protein-时间-进程号-序号/ 新建目录。每个完成的运行目录包含：

- pro_centered.xlsx：Summary 与全部蛋白的 Normalized_FC_Pval。
- pro_DE.xlsx：Summary、经过样本数过滤的 All、Up、Down。
- protein_volcano.pdf、protein_volcano.png、volcano_data.csv。
- 本次使用的配置副本和 run_info.tsv（输入、配置、代码哈希、软件版本、行数）。

## 项目结构

- R/：蛋白组计算与绘图函数。
- scripts/：命令行入口；后续可由界面或批处理调度。
- config/：样本设计、分析参数、图形预设，分开管理。
- app/：基础 Python Tkinter 桌面外壳与 R 流程桥接。
- docs/：需求、现有脚本映射、路线和验证记录。
- tests/fixtures/：经授权的小型样例或合成数据。
- runs/：源码运行的独立结果目录，不纳入 Git。
- packaging/：便携 Windows 程序的构建脚本与配置。

## 原始材料与后续计划

现有 C:\Users\dianaqwq\OneDrive\shiyan\毕设\figure 只作为读取和核对的材料。迁移功能时在本项目新增实现，不覆盖原始脚本、表格或图片。请阅读 AGENTS.md。

下一步按照 docs/roadmap.md 扩展图形预设、PCA 和热图，再接入乙酰化分析。targets 批处理和 Shiny/golem 界面框架可在后续阶段评估；当前桌面外壳已可直接调用同一条 R 核心链路。
