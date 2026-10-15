ProMS PASS 便携版使用说明

1. 解压并保留整个“ProMS PASS”文件夹。双击其中的“ProMS PASS.exe”启动。
2. “数据预处理”下有“蛋白组预处理”和“乙酰化组预处理”。先输入蛋白组 .xlsx，生成 pro_centered.xlsx；乙酰化组预处理读取 ace.xlsx 和该中心化表，生成 ace_pro_merged.xlsx 与 acetyl_results.csv。
3. 在统一的“图形绘制”页面选择所需模块，火山图和其他图形放在同一列表，共 23 个图形与统计模块。其中包括两种原有火山图，蛋白组/乙酰化组 PCA、Pearson、RSD、差异热图，双组联合图、位点数图、外部鉴定表 Venn 和乙酰化酶图。预处理完成后可使用当前结果或选择以前完成的 preprocess-*、acetyl-* 目录；每次绘图另建结果目录。
4. 结果保存在 EXE 旁边的 runs 文件夹。每次运行都创建新目录，不覆盖旧结果或原始输入。
5. 在“预设批处理”页面从统一图形列表中勾选两种火山图及其他模块，选择或保存组合，逐条添加输入，或导入批次 CSV。模板为 examples/batch-template.csv，包含原六列以及 site_dir、external_file、external_file_2、enzyme_coverage_file、enzyme_points_file；旧版五列或六列 CSV 仍可导入。点击运行后查看新的 batch-* 目录和 batch_results.csv；各模块结果各自保存在独立运行目录。各图所需输入详见 docs/graph-modules.md。

乙酰化输入固定为 SCRaV_1/2/3 对 Con_1/2/3 六个样本，采用每组至少两个非零矫正值、FC ≥ 1.5 或 0 < FC ≤ 0.667 且原始 P < 0.05 的修正版规则。两份输入表的列名和顺序必须与该模块要求一致；输入错误会报告并停止，不会把非数字文本默认为 0。
跨组联合图必须使用互相匹配的蛋白组与乙酰化组预处理结果。位点数量统计从原始 ace.xlsx 单独生成 site-count-*，位点数火山图读取该结果。乙酰化酶家族图需要经人工核对的 class,family,detected CSV；酶散点图需要标注信息工作簿。examples/enzyme-coverage-reference.csv 只是一份旧图数字快照。GO/KEGG、实验设计图、Figure 拼版、PDB 模型和代谢通路图本版暂不包含。
统一图形入口仅调整选择位置；蛋白组和乙酰化组原有火山图的计算、参数及输出保持原样。
请将文件夹放在具有写入权限的位置。_internal 文件夹含运行所需的程序和 R 环境，不要单独移动或删除。
如启动失败，请查看 EXE 旁边 logs 文件夹中的诊断日志。
