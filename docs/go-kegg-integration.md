# GO / KEGG：编号、前景和背景

## 当前功能

软件从已完成且校验通过的前处理或 LOC 注释结果中准备分析列表，调用 DAVID Web Service，保存 GO/KEGG Chart，再进入统一的 R/ggplot2 绘图流程。原始 Excel、代码和图片均为只读；每次分析建立新的运行目录。

2026-10-21 已使用真实账号完成鳜鱼 RefSeq 默认背景链路验证：407个蛋白编号映射到406个 DAVID 基因，返回269条 GO、79条 KEGG；Benjamini≤0.05 分别5条，PNG/PDF/SVG 均成功生成。本次 DEP 自定义背景也已获得用户授权并完成真实联调：5215个 RefSeq 背景编号映射比例100%，实际 Population 切换为 ProMS_PASS_background（索引1），正式预设连续完成分析、GO图和KEGG图。DAP、PNAD目前完成本地集合核对，未向服务器提交。

## 提交编号

- **RefSeq Protein（新界面默认）**：蛋白组读取 `Protein accession`；乙酰化优先读取原始 `ACE protein accession`，不使用 `Correction protein accession`。自动将 `XP_044021427.1` 规范化为 `XP_044021427` 后去重，保留审计；这不是跨物种转换。多个蛋白转录本可以对应同一个 DAVID 基因，因此蛋白编号数与基因数不一定相同。
- **NCBI GeneID**：仅兼容以前生成的已核验注释结果，只使用已核验的 `confirmed` / `still_LOC` 编号，不自动选择 ambiguous 匹配。
- **Official Gene Symbol**：保留本地列表准备和历史预设兼容。当前 SOAP 实测未提供此 ID 类型，在线使用会明确停止；可使用 RefSeq 或核验后的 GeneID。

物种必须是当前输入的实际物种。软件核对原始蛋白描述或注释物种；不能因旧 KEGG 表含 dre 编号就把鳜鱼名称直接当作斑马鱼基因。

## 背景选择

| 选项 | 内容 |
|---|---|
| DAVID 默认背景 | 不上传背景，读取并记录服务实际背景名称和位置 |
| 当前数据全部可比较结果 | DEP 从 `All`；DAP 从 `All_Filtered` 提取与前景一致的编号 |
| 导入自定义背景文件 | 在当前结果中核对并对应文件内的编号或基因名称，实际上传为 Background |

依据用户 `figure10.19/GO` 参考，本次 DEP 背景为5193个去重基因（5215个蛋白编号），DAP 为1779个基因。背景包含显著和不显著结果，不用 UP / DOWN 并集代替背景。数字仅为这批数据的核对结果，不硬编码到程序。

前景必须是背景的子集；不满足则在联网之前停止。在线先上传前景，再上传背景（listType=1），恢复并核对前景列表和实际物种，选择并验证自定义 Population 后才请求 Chart。背景映射为空或未正确选中时停止，**不回退到默认背景**。

LOC 策略对前景和背景一致：保留 LOC，或同时排除名称为 `LOC+数字` 的行；去 LOC 不代表完成注释。RefSeq 模式可以直接提交这些条目的原始蛋白编号，不猜测基因名称。

## PNAD 等自定义前景

1. 选择能对应这批基因的蛋白组结果目录和实际物种。
2. 在“可选自定义前景列表”中选择该组的 `gene_list.txt`。
3. 背景选择“导入自定义背景文件”，选择配套的 `background.txt`。
4. 编号选择 RefSeq Protein；软件在当前结果内把名称对应到现有蛋白编号，不搜索跨物种同源基因。任何未对应条目都会在提交之前明确报错。
5. 点击“先准备基因列表”检查；准备模式不会连接 DAVID。

参考 PNAD 是同张九象限图的 Mid_Down 左中区，不增加额外 P 值筛选；背景是该图实际绘制的2104个共同基因。软件导入配套列表以保留这一口径，不根据上调/下调按钮重新计算 PNAD。当前参考前景1896、背景2104；去 LOC 后前景1536、背景1709，均已完成本地逐集合核对。

