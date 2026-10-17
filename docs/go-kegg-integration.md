# GO/KEGG 富集分析与出图接入方案

当前实现：从预处理结果提取基因，调用 DAVID Web Service，保存 GO/KEGG Chart CSV，再交给统一绘图入口；手工表格导入仍可使用。GO 和 KEGG 的表格解析、条目筛选由 Python 完成，成图统一使用 R/ggplot2，按原始 GO/KEGG R 代码的样式生成 PNG/PDF/SVG。联网部分已通过模拟服务测试；2026-10-17 真实邮箱认证请求仍超时，尚未完成真实在线富集验证，不能将模拟结果当成生物学验证。

## 目标与现有依据

软件将差异基因列表准备、DAVID 富集、GO/KEGG 绘图作为三个独立阶段。蛋白组和乙酰化组预处理结果可以进入同一富集流程；GO/KEGG 成图仍放在统一的“图形绘制”页，并可加入预设批处理。原始 `figure/GO` 与 `figure/KEGG` 仅作只读参照。

现有 GO/KEGG 导出表的共同字段是 `Category`、`Term`、`Count`、`List Total`、`Pop Hits`、`Pop Total`、`P-Value`、`Benjamini`、`Fold Enrichment`、`Full Term` 和 `User Ids`。旧 GO 图合并 BP/CC/MF 并用气泡大小表示 Count、颜色表示 `-log10(Benjamini)`；旧 KEGG 图使用相同编码。旧脚本按黄色单元格或固定行号选条目，且包含旧机器的绝对路径。这些选择应迁移为显式、可保存的通路 ID 列表或筛选规则，不能作为默认的统计条件。

旧 KEGG `Full Term` 以 `dre` 开头，提示这批旧表可能为斑马鱼；用户决定新模块每次运行选择物种，不固定为斑马鱼。旧 GO 分类是 `GOTERM_BP_DIRECT`、`GOTERM_CC_DIRECT`、`GOTERM_MF_DIRECT`，KEGG 分类是 `KEGG_PATHWAY`。部分旧表没有结果行，例如 PNAD 的 GO CC/MF；导入器应显示“无结果”，不能伪造数值。

## 分阶段的数据流

1. **列表准备**：从已完成且通过校验的 `preprocess-*` / `acetyl-*` 目录，按所选上调或下调工作表提取基因。输出去重后的 ID 文件，以及记录来源行、空值、重复和复合名称的检查表。原先的 DAVID 操作没有上传自定义 Background，因此当前模式保留 DAVID 默认背景；`All` 和 `All_Filtered` 不作为背景提交。不得自动截断列表。
2. **富集分析**：已接入 DAVID Excel/CSV/TSV Functional Annotation Chart 只读导入，兼容单表和 GO 的 BP/CC/MF 多表。联网模式使用 DAVID SOAP Web Service，结果转换为相同的 Chart CSV 格式，供统一绘图模块读取。在线结果的真实服务返回格式仍须用注册账号核验。
3. **结果筛选与绘图**：Python 解析 Chart 并按分类、`Benjamini` 阈值、每类 Top N 或用户指定的 term ID 选择条目。默认保留 `Benjamini ≤ 0.05`，每类最多 10 项；选择“每类前 N”或“指定通路 ID”时遵循对应规则，不将手工选入等同于统计显著。R/ggplot2 复用原 GO/KEGG R 代码的结构和配色，以 Fold Enrichment 为横轴、条目为纵轴、Count 为气泡大小、`-log10(Benjamini)` 为颜色。界面可调整标题、字体大小、画布和 DPI；字号为基准字号，默认 12 pt，可调 4–36 pt。输出 PNG/PDF/SVG、用于绘图的 CSV 与参数快照。手工表导入、在线 Chart 和预设批处理共用这一套 R 成图流程。

单个 DAVID Chart 可以同时包含 GO 与 KEGG，导入后按 `Category` 分开。GO 也可读取存有 BP/CC/MF 表的文件夹。新版 Chart 中 `Term` 可能只有名称，编号与名称位于 `Full Term`；导入器优先使用 `Full Term` 保留稳定条目 ID。绘图引擎改为 R 不改变导入格式、差异筛选或多重检验口径，也不需要重新进行 DAVID 分析。

每阶段新建独立 `runs/` 子目录。富集运行记录至少保存：源预处理目录及哈希、提交与映射的基因数量、物种及 ID 类型、前景和背景列表及其来源、DAVID 分类、EASE/Count 阈值、DAVID 知识库版本或查询时间、原始导出/响应、归一化表和错误日志。绘图运行记录另存入选条目的稳定 ID 与排序规则，以便以后改样式时不重新查询 DAVID。

## DAVID 接入边界

DAVID 的 Functional Annotation Chart 提供 Excel/CSV 导出；其 `P-Value` 为 EASE（修正 Fisher）结果，`Benjamini` 是另一列多重检验校正值，不能混为同一指标。背景集合会影响富集结果，必须在每次运行中明确记录。DAVID 的在线数据库会更新，旧富集表和新查询的 P 值不保证一致。

