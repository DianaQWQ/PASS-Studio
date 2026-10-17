# 蛋白组首条链路验证（2026-10-14）

## 数据与本次输出

只读输入：figure/蛋白质组/pro.xlsx，共 6693 行蛋白、6 个 LFQ 强度样本。新项目用 scripts/run_proteomics.R 运行，默认配置的正式核对目录为 runs/protein-20261014-151116-32616-001/。runs/ 下另有开发中的试跑目录；以本段所列的最终严格输入校验版本为准。

## 与现有结果的数值核对

参照表：figure/蛋白质组/pro_centered.xlsx 和 figure/heatmap/pro_DE.xlsx。以 Protein accession 和行序逐项比较：

- 6693 行的前 10 列、6 列中心化值、FC 数值及 858 个 FC N/A 位置一致；归一化列名也与现有结果一致。
- 5215 个可计算 P 值与参照表的最大绝对误差为 2.4580337765e-13；1478 个 P N/A 位置一致。
- 新差异表的 All 有 5215 行，旧差异表的 All 有 6693 行。旧表保留了 1478 行 P=N/A；新结果执行现有 filter_DE.R 明确写出的“感染组和对照组均至少 2 个非零重复”规则。
- Up 55 行、Down 407 行，成员及顺序与现有差异表一致。新 All/Up/Down 互不冲突，筛选阈值来自本次 analysis.csv。

这种 All 的结构差异是历史结果版本不同造成的，不能宣称整个旧工作簿逐字节相同。新工作簿使用 Summary、Normalized_FC_Pval、All、Up、Down 的清晰工作表，不复制旧表中的装饰性格式。

## 图形和预设分离

正式核对目录的火山图有 PDF（1 页）和 PNG（1500×1500 像素）；volcano_data.csv 有 5215 行，其中 Up 55、Down 407、Unchanged 4753。每个点保留输入 Excel 行号、Protein accession、基因名、FC、P 值和是否因 P=0 对显示坐标做截断。

使用 tests/fixtures/plot-contrast.csv 只改变颜色、标题、图幅等视觉参数，再运行到 runs/protein-20261014-151132-12196-001/。两个运行目录的 pro_centered.xlsx 和 pro_DE.xlsx 所有工作表的单元格值完全一致；PNG 分别为 1500×1500 与 600×600 像素，文件哈希不同。这验证了绘图预设与统计结果分离。

## 可重复检查

tests/check_reference.py 可重新核对正式运行目录与现有中心化、差异表，需要 Python 和 openpyxl。tests/test_proteomics_edges.R 用合成行检查缺失值、全零、FC=0 与 P=0 绘图，已通过。另用 1001 行合成 Excel 验证：末行混入文本强度时，入口准确报出 Excel 第 1002 行并拒绝运行，不会把它静默变成缺失值。run_info.tsv 记录本次输入、配置、代码哈希和 R/包版本；运行时会核对文件在读取和导出期间没有变化。每次运行新建结果目录，不覆盖原有结果。

## 当前边界

本节以上结果记录了当时蛋白组单文件、两组比较的首轮回归验证。输入列布局须与样本设计一致。plot-starter.csv 仍是起始图形样例，尚未按用户最终论文风格定稿。此后的乙酰化预处理、PCA/热图、联合图和批处理已接入，当前模块说明见 [graph-modules.md](graph-modules.md)；GO/KEGG 相关功能按用户本轮范围暂缓。

## 桌面外壳接入验证（2026-10-14）

通过 app/proteomics.py 调用现有 R 入口，默认参数运行 pro.xlsx：run_info.tsv 为 complete，输入 6693 行、保留 5215 行、上调 55 行、下调 407 行，五个结果文件均存在。随后由 app/main.py 的运行按钮触发一次带自定义参数的完整运行：P 阈值改为 0.01、火山图标题改为 Acceptance Volcano；该运行保留 5215 行、上调 48 行、下调 353 行。运行目录中的 analysis.csv 和 plot.csv 记录了界面设置，PNG 已在界面内加载。原始 pro.xlsx 在运行前后 MD5 一致。

桌面窗口在 1200×720 与 1240×840 下检查过输入、运行按钮、状态、结果按钮和日志区域。结果目录均独立创建在 runs/ 下；界面只有在完整 manifest 和结果文件检查通过后才显示成功。无效 P 阈值会显示具体 R 校验错误、恢复运行按钮且不创建运行目录；点击取消后也不会把未完成结果标记为成功。

