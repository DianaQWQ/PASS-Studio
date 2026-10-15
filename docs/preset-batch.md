# 预设组合与批量执行

流程按「蛋白组预处理 → 乙酰化组预处理 → 各自与联合绘图」执行。批处理界面先选择需要的预处理阶段，再从统一的图形模块清单中勾选火山图及其他图形；图形清单合计 23 个模块。每个模块都有独立结果目录；批次目录只保存预设快照、结果索引和错误记录。乙酰化组预处理需要同批蛋白组中心化表，位点数量统计直接读取原始乙酰化位点表。完整图形清单和计算口径见 [图形模块说明](graph-modules.md)。

| 输入列 | 哪些模块使用 | 自动衔接 |
| --- | --- | --- |
| `protein_file` | 蛋白组预处理 | 生成 `preprocess_dir` 和 `protein_centered_file` |
| `ace_file` | 乙酰化组预处理、位点数量统计 | 乙酰化组预处理生成 `acetyl_dir`；位点统计生成 `site_dir` |
| `protein_centered_file` | 乙酰化组预处理 | 如果本行选择了蛋白组预处理，优先使用新生成文件 |
| `preprocess_dir` | 蛋白组火山图、五种蛋白组矩阵图、联合图 | 可以填写已有结果，也可由本行蛋白组预处理生成 |
| `acetyl_dir` | 乙酰化组火山图、五种乙酰化组矩阵图、联合图 | 可以填写已有结果，也可由本行乙酰化组预处理生成 |
| `site_dir` | 位点数火山图 | 可以填写已有结果，也可由本行位点数量统计生成 |
| `external_file`, `external_file_2` | 两份鉴定表的蛋白 Venn | 每行分别填写两份 Excel |
| `enzyme_coverage_file` | 乙酰化酶家族覆盖图 | 填写 `class,family,detected` CSV |
| `enzyme_points_file` | 两种乙酰化酶散点图 | 填写酶散点注释工作簿 |

批次清单模板在 [config/batch-template.csv](../config/batch-template.csv)，表头为 `label,protein_file,ace_file,protein_centered_file,preprocess_dir,acetyl_dir,site_dir,external_file,external_file_2,enzyme_coverage_file,enzyme_points_file`。每行是一组数据，没用的列留空。界面可导入旧版五列或六列 CSV；导出使用全字段格式。

预设保存模块组合、样本设计、分析参数及各图形参数，不保存这一批原始数据路径。旧版用户预设可读，原 JSON 不会被改写。界面内有“两组预处理 + PCA 与质量控制”和“两组预处理 + 联合图”等起始组合，也可以在同一图形列表中搭配两种火山图与其他图形后保存。勾选后模块按执行顺序运行；新生成的结果会交给后续模块。若上游失败，下游不会退回去使用同一行填写的旧结果；无依赖的分支可继续。某行失败会记录原因，再处理下一行；取消会停止后续模块。

乙酰化组差异分析目前固定为 SCRaV 与 Con 各三个样本、每组至少两个非零矫正值、上调 FC ≥ 1.5、下调 0 < FC ≤ 0.667、原始 P < 0.05。统一模块选择不改变两种原有火山图的差异判定和输出；改样式无需重新处理原始 Excel。