批量自动分析使用 DAVID 的**有状态 Web Service**（`authenticate`、`addList`、`getSpecies`、`setCurrentSpecies`、`setCategories`、`getChartReport`），不循环调用网页 URL API。Web Service 需要用户在 DAVID 页面注册机构邮箱。邮箱仅在当前界面输入并用于本次验证，不写入项目代码、运行记录、预设或打包资源。每次选择物种后，软件按 DAVID 对当前基因列表返回的候选物种顺序选择其位置索引并核对；不能把 NCBI Taxonomy ID 直接传给 `setCurrentSpecies`。使用 DAVID 默认背景，不上传 `All` 或 `All_Filtered` 作为背景。网络失败时保留已准备的基因列表，允许稍后再分析或导入 DAVID 导出表继续绘图。

DAVID 官方 Web Service 文档对**基因/通路聚类报告**说明超过 3,000 个基因的任务不会处理；当前软件调用的是 Functional Annotation Chart，不能把此限额直接套用到 Chart。仍需实际核验大列表性能与映射情况，不能静默抽样或截断。

## 与现有项目的接口

- 侧栏“DAVID 富集分析”选择蛋白组或乙酰化组预处理结果，分别准备 Up 或 Down 基因列表；当前使用 DAVID 默认背景，不自动提交自定义背景。
- 将 DAVID 结果归一化为一张表，至少包含 `analysis_id`、`dataset`、`direction`、`category`、`term_id`、`term_name`、`count`、`list_total`、`pop_hits`、`pop_total`、`ease_p`、`benjamini`、`fold_enrichment`、`user_ids`、`selected`。保留全部原始列，导入字段不完整时明确报错。
- 统一“图形绘制”页提供 GO 气泡图与 KEGG 气泡图，输入为 Chart 文件或 GO 的 BP/CC/MF 表文件夹。预设链路为：蛋白组/乙酰化组预处理 → 列表准备 → DAVID 查询或导入 → GO/KEGG R 绘图。
- 回归核验选取现有 DEP/DAP/PNAD 表，检查分类、条目 ID、Count、EASE P、Benjamini、Fold Enrichment 和图中条目选择；原始 Excel/PDF/PNG 不改动。

## 需要确认

1. 已确认：物种每次运行选择；旧分析上传 `Official Gene Symbol`，`List Type` 选 `Gene List`。
2. 已确认：旧分析只上传目标基因列表，没有另上传自定义 Background；旧表的具体 DAVID 数据库版本与分析阈值仍需从原运行记录核对。
3. 原图黄色高亮的条目是否由人工生物学判断选出；首版建议把它们迁移为可编辑的 term ID 选择，不将颜色视为统计显著性。
4. Web Service 的请求和 Chart 转换已接入并通过模拟响应测试；2026-10-17 真实邮箱认证仍超时，未得到 `true` 或 `false`，尚未进入基因提交和富集步骤。需在认证恢复后确认物种切换、类别设置、基因映射情况及 GO/KEGG 表与旧表的口径差异。

## Web Service 注册与首次使用

1. 打开 [DAVID Web Service 注册页](https://davidbioinformatics.nih.gov/webservice/register.htm)，填写名字、姓氏、单位邮箱和机构，学术研究选择 `Academic`，然后提交。DAVID 要求使用所属机构的邮箱。
2. 按注册页提示，用自己注册的邮箱替换 [官方认证检查地址](https://davidbioinformatics.nih.gov/helps/WS_Python_README.txt) 中 `YourRegisteredEmail@your.org`；返回 `true` 表示邮箱已被 DAVID 识别。网页可能沿用旧域名，优先用官方 Python 说明中的 `davidbioinformatics.nih.gov` 地址。
3. 在软件的“DAVID 富集分析”页选择已完成的蛋白组或乙酰化组预处理目录、上调或下调、物种，填入注册邮箱并运行。首次可先用“先准备基因列表”检查提交清单；该按钮不会访问 DAVID。
4. 查看新建的 `runs/david-*` 目录。`gene_list.csv` 是提交基因，`gene_audit.csv` 记录空值、重复及复合名称；在线完成后产生 `go_chart.csv`、`kegg_chart.csv` 和原始 Chart XML。GO/KEGG 图从同页快捷入口进入统一绘图模块。

## DAVID 官方资料

- [Functional Annotation Chart 与导出](https://davidbioinformatics.nih.gov/documentation/tools/chartReport.html)
- [Gene Enrichment Principles：背景、EASE、Benjamini](https://davidbioinformatics.nih.gov/documentation/tools/tech-gene-enrichment.html)
- [Web Service 操作列表](https://davidbioinformatics.nih.gov/webservice/services/listServices)
- [Web Service 注册](https://davidbioinformatics.nih.gov/webservice/register.htm)
- [DAVID 文档与列表规模说明](https://davidbioinformatics.nih.gov/documentation/)
