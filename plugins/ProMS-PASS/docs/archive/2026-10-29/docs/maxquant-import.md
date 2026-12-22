# MaxQuant 原始结果整理

## 位置与作用

侧栏“原始结果整理”位于数据预处理之前，选择来源 MaxQuant 与所需数据类型。读取已完成 MaxQuant 搜索的文本结果，生成供现有模块读取的 `pro.xlsx`、`ace.xlsx` 与 `sample-design.csv`。不启动 MaxQuant，不解析 Bruker `.d` 原始谱图，也不进行归一化、缺失值填补、FC/P 计算或蛋白丰度矫正；这些计算仍由后续数据预处理完成。

## 使用

1. 选择 MaxQuant 工程目录，或 `results`、`combined`、`txt` 文件夹，点击“识别文件与样本”。可以同时整理两表，或只整理其中一表。
2. 核对每个 Experiment 属于“实验组”“对照组”还是“不使用”。SCRaV/Con 等明确名称可预填；不能识别时不猜分组，须手动设置。输出统一为 `SCRaV_1…`、`Con_1…`，原 Experiment 名称写入 `sample-mapping.csv`。蛋白组至少每组两样本，乙酰化当前要求两组各三重复。
3. 核对本次搜索 FASTA 和对应版本的 NCBI 注释。已提供的 `maxquant_custom_20261013` 工程有来源清单，软件可识别本次 FASTA，并自动选用随软件提供的 GCF_020085105.1 / Annotation Release 100 官方 feature table。新提供的独立总蛋白组工程即使没有该清单，只要搜索 FASTA 的完整 SHA256 与软件中已核验的兼容记录一致，也会自动配对同版注释。其他数据可手动选择对应 FASTA 与 feature table/GFF3（支持 gzip）。不匹配的 assembly 会报错；不把其他物种或旧实验表作为来源。
4. 设置筛选参数后“开始整理”。完成后查看报告和逐行整理明细。
5. 点击“载入表格 → 蛋白组预处理”，会填入 pro、ace、样本设计，但不自动执行分析。蛋白组预处理完成后，进入乙酰化组预处理使用对应中心化表进行原有矫正。

## 两张表的来源

| 输出 | 输入 | 强度 | 行粒度 |
| --- | --- | --- | --- |
| pro.xlsx | proteinGroups.txt | LFQ intensity + Experiment | 每个 MaxQuant protein group 一行 |
| ace.xlsx | Acetyl (K)Sites.txt | Intensity + Experiment 总列 | 每个保留的 K 位点一行 |

一个蛋白组选择第一条 Majority protein ID 作代表 accession，明细保留全部成员。不会向多个蛋白复制同一组强度。不同蛋白组若使用相同代表 accession 会报错，要求核对后再整理。

位点使用 Protein 与 Position。Position 缺失时按代表蛋白在 Proteins 中的索引读取 Positions within proteins，避免把其他蛋白的位置错配到代表蛋白。仅使用样本总强度，不把 `___1/___2/___3` 分项再相加。Modified sequence 标签优先读取同名列，否则保留 Acetyl (K) Probabilities 标注肽段；这是来源标签，并非重新推断修饰序列。

两份工作簿的第一工作表为 `Sheet1`：pro 第一行是严格10列（六样本时）的表头，ace 第一行说明、第二行严格12列表头，与现有 R 读入逻辑一致；强度写为 Excel 数字，不附加合计行，不新增 FC/P 列。后续预处理继续读取该首表。

## 肽段明细：第二部分 Peptide_quant

每次整理会在各自的 `pro.xlsx`、`ace.xlsx` 中自动增加第二工作表 **`Peptide_quant`**，便于查看公司报告中类似的肽段鉴定与定量信息。首表的内容、列顺序、过滤参数和后续计算保持原规则。

### 一行代表什么

一行来自本次工程 `evidence.txt` 中的一条肽段观测记录，保留所选样本。同一个序列在不同样本、电荷状态或修饰形式下可以有多行，**记录数不等于不重复肽段数**。乙酰化工程的明细也会保留未修饰肽段，不能将整张明细当作通过定位筛选的乙酰化位点表。

明细保留肽段序列及长度、修饰与修饰序列、全部候选蛋白、Leading proteins / Leading razor protein、蛋白分组ID、原始数据文件和样本名称、规范样本名称，以及电荷、质荷比、质量误差、PEP、Score 和 Intensity 等源信息。唯一性通过 `evidence.txt` 的 `Peptide ID` 与 `peptides.txt` 的 `id` 精确关联：

- `Unique (Groups)`：该肽段是否对一个蛋白分组唯一。
- `Unique (Proteins)`：该肽段是否对一个蛋白登录号唯一。

