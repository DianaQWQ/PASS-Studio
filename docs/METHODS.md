# 数据与计算方法

返回[使用入口](../README.md)；架构和扩展见[开发文档](DEVELOPMENT.md)。本文描述 2026-10-29 核对的实现，默认阈值不代替某次任务保存的参数。旧批次的输入行数和上下调数量不是新项目的预期答案。

## 输入、分组与导入

| 入口 | 输入及数据层级 | 关键要求 |
| --- | --- | --- |
| MaxQuant 整理 | 已完成搜索的 proteinGroups / Acetyl (K)Sites 文本结果 | 选择本次来源、样本和参考；不解析原始 Bruker 谱图或执行 MaxQuant 搜索 |
| 蛋白组预处理 | pro.xlsx 与样本设计 CSV | 标准表前四列为 Protein accession、Protein description、Gene name、Unique peptides；其后为设计声明的强度列 |
| 乙酰化预处理 | ace.xlsx 与对应 pro_centered.xlsx | 标准 ace 第一行说明、第二行12列表头，Gene name 在第5列、六个强度在第7–12列；矫正蛋白表须含 Normalized_FC_Pval |
| 已有结果绘图 | 对应阶段完成的运行目录 | 保留 run_info、工作簿、配置及哈希；可定位唯一内部结果，有歧义时须选择具体目录 |
| 自定义火山图 | XLSX/CSV/TSV/TXT 的 FC/P 表 | 明确工作表、列、FC 或 log2FC 及阈值；不伪装为已完成预处理 |
| GO/KEGG 绘图 | 已有 DAVID Chart 文件、GO 分类文件夹或本次在线结果 | 按 Category 区分分类，双表须分别选择 Up/Down |

自定义布局先经“导入与样本设计…”选择表头、映射字段、添加样本和实验/对照方向。强度列必须与设计同名同序，名称唯一。向导检查全部行、无缓存公式、非数值和负数，不只检查预览。生成输入快照，不改源表。

蛋白组预处理接受两组设计，每组至少满足有效重复阈值；乙酰化矫正目前要求两组各三重复。PCA、Pearson、RSD、两种差异热图及现有联合图也受六样本设计限制。不能自动丢弃额外样本或补重复。乙酰化向导可将实际样本名映射到内部 SCRaV/Con 编码，并保存 sample-display.csv；矫正蛋白表须与样本名及比较方向一致。

缺失规则属于各模块，不做全局统一填零：整理/蛋白组预处理对允许的空白强度按零处理；乙酰化输入缺失、无效数字、负值按其严格校验报错；PCA、RSD、Pearson 的处理见下文。

## MaxQuant 整理

实现：`app/preparation*.py`、`maxquant_import.py`、`maxquant_reference.py`、`maxquant_peptides.py`。

| 输出首表 | 来源与强度 | 一行的含义 |
| --- | --- | --- |
| pro.xlsx / Sheet1 | proteinGroups.txt 的 LFQ intensity + Experiment | 一个 MaxQuant protein group |
| ace.xlsx / Sheet1 | Acetyl (K)Sites.txt 的 Intensity + Experiment 总列 | 一个保留的 K 位点 |

有独立总蛋白组结果时分别整理，不要求蛋白组工程同时有乙酰化位点文件。整理只生成输入表、设计、样本映射、审计及来源快照，不在此处进行归一化、FC/P 或蛋白丰度矫正。

### 蛋白归属与位点

蛋白主表采用第一条 Majority protein ID 作代表 accession，完整成员保留在审计。一组的定量不拆分、不复制给每个候选蛋白；相同代表 accession 出现在不同组时要求核对。位点优先使用 Protein 与 Position，必要时按代表蛋白在 Proteins 中的索引取 Positions within proteins，不错配其他成员的位置。只用样本总强度，不再相加 ___1/___2/___3 分项。

### 主表筛选

