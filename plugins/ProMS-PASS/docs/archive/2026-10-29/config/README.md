# 配置目录

sample-design.csv 将输入强度列名映射到 SCRaV/Con 分组。输入表的样本列须与这里逐列同名、同序。

analysis-defaults.csv 控制组名、每组最少非零重复数、上调/下调 FC、P 值阈值与保留小数位数。当前数值用于复现现有蛋白组 R 脚本：每组至少 2 个非零值、FC ≥ 1.5 或 0 < FC ≤ 0.667、P < 0.05。

plot-starter.csv 控制标题、配色、图幅、分辨率、点的外观、标注数量、字体、字体大小（font_size，单位 pt）及图例位置。它参考现有火山图脚本，是可编辑的起始示例；用户最终论文出图规范仍待确定。只改图形预设不应改变分析结果。

可以复制配置文件、给副本新名字，再通过命令行的 --design、--analysis、--plot 使用副本。入口会把实际使用的配置复制到本次 runs/ 目录。

`batch-template.csv` 是预设批处理的空白输入列表模板。每行是一组数据，未使用的输入列留空；新增的 `site_dir,external_file,external_file_2,enzyme_coverage_file,enzyme_points_file` 分别供位点火山图、外部表 Venn 和酶图使用。旧版五列或六列 CSV 仍可导入，缺少的新列按空值处理。界面也能直接添加行并导出同格式 CSV。模块选择、样本设计、分析参数和各图形参数保存在预设中，与批次输入列表分开。

`enzyme-coverage-reference.csv` 是旧家族覆盖图中人工统计数字的可编辑副本，不会根据预处理结果自动推算酶家族。使用新的数据集时，请先核对并另存自己的 `class,family,detected` 注释表。
