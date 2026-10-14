# 桌面外壳

Windows 上双击项目根目录的 Start-ProMS-PASS.cmd。也可以在项目根目录执行 python -m app.main。当前没有打包的 .exe；需要 Python 3（含 Tkinter）和项目命令行流程所需的 R 与 R 包。

界面分为概览、蛋白组分析、乙酰化组和更多图形。后两项是明确标记的模块接入位置，目前没有可运行的计算按钮。首版功能集中在蛋白组：选择 .xlsx 输入和样本设计 .csv，设置实验组、对照组、FC/P 阈值以及火山图标题、尺寸、颜色、DPI、标注数和图例位置，然后开始分析。

app/main.py 只负责界面状态、预览和打开结果。app/proteomics.py 为每次运行创建临时的参数 CSV，通过参数列表启动 scripts/run_proteomics.R；统计与绘图仍由 R 核心执行。原始 Excel 仅被读取。R 会在 runs/ 下创建新目录，把本次参数 CSV 复制进去，并导出 pro_centered.xlsx、pro_DE.xlsx、protein_volcano.png、protein_volcano.pdf、volcano_data.csv 和 run_info.tsv。只有 run_info.tsv 标记为 complete 且所有结果文件存在时，界面才显示成功。

界面的进度条表示“正在运行”，当前不报告阶段百分比。运行中可点「取消」；取消时若已创建部分输出，该目录没有 complete 标记，不能用于分析。异常时在界面显示 R 的报错和日志。侧栏的「打开全部运行目录」可查看历史结果。若系统找不到 Rscript，可将环境变量 PROMS_PASS_RSCRIPT 设为 Rscript.exe 的完整路径。

该外壳一次运行一个蛋白组文件，作为后续模块和批量调度的可用入口。火山图样式采用起始预设，尚未按最终论文版式定稿。