- 反向库/Decoy 按本行 `Reverse` 或 `Decoy` 任一为 `+` 及对应开关删除；两列同时出现时不以空白列覆盖另一列的 `+`，同一行只计一次反向库原因。污染物仍按本行 Potential contaminant=+ 及对应开关删除。不因候选编号出现 REV__/CON__ 前缀而删行，未标记的全前缀组也不因此删除。
- 蛋白组默认排除 Only identified by site；Unique peptides 下限默认0。
- 乙酰化只保留 K，定位概率默认 ≥0.75，阈值0关闭此项筛选。定位概率是搜索定位评分，不是由本软件重新计算的显著性或生物学真实性。
- 保留全零行与原始零值；允许的空白/NA 按0整理并记录。非数字、负数和 NaN/Inf 定量强度报错。
- 无反向/污染标记不表示跳过其他质量检查。排除原因可能重叠，不能将原因计数直接相加作为总删除数。

### 基因名与参考版本

不复用旧 pro/ace 实验表。优先使用本次搜索对应 NCBI feature table 的 CDS product_accession→symbol，或 GFF3 的 protein_id 与 gene/转录本关系。使用带版本号的完整 accession 精确匹配；核对 assembly、来源清单、参考 SHA256。已登记且 FASTA 全文件哈希一致的兼容记录可配对同版参考，不凭相同文件名自动套用。

没有同版参考匹配时，可使用源表唯一明确的 Gene names 或本次 FASTA 的 GN=、[gene=…]、LOC 信息。多个名称冲突或无明确名称时用原 accession 占位并记审计，不从描述推测同源名称，不把未知蛋白全部合并成 Unknown。内置特定参考的登记在 config/maxquant-reference/reference.json，仅匹配适用来源，不是通用物种注释库。

LOC 名称推断模块已移除。上述 MaxQuant 参考匹配保留，历史核验注释仅只读兼容；不会因描述含“like”自动推断新符号。

### 肽段明细 Peptide_quant

两表首表后附加 Peptide_quant，必要时续写 Peptide_quant_2 等，超过 Excel 单表行数不截断。一行是 evidence.txt 的一条所选样本观测；同序列可因样本、电荷或修饰不同而多行。它不是不重复肽段清单，乙酰化工程中也可能包含未修饰肽段。

通过 evidence 的 Peptide ID 与 peptides 的 id 精确关联 Unique (Groups) 和 Unique (Proteins)。组唯一不等于单蛋白唯一；明细 Intensity 不是蛋白 LFQ，不向各候选成员分摊。

| 类别 | 31列的原样字段，按类别中的顺序排列 |
| --- | --- |
| 证据/序列 | ID、Sequence、Length、Modifications、Modified sequence |
| 展示注释 | Protein accession、Protein description、Gene name (reference) |
| 鉴定/定量 | Charge、m/z、Mass error [ppm]、PEP、Score、Experiment、Intensity |
| 唯一性/归属 | Unique (Groups)、Unique (Proteins)、All protein accessions、Leading proteins、Leading razor protein、Protein group IDs、Peptide ID |
| 来源/修饰 | Raw file、Source experiment、Acetyl (K)、Acetyl (K) Probabilities、Source row、Protein accession source |
| 鉴定说明 | Type、鉴定方式、修饰序列空缺原因 |

Experiment 是规范样本名，Source experiment 保留原名。Gene name (reference) 是明细展示注释，不替代主表 Gene name。Modified sequence 保留原值；MATCH 为匹配转移，MS/MS 为直接鉴定，未知类型不猜测。空白不等于未修饰，缺列也单独说明，不按修饰名称补写位点。

明细按自身反向/污染标志筛选，反向库同样识别 `Reverse` / `Decoy` 两列，先执行标志筛选再校验蛋白归属；被排除的 Decoy 记录不因 Proteins 为空而中止导入。未排除记录仍须满足代表蛋白属于非空 Proteins 候选列表，不放宽空值或不一致校验。明细不按主表是否保留该蛋白/位点裁剪，也不套用主表 Unique peptides 或定位概率阈值。非唯一、未修饰及 PEP/Score 空白仍可保留；PEP、Score、Mass error 的 NaN 按质量字段缺失写空，定量强度的非有限值仍报错。无 evidence 时留空表头并提醒；缺 peptides 时唯一性留空并提醒。