## 乙酰化修正版迁移与回归（2026-10-14）

只读输入为乙酰化组 `ME/ace.xlsx` 和 `ME/pro_centered.xlsx`；对照为 `ME/全量重算_修正版_2026-10-14/ace_pro_merged_corrected.xlsx`。新软件在独立的 `runs/acetyl-*` 目录输出 `ace_pro_merged.xlsx`、`acetyl_results.csv` 和 `run_info.tsv`。输入和计算代码的哈希写入 manifest；原始三份文件在核对前后 SHA256 未变化。

`tests/check_acetyl_reference.py` 比较了四张数据表的前 30 列、基因顺序和成员、FC/P 的 Excel 数值类型，以及蛋白异构体 accession。新结果与参考表最大数值绝对差为 3.73×10⁻⁹，出现在原始强度求和列；中心化、矫正、FC 和 P 列的误差不超过 1×10⁻¹²。结果与修正版一致：12,057 个位点、3,912 个基因、3,575 个蛋白组匹配、1,779 个筛选保留、上调 11、下调 1,429。598 个基因的首个乙酰化位点 accession 与实际参与矫正的蛋白 accession 不同，新表将两者分列记录。四张 Summary 页沿用原有工作表名称和指标，但使用 `writexl` 导出，视觉排版不与旧版逐格比对。

桌面桥接使用同一对输入独立运行后，也通过上述全表回归检查。`tests/test_acetyl_edges.R` 验证缺失值先过滤再计算 FC/P、有效重复不足时 P 为空、非数字/负数/缺失的乙酰化强度会报错。当前模块固定六个 SCRaV/Con 样本；P 值为矫正值取 log2 后的双侧等方差 t 检验，输出原始 P 值，不做多重检验校正。这是本次修正版的计算口径，尚未开放可配置分析参数。

便携版 EXE 的 `--verify-acetyl` 入口使用同一对原始输入完成运行；产出工作簿再次通过全表回归检查。旧蛋白组前处理加火山图的 `--verify-package` 入口也通过。便携 ZIP 已通过 CRC 检查，包含 `R/acetylation.R`，未打包本机 `runs/` 或 `logs/`；EXE 图形界面能启动并保持运行。构建前旧便携目录及 ZIP 分别备份为 `dist/ProMS PASS-before-acetyl-20261014` 和 `dist/ProMS-PASS-portable-before-acetyl-20261014.zip`。

## 预设批处理验证（2026-10-14）

新 `app/presets.py` 按声明的模块依赖调度，用户预设保存在便携版 EXE 旁的 `presets/`；一个预设对批次列表的每一行运行。8 项隔离测试覆盖三模块顺序和结果交接、逐行失败继续、火山图失败而乙酰化继续、前处理失败阻止依赖阶段、取消、缺失输入、非法组合、预设保存及拒绝同名覆盖。界面隐藏窗口测试覆盖四个内置预设的加载、批次 CSV 导入导出、切换页面后的草稿保留和运行状态更新。

用真实输入 `figure/蛋白质组/pro.xlsx` 与乙酰化组 `ME/ace.xlsx` 运行三模块预设，批次状态 complete，蛋白组为 6,693 输入、5,215 保留、上调 55、下调 407；同一批次生成的乙酰化结果与独立修正版四张数据表逐项一致（12,057 位点、3,912 基因、1,779 保留、上调 11、下调 1,429）。另以相同蛋白组输入运行两行「前处理 + 火山图」批次，两行均完成且生成四个不同的模块运行目录，没有覆盖已有结果。

预设版便携 EXE 使用 `--verify-batch` 完成三模块真实数据运行，生成的乙酰化工作簿再次通过全表回归核对。图形界面启动后保持运行。新 ZIP 通过 CRC 检查，包含 `config/batch-template.csv`，不包含本机 `runs/` 与 `logs/`。构建前的旧 EXE 目录及 ZIP 备份在 `dist/ProMS PASS-before-presets-20261014` 和 `dist/ProMS-PASS-portable-before-presets-20261014.zip`。

## 双预处理、双绘图链路验证（2026-10-15）

