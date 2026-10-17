ProMS PASS 便携版使用说明

本版新增「数据预处理 → LOC 基因注释」：选择蛋白组/乙酰化组预处理结果目录，或已有差异 Excel，填写实际物种和 NCBI Taxonomy ID 后运行。参考留空时仅按物种下载公开参考，在本地匹配；也可复用以前运行的 reference.csv。新表保留原列，追加 Gene name annotated、NCBI GeneID、状态、来源、候选名称和功能注释。无法确认名称的 LOC 保留编号，歧义或未核验记录不用于 GeneID 提交。完成后点击“使用注释结果进入 DAVID”，会自动选择 NCBI GeneID。预设批处理也可勾选此阶段。详细规则见 docs/gene-annotation.md。

1. 解压并保留整个“ProMS PASS”文件夹。双击其中的“ProMS PASS.exe”启动。
2. “数据预处理”下有“蛋白组预处理”和“乙酰化组预处理”。先输入蛋白组 .xlsx，生成 pro_centered.xlsx；乙酰化组预处理读取 ace.xlsx 和该中心化表，生成 ace_pro_merged.xlsx 与 acetyl_results.csv。
3. 在统一的“图形绘制”页面选择所需模块，火山图和其他图形放在同一列表，共 25 个图形与统计模块。其中包括两种原有火山图，蛋白组/乙酰化组 PCA、Pearson、RSD、差异热图，双组联合图、位点数图、外部鉴定表 Venn、乙酰化酶图和 DAVID GO/KEGG 气泡图。预处理完成后可使用当前结果或选择以前完成的 preprocess-*、acetyl-* 目录；每次绘图另建结果目录。
   预处理结果页不再提供旧版直接绘制火山图的按钮，请从侧栏进入“图形绘制”选择火山图。
4. 结果保存在 EXE 旁边的 runs 文件夹。每次运行都创建新目录，不覆盖旧结果或原始输入。
5. 在“预设批处理”页面从统一图形列表中勾选两种火山图及其他模块，选择或保存组合，逐条添加输入，或导入批次 CSV。模板为 examples/batch-template.csv，包含原六列以及 site_dir、external_file、external_file_2、enzyme_coverage_file、enzyme_points_file；旧版五列或六列 CSV 仍可导入。点击运行后查看新的 batch-* 目录和 batch_results.csv；各模块结果各自保存在独立运行目录。各图所需输入详见 docs/graph-modules.md。

乙酰化输入固定为 SCRaV_1/2/3 对 Con_1/2/3 六个样本，采用每组至少两个非零矫正值、FC ≥ 1.5 或 0 < FC ≤ 0.667 且原始 P < 0.05 的修正版规则。两份输入表的列名和顺序必须与该模块要求一致；输入错误会报告并停止，不会把非数字文本默认为 0。
跨组联合图必须使用互相匹配的蛋白组与乙酰化组预处理结果。位点数量统计从原始 ace.xlsx 单独生成 site-count-*，位点数火山图读取该结果。乙酰化酶家族图需要经人工核对的 class,family,detected CSV；酶散点图需要标注信息工作簿。examples/enzyme-coverage-reference.csv 只是一份旧图数字快照。实验设计图、Figure 拼版、PDB 模型和代谢通路图按要求先跳过。
“DAVID 富集分析”在侧栏：选择已完成的蛋白组或乙酰化组预处理目录、上调或下调、研究物种。可先点“先准备基因列表”检查基因；在线分析需先在 https://davidbioinformatics.nih.gov/webservice/register.htm 注册机构邮箱，再在软件里填写该邮箱。在线结果自动生成 GO/KEGG Chart CSV，可直接进入统一绘图页。当前在线链路已通过模拟服务测试，仍需真实注册账号完成首次联调；邮箱不会写入运行记录。每次运行使用 DAVID 默认背景。
“预设批处理”也可勾选 DAVID 在线分析阶段，把同一批次的预处理结果、GO/KEGG 分析和气泡图串联。一个预设目前选择一类数据、一个差异方向；注册邮箱仅在开始运行时输入，不保存到预设或批次结果。
统一图形入口集中选择模块；蛋白组和乙酰化组原有火山图的差异计算口径与输出结构保持原样。
全部出图模块可在“图形参数”中调整字体大小（pt）。两种数据预处理完成后，结果区显示红色上调、蓝色下调的柱状图；字号在预处理页设置，PNG/PDF/SVG 和计数 CSV 位于另建的 summary-bar-* 目录。原始数据和预处理结果不会被图形覆盖。
图形完成后的预览和预处理上下调柱图预览支持放大、缩小、适合窗口；也可用鼠标滚轮缩放、按住鼠标拖动查看细节。预览缩放不改变导出的图像文件。
PCA、RSD 和 Pearson 的数据筛选、统计计算和 PNG/PDF/SVG 成图均使用 Python；每次运行各只生成一套图、绘图数据 CSV 和运行记录。RSD 默认按原双面板无标题参考图绘制，Pearson 默认按原 8×7 cm 分组相关热图绘制；可自行填写标题。其他需要 R 的模块仍随软件附带 R 环境。
GO 和 KEGG 气泡图统一由 R/ggplot2 按原 R 代码样式绘制，输出 PNG/PDF/SVG。输入仍可使用 DAVID Chart 单表（可同时含 GO/KEGG）、GO 的 BP/CC/MF 表文件夹或在线分析结果。Python 负责解析和筛选，默认 Benjamini ≤ 0.05、每类最多 10 项；可改为每类前 N 或指定通路 ID。新 Chart 的 Full Term 列用于保留条目 ID。字体大小为基准字号，默认 12 pt，可调 4–36 pt；标题、图幅和 DPI 仍可调整。预设批处理同样调用这一套 R 绘图。
2026-10-17 真实 DAVID 邮箱认证请求仍超时，真实在线富集尚未验证；已有 Chart 可直接导入绘图，无需在线认证。
请将文件夹放在具有写入权限的位置。_internal 文件夹含运行所需的程序和 R 环境，不要单独移动或删除。
如启动失败，请查看 EXE 旁边 logs 文件夹中的诊断日志。