明细仅附在原整理的 pro/ace，导入向导的 input.xlsx 和后续预处理结果不再复制大明细。需要追溯时回查原工作簿及来源快照。共享只读读取器只读所需工作表，不为预览首表扫描整份肽段表。

## 蛋白组预处理

实现：`R/proteomics.R`，配置为 config/analysis-defaults.csv 与实际保存的 analysis.csv。

1. 按设计取原始强度，允许的缺失按零计；每行以全部非零样本强度的均值中心化，零保持零。
2. FC 为实验组与对照组非零中心化强度均值之比。对照无有效值则不可计算；实验组无有效值时可得0。
3. P 值来自两组原始正强度取 log2 后的双侧等方差 t 检验；各组至少两个正值，无法计算时留空。不对原始 P 作多重校正。
4. 两组正强度重复数均达到 min_nonzero_per_group 才进入筛选保留集合；默认2。默认上调 FC≥1.5，下调 0<FC≤0.667，均要求原始 P<0.05。
5. FC 与中心化值按 round_digits（默认6）保留小数；阈值从本次 analysis.csv 读取，不能用另一次界面草稿解释旧结果。

pro_centered.xlsx 的 Normalized_FC_Pval 保留全表处理结果；pro_DE.xlsx 的 All 是通过重复数过滤的全体，Up/Down 是其中差异子集。All 不是原始所有行，也不是 Up/Down 的并集。基因、蛋白组、蛋白编号、去重 RefSeq 和 DAVID 基因的数量各有层级，不能混称。

## 乙酰化组预处理

实现：`R/acetylation.R`，以 2026-10-14 修正版为计算基线，当前为固定三对三规则。

1. 按 Gene name 汇总位点强度并计位点数，逐行按全部非零样本均值中心化；只移除能明确识别的合计行。
2. 与蛋白组按基因匹配。同基因多个蛋白条目，选择六个原始 LFQ 总和最大的条目，严格并列时保留第一条。
3. 对每个样本，将乙酰化中心化值除以所选蛋白中心化值；任一为零则不产生有效矫正值，结果保留六位小数。
4. 两组各至少两个有效非零矫正值才保留。FC 为两组有效矫正值均值之比；P 为正矫正值 log2 后双侧等方差 t 检验，无法计算则空白。
5. 固定上调 FC≥1.5，下调 0<FC≤0.667，均要求原始 P<0.05，不作多重校正。

输出 ace_pro_merged.xlsx 与 acetyl_results.csv。Merged_Data 为合并层，All_Filtered 为有效重复过滤后集合。ACE protein accession 是乙酰化来源代表，Correction protein accession 是实际矫正蛋白，不能互换解释或错用后者作为乙酰化 DAVID 前景。

## 标准结果接口

`app/analysis_data.py` 集中定义逻辑用途；新结果的 analysis-data.json 带 schema_version=1、表头及文件校验。旧结果按只读适配载入。

| 用途 | 蛋白组 | 乙酰化组 |
| --- | --- | --- |
| PCA 矩阵 | pro_centered.xlsx / Normalized_FC_Pval | ace_pro_merged.xlsx / All_Filtered |
| RSD/Pearson 质控 | pro_centered.xlsx / Normalized_FC_Pval | ace_pro_merged.xlsx / Merged_Data |
| DAVID 全部可比较背景 | pro_DE.xlsx / All | ace_pro_merged.xlsx / All_Filtered |
| 上调/下调 | pro_DE.xlsx / Up、Down | ace_pro_merged.xlsx / Up (FC>=1.5 & P<0.05)、Down (FC<=0.667 & P<0.05) |

