# 分析与绘图模块

config.R 提供通用配置解析；proteomics.R 提供样本设计/输入校验、逐行中心化、等方差双侧 t 检验和差异筛选；volcano.R 读取图形预设并生成火山图。旧脚本中的 E:/、F:/ 路径、自动调用与覆盖输出都没有带入新模块。入口在 scripts/run_proteomics.R，每次输出到新的 runs/ 目录。

计算采用现有 R 脚本作为方法基线，但修正其中 P 值计数的 NA 处理。现存的差异 Excel 表来自另一版流程，其 All 工作表包含未通过重复数过滤的行；具体差异见 docs/validation.md。