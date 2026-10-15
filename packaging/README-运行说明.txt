ProMS PASS 便携版使用说明

1. 解压并保留整个“ProMS PASS”文件夹。双击其中的“ProMS PASS.exe”启动。
2. “数据预处理”下有“蛋白组预处理”和“乙酰化组预处理”。先输入蛋白组 .xlsx，生成 pro_centered.xlsx；乙酰化组预处理读取 ace.xlsx 和该中心化表，生成 ace_pro_merged.xlsx 与 acetyl_results.csv。
3. “图形绘制”下有“蛋白组火山图”和“乙酰化组火山图”。预处理完成后可直接进入相应绘图页，也可选择以前完成的 preprocess-* 或 acetyl-* 结果文件夹。两种火山图各自调整标题、配色和尺寸；改样式无需重算数据。
4. 结果保存在 EXE 旁边的 runs 文件夹。每次运行都创建新目录，不覆盖旧结果或原始输入。
5. 在“预设批处理”页面选择或保存模块组合，逐条添加输入，或导入六列批次 CSV：label,protein_file,ace_file,protein_centered_file,preprocess_dir,acetyl_dir。旧版五列 CSV 仍可导入。点击运行后查看新的 batch-* 目录和 batch_results.csv；各模块结果保存在独立的 preprocess-*、acetyl-*、volcano-*、acetyl-volcano-* 目录。

乙酰化输入固定为 SCRaV_1/2/3 对 Con_1/2/3 六个样本，采用每组至少两个非零矫正值、FC ≥ 1.5 或 0 < FC ≤ 0.667 且原始 P < 0.05 的修正版规则。两份输入表的列名和顺序必须与该模块要求一致；输入错误会报告并停止，不会把非数字文本默认为 0。
当前批处理按列表顺序执行已接入的四个模块；尚未接入 GO/KEGG、跨数据集统计汇总和用户最终论文风格。
请将文件夹放在具有写入权限的位置。_internal 文件夹含运行所需的程序和 R 环境，不要单独移动或删除。
如启动失败，请查看 EXE 旁边 logs 文件夹中的诊断日志。
