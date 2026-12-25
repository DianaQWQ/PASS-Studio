# Spectronaut PASS（Spectronaut 专用分析器）

面向 **Bruker ProteoScape / Spectronaut 20** DIA 蛋白质组学导出结果的专用下游分析工作台，整合上游处理审计、ProMS PASS 口径统计分析、出版级可视化、GO/KEGG 富集与 STRING PPI，并输出 **V12 离线交互式客户报告（HTML）** 及规范 Excel 数据表。

## 内置报告模板

桌面与 CLI 共用 `report_v12.py` 的 V12 模板，每次运行输出一份自包含 HTML。样本检出柱状图和信号强度箱线图覆盖纳入分析的全部组。PCC 和 PCA 分别按比较顺序排列。火山图、差异热图、GO、KEGG 和 PPI 放在各自比较章节，表格与图件可离线下载。

## 核心能力

1. **按需流式读取 `artifact-export.zip`**：无需解压数 GB 的 `.sne` 与原始报告 TSV，直接流式读取 `summary-results.proteinpgquantity.parquet`、`metadata.csv`、`AnalysisOverview.txt`、`RunIdentifications.tsv`、`ConditionSetup.tsv` 与 `ExperimentSetupOverview*.txt`；同时支持解压目录、独立 `.parquet` 或 `.tsv/.csv` 宽表。
2. **Spectronaut 上游处理透明审计**：自动解析 Spectronaut 版本、FDR 阈值、MaxLFQ、跨运行 Local Normalization、无填补策略（Imputation = None）及未剔除的 `con_*` 污染物与 `iRT-kit` 内标，提示异常检出样本。
3. **ProMS PASS 统计口径（纯 Python + NumPy，零 R 依赖）**：默认沿用 Spectronaut Local Normalization，剔除污染物/iRT/诱饵，执行逐行非零均值中心化、log₂ 双侧等方差 t 检验（可切换 Welch）、原始 P / BH-FDR 双轨输出、组特异检出与多组两两比较。
4. **出版级图件与 V12 离线客户报告**：输出 PNG/PDF/SVG 与绘图 CSV，内嵌打包至 V12 单文件离线 HTML 报告（支持点击放大、逐项 `DecompressionStream` 单文件下载与一键下载全部附件 ZIP）。
5. **多引擎功能富集与内置 Cytoscape PPI**：内置免费免注册 STRING GO/KEGG 富集与 STRING + Cytoscape 3.10.5（便携 JDK 17，位于 `cytoscape/`）自动互作网络绘图（仅画最大主连通网络、等大圆圈、基因名居中置于圈内、置信度默认 ≥ 0.70）；同步支持 g:Profiler、DAVID SOAP（兼容 ProMS PASS 本地邮箱配置）、本地富集表导入与纯离线模式。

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