这两个标志保留原表判断。单个代表登录号不能替代全部候选蛋白，也不能用“组唯一”推断“蛋白唯一”。**Intensity 为该条肽段观测的原始强度，不是蛋白LFQ，不是蛋白丰度矫正结果；软件不会把它分摊或复制到各候选蛋白。**

### 明细字段

第二部分固定31列，按下表顺序排列：

| 类别 | 字段（原样列名） |
| --- | --- |
| 证据与序列 | `ID`、`Sequence`、`Length`、`Modifications`、`Modified sequence` |
| 展示用蛋白注释 | `Protein accession`、`Protein description`、`Gene name (reference)` |
| 鉴定和定量 | `Charge`、`m/z`、`Mass error [ppm]`、`PEP`、`Score`、`Experiment`、`Intensity` |
| 唯一性与完整归属 | `Unique (Groups)`、`Unique (Proteins)`、`All protein accessions`、`Leading proteins`、`Leading razor protein`、`Protein group IDs`、`Peptide ID` |
| 来源与乙酰化标记 | `Raw file`、`Source experiment`、`Acetyl (K)`、`Acetyl (K) Probabilities`、`Source row`、`Protein accession source` |
| 鉴定来源与空缺说明（末尾新增） | `Type`、`鉴定方式`、`修饰序列空缺原因` |

`Experiment` 是本次映射后的规范样本名，`Source experiment` 保留源样本名。`Protein accession` 是展示用代表编号，完整候选列表保存在 `All protein accessions`，选择依据保存在 `Protein accession source`；展示一列代表编号不意味着定量被分配到该单个蛋白。`Gene name (reference)` 是参考注释，不作为后续基因主表字段；它有意与首表 `Gene name` 区分，区分蛋白或位点主表与逐条肽段观测。

第二部分只附加在原始结果整理生成的pro/ace工作簿中。后续导入向导生成的规范化 `input.xlsx` 及预处理输出继续按首表产生，不重复附带大肽段表；需要追溯时查看原整理工作簿及其来源快照。

### 修饰序列为什么为空

末尾新增Type（原始值）、鉴定方式、修饰序列空缺原因三列：MATCH表示匹配转移，MS/MS表示直接鉴定；源类型缺失或未知时明确标记。Modified sequence保留原值，不按修饰名称补写位置；空白不代表未修饰，MS/MS记录为空时提示回查。整理报告汇总空白及其鉴定类型数量。

已有28列顺序不变，三列说明附加在末尾。源表缺少Modified sequence整列时单独说明，不把缺列当成未修饰；未知Type保留原文，不猜测类型。

### 明细如何筛选

按本次设置检查肽段记录自身的 Reverse / Potential contaminant 标志；不以首表是否保留该蛋白或位点来裁剪明细。不使用首表的 Unique peptides 门槛或位点定位概率阈值过滤明细。非唯一肽段、未修饰肽段，以及 PEP / Score 为空的记录仍可保留。源表 `PEP`、`Score`、`Mass error [ppm]` 中的 `NaN` 作为质量字段缺失标志写为空白并计数，不替换为0；`Intensity` 等定量字段的非有限数字仍会报错。由此，首表和明细的数量无需一一对应，也不能直接把明细强度相加当作首表LFQ。

### 文件缺失和大表

- 如果只有以前的精简输入、没有 `evidence.txt`，首表仍可导出，第二表保留表头；报告会明确提醒没有肽段观测明细。
- 如果存在 `evidence.txt`、缺少 `peptides.txt`，仍输出观测记录，但两列唯一性留空，并在报告提醒无法补充唯一性，不能将空白理解为 `no`。
- 明细超过 Excel 单个工作表的行数上限时，自动续写 `Peptide_quant_2`、`Peptide_quant_3` 等工作表，每张续表重复表头，不静默截断。
- 本次使用的肽段来源文件会随来源快照和SHA256记录保存，可用记录ID回查原始证据。

## 筛选默认值

- 两张主表的反向库/污染物筛选只按本行 `Reverse = +` 或 `Potential contaminant = +` 删除（服从对应开关）。没有标记时，不检查候选编号前缀：混合成员及全部为 `REV__` / `CON__` 的未标记记录都不会被这两项筛选删除。
- `Only identified by site`、定位概率、特异肽段门槛及输入有效性检查仍各自执行；未标记不等于跳过所有质量检查。代表蛋白选择与组强度不重新分配。
- 蛋白组排除 Only identified by site。
- 乙酰化位点仅保留 K，定位概率 ≥0.75；阈值0关闭定位筛选。
- Unique peptides 门槛默认0，不附加肽段数筛选。
- 保留全零行和原始零值；空白/NA 强度按0整理并计数。非数字、负数、NaN/Inf 强度报错。
- 所选 FASTA 不含普通目标代表蛋白时提示核对，不静默删去该宿主记录。用户显式保留的污染物/反向库条目可保留源编号。

