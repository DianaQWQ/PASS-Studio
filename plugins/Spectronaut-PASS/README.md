# Report PASS

支持 DIA-NN 和 Spectronaut 的蛋白组定量结果，两种来源共用统计分析、绘图、Excel 和 V12 离线报告。保留 spectronaut-pass 插件标识，兼容原启动入口。

## 导入

- DIA-NN 可选择 global、search、report.pg_matrix.tsv 或含 PG.MaxLFQ / PG.Quantity 的 report.parquet。目录优先读取蛋白组矩阵。长表按样本与蛋白组去重，使用可用的 q 值列按 0.01 筛选。建议自定义阈值项目直接使用原输出矩阵。请核对样本分组、物种和比较方向。
- Spectronaut 支持下述导出包和定量表。
- 默认按原始 P 值筛选，GO/KEGG 使用 DAVID，PPI 使用 STRING 和 Cytoscape，包含组特异候选。联网前请确认服务设置和 DAVID 注册邮箱。离线时请选择离线富集并关闭 PPI。

## 内置报告模板

桌面与 CLI 共用一套导出。每次分析生成一个交付目录，包含 `项目名_Results.html` 与以下五个文件夹：

| 文件夹 | 内容 |
| --- | --- |
| 01_原始数据 | 蛋白及肽段定量 TSV、实际纳入分析的样本分组 CSV |
| 02_样本质控 | 蛋白及肽段检出、强度箱型图、PCC、PCA 的 PDF |
| 03_差异分析 | 火山图、热图及差异分析明细 Excel |
| 04_GO与KEGG富集 | 显著富集图的 PDF，以及显著结果和筛选前条目的 Excel |
| 05_蛋白互作网络 | 上下调网络的 PDF，以及蛋白节点和互作边的 Excel |

多组比较时，PCC、PCA 和各比较的图件附加比较名，全样本图各一份。网页中的附件中心介绍目录，图旁 PDF 按钮可离线下载。肽段 TSV 保留可用的上游前体层级。蛋白级输入没有肽段定量时，网页说明缺失。原始质谱数据、绘图 CSV、DAVID/STRING 提交清单及 Cytoscape 工程均不随交付输出。

## 核心能力

1. **按需流式读取 `artifact-export.zip`**：无需解压数 GB 的 `.sne` 与原始报告 TSV，直接流式读取 `summary-results.proteinpgquantity.parquet`、`metadata.csv`、`AnalysisOverview.txt`、`RunIdentifications.tsv`、`ConditionSetup.tsv` 与 `ExperimentSetupOverview*.txt`；同时支持解压目录、独立 `.parquet` 或 `.tsv/.csv` 宽表。
2. **Spectronaut 上游处理透明审计**：自动解析 Spectronaut 版本、FDR 阈值、MaxLFQ、跨运行 Local Normalization、无填补策略（Imputation = None）及未剔除的 `con_*` 污染物与 `iRT-kit` 内标，提示异常检出样本。
3. **ProMS PASS 统计口径（纯 Python + NumPy，零 R 依赖）**：默认沿用上游定量，剔除污染物/iRT/诱饵，执行逐行非零均值中心化、log₂ 双侧等方差 t 检验（可切换 Welch）、原始 P / BH-FDR 双轨输出、组特异检出与多组两两比较。
4. **离线交付**：网页内可点击放大图件，并从每张图旁下载与交付目录一致的 PDF。
5. **多引擎功能富集与内置 Cytoscape PPI**：内置免费免注册 STRING GO/KEGG 富集与 STRING + Cytoscape 3.10.5（便携 JDK 17，位于 `cytoscape/`）自动互作网络绘图（展示全部达标互作，保留独立子网络、等大圆圈、基因名居中置于圈内、置信度默认 ≥ 0.70）；同步支持 g:Profiler、DAVID SOAP（兼容 ProMS PASS 本地邮箱配置）、本地富集表导入与纯离线模式。

## 从源码构建与测试

```powershell
python -m pip install --target runtime -r requirements.txt
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run build
& '.\启动SpectronautPASS.cmd' --check
```

## 命令行调用

```powershell
python cli.py inspect "Z:\artifact-export (4).zip"
python cli.py analyze "Z:\artifact-export (4).zip" --output "D:\out" --groups "groups.csv" --compare Case:Control
```
