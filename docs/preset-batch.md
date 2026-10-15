# 预设组合与批量执行

流程分为两层：**数据预处理**先生成蛋白组和乙酰化组的分析数据，**图形绘制**再分别读取各自的结果。乙酰化组预处理需要蛋白组中心化表作为矫正输入。

```text
蛋白组 Excel → 蛋白组预处理 → preprocess-* 结果目录 → 蛋白组火山图
                         └→ pro_centered.xlsx + 乙酰化位点 Excel
                            → 乙酰化组预处理 → acetyl-* 结果目录 → 乙酰化组火山图
```

| 模块 | 每行需要的输入 | 自动衔接 |
| --- | --- | --- |
| 蛋白组预处理 | `protein_file`，蛋白组 Excel | 产生 `preprocess_dir` 和 `pro_centered.xlsx` |
| 乙酰化组预处理 | `ace_file`，乙酰化位点 Excel；若未选蛋白组预处理，还需 `protein_centered_file` | 优先使用本行新生成的蛋白组中心化表，产生 `acetyl_dir` |
| 蛋白组火山图 | 若未选蛋白组预处理，需 `preprocess_dir` | 读取本行新生成或已有的蛋白组预处理结果 |
| 乙酰化组火山图 | 若未选乙酰化组预处理，需 `acetyl_dir` | 读取本行新生成或已有的乙酰化组预处理结果 |

预设保存模块组合、样本设计、蛋白组分析参数和两套独立的火山图样式；不保存某一批次的原始数据。旧版用户预设兼容读取，原 JSON 文件不会被改写。

批次 CSV 使用 `config/batch-template.csv` 的六列：`label,protein_file,ace_file,protein_centered_file,preprocess_dir,acetyl_dir`。不使用的字段留空。旧版五列 CSV 也可导入，新增的 `acetyl_dir` 视为空。每行是一组数据，所选模块对每行依次运行。

各模块在 `runs/` 下新建独立的 `preprocess-*`、`acetyl-*`、`volcano-*` 或 `acetyl-volcano-*` 目录。`batch-*` 保存预设快照、每行的结果目录和失败原因，不覆盖已有结果。上游失败时依赖它的模块跳过，不会回退到该行填过的旧文件；独立分支可继续。某一行失败会记录原因并继续下一行；取消会停止后续模块。

乙酰化组差异分析目前固定为 SCRaV 与 Con 各 3 个样本、上调 FC ≥ 1.5、下调 0 < FC ≤ 0.667、原始 P < 0.05。乙酰化组火山图沿用这套判定口径；修改图题、颜色和尺寸只需重新绘图。