支持无表头单列 TXT，或带唯一 `gene_symbol` / `refseq_protein` / `gene_id` 等列名的 CSV、TSV、XLSX。PNAD 自定义列表填入后，前景由文件决定。留空则按上调/下调差异表提取。一个文件含多个候选编号列时，要求用户先明确单列，不猜测列。

## 分析与出图条件

- 默认请求 GO BP/CC/MF DIRECT 和 KEGG，EASE 上限1.0，最少命中2。EASE 阈值控制服务返回条目；1.0不表示全部条目显著。
- 绘图默认 Benjamini≤0.05、每类最多10项；可以改为每类前 N 或指定稳定通路 ID。后两种方式的选入不等于统计显著。
- 统一 R 图以 Fold Enrichment 为横轴、Count 为气泡大小、-log10(Benjamini)为颜色；输出 PNG/PDF/SVG、全部条目和绘图条目 CSV。
- 改变背景、物种、数据库版本会改变统计结果，不保证与旧表 P 值相同。没有显著条目时不放宽阈值凑图。

## 保存与批处理

DAVID 页面与预设批处理均保存编号类型、前景文件、背景模式/文件和 LOC 策略。旧预设继续保留原先的背景和编号设置；新界面初始选 RefSeq 与全部可比较结果。邮箱仅用于本次认证，不写入预设、项目文件、结果或软件包。

每次运行保存 `gene_list.csv`、`gene_audit.csv`、可选 `background_list.csv` / `background_audit.csv`，自定义文件快照和 SHA256，以及 `run_info.tsv` / `module.json`。在线完成另存原始 Chart XML、`go_chart.csv`、`kegg_chart.csv`。记录服务映射比例、候选和当前物种、实际 Population 名称、提交时间、源文件和背景哈希。结果通过同页按钮进入绘图时，传递实际编号类型和默认/自定义背景标签。

## 官方资料

- [Web Service 操作与背景列表支持](https://davidbioinformatics.nih.gov/content.jsp?file=WS.html)
- [背景、EASE、Benjamini](https://davidbioinformatics.nih.gov/documentation/tools/tech-gene-enrichment.html)
- [注册 Web Service](https://davidbioinformatics.nih.gov/webservice/register.htm)
- [Chart 导出](https://davidbioinformatics.nih.gov/documentation/tools/chartReport.html)


## FDR 单位修复（2026-10-22）

在线 SOAP 响应的 afdr（兼容字段 fdr）是百分数，新输出 Chart CSV 的 FDR 统一为 0–1：始终除以 100，包括小于 1 的百分数。例如 0.2472724088499384% 导出为 0.002472724088499384。空缺保留空白；非数值、非有限值及超出 0–100 的百分数停止导出并提示错误。

run_info.tsv 记录 fdr_source_unit=percent、fdr_output_unit=probability_0_1 与 fdr_conversion=divide_by_100；模块规范版本为 1.2。原始 david_chart_response.xml 保留不变。P-Value、Benjamini、Bonferroni、检验计数、默认 EASE 和绘图规则不受本次修复影响。

此规则仅用于解析在线 SOAP 响应。导入网页 Chart 不再除以 100，也不会自动覆盖或转换旧 CSV；旧任务可重新运行以生成独立的新结果。GO/KEGG 绘图当前按 Benjamini 筛选，与本次 FDR 换算独立。

DAVID模块新增“测试接口连接”：可选跟随系统或仅本次直连，检查DNS、官网HTTPS、WSDL、SOAP及可选邮箱认证，报告可复制/另存，不上传实验列表，不保存邮箱。此测试不改变正式分析的网络设置，也不保证大列表分析全程成功。GO和KEGG绘图的输入区新增“使用本次分析结果”，载入本次DAVID对应Chart并同步物种、方向、背景和编号类型；手动导入继续支持。

## 上下调合并入口与邮箱记忆

默认一次分别运行上下调并输出Up/Down双表，注册邮箱仅在本机自动记忆。详见[上下调一起分析](david-paired.md)。
