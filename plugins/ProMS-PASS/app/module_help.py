"""User-facing module methods. Keep rules aligned with the cited implementation.

Help is read-only and local: opening it never runs an analysis or contacts a service.
Parameter snapshots are collected at click time, independently of stored results.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from collections.abc import Mapping


@dataclass(frozen=True)
class HelpDocument:
    title: str
    sections: tuple[tuple[str, str], ...]
    sources: tuple[str, ...] = ()

    def text(self) -> str:
        parts = [self.title]
        parts.extend(f"{heading}\n{body}" for heading, body in self.sections)
        if self.sources:
            parts.append("代码依据\n" + "\n".join(self.sources))
        return "\n\n".join(parts)


COMMON_OUTPUT = (
    "每次运行直接在顶部选择的位置创建独立任务目录，完整保存图片、表格、参数、输入快照及运行记录；软件 runs 不再另存一份。"
    "原始输入与旧结果保持原样。预览缩放只改变显示，不改变导出文件。"
)
P_NOTE = "这里的差异 P 值是原始 P 值，未进行多重检验校正；不要与富集表的 Benjamini 校正值混用。"
FONT_NOTE = (
    "字体大小（pt）是基准字号；论文样式与导出按钮可分别设置标题、轴标签、刻度、图例和注释。0表示继承基准；论文默认分别为1.2、1、0.9、0.9、0.9倍。"
    "支持Arial等字体、白底和统一线宽；单栏85mm、双栏180mm可快捷设定宽度及600DPI。PDF/SVG为矢量导出；PCA的PDF已改为矢量文字与图形，R SVG文字可能转曲。"
    "PNG分辨率、图幅与预览缩放分别控制不同内容。图幅过小且条目过多时请减少展示项或使用双栏。figure-export.json保存实际尺寸、DPI与校验值。"
)

# The full topics stay in source so frozen/offline software has the same help.
TOPICS = {
    "maxquant": ("MaxQuant 原始结果整理",(
        ("功能边界","将已完成搜索的 proteinGroups.txt 与 Acetyl (K)Sites.txt 整理为 pro.xlsx 和 ace.xlsx；不运行 MaxQuant 搜索，也不计算归一化、FC、P值或蛋白丰度矫正。矫正仍在后续乙酰化组预处理中完成。"),
        ("强度与样本","pro 读取 LFQ intensity；ace 只读取 Intensity 样本总列，不叠加 ___1/___2/___3 分项。样本按分组映射到 SCRaV/Con 标准列，原名保存在 sample-mapping.csv。乙酰化要求三对三。"),
        ("筛选","反向库按本行Reverse或Decoy任一为+及对应开关删除；污染物按本行Potential contaminant的+标记及对应开关删除。未标记时，候选中出现REV__/CON__（包括全部成员带前缀）均不触发这两项删除。其他质量筛选独立执行。蛋白组默认排除 Only identified by site。K位点定位概率默认≥0.75，设为0关闭；Unique peptides 默认0，不附加门槛。原始零值、全零行保留，缺失强度按0记录；非数字/负数/无穷强度报错。每条排除原因写入明细。"),
        ("蛋白组与基因注释","一个蛋白组只输出一行，选第一 Majority protein ID 作代表，完整成员保留在明细；不向多蛋白复制同一强度。基因名优先按完整 accession 匹配本次搜索的同版 NCBI feature table/GFF，其次明确基因字段或本次FASTA的GN/LOC标签；禁止使用旧 pro/ace 表作参照；歧义和缺失用accession占位并标记，不猜测名称。原始LOC保持原样。"),
        ("位点字段","使用 MaxQuant Protein/Position 的对应代表位点；没有时按 Leading proteins 与 Positions within proteins 对齐。Modified sequence列保留来源文本；缺少时使用 Acetyl (K) Probabilities 标注肽段，仅作标签，不代表重建完整修饰肽。"),
        ("肽段明细（第二部分）","pro.xlsx、ace.xlsx在首表Sheet1之后自动附加Peptide_quant，从本次evidence.txt保留所选样本的逐条肽段观测；用Peptide ID对应peptides.txt的id，精确补充Unique (Groups)和Unique (Proteins)。明细保留全部候选蛋白、Leading信息、分组ID、Raw file、原样本名和规范样本名，以及修饰、鉴定质量和Intensity。组唯一不等于单个蛋白唯一；Intensity不是蛋白LFQ，不向候选蛋白分摊或复制。末尾新增Type（原始值）、鉴定方式、修饰序列空缺原因三列：MATCH表示匹配转移，MS/MS表示直接鉴定；源类型缺失或未知时明确标记。Modified sequence保留原值，不按修饰名称补写位置；空白不代表未修饰，MS/MS记录为空时提示回查。整理报告汇总空白及其鉴定类型数量。共31列，Gene name (reference)与首表Gene name区分。第二部分仅附在原整理的pro/ace；向导input.xlsx及后续预处理输出不重复附带大肽段表，需回原整理工作簿查看。"),
        ("明细范围与缺文件","按明细记录自身反向库/污染物标志与本次设置筛选；不套用首表的肽段数或位点定位阈值，保留非唯一、未修饰肽段与空PEP/Score；PEP、Score和Mass error [ppm]的NaN写空并计数，不当作0，Intensity等定量字段的非有限值仍报错。缺evidence.txt时第二表只有表头并提醒；缺peptides.txt时可输出观测，但唯一性留空并提醒。超过Excel单表行数上限自动写Peptide_quant_2等续表，不截断。首表及后续算法保持原规则。"),
        ("输出与衔接","pro表第一行表头，ace第二行表头，与现有预处理内核一致。可一键载入两表和样本设计；整理不改变后续算法。原始TSV、NCBI注释快照、FASTA表头快照及全文件SHA256、参数和审计一起保存。"+COMMON_OUTPUT)),
        ("app/maxquant_import.py", "app/desktop_separated.py")),
    "overview": (
        "软件流程说明",
        (
            ("功能与顺序", "原始结果整理 → 蛋白组/乙酰化组预处理 → 可选 DAVID 富集 → 按数据选择图形。"
             "已有完整预处理结果可直接绘图；预设批处理可串联需要的阶段。"),
            ("输入与适用范围", "当前接入蛋白组与乙酰化组。PCA、Pearson、RSD 和差异热图要求两组各三重复；"
             "乙酰化矫正当前需三对三；导入向导可映射自定义列名、样本名和分组。请先核对实际实验设计。"),
            ("结果在哪里", COMMON_OUTPUT),
            ("最近结果", "概览显示当前项目最近10项任务，提供图片缩放预览和打开文件夹。高级菜单可检索全部结果、导入旧运行记录或整理旧结果副本；查看概览不会自动导入或复制旧文件。"),
        ),
        ("app/main.py", "app/data_workflow.py", "app/presets.py"),
    ),
    "preprocess": (
        "蛋白组预处理",
        (
            ("功能与输入", "可点击“导入与样本设计”选择工作表/表头、映射列与分组；或直接输入规范 .xlsx 和样本设计 CSV。Excel 包含 Protein accession、Protein description、"
             "Gene name、Unique peptides 及各样本强度列；CSV 必须为 column,group 两列，样本列须与 Excel 同名同序。"
             "默认两组各三个重复，实验/对照名称来自分析参数。"),
            ("计算过程", "缺失强度按 0 处理；每行非零强度除以该行非零值的均值，得到中心化强度。"
             "FC = 实验组非零中心化值均值 / 对照组非零中心化值均值。"
             "P 值用两组原始正强度的 log2 值进行双侧等方差 t 检验，每组至少两个正值；无法检验时为缺失。"),
            ("筛选条件", "先要求两组分别达到“每组最少非零样本”。"
             "上调：FC ≥ 上调阈值且 P < P 值阈值；下调：0 < FC ≤ 下调阈值且 P < P 值阈值。"
             "FC 先按“保留小数位数”取整再分类。默认至少 2 个、FC ≥ 1.5 或 0 < FC ≤ 0.667、P < 0.05。"
             + P_NOTE),
            ("输出与后续", "生成 pro_centered.xlsx、pro_DE.xlsx 和运行记录。"
             "pro_DE.xlsx 按原始 LFQ 输出实验组和对照组特异检出表，本组至少两个正值，另一组零个正值。"
             "蛋白组统计总览按蛋白条目合计常规上下调与对应方向的组特异检出。"
             "上下调柱图以堆叠形式展示常规差异与组特异检出合计，上调红色系、下调蓝色系。"
             "按本次样本设计自动生成蛋白 LFQ 强度箱线图与样本检出数柱状图，见结果总览的样本质控。"
             "乙酰化矫正使用 pro_centered.xlsx；火山图及其他图在绘图工作台选择。"),
            ("保存与字号", COMMON_OUTPUT + FONT_NOTE),
        ),
        ("R/proteomics.R: process_proteomics / protein_pvalue",
         "app/proteomics.py", "app/preprocess_summary.py"),
    ),
    "acetyl": (
        "乙酰化组预处理",
        (
            ("功能与输入", "输入原始乙酰化位点 .xlsx 和同批蛋白组 pro_centered.xlsx（含 Normalized_FC_Pval 工作表）。"
             "核心按六样本编码计算；自定义列与实际样本名可由导入向导适配并记录。当前需两组各三个重复。"),
            ("合并与矫正", "按 Gene name 合并位点并逐样本求和，再按每行非零均值中心化。"
             "同名蛋白有多行时，选择六样本原始强度总和最大的蛋白行，平局保留首行。"
             "矫正值 = 乙酰化中心化值 / 匹配蛋白中心化值；未匹配、分子为零或分母为零时不作为有效矫正值。"),
            ("计算与筛选", "两组各至少 2 个非零且非缺失矫正值。"
             "FC = 实验组非零矫正均值 / 对照组非零矫正均值；P 值对正矫正值 log2 后做双侧等方差 t 检验。"
             "值按代码保留六位小数；固定上调 FC ≥ 1.5 且 P < 0.05，下调 0 < FC ≤ 0.667 且 P < 0.05。"
             + P_NOTE),
            ("输出与后续", "生成 ace_pro_merged.xlsx、差异结果表及 acetyl_results.csv 等。"
             "上下调柱图以堆叠形式展示蛋白校正后差异、组特异检出及未校正补充比较三项合计，上调红色系、下调蓝色系。"
             "用原始位点强度自动生成样本强度箱线图和样本检出数柱状图，见结果总览的样本质控。"),
            ("保存与字号", COMMON_OUTPUT + FONT_NOTE),
        ),
        ("R/acetylation.R: acetyl_data_frame / acetyl_pvalue",
         "app/acetylation.py", "app/preprocess_summary.py"),
    ),
    "david": (
        "DAVID GO / KEGG 富集分析",
        (
            ("功能与输入", "选择完成的预处理结果目录（兼容已有核验历史结果）、数据类型、上下调一起/单方向和真实物种。"
             "预处理模式保留完整性校验与差异规则；独立自定义模式可直接导入XLSX/CSV/TSV/TXT或粘贴编号，选择任意工作表、表头和编号列，直接使用所选列全部条目，子集在外部准备，无需预处理结果。直接GeneID不要求历史注释。RefSeq去版本号有记录。"),
            ("两种操作", "独立集合使用自定名称，不标为上下调。导入预览展示原始行、导入/有效/去重数量、实际编号、自动规范化、空值/无效项及背景缺项；只有明确选择才使用可确定有效条目。直接使用用户编号，不提供编号类型转换或条件筛选。已有分析背景有独立来源入口，仅选择该背景时沿用结果完整性校验。预处理模式默认一次分别分析上下调，以相同背景分别统计；结果Excel含Up/Down两个工作表，分别进入GO/KEGG绘图。“先准备基因列表”仅生成本地提交清单，不提交实验基因。"
             "“在线获取 GO / KEGG”使用已注册的 DAVID Web Service 邮箱，将所选基因编号、物种与分析设置提交到 DAVID。"),
            ("分析条件", "请求 GO BP/CC/MF 和 KEGG。EASE 上限默认 1.0，最少基因数默认 2，"
             "分别控制 DAVID Chart 返回条目的 EASE P 值范围和命中数。"
             "背景可选 DAVID 默认、当前全部可比较结果（蛋白 All 及两组特异检出 / 乙酰化 All_Filtered、两组特异检出及未校正补充比较）或独立导入背景。前景同步纳入对应方向的组特异检出（实验组→上调、对照组→下调）及乙酰化未校正补充比较达阈值项，背景由用户明确选择，不自动取前景或UP/DOWN并集；背景缺项逐项报出、不取交集。旧预处理模式的LOC策略对两者一致。"
             "提交编号类型仅可选 RefSeq Protein 和 NCBI GeneID；旧 Symbol 配置须重新选择。"),
            ("分析与选图的区别", "EASE 是 DAVID 富集检验的 P 值；Benjamini 是多重检验校正值。"
             "在线分析条件决定返回哪些条目，后续 GO/KEGG 气泡图再按 Benjamini 或指定 ID 选展示条目。"
             "新版在线 Chart 的 FDR 统一为 0–1；旧结果保留原样，不自动换算已有文件。"
             "可点击‘测试接口连接’检查官网、接口和可选邮箱认证；支持比较系统连接与直连，报告可复制或另存，不上传基因列表。"
             "RefSeq 去版本号后已完成鳜鱼真实认证与富集；自定义背景保存实际背景名、匹配比例及输入审核，不成功时停止而不改用默认背景。已有 Chart 可直接导入绘图。"),
            ("失败续跑", "上下调一起分析时，点击“继续未完成方向”，选择原技术结果内的resume.json。恢复原参数并验证输入与成功结果，只向DAVID提交未完成方向；不会自动反复提交。成功方向沿用原分析时间和结果，重试方向使用本次服务返回，服务数据库更新可能造成时间差异。准备列表记录不作为在线完成记录。"),
            ("输出与记录", "本地格式通过不等于DAVID已识别；在线返回的映射比例及所选物种识别数量分别保留。生成去重编号列表、前景/背景审核、自定义文件快照、完整 Chart、GO/KEGG CSV 和日志。"
             "注册邮箱自动保存在本机用户设置，DAVID与预设页面共用；不保存到项目包、预设或结果参数。"+COMMON_OUTPUT),
        ),
        ("app/david_analysis.py: run_david_analysis", "app/desktop_separated.py"),
    ),
    "gallery": (
        "绘图工作台",
        (
            ("功能与输入", "“按数据绘图”先选数据集与完整预处理结果目录，再勾选火山图、PCA、Pearson、RSD 或差异热图。"
             "“联合与专项图”提供 GO/KEGG、联合分析、位点计数与外部表图。每个图形旁的 ? 提供具体算法与筛选说明。"),
            ("参数与执行", "各图有独立参数，切换数据集会保留各组设置；运行时逐图记录完成、失败或取消。"
             "通用火山图和差异热图沿用来源结果的差异阈值；修改预处理页面不会追溯改变已完成结果。"),
            ("结果与显示", COMMON_OUTPUT + FONT_NOTE),
        ),
        ("app/data_workflow.py", "app/graphs.py", "app/desktop_custom.py"),
    ),
    "presets": (
        "预设批处理",
        (
            ("功能", "保存数据处理阶段、数据集/图形组合与各模块参数，对多组输入按依赖顺序运行。"
             "可仅运行已有结果的图形，也可串联预处理、DAVID 和图形。"),
            ("输入与顺序", "逐组添加数据或导入批次 CSV。只显示所选阶段需要的输入；"
             "本次预处理输出自动传给下游，未运行预处理时需提供完整的已有结果目录。"
             "乙酰化矫正依赖同批蛋白中心化表；不能把未适配的数据类型当成已有类型。"),
            ("筛选规则", "每个阶段复用对应独立模块的算法。"
             "图形参数窗口右上角 ? 可查看当前图；蛋白组预处理使用保存的分析参数，乙酰化使用固定修正版规则。"
             "邮箱仅供当次联网使用，不写入预设。"),
            ("失败续跑", "点击“继续未完成批次”，选择旧批次技术结果内的resume.json，恢复原输入和参数。核对文件与软件版本后复用成功步骤，重试失败步骤。修改过输入、参数、输出或软件版本时应重新运行。每次续跑保存到新目录，旧结果保留；旧版本没有续跑记录时不能直接续跑。"),
            ("结果", "生成批次汇总与逐模块结果。网页总览保存在本次任务输出目录的结果说明.html，与图表和完整结果同级；运行结束可点击“查看结果网页总览”，也可勾选结束后自动打开。部分成功、取消或全失败时按实际保存结果显示；新任务开始会清除上一任务的网页入口。请检查每项的实际状态；勾选模块不表示运行已成功。"+COMMON_OUTPUT),
        ),
        ("app/presets.py", "app/desktop_batch.py"),
    ),
    "history": (
        "高级结果管理",
        (
            ("功能与查找", "按项目、数据集、关键词检索所选成果库的任务；选中任务后预览图片、打开任务和模块结果目录。"),
            ("保存逻辑", "完整结果直接按“项目 → 数据集 → 时间与任务 → 完整结果 → 模块”保存，图片和表格在各自模块内，历史引用同一份文件。"
             "保存位置不可用时提示错误，不回退到软件 runs。切换成果位置会显示该位置的记录，不自动搬动旧结果。"),
            ("旧结果", "导入旧目录仅建立原位索引，仍依赖旧路径；移动或删除原文件会导致缺失。"
             "“整理副本到当前项目”复制可识别成果，原文件保留。"),
            ("预览", "使用滚轮或按钮缩放、拖动查看、适合窗口；这些操作不重绘、不改变导出分辨率。"),
            ("项目保存与迁移", "侧栏“项目文件 / 导入导出”保存输入、设计、参数、图形组合和批次状态；可导出包含输入的项目包，校验导入后继续分析。普通项目JSON仅保存状态和引用，完整迁移请使用项目包。"),
        ),
        ("app/results_library.py", "app/desktop_api.py", "app/overview_report.py"),
    ),
}

TOPICS["raw_preparation"] = ("原始结果整理",(
    ("用途","选择结果来源和数据类型，将搜索结果整理为可进入后续预处理的表格。现已接入 MaxQuant 蛋白质组与乙酰化组；其他组学需提供实际适配器后注册。"),
    ("通用流程","读取结果 → 选择数据类型 → 确认样本分组 → 检查可选设置 → 开始整理。输出文件、样本要求和后续入口来自所选适配器。"),
    ("筛选与参考","高级参数分为来源设置与各数据类型设置。同名参数按类型分别保存；实际筛选及配套参考记录在模块结果内。现有 MaxQuant 的同版注释与原始数值规则保持一致。"),
    ("MaxQuant肽段明细","pro.xlsx和ace.xlsx的首表Sheet1继续用于预处理；第二表Peptide_quant自动保留所选样本的肽段观测、全部候选蛋白、Leading/分组信息、原始强度、鉴定质量及两种唯一性。来源为evidence.txt，按Peptide ID与peptides.txt的id关联；不拆分或复制到各蛋白。明细包含非唯一和未修饰肽段，不按首表肽段数或定位概率过滤；Intensity不是蛋白LFQ；PEP、Score和质量误差的NaN按缺失写空并计数，不当作0，Intensity等定量字段的非有限值仍报错。末尾新增Type（原始值）、鉴定方式、修饰序列空缺原因三列：MATCH表示匹配转移，MS/MS表示直接鉴定；源类型缺失或未知时明确标记。Modified sequence保留原值，不按修饰名称补写位置；空白不代表未修饰，MS/MS记录为空时提示回查。整理报告汇总空白及其鉴定类型数量。共31列，Gene name (reference)与首表Gene name区分；第二部分仅附在原整理pro/ace，向导input.xlsx和后续输出不重复附带。缺来源文件时报告提醒，超Excel行限自动续表。"),
    ("预设组合","原始结果整理输出的表格按用途自动传给后续模块。只选择蛋白质组时不会声明乙酰化输出；后续需要的其他文件需单独提供。旧项目、预设与CSV可继续读取。"),
    ("保存",COMMON_OUTPUT)),("app/preparation.py","app/preparation_builtins.py","app/desktop_separated.py"))
TOPICS["maxquant_import"] = TOPICS["raw_preparation"]

GRAPH_RULES = {
    "volcano": (
        "可选前处理结果目录，或自定义 XLSX/CSV/TSV 数据文件。目录模式读取分析总表的 FC、原始 P 值和已保存阈值；自定义模式读取指定工作表与列，支持 FC/log2FC 和独立阈值。两者均使用已有 FC/P 值，不重新计算差异检验。仅绘制有限 FC > 0 且有效 P 在0至1之间的行；缺失和非正 FC 记录到导入审核。"
        "横轴 log2(FC)，纵轴 −log10(P)；P=0 仅在显示时作下限保护。"
        "上调 FC ≥ 上调阈值且 P < 阈值；下调 0 < FC ≤ 下调阈值且 P < 阈值。"
        "每组标签按 FC 最极端的前 N 个选择，标签数量不会改变差异数。"+P_NOTE,
        ("R/volcano.R", "R/volcano_split.R", "R/acetyl_volcano.R", "app/graph_custom_volcano.py"),
    ),
    "pca": (
        "蛋白组读取 Normalized_FC_Pval 中的原始强度列；乙酰化组读取 All_Filtered 中按基因合并的 _sum 列，"
        "后者已经过前处理的矫正有效性筛选。PCA 实际计算使用这些原始/合并强度，不直接使用中心化或矫正值。"
        "再按原始六样本强度筛选：任一组至少 2 个正值即可保留。"
        "对正值取 log2，其余视为缺失，以该特征 log2 行均值填补；"
        "去掉无有限值或零方差特征，逐特征减均值并除以样本标准差，再用 SVD 计算 PC1/PC2。"
        "不按差异 P 值筛选。坐标轴百分比是解释方差。"
        "椭圆仅表示组内散布，默认 0.85 对应原图 1.5 倍标准差的视觉范围，不是置信区间或显著性检验。"
        "为匹配原风格显示方向可镜像 PC1，来源得分 CSV 不受绘图镜像影响。",
        ("app/pca_compute.py: compute_pca_scores", "app/pca_style.py"),
    ),
    "pearson": (
        "读取六样本原始丰度：蛋白组为原始强度，乙酰化组为按基因合并的位点强度和。"
        "不取 log2、不用差异 P 筛选；每对样本独立取双方均非缺失的行，0 仍参与计算。"
        "计算 Pearson r，并保存每对的有效行数；不足两对或无变化时不可计算。"
        "显示的是相关系数，不是显著性 P 值。",
        ("app/pearson_compute.py", "app/pearson_style.py"),
    ),
    "rsd": (
        "RSD = 样本标准差（ddof=1）/ 均值 × 100%。每组独立筛选。"
        "完整三重复口径要求 3/3 有限正值；公司报告对照要求至少 2 个有限正值，且 RSD≤60%。"
        "公司口径使用至少 2 条唯一肽的蛋白 LFQ 和乙酰化位点原始强度。自定义文件须按上述口径准备。"
        "图中标注纳入数及 0/3 到 3/3 的检出条目数，另存覆盖统计。",
        ("app/rsd_compute.py", "app/rsd_style.py"),
    ),
    "intensity_boxplot": (
        "逐样本对有限正强度取 log10 后绘制箱线图，n 为该样本的正值数。"
        "蛋白组使用 LFQ 强度，乙酰化组默认使用位点原始强度，可选择基因汇总原始强度。",
        ("app/sample_qc.py", "app/rsd_compute.py: read_qc_input"),
    ),
    "sample_detection": (
        "按样本分别统计正值、零值和缺失。所有样本共用输入矩阵的总行数作为分母。"
        "蛋白组使用 LFQ 强度，乙酰化组默认使用位点原始强度，可选择基因汇总原始强度。",
        ("app/sample_qc.py", "app/rsd_compute.py: read_qc_input"),
    ),
    "heatmap_six": (
        "按来源差异 FC/P 阈值选行，上调按 FC 降序、下调按 FC 升序，各取 top_n（默认 25）；"
        "平局再按 P 值和原行序。使用中心化/矫正强度，对每个特征跨六样本做 Z 标准化，"
        "剔除无法形成有效标准化值的行后聚类展示。不在此图重新做差异检验。"+P_NOTE,
        ("R/graph_matrix.R: gm_select_de / gm_heatmap",),
    ),
    "heatmap_mean": (
        "差异筛选及每侧前 N 的排序与六样本差异热图相同。"
        "对中心化/矫正强度分别计算两组均值，剔除均值非有限的行；"
        "直接展示组均值，不做六样本图的 Z 标准化。不重新计算差异 P 值。"+P_NOTE,
        ("R/graph_matrix.R: gm_select_de / gm_heatmap",),
    ),
    "nine_quadrant": (
        "读取用户选择的蛋白组和乙酰化组 Excel，按共同 Gene name 联表；"
        "蛋白同名多行选六样本原始总强度最大者，平局保留首行。"
        "横纵轴使用常规比较的蛋白 FC 与矫正后乙酰化 FC 的 log2 值，按 FC 边界分九区（组特异检出与乙酰化未校正补充比较无对应连续校正 log2FC，不纳入九象限散点）；P 阈值用于筛选可标注基因，"
        "不作为点划入九象限的条件。每区标签数仅改变文字标注。"+P_NOTE,
        ("R/graph_joint.R: graph_joint_pro_representative / graph_joint_nine_quadrant",),
    ),
    "gene_venn": (
        "从蛋白中心化全表和乙酰化合并全表提取非空基因名，去重后计算交集与差集。"
        "这是鉴定基因集合，不按 FC/P 值筛选；Venn 数量不等于蛋白条目数。",
        ("R/graph_joint.R",),
    ),
    "composition": (
        "动态统计两类数据的条目、唯一蛋白及唯一基因；乙酰化还从原始位点表统计位点。"
        "不按差异 FC/P 筛选。原始位点表必须仍可访问且来源校验一致。"
        "不同柱代表不同计数单位，不能直接当作相同层级的差异数比较。",
        ("R/graph_joint.R",),
    ),
    "de_bar": (
        "按当前 FC 和原始 P 阈值分类并统计去重基因，存在补充工作表时同步纳入组特异检出（实验组→上调、对照组→下调）及乙酰化未校正补充比较达阈值项（按当前 FC/P 动态判定），以红/蓝同色系分组堆叠展示。"
        "同基因优先采用常规/矫正后差异；常规表内多蛋白方向冲突选最小显著 P，再按 |log2 FC| 最大和原行序定方向；非常规差异基因才按组特异或未校正补充归属，不重复计数。"
        "上下调：FC ≥ up_fc 或 0 < FC ≤ down_fc，且 P < p_threshold。这与预处理摘要按蛋白条目计数的口径可能不同。"+P_NOTE,
        ("R/graph_joint.R: graph_joint_de_sets / graph_joint_de_bar",),
    ),
    "de_venn": (
        "按当前 FC/P 阈值取得两类数据的唯一差异基因集合，再计算交并差；存在补充工作表时自动纳入组特异检出与乙酰化未校正补充比较达阈值项（与联合差异柱图共用同一基因级归属与去重规则），并在绘图数据表附带蛋白/乙酰化来源列。"
        "同名多蛋白在常规表内的方向冲突使用最小显著 P，再按 |log2 FC| 最大和原行序解决。"
        "上调 FC ≥ up_fc、下调 0 < FC ≤ down_fc，同时 P < p_threshold。"+P_NOTE,
        ("R/graph_joint.R: graph_joint_de_sets / graph_joint_de_venn",),
    ),
    "site_count": (
        "按蛋白编号聚合原始乙酰化位点；每样本统计强度 > 0 的位点数。"
        "FC = 实验组三重复位点计数均值 / 对照组均值；对照均值为 0 时 FC 缺失。"
        "两组各至少 2 个正计数才对原始三重复计数做双侧等方差 t 检验，不取 log2。"
        "输出 site_counts.csv 和运行记录，不生成图；这不是蛋白丰度矫正后的乙酰化差异分析。",
        ("R/graph_site.R: site_count_data",),
    ),
    "site_volcano": (
        "读取完整 site-count-* 的 site_counts.csv，不重新计数或检验。"
        "绘制有限 FC > 0 和有效 P；上调 FC > fc_threshold，下调 FC < 1/fc_threshold，"
        "两者均需 P < p_threshold。默认 FC 阈值 1.5、P 阈值 0.05；标签数只影响显示。"+P_NOTE,
        ("R/graph_site.R",),
    ),
    "external_venn": (
        "读取两份 .xlsx，使用参数指定的工作表、表头行和蛋白编号列。"
        "去除空编号并去重，计算两个鉴定集合的交并差；不进行 FC/P 检验或同源匹配。"
        "表头行从 1 开始，默认两表分别为第 1/2 行；请核对编号体系是否一致。",
        ("R/graph_external_venn.R",),
    ),
    "enzyme_coverage": (
        "读取经人工核对的 class,family,detected CSV，依据提供的家族和检出数量绘图。"
        "不会从原始定量表自动识别酶家族，不进行差异检验。"
        "内置参考只是旧图数字快照，新实验需提供自己的注释计数。",
        ("R/graph_enzyme.R",),
    ),
    "enzyme_scatter_protein": (
        "读取人工标注的 16 列酶散点工作簿，选择蛋白表达记录，读取已有 FC/P 值。"
        "高亮来自表中人工颜色，不是软件自动鉴定酶。"
        "FC/P 参数只设置图中参考阈值线，不改变人工高亮分组，也不重做原始统计；请核对注释来源。"+P_NOTE,
        ("R/graph_enzyme.R",),
    ),
    "enzyme_scatter_acetyl": (
        "读取人工标注的 16 列酶散点工作簿，选择乙酰化记录并使用已有 FC/P 值。"
        "高亮来自人工颜色，不自动推断酶；图中阈值不会重做乙酰化矫正或统计。"+P_NOTE,
        ("R/graph_enzyme.R",),
    ),
}
ENRICHMENT_RULE = (
    "支持 DAVID Functional Annotation Chart 的 .xlsx/.csv/.tsv；GO 也可选择 BP/CC/MF 表所在文件夹。"
    "需要 Category、Term、Count、P-Value、Benjamini、Fold Enrichment，优先从 Full Term 提取条目 ID。"
    "GO/KEGG 输入区的‘使用本次分析结果’可载入本次 DAVID 对应表，并带入物种、方向和背景；仍可手动导入文件。"
    "按 Category 区分 BP/CC/MF 或 KEGG。\n"
    "“Benjamini 阈值”：Benjamini ≤ 指定阈值，再每类最多 N 项（默认 0.05、10）；"
    "“每类前 N”：不应用 Benjamini 截断；“指定通路 ID”：按所填 ID 选择，不应用 Benjamini 截断或前 N 限制。"
    "前 N 按 Benjamini 升序、Fold Enrichment 降序、ID 排序。"
    "选图改变展示范围，不重做富集，也不证明所有展示条目都显著。\n"
    "Python 解析和筛选，R/ggplot2 绘图；横轴 Fold Enrichment，点大小 Count，颜色 −log10(Benjamini)。"
    "物种、编号类型、方向和背景填写原分析信息，仅作为记录，不会改变原 Chart 的分析物种或重新计算 P 值。"
)


def _parameters(values: Mapping[str, object], labels: Mapping[str, str] | None = None) -> str:
    return "\n".join(f"{(labels or {}).get(key, key)}：{str(value) if str(value) else '（空）'}"
                     for key, value in values.items() if "email" not in key.lower())


def topic_help(key: str, values: Mapping[str, object] | None = None) -> HelpDocument:
    title, sections, sources = TOPICS[key]
    if values:
        sections += (("当前界面参数快照", _parameters(values)),)
    return HelpDocument(title, sections, sources)


def graph_help(spec, values: Mapping[str, object] | None = None, *,
               source_dir: str = "") -> HelpDocument:
    """Accept a GraphSpec or a plugin spec; never invent a plugin's statistics."""
    key = spec.key
    kind = "volcano" if key in ("volcano", "acetyl_volcano") else key
    if key.startswith(("protein_", "acetyl_")) and key != "acetyl_volcano":
        kind = key.split("_", 1)[1]
    if key in ("go_bubble", "kegg_bubble"):
        rule, sources = ENRICHMENT_RULE, ("app/enrichment.py: _select / _top_by_category",
                                        "R/graph_enrichment.R")
    else:
        rule, sources = GRAPH_RULES.get(kind, (
            "此扩展模块尚未提供详细算法说明，请参照模块描述、运行记录和实现；不自动套用蛋白组或乙酰化组的筛选规则。",
            (),
        ))
    inputs = {
        "protein": "完整蛋白组 preprocess-* 结果目录，保留参数、样本设计和来源校验文件。",
        "acetyl": "完整乙酰化组 acetyl-* 结果目录。",
        "protein+acetyl": "选择两份结果目录，直接读取所需 Excel；仅检查可读性、必要工作表和列。不要求同批、run_info.tsv、完成标记、MD5或来源绑定。",
        "site": "完整 site-count-* 位点数量统计结果目录。",
        "external": "本模块要求的原始或人工注释文件，具体列结构见下方规则。",
        "external_pair": "两份具有可比较蛋白编号的 Excel 工作簿。",
        "enrichment": "本软件分析结果可带入本次 Chart 和已记录的来源信息。自定义富集表可直接使用 XLSX、CSV、TSV，GO 也支持分类文件夹。双表选择 Up 或 Down。自定义来源可填写本次输出文件夹名称。",
    }
    from app.matrix_input import options, KINDS, processing_rule
    custom_matrix=kind in KINDS and (values or {}).get('matrix_source')=='自定义文件'
    custom_volcano=kind=='volcano' and Path(source_dir).suffix.lower() in {'.xlsx','.csv','.tsv','.txt'}
    rules={}
    if custom_matrix:
        try:rules=options((values or {}).get('matrix_import'))
        except Exception:pass
        inputs[getattr(spec,'source_kind','')]='自定义矩阵文件：XLSX / UTF-8 CSV / TSV；明确选择工作表、表头、编号/标签、六样本、分组及顺序。不要求预处理完成记录、run_info.tsv或历史来源。'
        try:rule=processing_rule(kind,rules.get('scale',''))
        except Exception:rule='请先声明适用的数据尺度并完成本图导入预览。'
        rule+=' 每组3重复；沿用既有缺失值、排序和绘图方法。'
    if custom_volcano:
        inputs[getattr(spec,'source_kind','')]='自定义火山图文件：直接读取已有FC / log2FC和P列，不要求预处理结果目录或完成记录。'
    description='直接读取本图所选文件；配置范围见实际输入摘要。' if custom_matrix or custom_volcano else spec.description
    sections = (("功能与输入", description + "\n" + inputs.get(
        getattr(spec, "source_kind", ""), "输入格式由该数据类型适配器定义。")),
        ("计算与筛选规则", rule))
    if kind in ("volcano", "heatmap_six", "heatmap_mean"):
        if custom_matrix:
            thresholds=(f"本图选定：{rules.get('fc_scale','FC')}列={rules.get('fc_column','未选择')}；P列={rules.get('p_column','未选择')}；输入比较方向={rules.get('comparison','未声明')}。\n"
                        f"转换为实验/对照FC后：FC≥{rules.get('up_fc',1.5)} 或 0<FC≤{rules.get('down_fc',.667)}；P<{rules.get('p_threshold',.05)}；每侧Top {(values or {}).get('top_n',25)}。不重新计算统计。")
        elif custom_volcano:
            thresholds=(f"自定义表：工作表={(values or {}).get('input_sheet') or '按现有自动规则'}；FC列={(values or {}).get('fc_column') or '按现有自动规则'}；P列={(values or {}).get('p_column') or '按现有自动规则'}；FC类型={(values or {}).get('fc_scale','自动')}。\n"
                        f"FC≥{(values or {}).get('custom_up_fc',1.5)} 或 ≤{(values or {}).get('custom_down_fc',.667)}；P<{(values or {}).get('custom_p_threshold',.05)}。")
        elif getattr(spec, "source_kind", "") == "acetyl":
            thresholds = "来源使用乙酰化固定差异阈值：FC ≥ 1.5 或 0 < FC ≤ 0.667，P < 0.05。"
        else:
            thresholds = "蛋白组差异阈值取自所选结果目录的 analysis.csv，修改当前预处理表单不会改变该结果。"
            if source_dir:
                try:
                    from app.proteomics import read_settings
                    config = read_settings(Path(source_dir) / "analysis.csv")
                    thresholds += (f"\n所选来源记录：FC ≥ {config['up_fc']} 或 0 < FC ≤ {config['down_fc']}，"
                                   f"P < {config['p_threshold']}；每组最少非零 {config['min_nonzero_per_group']}。"
                                   "此处仅展示文件记录，正式运行还会校验完整性。")
                except Exception:
                    # Read-only help stays available even for an unfinished/missing source.
                    thresholds += "\n尚未读取到完整来源参数，请选择有效预处理结果后再次打开说明。"
        sections += (("差异阈值来源", thresholds),)
    parameters = tuple(getattr(spec, "parameters", ()))
    hints = "\n".join(f"{p.label}：{p.hint()}" for p in parameters if hasattr(p, "hint") and p.hint())
    if hints:
        sections += (("统一参数规范 · 版本 1.0", hints),)
    current = {parameter.key: parameter.default for parameter in parameters}
    current.update(values or {})
    if custom_matrix:
        current.pop('matrix_import',None)
        sections+=(("本图实际来源与映射",f"文件：{source_dir or '未选择'}\n工作表：{rules.get('sheet','未选择')}；表头行：{rules.get('header_row',1)}；尺度：{rules.get('scale','未声明')}。\n"+
                    '\n'.join(str(s.get('column','?'))+' → '+str(s.get('sample','?'))+' ['+str(s.get('group','?'))+']；顺序 '+str(s.get('order','?')) for s in rules.get('samples',[]))),)
    labels = {parameter.key: parameter.label for parameter in parameters}
    if current:
        sections += (("当前图形参数快照（打开时读取，运行时另行校验）",
                      _parameters(current, labels)),)
    sections += (("输出与显示", (
        "位点数量统计只输出表格与记录。" if key == "site_count" else
        "保存图像、绘图数据和运行记录；实际格式以结果文件列表为准。"+FONT_NOTE
    ) + COMMON_OUTPUT),)
    return HelpDocument(spec.label + " · 模块说明", sections, tuple(sources))