桌面导航按「数据预处理 → 蛋白组/乙酰化组」和「图形绘制 → 蛋白组/乙酰化组火山图」组织。乙酰化组预处理仍按修正版固定统计口径计算；新乙酰化组火山图从已完成的 `acetyl-*` 目录读取结果，单独保存 PNG、PDF、绘图数据和来源哈希，不重算原始位点表。真实 `acetyl_results.csv` 绘图得到 1,779 点、Up 11、Down 1,429，与预处理记录一致。

11 项预设单元测试通过，覆盖完整四阶段数据交接、双分支失败隔离、上游失败时拒绝旧结果回退、取消、单独绘制乙酰化图、旧版预设兼容和保存拒绝覆盖。隐藏 Tk 界面检查覆盖六个内置预设、旧五列 CSV 导入、页面切换后草稿保留、乙酰化预处理至绘图入口和独立绘图参数。

用只读原始 `pro.xlsx` 和 `ace.xlsx` 运行四阶段预设，批次 `runs/batch-20261015-084718-0ca5f5c9` 状态 complete，产生独立的 `preprocess-*`、`acetyl-*`、`volcano-*`、`acetyl-volcano-*` 四个目录。该批次乙酰化工作簿通过 `tests/check_acetyl_reference.py` 与修正版全表回归：12,057 位点、3,912 基因、3,575 匹配、1,779 保留、Up 11、Down 1,429；最大数值误差 3.73×10⁻⁹。

便携 EXE 的 `--verify-batch` 也完成四阶段真实数据运行，批次 `dist/ProMS PASS/runs/batch-20261015-085058-f9accce3` 状态 complete；其乙酰化工作簿通过同一全表核对。GUI 启动后保持运行。ZIP 完整性检查通过，包含新 `R/acetyl_volcano.R` 和 `scripts/run_acetyl_volcano.R`，不包含本机运行目录及日志。构建前旧便携目录和 ZIP 分别保存为 `dist/ProMS PASS-before-dual-flow-20261015` 和 `dist/ProMS-PASS-portable-before-dual-flow-20261015.zip`。

## PCA Python 精修风格验证（2026-10-15）

R 仍从六样本矩阵计算 PCA 得分；Python 仅读取该次 `plot_data.csv`，另生成 `graph_python.png/pdf/svg`，界面优先预览 Python PNG。蛋白组和乙酰化组分别用已完成的预处理目录真实运行，`pca_style_info.tsv` 中的 Python 文件 MD5 与文件一致，原 R `run_info.tsv` 中的得分 CSV、R PNG/PDF MD5 也保持一致。蛋白组仅在绘图层翻转 PC1，使实验组位于原 Python 参考图的右侧；乙酰化组维持实验组在左侧，得分 CSV 均未改动。

Python 测试 20/20 通过，覆盖动态样本标签、格式输出、拒绝覆盖、PC1 显示方向和 R 原件保留。重新打包的 EXE 使用已有输入完成 23/23 图形模块自检，记录保存在 `dist/verification-python-pca-20261015/runs/package-graphs-20261015-145014-dcc56d95/verification.tsv`。便携 ZIP 的 7,744 个条目 CRC 检查通过，包含 EXE，不包含本机运行结果与日志。旧便携目录和 ZIP 保存为 `dist/ProMS PASS-before-python-pca-20261015`、`dist/ProMS-PASS-portable-before-python-pca-20261015.zip`。

## PCA 全 Python 计算与出图验证（2026-10-15）

以上「Python 精修风格」一节记录的是此前版本。本版 PCA 从经过校验的蛋白组或乙酰化组预处理工作簿直接用 Python 读取六样本原始强度，以 NumPy 完成特征筛选、log2 转换、缺失值填补、标准化和奇异值分解，再用 Python 绘图；R 矩阵图入口不再接受 PCA。Pearson、RSD 与两种热图仍沿用 R。

真实数据结果分别保存在 `runs/graph-protein-pca-20261015-151305-402d266a` 和 `runs/graph-acetyl-pca-20261015-151306-eb3dbfe4`。新 Python 得分与原 R 得分在统一主成分符号后，PC1/PC2 最大差异小于 `8.3×10⁻¹³`；解释方差只因原 R 表保留三位小数而有不超过 0.00046 个百分点的差异。蛋白组使用 5,820 个特征，乙酰化组使用 1,779 个特征。两个目录均只包含一套 `graph.png/pdf/svg`、`plot_data.csv`、`settings.csv` 和 `run_info.tsv`；manifest 标记 `calculation=python`、`renderer=python`，并记录来源与结果 MD5。原始输入只读，运行目录独立新建。