不要为了看起来统一而把 PCA 和质控改读同一个乙酰化表。R 热图仍通过校验后读取其标准布局：蛋白 All，乙酰化 Merged_Data，并按来源差异阈值选择；不保证所有模块都使用相同数据宇宙。

## PCA、RSD、Pearson 和差异热图

PCA、RSD、Pearson 的计算和绘图均为 Python；两种差异热图为 R/pheatmap。

| 图形 | 数据与算法 |
| --- | --- |
| PCA | 蛋白用原始 LFQ，乙酰化用基因汇总强度 *_sum；任一组至少两个正值的特征可进入候选。正值 log2，缺失按该特征行均值填补，去零方差特征，按样本标准差（ddof=1）标准化，经 SVD 得分和解释方差 |
| RSD | 按组保留三个原始丰度均为有限正值的特征，样本标准差/均值×100%。两组的有效特征集合可不同；不对数转换，不使用蛋白矫正后的乙酰化值 |
| Pearson | 每对样本用有限的成对观测计算相关，保存 complete_pairs；缺失不填补，有限零值可参与。少于两对或零方差时拒绝无定义结果。保留六样本36个有序配对 |
| 六样本热图 | 从对应差异集合分别按 FC 选上/下调 Top N，使用中心化/矫正值，对每个特征跨样本标准化，再聚类。标签是特征展示名，不等于先按基因合并 |
| 组均值热图 | 同样选差异特征，使用来源中心化/矫正值的组均值，不额外改为六样本 Z 分数；保留上下调标记 |

PCA 坐标符号有任意性，绘图可按旧布局镜像 PC1，得分 CSV 不变，记录显示翻转。椭圆是视觉散布范围，默认约1.5倍组内标准差；界面的 ellipse_level 并非统计置信区间。

RSD 使用1.5倍IQR箱线，保留逐行结果；显示上限按分位数设置，不代表删除对应观测。具体显示参数与代码分别在 pca_style、rsd_style、pearson_style、R/graph_matrix.R。

## 火山图与专项图

| 图形 | 输入与规则 |
| --- | --- |
| 蛋白/乙酰化火山图 | 读取完成结果的 FC/P 和来源阈值；自定义表另记列映射、FC/log2FC 与阈值。P=0 的显示截断有记录，不改原始统计 |
| 预处理上下调柱图 | 单次预处理与预设批处理均从完成结果的 up_rows/down_rows 取计数，另建 summary-bar 目录，保存PNG/PDF/SVG并进入结果图集；上调红、下调蓝，不重复做差异检验 |
| 九象限 | 用户选择的蛋白/乙酰化结果按共同基因匹配，两种 FC 的 log2 值分区；差异标注另受 FC/P 条件约束 |
| 全基因 Venn | 根据蛋白中心化表与乙酰化合并表动态求唯一基因交并集 |
| 数据组成柱图 | 动态区分条目、位点、蛋白、基因数量，仍需访问并核对乙酰化原始输入 |
| 差异柱图/差异基因 Venn | 按指定 FC/P 统计唯一基因；同基因多条蛋白按模块既有代表/最小P规则定方向，不直接用行数替代基因数 |
| 位点数量统计 | 从原 ace 按蛋白和样本计正强度位点数，计算三对三均值 FC 及双侧等方差 t 检验；只输出统计表 |
| 位点数量火山图 | 读取 site-count 完成结果，独立设置 FC/P 和标签参数，不重新计位点 |
| 外部鉴定 Venn | 两份 Excel 明确工作表、表头行、编号列后求集合。默认 Protein_quant 第1行、Site_quant Normalized 第2行，可修改 |
| 酶家族覆盖图 | 读取 class,family,detected 人工注释 CSV；内置 reference CSV 只是旧图数字快照，不自动识别新数据酶家族 |
| 两类酶散点图 | 使用16列点信息工作簿中的 FC、P、基因和人工高亮颜色，分别选择蛋白/乙酰化对应图记录 |