每行排除原因记录在 `整理明细.csv`，含 MaxQuant 原 id、原行号、代表与全部蛋白、位点位置、基因来源和输出 Excel 行号。统计值可能重叠：一条记录可同时有多个排除原因，不能直接把原因计数相加当作排除总数。

## 基因名如何得到

**禁止复用旧 pro/ace 实验表。** 优先用本次搜索对应 NCBI feature table 的 CDS `product_accession → symbol`，或 GFF3 的 protein_id 与其 gene/转录本关系。采用包含版本号的完整 accession 精确匹配，不剥除版本去混配。

如果没有同版参考匹配，可使用源表明确的 Gene names（仅一个名称时）或本次 FASTA 中明确的 `GN=`、`[gene=…]`、LOC 编号。不会把描述如“oxidoreductase HTATIP2”转换成猜测的 gene symbol。多个名称冲突或没有明确名称时用原 accession 占位，并标记歧义/未匹配，保证不同未知蛋白不会合并为一个 Unknown。

这份搜索 FASTA 包含58,607条序列，其中58,502条基础RefSeq蛋白、105条自定义SCRav蛋白；没有GN或[gene=]字段。自定义SCRav的编号不强行对应宿主基因，保留原编号供后续单独处理。原本的LOC仍是LOC；推断新名字由后续独立注释模块负责。

官方公开参考下载地址与SHA256存于 `config/maxquant-reference/reference.json`。使用时本地匹配，不上传实验基因、蛋白清单或强度。若没有可对应的内置参考，不会自动联网猜测注释。

字段含义参考 [Cox Lab MaxQuant output tables](https://cox-labs.github.io/coxdocs/output_tables.html)，注释版本参考 [NCBI AR100](https://www.ncbi.nlm.nih.gov/datasets/gene/122870638/)。

## 预设与保存

预设批处理中可勾选“原始结果整理 → 蛋白组预处理 → 乙酰化组预处理 → 所需图形”。新增数据行的 `preparation_source` 指向搜索结果（旧maxquant_dir仍可读取），生成的 pro、ace 和样本设计自动传到后续模块。整理阶段可按所选类型分别或同时输出；“整理设置…”可调整定位概率、肽段门槛和本次参考来源。无法自动识别分组时，先用独立页面手动分组整理，再将生成的表交给批处理。

新版预设使用schema5，旧schema1/2/3/4仍可读取。项目文件记录页面选择、样本分组、整理设置及结果位置。

所有文件按软件顶部所选位置保存到独立任务：原表/FASTA/注释快照、参数、SHA256、样本映射、明细、报告、module.json 与 run_info.tsv。未复制原始Bruker谱图目录或无关MaxQuant中间文件。旧数据、原始代码和已有图片保持原位。

统一界面和扩展机制见 [原始结果整理使用说明](raw-preparation.md) 与 [开发扩展接口](preparation-adapters.md)。


## 独立总蛋白组工程（2026-10-22）

选择 `maxquant_protein_RE702LQB1_plus_SCRav_20261021` 工程或其中的 txt 目录后，软件自动识别蛋白质组与六个 LFQ 样本；没有乙酰化位点表时取消并禁用该数据类型。此次只生成 pro.xlsx、样本设计和审计文件，不要求 ace 表；pro.xlsx 内同样自动附加肽段明细工作表。

该搜索 FASTA 与此前已核验数据库内容完全相同，SHA256 为 68e70013532e2125cdee85d357ce25fdc55e26a876dffa596d1e69d4883eb84f。兼容信息登记在软件配置中，原工程不添加或改写清单；改名但内容相同仍能识别，同名内容不同不会仅凭名称自动套用参考。与明确工程来源信息冲突时停止并提示，配对后的注释文件继续核对 SHA256。

默认去除污染、反向库和 Only identified by site，并保留原始 LFQ 零值。输出通过“进入蛋白组预处理”载入；所得蛋白中心化结果可供已有乙酰化组预处理选择。乙酰化 ace.xlsx 从其独立富集工程整理，蛋白丰度矫正仍在后续模块完成。


## 大肽段明细的读取

输入预览、导入与运行前检查使用按需只读读取器。打开工作簿时只读取工作表头部；流式XLSX没有尺寸信息时，不预先扫描Peptide_quant全部记录。首表数据仍按原规则校验；需要查看肽段表时才读取它。支持既有整理文件，无需重写或删除第二部分；原始值和后续科学计算不改变。
