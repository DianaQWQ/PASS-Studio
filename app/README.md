# 桌面外壳

Windows 上双击 `dist/ProMS PASS/ProMS PASS.exe` 使用便携版；源码运行入口为项目根目录的 `Start-ProMS-PASS.cmd` 或 `python -m app.main`。源码运行需要 Python 3（含 Tkinter）及项目所需的 R 和 R 包。

界面把四个计算模块分在两层：「数据预处理」含蛋白组预处理、乙酰化组预处理；「图形绘制」含蛋白组火山图、乙酰化组火山图。乙酰化组预处理读取位点表和蛋白组中心化表，输出矫正及差异分析 Excel/CSV；其火山图独立读取已完成的乙酰化组结果。两种火山图各有图形样式，可分别重绘 PNG/PDF。「预设批处理」保存模块组合和参数，对多组输入顺序运行并汇总。乙酰化页可复用本次蛋白组预处理的 `pro_centered.xlsx`，也可手动选取已有文件。

`app/main.py` 管理界面状态、进度、日志和结果入口；`app/proteomics.py` 与 `app/acetylation.py` 通过参数列表启动各自 R 入口，所有输入仅被读取。`app/presets.py` 负责预设保存、输入依赖、模块顺序与逐行结果记录，`app/preset_ui.py` 提供对应界面。每个模块运行在 `runs/` 下使用独立目录，只有 `run_info.tsv` 标记 complete 且预期结果文件存在时界面才显示成功。批处理另建 `runs/batch-*` 汇总每行的完成、失败或取消状态；一行失败时，仍会尝试不依赖失败步骤的其他模块。单模块进度条表示正在运行，不代表阶段百分比；取消后没有 complete 标记的部分结果不得用于分析。

如找不到 Rscript，可设置环境变量 `PROMS_PASS_RSCRIPT` 指向 `Rscript.exe`。便携版自带 R 运行环境和所需包；将完整程序文件夹放在可写入的位置。
