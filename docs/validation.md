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

目前只核验蛋白组的一个 Excel 文件、一个两组比较。输入列布局必须与样本设计一致。plot-starter.csv 是起始图形样例，尚未按用户最终论文风格定稿。乙酰化、GO/KEGG、PCA/热图、批处理调度和界面尚未接入。