Python 测试 22/22 通过。重新构建的便携 EXE 使用真实输入完成全部 23/23 图形模块自检，其中两条 PCA 的打包后结果也仅有一套 Python 图像，得分 CSV 的 MD5 与 manifest 一致；记录归档于 `dist/verification-python-only-pca-20261015/runs/package-graphs-20261015-151628-77e49687/verification.tsv`。新版 ZIP 共 7,786 个条目，CRC 检查无错误，包含 EXE 且不包含运行结果和日志。构建前的便携目录及 ZIP 分别保存为 `dist/ProMS PASS-before-python-only-pca-20261015`、`dist/ProMS-PASS-portable-before-python-only-pca-20261015.zip`。

## RSD 全 Python 计算与出图验证（2026-10-15）

`figure/box plots` 中可见的 RSD 原稿是 `plot_rsd_boxplot_notitle.R` 与相应 PNG/PDF，没有可复用的 Python 源脚本。本版用 Python 复刻其双面板、蓝红配色、无标题、箱线与四分位数标注；图形经与原 PNG 目视核对，因绘图引擎不同不声明逐像素一致。每组独立筛选三个严格正值的原始强度，按样本标准差除以均值乘 100；R 端不再提供 RSD 入口，Pearson 与两种差异热图保留。

真实预处理结果在 `runs/graph-protein-rsd-20261015-195429-9e05ac3b` 和 `runs/graph-acetyl-rsd-20261015-195431-44355e5c` 独立出图。Python 与原 R 的逐行 CSV 分别有 10,484 与 4,263 行，特征、基因、组别顺序一致，RSD 数值最大绝对差分别为 `1.99×10⁻¹³`、`4.83×10⁻¹³`。蛋白组 SCRaV/Con 有效行数为 4,969/5,515；乙酰化组为 1,603/2,660，与原参考图标注相符。每次只生成 `graph.png/pdf/svg`、`plot_data.csv`、`settings.csv` 和 `run_info.tsv`，来源及输出 MD5 均被记录；原始文件与已有结果未修改。

Python 回归测试 27/27 通过；R 单测证实旧入口拒绝 PCA 和 RSD，真实蛋白组 Pearson 及两种热图运行成功。最终便携 EXE 的 23/23 图形模块真实数据自检全部通过，包括两组 Python RSD；记录归档于 `dist/verification-python-rsd-20261015/runs/package-graphs-20261015-195817-11f56a99/verification.tsv`。便携 ZIP 有 8,002 个条目、CRC 检查无错误，包含 Matplotlib 资源与 EXE，不包含运行结果或日志。上一版便携目录与 ZIP 保存在 `dist/ProMS PASS-before-python-rsd-20261015`、`dist/ProMS-PASS-portable-before-python-rsd-20261015.zip`。

## Pearson 全 Python 计算与出图验证（2026-10-16）

`figure/pearson hot` 中的参考脚本为 `pearson_heatmap.R`，没有现成的 Python 源脚本。本版用 Python 从蛋白组或乙酰化组预处理工作簿读取六样本原始强度，以成对完整观测计算 Pearson 相关系数，并按参考图的 8×7 cm、600 DPI、无标题、分组色条与格内系数布局绘图。R 矩阵图入口不再接受 Pearson；保留的 R 入口仅用于两种差异热图。原始参考文件只读，既有结果不覆盖。

真实数据的 Python 结果分别在 `runs/graph-protein-pearson-20261015-235557-58798246` 和 `runs/graph-acetyl-pearson-20261015-235558-aa04e7aa`。与此前 R 的 `plot_data.csv` 对比，36 行的标签、顺序和成对有效行数完全一致，相关系数最大绝对差分别为 `1.22×10⁻¹⁵` 和 `3.22×10⁻¹⁵`。蛋白组使用 6,693 个特征，乙酰化组使用 3,912 个特征；输出仅有一套 `graph.png/pdf/svg`、`plot_data.csv`、`settings.csv`、`run_info.tsv`，manifest 标记 `calculation=python` 与 `renderer=python`，并记录输入和输出哈希。图像与原参考 PNG 目视核对，因绘图引擎不同不声明逐像素一致。

