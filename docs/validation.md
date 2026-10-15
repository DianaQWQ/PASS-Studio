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