联合模块按用户选择的两份结果直接读取所需Excel，仅检查文件可读、必要工作表和列；不要求输入来源绑定或同次运行记录。具体集合清洗、排序和边界以 R/graph_joint.R、graph_site.R 及每次 plot_data/audit 为准；不能把历史图写死的数字当作新数据结论。

九象限的 `九象限基因列表.xlsx` 仅含“全部绘图基因”一表。直接使用本次 `plot_data.csv` 中全部实际绘制行，不增加P值或FC筛选、不去重、不重算log2FC。按原象限值 Up_Up、Up_Mid、Up_Down、Mid_Up、Mid_Mid、Mid_Down、Down_Up、Down_Mid、Down_Down 分组排序（前者蛋白组、后者矫正后乙酰化），组内保持绘图数据顺序。包含所属象限、基因名、双方蛋白编号、双方FC/P和双方log2FC，缺失P保留为空。Excel与图片放在同一图表目录，不分象限建文件或工作表，原绘图CSV与统计规则不变。

## DAVID GO和KEGG

接口性能记录不参与统计：每次调用记录实际起止和状态，以单调时钟计时。接口耗时包含 SOAP XML 解析，其解析耗时单列，不能重复加总；Chart条目提取和规范化另列“富集结果解析”；Excel构建及保存另列“Excel导出”。取消请求后在原调用返回或原超时触发时结束计时，不改变原取消检查位置；已返回但任务已取消的调用标为cancelled。复用旧步骤不会产生新的接口耗时。

仅上调、仅下调、上下调一起运行均通过共享导出器生成 `DAVID_results.xlsx`：预处理结果单方向仅含对应Up或Down表，联合含两表；自定义集合使用用户集合名称作为单工作表名（Excel非法字符替换、最长31字符，完整名称仍在记录中），CSV继续保留。通路结果表仅追加“成员基因名”列；原 User Ids、通路、成员顺序/重复及计数/P值等统计列保持不变，CSV和绘图筛选不变。优先读本次已验证结果的全部可比较数据中的明确编号—基因名映射，再按 Taxonomy ID 匹配并经 SHA256 校验的内置同物种 NCBI feature table 补充。RefSeq 去版本仅用于查找，原编号保留；不按跨物种同源、列位置或蛋白描述猜测。所有已知映射名称不一致、多名称或注释歧义标为 `[冲突:原编号]`，无映射标为 `[未匹配:原编号]`；LOC 名称照实保留，不推断别名。各成员用分号按原列表顺序显示，不新增工作表。旧结果只读，新增列作用于后续生成的 Excel。

实现：david_analysis、david_inputs、david_pair；Python 解析和筛选，R/ggplot2 绘图。

### 前景、编号与物种

默认上下调一起运行：先本地检查两份列表和背景，再使用独立会话分别富集，不合并前景或 P/FDR。在线 DAVID_results.xlsx 为 Up/Down 双表，GO/KEGG 按方向进入绘图。空方向不上传，失败/取消保留成功方向。旧预设中的结果内列表选择继续兼容；独立外部列表请使用自定义基因集模式，没有强制上下调方向。

RefSeq Protein 用原始蛋白 accession 去 .1 等版本号后去重，记录审计；乙酰化使用 ACE protein accession，不用 Correction protein accession。去版本号仅用于 DAVID 提交，与 MaxQuant 同版注释时的完整 accession 精确匹配是两回事。多个蛋白编号可映射同一个 DAVID 基因。

预处理结果模式中的NCBI GeneID保留历史核验注释兼容，只用已核验编号，不选择ambiguous；自定义模式直接提交合法的正整数GeneID，无历史注释要求。Official Gene Symbol 也保留配置/旧预设兼容，但不能保证服务接口接受。2026-10-21 的 SOAP 联调未提供该类型；今日可用类型应以实际接口返回为准，不从旧网页操作推断。物种每次选择，并与实际描述/来源核对，不跨物种猜同源基因。

### 独立自定义基因集

