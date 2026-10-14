# 现有材料到新模块的映射

来源：C:\Users\dianaqwq\OneDrive\shiyan\毕设\figure
状态：仅静态检查，未运行脚本。相对路径均相对于上述目录。标为“待确认”的输入或步骤不能视作已打通。

| 计划模块 | 现有来源 | 已见输入 → 输出 | 迁移关注点 |
| --- | --- | --- | --- |
| 蛋白组处理 | 蛋白质组/process_proteomics.R；filter_DE.R | pro.xlsx → pro_centered.xlsx → pro_DE.xlsx | 路径、阈值、工作表命名、避免覆盖；R/Python 双版本择一作为核对基准 |
| 乙酰化组整合 | 乙酰化组/process_acetyl.R | ace.xlsx + pro_centered.xlsx → ace_pro_merged.xlsx | 基因合并、母蛋白匹配及矫正层级；结果有 8 个工作表 |
| 位点数差异 | 乙酰化位点/calc_site_count_fc.py；volcano_site_count.R | 位点原始 Excel → Protein_site_count_FC.xlsx → PNG/PDF | 与基因汇总分析分开定义；旧绝对路径 |
| PCA | PCA/PCA_analysis.R；README.md | 差异表/整合表 → 得分表和 PNG/SVG/可选 EMF | 说明引用的带 # 输入文件在所述位置未找到；得分表版本待核对 |
| 火山图 | volcano/volcano_pro_DE.R；volcano_ace_merged.R；volcano_labeled_new/ | 差异表/整合表 → PDF/PNG | 多份相似脚本合并；分类边界与差异筛选边界不完全相同 |
| 热图 | heatmap/six_samples/；heatmap/group_mean/ | 差异表/整合表 → 六样本或组均值 PDF/PNG | Top N、标准化、聚类及标注参数化 |
| GO 图 | GO/DEP GO/；GO/DAP GO/；GO/PNAD GO/ | 已完成的 BP/CC/MF 富集 Excel → 气泡图 PDF/PNG | 缺少差异表到富集表的自动链路；黄色高亮/固定行号选条目 |
| KEGG 图 | KEGG/DEP KEGG/；KEGG/DAP KEGG/；KEGG/PNAD KEGG/ | 已完成的 UP/DOWN 富集 Excel → 气泡图 PDF/PNG | 同上；目标物种和注释来源待确认 |
| Venn 与组成图 | VENN BARPLOT/；virus venn/；DE-venn 柱状图/ | 部分从表读取，部分直接使用固定计数 → PDF/PNG | 先实现集合计算，再绘图；联合分析表来源待确认 |
| 其他统计图 | pearson hot/；box plots/；散点图/ | 差异/整合/联合表 → 相关性、RSD、九象限图 | 输入分散复制、旧路径、图形预设需统一 |
| 专题与组合图 | 乙酰化酶/；代谢通路图/；实验设计图/；Figure/；PDB模型/ | 混合 Excel、PPTX、PDF、AI、结构文件 | 逐项界定可自动化范围；首版不假定端到端生成 |

## 已识别的断点

- 部分脚本依赖 E:/、F:/ 或复制到绘图目录的中间表。
- GO/KEGG 目前主要是“已有富集表 → 图”，未见统一的自动富集计算。
- 一些 Venn/组成图计数直接写在代码中。
- 多个原脚本允许覆盖输出文件；新项目必须使用独立运行目录。
- PCA 文档与当前文件/脚本输出存在命名差异，需以实际数据与结果核对。