Python 测试 32/32 通过；R 单测验证 Pearson/PCA/RSD 入口均被拒绝，真实蛋白组的两种 R 差异热图仍可运行。重新构建的便携 EXE 使用真实输入完成全部 23/23 图形模块自检；两组打包版 Pearson 的 CSV 均为 36 行，源文件及图像哈希与 manifest 一致，PNG/PDF/SVG 可以正常读取。自检记录归档于 `dist/verification-python-pearson-20261016/runs/package-graphs-20261015-235929-a930b181/verification.tsv`。新版 ZIP 共 8,002 个条目，CRC 检查无错误，包含 EXE 和 Matplotlib 资源，不包含运行结果或日志。上一版便携目录与 ZIP 保存在 `dist/ProMS PASS-before-python-pearson-20261015`、`dist/ProMS-PASS-portable-before-python-pearson-20261015.zip`。

## 全图字体与预处理上下调柱图验证（2026-10-16）

统一图形清单中的 22 个出图模块均新增 `font_size` 参数；只生成 CSV 的位点数量统计不设置字号。PCA、Pearson、RSD 的 Python 渲染器分别保留原 8、8、10 pt 默认视觉，R 图以 11 pt 为默认并按原各层文字比例缩放。Python 允许 4–24 pt，R 允许 6–36 pt。设置随运行保存，重绘不改变预处理差异统计。36 项 Python 回归测试通过；R 字号专项测试覆盖火山图、热图、联合 Venn、乙酰化酶图的自定义字号、默认值与非法值，原有 R 回归测试也通过。

蛋白组和乙酰化组预处理完成后，Python 从已校验运行记录的 `up_rows`/`down_rows` 绘制红 Up、蓝 Down 柱图，另建 `runs/summary-bar-*` 目录保存 PNG/PDF/SVG、计数 CSV 和来源哈希，不改预处理目录。默认字号设为 9 pt，使刻度、数值和标题字号贴合原 `bar_composition-Diana.py` 的比例。最终默认字号的真实结果分别为 `runs/summary-bar-protein-20261016-021000-db3254c1`（55/407）和 `runs/summary-bar-acetyl-20261016-021001-bbc1b3f6`（11/1429），图像已目视核对；隐藏桌面窗口可在两种预处理结果页加载图像并启用文件按钮。

源码对真实输入的 23/23 个图形模块回归均完成，并单独验证 14 pt Python PCA/Pearson/RSD、18 pt R 火山图/差异热图/联合柱图。最终便携 EXE 对同一组真实输入运行 23/23 个模块均成功，记录在 `dist/font-summary-20261016/verification/runs/package-graphs-20261016-021207-e211d337/verification.tsv`。新版便携 ZIP 位于 `dist/font-summary-20261016/ProMS-PASS-portable.zip`，8,002 个条目 CRC 检查无错误，含 EXE/Matplotlib 资源，不含运行结果或日志。旧版 `dist/ProMS PASS` 当时被进程占用，因此保留原位；本版在独立 `dist/font-summary-20261016/ProMS PASS` 发布。

## 统一绘图入口与可缩放预览验证（2026-10-16）

蛋白组和乙酰化组预处理结果页的旧版“默认火山图”按钮及重复的绘图表单已移除；火山图仍在统一“图形绘制”清单与预设批处理中。两种预处理结果页的上下调柱图、统一图形页的 PNG 预览均使用同一缩放组件，支持按钮、滚轮、拖动、适应窗口与 100% 查看，预览操作不改输出文件。

40 项 Python 测试通过，包括可见区域渲染、缩放几何及 Tk 图片交互。隐藏桌面窗口加载真实柱图和 PCA PNG，分别经结果展示流程验证预览显示、放大和复位。新便携 EXE 正常启动且无启动错误日志；其 23/23 个图形模块真实数据自检全部通过，记录位于 `dist/zoom-preview-20261016/verification/runs/package-graphs-20261016-083716-e87eb4c0/verification.tsv`。交付 ZIP 为 `dist/zoom-preview-20261016/ProMS-PASS-portable.zip`，共 8,002 个条目，CRC 检查通过，不包含自检生成的 `runs/` 及日志。