无需预处理目录、run_info.tsv、任务状态或来源MD5，不要求成员存在于本软件结果。支持文件XLSX、CSV、TSV、TXT（UTF-8，可带BOM）和粘贴。XLSX工作表由用户明确选择；表头行、无表头起始行和编号列按列位置选择并展示列名，不按多个候选列猜测。原始行号保留，表内空值可见。粘贴按空白、逗号或分号拆分。

可视化条件仅执行文本等于/不等于、属于/不属于集合、包含和数值比较，多个条件按AND或OR组合；无任意代码求值、不自动加入FC/P筛选。筛选后逐条进行格式检查、可选转换与编号去重，保留原始编号、规范化、候选和决定；数量标为条目/编号数。直接RefSeq去版本号用于提交并记录，直接GeneID或Symbol不强制本地映射。服务是否接受编号类型由本次getConversionTypes核对，不静默替换。

转换可选择已有结果或同物种登记参考。已有结果读取明确编号列与基因名/核验注释，参考按Taxonomy ID及SHA256校验；不跨物种。多候选、一对多、冲突、未匹配及无效格式在预览和审计中分开记录，不猜测选择。用户可修正或明确仅使用可确定条目；全部无效停止，背景缺项必须修正。预览确认后，源表内容或实际转换列表变化会要求重新预览。

自定义前景与背景分别选表、选列、条件及编号处理；不把前景自动当背景。预览完整列出实际准备提交编号与背景缺项，导入和本地预览不创建SOAP会话。在线启动后共享既有DAVID算法与输出；addList返回比例与所选物种返回数量按服务口径展示，不由本地格式检查推断“已识别”。缺少成员基因名映射时显示未匹配/冲突标记，不阻断有效编号富集。

### 背景

| 背景模式 | 内容 |
| --- | --- |
| DAVID 默认 | 不上传自定义背景，记录服务实际 Population |
| 当前全部可比较结果 | 蛋白 All 或乙酰化 All_Filtered，使用与前景一致的编号类型 |
| 自定义背景文件 | 独立模式直接读取和处理所选表列；旧结果内列表模式在当前结果中对应，上传为Background |

背景包括符合比较条件的显著和非显著结果，不用 Up/Down 并集替代。前景必须在所选自定义背景内，不满足在联网前停止。自定义背景映射为空或 Population 切换未验证时停止，不回退到默认背景。LOC 保留/排除策略同时作用于前景和背景，去 LOC 不代表完成注释。

PNAD 等特殊集合应导入明确前景及配套背景，不能用上下调按钮自行重构。参考 PNAD 源于九象限 Mid_Down 的实际共同基因集合，不额外增加 P 筛选；旧数据的集合数字只属于该批。

独立导入允许任意列名及多候选列，由用户明确选择；旧结果内列表的无表头单列及历史表头继续兼容。

### 分析条件与绘图条件

- 在线默认请求 GO BP/CC/MF DIRECT 与 KEGG；EASE 上限1.0、最少命中2，控制返回条目，EASE=1.0 不表示全部显著。
- 新组合绘图默认 Benjamini≤1、每类最多10项；用户显式保存的阈值保留，可主动修改。该设置只筛选本地绘图，不改变在线请求或蛋白/乙酰化差异分析。每类前N或指定稳定ID也不等于统计显著。
- 有效 Chart 筛选后为0条属于正常空结果，保存全部条目、空 plot_data、设置和原因，不调用绘图器、不伪造图片。上下调独立处理；一个方向失败仍保留另一个方向，状态分别记录。
- 横轴 Fold Enrichment，气泡大小 Count，颜色 -log10(Benjamini)。Full Term 保留条目ID和名称；GO按分类分面，原表、全部标准条目与实际展示条目分别保存。
- 在线 SOAP afdr/fdr 是百分数，新输出 FDR 始终除100转为0–1；例如0.247%约为0.00247。记录转换单位并保留原始XML。网页 Chart 导入不重复除100，不重写旧 CSV；Benjamini 与 FDR 不是同一列。
- “使用本次分析结果”传递 Chart、方向、物种和背景标签，用于识别/标注，不因传了标签重做富集。已有 Chart 绘图无需在线认证。

