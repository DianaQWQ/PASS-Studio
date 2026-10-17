# LOC 基因注释

## 使用步骤

1. 侧栏进入「数据预处理 → LOC 基因注释」。蛋白组或乙酰化组预处理完成后，也可点击结果页的基因注释按钮。
2. 选择数据类型和完整的预处理结果目录。已有差异表可直接选择 `.xlsx`，要求第一行包含唯一的 `Gene name` 列。
3. 选择实际研究物种，并填写对应 NCBI Taxonomy ID。示例 `pro_DE#.xlsx` 的蛋白描述为 `Siniperca chuatsi`，其 Taxonomy ID 为 `119488`，不能直接按斑马鱼处理。
4. 参考文件留空时，从 NCBI 下载该物种的公开基因参考，在本地匹配实验数据。联网请求仅包含物种编号及分页参数。可选择先前运行的 `reference.csv`，供后续离线复用。
5. 点击「开始基因注释」。完成后打开新生成的 Excel，或点击「使用注释结果进入 DAVID」。后者自动带入物种、数据类型和 `NCBI GeneID` 编号模式；再选择上调或下调，先准备列表检查。

所有输出保存到新的 `runs/gene-annotation-*`，原始工作簿、原有前处理结果和 `figure` 原稿不改写。

## 匹配规则与输出

模块按同物种 NCBI GeneID、正式名称/别名、参考文件内明确的 RefSeq 蛋白对应关系查找。`LOC` 后的数字仅在所选物种参考中确实存在时才视为已核验 GeneID。不同匹配指向不同基因时标记为歧义，不能任意选一个。

每个含 `Gene name` 的工作表在原有列之后增加：

| 新列 | 内容 |
| --- | --- |
| `Gene name annotated` | 查到的同物种现行正式名称；未确认时保留原名称 |
| `NCBI GeneID` | 参考中的基因编号；未核验 LOC 的推导编号会同时标注 `unverified_id` |
| `Annotation status` | `confirmed` 已核验名称；`still_LOC` 编号已核验但正式名称仍为 LOC；`ambiguous` 歧义；`unverified_id` 编号未核验；`unmatched` 无匹配 |
| `Annotation source` | 匹配证据的来源 |
| `Candidate symbols` | 参考中的名称或别名，供人工检查；不自动视为唯一正式名称 |
| `Protein functional annotation` | 参考功能描述，或输入蛋白描述整理后的文本；不是推断的正式基因名 |

模块保留原工作表、原 `Gene name`、行序和全部统计数值。另存 `annotation_audit.csv`、本次实际使用的 `reference.csv`、原表字节快照与含 SHA-256 的运行记录。不会根据相似蛋白描述或跨物种名称猜测正式基因名；同源基因推断需要额外证据和独立分析流程。

## DAVID 与预设批处理

DAVID 选择 `NCBI GeneID` 时，只接收注释结果中 `confirmed`、`still_LOC` 且有合法编号的记录；歧义、未核验和无匹配记录不提交，重复 GeneID 去重。仍为 LOC 的已核验编号可尝试以 `ENTREZ_GENE_ID` 交给 DAVID；能否被实际识别取决于 DAVID 数据库的覆盖与版本。

在「预设批处理」勾选「LOC 基因注释」，打开「注释参数…」设置数据类型、物种、Taxonomy ID 和可选参考文件。该阶段位于两种预处理之后、DAVID 之前，使用当前行生成或提供的 `preprocess_dir` / `acetyl_dir`。同时勾选 DAVID 时，后续自动使用新注释结果。每个预设处理一个数据类型和一个差异方向；蛋白组与乙酰化组分别保存预设即可。

本模块的公开参考下载不会发送实验基因列表。点击 DAVID 在线运行或执行含 DAVID 的预设才会向 DAVID 提交所选列表。注册邮箱仅在本次运行使用。

## 2026-10-17 验证

- 原始 `pro_DE#.xlsx` 的 All 表有 6,693 行，其中 1,336 行为 LOC：104 行找到同物种现行正式名称，1,232 行在参考中仍为 LOC。计数单位为行，包含同一基因的不同蛋白记录。
- 所有工作表原有列逐单元格比较一致，源文件字节哈希保持不变；Summary 表原样保留。
- 从新表成功准备上调 55 个、下调 405 个去重后的已核验 GeneID 列表。列表准备在本地完成，未向 DAVID 提交本次实验数据。
- 60 项 Python 测试通过，覆盖原数据保护、公式、物种隔离、歧义、未核验排除、文件篡改、取消及预设衔接。
- 对项目中已有的真实蛋白组和乙酰化组预处理目录分别执行批量注释，均完成并成功准备 GeneID 清单；界面自动带入物种、数据类型和编号类型的衔接检查通过。
- DAVID 真实在线认证此前仍超时；本次未将本地列表准备验证表述为真实在线富集验证。

## 本地参考格式

支持本模块生成的规范 CSV、NCBI Gene JSON/JSONL 和含 `gene_data.jsonl` 或 `data_report.jsonl` 的 NCBI ZIP。CSV 表头为 `tax_id,gene_id,symbol,synonyms,description,protein_accession,source`；多个别名或蛋白 accession 使用分号分隔。物种必须与所选 Taxonomy ID 一致。参考文件被复制到新结果目录，后续载入会校验哈希。
