# 配置目录

sample-design.csv 将输入强度列名映射到 SCRaV/Con 分组。输入表的样本列须与这里逐列同名、同序。

analysis-defaults.csv 控制组名、每组最少非零重复数、上调/下调 FC、P 值阈值与保留小数位数。当前数值用于复现现有蛋白组 R 脚本：每组至少 2 个非零值、FC ≥ 1.5 或 0 < FC ≤ 0.667、P < 0.05。

plot-starter.csv 控制标题、配色、图幅、分辨率、点的外观、标注数量、字体及图例位置。它参考现有火山图脚本，是可编辑的起始示例；用户最终论文出图规范仍待确定。只改图形预设不应改变分析结果。

可以复制配置文件、给副本新名字，再通过命令行的 --design、--analysis、--plot 使用副本。入口会把实际使用的配置复制到本次 runs/ 目录。

`batch-template.csv` 是预设批处理的空白输入列表模板。表头六列分别为 `label,protein_file,ace_file,protein_centered_file,preprocess_dir,acetyl_dir`；每一行代表一组数据，未使用的输入列留空。旧版五列文件仍可导入。界面也能直接添加行并导出同格式 CSV。模块选择、样本设计及分析/两种绘图参数保存在预设中，批次输入列表与预设分开。