注册邮箱在本机自动记忆并可改/清空，不写入项目、预设、结果或发布包。“测试接口连接”检查 DNS、HTTPS、WSDL、SOAP 和可选认证，不上传实验列表；只诊断本次连接，不证明大列表富集必成功。

在线输出保留基因列表、审计、背景/自定义文件快照、原始响应、标准 Chart、映射比例、实际物种/Population 与时间。2026-10-21 曾对获准的鳜鱼蛋白下调及DEP背景完成真实联调；这是历史验证，不构成未来任意数据上传许可，也不保证不同数据库时间的 P 值一致。

## 论文样式与导出

新图形目录默认“论文统一”、基准9pt；已有显式参数优先保留。论文模式字体用 paper_font（默认Arial，可选Times New Roman、DejaVu Sans、Microsoft YaHei），旧图形的 font_family 在原有样式路径使用。中文在 Python 有雅黑补字；字体可用性仍受机器影响。

| 控制 | 论文默认及含义 |
| --- | --- |
| 标题、轴标签 | 基准的1.2倍、1倍 |
| 刻度、图例、注释 | 各为基准的0.9倍；独立值0表示继承 |
| 底色和轴线 | 白底、0.6pt；保留各图数据语义的调色方案 |
| 单栏/双栏 | 宽85mm / 180mm，按当前长宽比设高，受2–30英寸范围约束；不是期刊合规承诺 |
| PNG | 按指定DPI输出；样式快捷预设设为600DPI。过大的像素组合在样式对话框被阻止 |
| PDF/SVG | 矢量几何；PCA PDF不嵌整页PNG，嵌入字体；Python SVG保留文本，R SVG可能转为轮廓 |

尺寸界面使用英寸，1英寸=25.4mm。不同设备页面尺寸可能有取整误差；提高DPI不会提高矢量几何本身的清晰度。热图/GO条目多时用更大图幅或减少展示项，不能依靠缩小预览解决标签拥挤。

批量应用共享字体、字号、线宽、DPI，不覆盖各图标题、尺寸、统计阈值或数据来源。figure-export.json 保存有效样式、实际 PNG 像素/DPI/毫米尺寸与图形 SHA256。样式修改不更新旧图，需重新绘制。

## 兼容性边界

蛋白组结果复用先验证完整任务内唯一候选、完成标记及数据接口哈希；新输出 `sample-contract.json` 保存样本身份和实验/对照角色。旧输出读取同目录样本设计及可核对的原整理映射，来源不足则明确报错。乙酰化按身份与角色对应并适配已有六样本内核；名称不同须显式一对一映射。新输出 `protein-reuse.json` 记录原蛋白哈希、实际矫正哈希及样本对应，联合图仅按文件名定位目录并直接读Excel，不读取输入run_info.tsv、任务状态、输入MD5或来源绑定；不要求同一次运行。仅验证文件可读、必要工作表和列。九象限及差异图读取 pro_DE.xlsx/All 与 ace_pro_merged.xlsx/Merged_Data；全基因Venn读取 pro_centered.xlsx/Normalized_FC_Pval 与 Merged_Data 的 Gene name；组成柱图另从同一乙酰化目录读取 ace.xlsx 第一个工作表（跳过首行）的原始 Protein accession，继续原有位点计数。LFQ列与FC比较列直接按Excel表头读取，保留原有计算与FC/P阈值。新输出记录和输出校验照常保存。适配只重排并重命名输入列，不改数值或统计规则。

已有结果须核对阶段、完成状态和哈希；流式 Excel 行尾空缺按列宽补齐，不能因 Peptide_quant 大就删除第二部分。旧注释结果只读，旧项目忽略已移除 LOC 页，旧预设在内存迁移，不改写原 JSON。软件更新、输入/结果变化或搬迁可使旧检查点不能复用，详见[开发文档](DEVELOPMENT.md#数据接口与失败续跑)。
