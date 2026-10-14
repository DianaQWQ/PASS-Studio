# ProMS PASS

面向蛋白质组、乙酰化组和乙酰化位点分析的可扩展批量出图项目。

## 当前状态

已完成第一条蛋白组链路：Excel 定量表 → 输入校验 → 中心化、FC/P 值与差异筛选 → 火山图 → 独立运行目录。现已接入基础桌面外壳，可在界面中选择文件、修改阈值和火山图样式、运行并预览结果。2026-10-14 用原有 pro.xlsx 试运行：输入 6693 行，筛选保留 5215 行，上调 55 行，下调 407 行。数值回归详情见 docs/validation.md。

尚未实现乙酰化、GO/KEGG、多文件批处理及用户最终论文风格；config/plot-starter.csv 只是从现有火山图脚本整理出的起始示例，不代表最终预设。

## 运行

Windows 上双击 [Start-ProMS-PASS.cmd](Start-ProMS-PASS.cmd) 打开桌面界面。需要 Python 3（含 Tkinter）和下面列出的 R 包；本机已具备。点击「选择」选取蛋白组 .xlsx，保留默认样本设计或选择自己的 .csv，按需调整分析参数与火山图样式，点击「开始分析并出图」。完成后界面显示行数、火山图、运行日志和结果文件入口；运行中可取消，侧栏可打开全部历史运行目录。每次都新建 runs/ 目录，输入 Excel 只读。当前界面一次处理一个文件，尚无打包的 .exe。

也可继续使用命令行入口：

需要 R、readxl、writexl、ggplot2、ggrepel。本机已将 writexl 安装到项目 .Rlib/；该目录不纳入 Git。入口脚本会自动加入项目包目录，并在 Windows 上设置能读取中文路径的 locale。

在 PowerShell 中运行（把输入路径替换为自己的表格）：

    & 'C:\Users\dianaqwq\AppData\Local\Programs\R\R-4.6.1\bin\x64\Rscript.exe' --vanilla 'D:\ProMS PASS\scripts\run_proteomics.R' --input 'C:\Users\dianaqwq\OneDrive\shiyan\毕设\figure\蛋白质组\pro.xlsx'

可通过 --design、--analysis、--plot 分别指定样本设计、分析参数和图形预设 CSV。运行前阅读 config/README.md。本版要求输入是一个 .xlsx：前四列依次为 Protein accession、Protein description、Gene name、Unique peptides，后续样本列与样本设计文件逐列同名、同序。缺失强度在计算时按 0 处理；非数字文本会报告具体 Excel 行并拒绝运行；原始表格不会被改写。

每次运行在 runs/protein-时间-进程号-序号/ 新建目录，包含：

- pro_centered.xlsx：Summary 与全部蛋白的 Normalized_FC_Pval。
- pro_DE.xlsx：Summary、经过样本数过滤的 All、Up、Down。
- protein_volcano.pdf、protein_volcano.png、volcano_data.csv。
- 本次使用的配置副本和 run_info.tsv（输入/配置/代码哈希、软件版本、行数）。

## 项目结构

- R/：蛋白组计算与绘图函数。
- scripts/：命令行入口；后续可由界面或批处理调度。
- config/：样本设计、分析参数、图形预设，分开管理。
- app/：基础 Python Tkinter 桌面外壳与 R 流程桥接。
- docs/：需求、现有脚本映射、路线和验证记录。
- tests/fixtures/：经授权的小型样例或合成数据。
- runs/：独立结果目录，不纳入 Git。

## 原始材料与后续计划

现有 C:\Users\dianaqwq\OneDrive\shiyan\毕设\figure 只作为读取和核对的材料。迁移功能时在本项目新增实现，不覆盖原始脚本、表格或图片。请阅读 AGENTS.md。

下一步按照 docs/roadmap.md 扩展图形预设、PCA 和热图，再接入乙酰化分析。targets 批处理和 Shiny/golem 界面框架可在后续阶段评估；当前桌面外壳已可直接调用同一条 R 核心链路。