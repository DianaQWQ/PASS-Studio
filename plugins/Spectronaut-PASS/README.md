# Report PASS

支持 DIA-NN 和 Spectronaut 的蛋白组定量结果，两种来源共用统计分析、绘图、Excel 和 V12 离线报告。保留 spectronaut-pass 插件标识，兼容原启动入口。

## 导入

- DIA-NN 可选择 global、search、report.pg_matrix.tsv 或含 PG.MaxLFQ / PG.Quantity 的 report.parquet。目录优先读取蛋白组矩阵。长表按样本与蛋白组去重，使用可用的 q 值列按 0.01 筛选。建议自定义阈值项目直接使用原输出矩阵。请核对样本分组、物种和比较方向。
- Spectronaut 支持下述导出包和定量表。
- 默认按原始 P 值筛选，GO/KEGG 使用 DAVID，PPI 使用 STRING 和 Cytoscape，包含组特异候选。联网前请确认服务设置和 DAVID 注册邮箱。离线时请选择离线富集并关闭 PPI。

## 内置报告模板

桌面与 CLI 共用 `report_v12.py` 的 V12 模板，每次运行输出一份自包含 HTML。样本检出柱状图和信号强度箱线图覆盖纳入分析的全部组。PCC 和 PCA 分别按比较顺序排列。火山图、差异热图、GO、KEGG 和 PPI 放在各自比较章节，每张图可单独下载 PDF。附件中心按实际结果分类，支持搜索、单项下载、整包 ZIP 下载。分析记录、入选样本分组、过滤前蛋白定量矩阵和 SHA-256 清单随报告交付。仅打包指定结果文件，不包含原始 .d 数据。

## 核心能力

1. **按需流式读取 `artifact-export.zip`**：无需解压数 GB 的 `.sne` 与原始报告 TSV，直接流式读取 `summary-results.proteinpgquantity.parquet`、`metadata.csv`、`AnalysisOverview.txt`、`RunIdentifications.tsv`、`ConditionSetup.tsv` 与 `ExperimentSetupOverview*.txt`；同时支持解压目录、独立 `.parquet` 或 `.tsv/.csv` 宽表。
2. **Spectronaut 上游处理透明审计**：自动解析 Spectronaut 版本、FDR 阈值、MaxLFQ、跨运行 Local Normalization、无填补策略（Imputation = None）及未剔除的 `con_*` 污染物与 `iRT-kit` 内标，提示异常检出样本。
3. **ProMS PASS 统计口径（纯 Python + NumPy，零 R 依赖）**：默认沿用上游定量，剔除污染物/iRT/诱饵，执行逐行非零均值中心化、log₂ 双侧等方差 t 检验（可切换 Welch）、原始 P / BH-FDR 双轨输出、组特异检出与多组两两比较。
4. **出版级图件与 V12 离线客户报告**：本地输出 PNG/PDF/SVG 与绘图 CSV，其中 PDF 和绘图数据作为附件内嵌至 V12 单文件离线 HTML 报告（支持点击放大、逐项 `DecompressionStream` 单文件下载与一键下载全部附件 ZIP）。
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
