"""Declarative catalog and dispatcher for independently runnable graphs.

Every graph module returns a RunResult backed by a fresh runs/ directory.
The catalog holds only user-facing choices; calculations live in their modules.
"""

from __future__ import annotations

from app.output_paths import output_session

import threading
from dataclasses import dataclass, replace

from app.proteomics import CONFIG_DIR, PipelineError, RunResult, read_settings


from app.module_contracts import ParameterSpec as GraphParameter, parameter_metadata
from app.matrix_input import QC_GENE, QC_SITE, RSD_COMPANY, RSD_COMPLETE, SAMPLE_QC_KINDS


@dataclass(frozen=True)
class GraphSpec:
    key: str
    label: str
    source_kind: str
    description: str
    parameters: tuple[GraphParameter, ...] = ()
    category: str = ""


@dataclass(frozen=True)
class GraphSource:
    protein_dir: str = ""
    acetyl_dir: str = ""
    external_file: str = ""
    external_file_2: str = ""
    site_dir: str = ""
    enrichment_path: str = ""


TOP_N = GraphParameter("top_n", "每侧差异蛋白数量", "25")
UP_FC = GraphParameter("up_fc", "上调 FC 阈值", "1.5")
DOWN_FC = GraphParameter("down_fc", "下调 FC 阈值", "0.667")
P_THRESHOLD = GraphParameter("p_threshold", "P 值阈值", "0.05")
LABEL_COUNT = GraphParameter("label_count", "九象限每区域标签数", "3")

VOLCANO_FIELDS = (
    ("title", "图标题", ()),
    ("width_in", "宽度（英寸）", ()),
    ("height_in", "高度（英寸）", ()),
    ("dpi", "PNG 分辨率", ()),
    ("up_color", "上调颜色", ()),
    ("down_color", "下调颜色", ()),
    ("unchanged_color", "其余点颜色", ()),
    ("point_size", "散点大小", ()),
    ("point_alpha", "散点透明度", ()),
    ("label_top_each", "每组标注数量", ()),
    ("font_family", "字体", ()),
    ("legend_position", "图例位置", ("right", "bottom", "left", "top", "none")),
)


def _volcano_parameters(title: str | None = None) -> tuple[GraphParameter, ...]:
    """Expose every setting accepted by the original volcano renderer."""
    defaults = read_settings(CONFIG_DIR / "plot-starter.csv")
    if title is not None:
        defaults["title"] = title
    return tuple(
        GraphParameter(key, label, defaults[key], choices)
        for key, label, choices in VOLCANO_FIELDS
    ) + (
        GraphParameter("input_sheet", "自定义表工作表（留空自动）", ""),
        GraphParameter("header_row", "自定义表表头行", "1", kind="integer", minimum=1, maximum=100),
        GraphParameter("gene_column", "自定义表基因列（留空自动）", ""),
        GraphParameter("id_column", "自定义表蛋白编号列（留空自动）", ""),
        GraphParameter("fc_column", "自定义表FC列（留空自动）", ""),
        GraphParameter("p_column", "自定义表P值列（留空自动）", ""),
        GraphParameter("fc_scale", "自定义表FC数值类型", "自动", ("自动", "FC", "log2FC")),
        GraphParameter("fc_comparison", "输入 FC 比较方向", "实验组/对照组", ("实验组/对照组", "对照组/实验组")),
        GraphParameter("custom_up_fc", "自定义表上调FC阈值", "1.5"),
        GraphParameter("custom_down_fc", "自定义表下调FC阈值", "0.667"),
        GraphParameter("custom_p_threshold", "自定义表P值阈值", "0.05"),
    )


def _joint_style(title: str, width: str, height: str) -> tuple[GraphParameter, ...]:
    return (
        GraphParameter("title", "图标题", title),
        GraphParameter("width_in", "宽度（英寸）", width),
        GraphParameter("height_in", "高度（英寸）", height),
        GraphParameter("dpi", "PNG 分辨率", "300"),
    )


def catalog() -> tuple[GraphSpec, ...]:
    matrix = (
        ("pca", "PCA 主成分图", "Python 根据六样本矩阵计算 PCA，并按原精修版样式绘图。",
         "Principal component analysis", "5", "4.3",
         (GraphParameter("ellipse_level", "椭圆范围（0.85 为原图大小）", "0.85"),)),
        ("pearson", "Pearson 相关热图", "Python 计算六样本 Pearson 相关系数并按原分组注释热图绘制。",
         "Pearson correlation", "3.1496", "2.7559", ()),
        ("rsd", "RSD 箱线图", "默认只纳入每组 3/3 检出条目，并显示实际纳入数及各档检出数。公司报告对照使用每组至少 2 个正值，保留 RSD≤60% 的条目。",
         "RSD boxplot", "4.2", "3.8", (
             GraphParameter("rsd_rule", "RSD 计算口径", RSD_COMPLETE, (RSD_COMPLETE, RSD_COMPANY)),
         )),
        ("intensity_boxplot", "样本强度箱线图", "按样本绘制有限正强度的 log10 分布，标注用于绘图的检出数。",
         "Sample intensity", "7", "4.6", ()),
        ("sample_detection", "样本检出数柱状图", "按样本显示正值、零值和缺失的条目数，所有样本使用同一输入条目总数。",
         "Sample detection", "7", "4.6", ()),
        ("heatmap_six", "差异热图 · 六样本", "差异行上下调各取前 N，逐行标准化。",
         "Differential six-sample heatmap", "22", "6", (TOP_N,)),
        ("heatmap_mean", "差异热图 · 组均值", "差异行上下调各取前 N，展示两组均值。",
         "Differential group-mean heatmap", "22", "6.5", (TOP_N,)),
    )
    specs: list[GraphSpec] = []
    for dataset, label in (("protein", "蛋白组"), ("acetyl", "乙酰化组")):
        specs.append(GraphSpec(
            key="volcano" if dataset == "protein" else "acetyl_volcano",
            label=f"{label} · 火山图", source_kind=dataset,
            description=f"选择{label}预处理结果目录，或导入含FC/P值的自定义XLSX/CSV/TSV。目录模式沿用前处理阈值；自定义表可指定列、FC/log2FC及阈值。",
            parameters=_volcano_parameters(
                None if dataset == "protein" else "乙酰化组火山图"
            ), category="差异表达",
        ))
        for key, name, description, english, width, height, parameters in matrix:
            default_title = (
                f"PCA of {'Proteomics Data' if dataset == 'protein' else 'Acetylproteomics'} — SCRaV vs Con"
                if key == "pca" else
                "" if key in ("pearson", "rsd", *SAMPLE_QC_KINDS) else
                f"{'Proteome' if dataset == 'protein' else 'Acetylome'} — {english}"
            )
            style = (
                GraphParameter("title", "图标题", default_title),
                GraphParameter("width_in", "宽度（英寸）", width),
                GraphParameter("height_in", "高度（英寸）", height),
                GraphParameter("dpi", "PNG 分辨率", "600" if key == "pearson" else "300"),
            )
            if dataset == "acetyl" and key in SAMPLE_QC_KINDS:
                parameters += (GraphParameter("qc_level", "乙酰化强度层级", QC_SITE, (QC_SITE, QC_GENE)),)
            if key == "rsd":
                description += (
                    " 公司口径的乙酰化自定义表需选位点原始强度。"
                    if dataset == "acetyl" else
                    " 公司口径的蛋白自定义表需先筛选 Unique peptides≥2。"
                )
            import_description = (
                " 支持蛋白组预处理的实际样本设计；独立XLSX/CSV/TSV需映射两组各3重复。"
                if dataset == "protein" and key in SAMPLE_QC_KINDS else
                " 支持本软件分析结果或独立XLSX/CSV/TSV；明确两组各3重复的列映射。"
            )
            specs.append(GraphSpec(
                key=f"{dataset}_{key}", label=f"{label} · {name}",
                source_kind=dataset, description=description+import_description,
                parameters=style + parameters + (
                    GraphParameter('matrix_source', '矩阵输入来源', '本软件分析结果', ('本软件分析结果','自定义文件')),
                    GraphParameter('matrix_import', '矩阵导入规则（由选表选列预览填写）', '{}'),
                ), category="样本质量与差异",
            ))
    specs.extend((
        GraphSpec("go_bubble", "GO 富集气泡图", "enrichment",
                  "导入 DAVID GO Chart（单个导出表或 BP/CC/MF 文件夹），保存完整结果并使用 R 原版样式绘图。", (
                      GraphParameter("input_sheet", "富集表工作表（留空读取原有分类表）", ""),
                      GraphParameter("species", "本次分析物种", ""),
                      GraphParameter("id_type", "原分析编号类型", "", ("", "OFFICIAL_GENE_SYMBOL", "ENTREZ_GENE_ID", "REFSEQ_PROTEIN")),
                      GraphParameter("dataset", "数据类型", "", ("", "蛋白组", "乙酰化组", "联合", "其他", "自定义基因集")),
                      GraphParameter("direction", "方向／集合名称", "Up"),
                      GraphParameter("background", "原分析背景", "",
                                     ("", "DAVID 默认背景", "自定义背景", "未知（旧表）")),
                      GraphParameter("selection_mode", "选图方式", "Benjamini 阈值",
                                     ("Benjamini 阈值", "每类前 N", "指定通路 ID")),
                        GraphParameter("benjamini_threshold", "Benjamini 最大值（本地绘图）", "1"),
                      GraphParameter("top_n", "每类最多条目", "10"),
                      GraphParameter("term_ids", "指定通路 ID（逗号分隔）", ""),
                      GraphParameter("title", "图标题", "GO Enrichment"),
                      GraphParameter("width_in", "宽度（英寸）", "10.4"),
                      GraphParameter("height_in", "高度（英寸）", "8"),
                      GraphParameter("dpi", "PNG 分辨率", "300"),
                  ), "富集分析"),
        GraphSpec("kegg_bubble", "KEGG 富集气泡图", "enrichment",
                  "导入 DAVID KEGG Chart，保存完整结果并使用 R 原版样式绘图。", (
                      GraphParameter("input_sheet", "富集表工作表（留空读取原有分类表）", ""),
                      GraphParameter("species", "本次分析物种", ""),
                      GraphParameter("id_type", "原分析编号类型", "", ("", "OFFICIAL_GENE_SYMBOL", "ENTREZ_GENE_ID", "REFSEQ_PROTEIN")),
                      GraphParameter("dataset", "数据类型", "", ("", "蛋白组", "乙酰化组", "联合", "其他", "自定义基因集")),
                      GraphParameter("direction", "方向／集合名称", "Up"),
                      GraphParameter("background", "原分析背景", "",
                                     ("", "DAVID 默认背景", "自定义背景", "未知（旧表）")),
                      GraphParameter("selection_mode", "选图方式", "Benjamini 阈值",
                                     ("Benjamini 阈值", "每类前 N", "指定通路 ID")),
                        GraphParameter("benjamini_threshold", "Benjamini 最大值（本地绘图）", "1"),
                      GraphParameter("top_n", "每类最多条目", "10"),
                      GraphParameter("term_ids", "指定通路 ID（逗号分隔）", ""),
                      GraphParameter("title", "图标题", "KEGG Enrichment"),
                      GraphParameter("width_in", "宽度（英寸）", "8"),
                      GraphParameter("height_in", "高度（英寸）", "5"),
                      GraphParameter("dpi", "PNG 分辨率", "300"),
                  ), "富集分析"),
        GraphSpec("nine_quadrant", "蛋白 × 乙酰化 · 九象限散点", "protein+acetyl",
                  "按共同基因动态联表，并记录蛋白重复基因的代表行规则。",
                  (UP_FC, DOWN_FC, P_THRESHOLD, LABEL_COUNT) +
                  _joint_style("Proteomics vs Acetylomics: nine quadrants", "8.5", "7.5"),
                  "联合分析"),
        GraphSpec("gene_venn", "蛋白 × 乙酰化 · 基因 Venn", "protein+acetyl",
                  "统计原始蛋白与乙酰化基因集合的交并差。",
                  _joint_style("Proteomics vs Acetylomics: identified genes", "6.8", "5"),
                  "联合分析"),
        GraphSpec("composition", "蛋白 × 乙酰化 · 数据组成柱图", "protein+acetyl",
                  "动态统计鉴定蛋白、乙酰化位点和基因。",
                  _joint_style("", "5.2", "4.35"),
                  "联合分析"),
        GraphSpec("de_bar", "蛋白 × 乙酰化 · 差异上下调柱图", "protein+acetyl",
                  "动态统计各组去重差异基因（含组特异检出与乙酰化未校正补充比较），分组堆叠展示。",
                  (UP_FC, DOWN_FC, P_THRESHOLD) +
                  _joint_style("", "5.7", "4.35"),
                  "联合分析"),
        GraphSpec("de_venn", "蛋白 × 乙酰化 · 差异基因 Venn", "protein+acetyl",
                  "动态绘制两类组学去重差异基因（含组特异检出与乙酰化未校正补充比较）的交并集。",
                  (UP_FC, DOWN_FC, P_THRESHOLD) +
                  _joint_style("Proteomics vs Acetylomics: DE gene overlap", "15", "5.2"),
                  "联合分析"),
        GraphSpec("site_count", "乙酰化位点数量统计", "external",
                  "从原始位点 Excel 按蛋白计算六个重复的位点数、FC 与 P 值。",
                  (), "乙酰化位点"),
        GraphSpec("site_volcano", "乙酰化位点数量火山图", "site",
                  "使用已完成的位点数量统计结果，独立调整绘图参数。", (
                      GraphParameter("title", "图标题", "Protein Site Count Volcano Map"),
                      GraphParameter("fc_threshold", "FC 阈值", "1.5"),
                      P_THRESHOLD,
                      GraphParameter("label_top_each", "每组标注数量", "5"),
                      GraphParameter("width_in", "宽度（英寸）", "8"),
                      GraphParameter("height_in", "高度（英寸）", "6"),
                      GraphParameter("dpi", "PNG 分辨率", "300"),
                  ), "乙酰化位点"),
        GraphSpec("external_venn", "两份鉴定表 · 蛋白 Venn", "external_pair",
                  "从两份 Excel 的蛋白编号列动态计算交并集；可调整工作表和列名。", (
                      GraphParameter("sheet_a", "第一表工作表", "Protein_quant"),
                      GraphParameter("sheet_b", "第二表工作表", "Site_quant Normalized"),
                      GraphParameter("header_row_a", "第一表表头行", "1"),
                      GraphParameter("header_row_b", "第二表表头行", "2"),
                      GraphParameter("column_a", "第一表编号列", "Protein accession"),
                      GraphParameter("column_b", "第二表编号列", "Protein accession"),
                      GraphParameter("label_a", "第一组图例", "Proteomics"),
                      GraphParameter("label_b", "第二组图例", "Acetylomics"),
                      GraphParameter("title", "图标题", "Identified protein overlap"),
                      GraphParameter("width_in", "宽度（英寸）", "6"),
                      GraphParameter("height_in", "高度（英寸）", "4.5"),
                      GraphParameter("dpi", "PNG 分辨率", "300"),
                  ), "外部鉴定表"),
        GraphSpec("enzyme_coverage", "乙酰化酶 · 家族覆盖柱图", "external",
                  "读取 class,family,detected 注释 CSV；内置参考表是旧图数字的可编辑快照。", (
                      GraphParameter("title", "图标题", "Acetylation enzyme family coverage"),
                      GraphParameter("width_in", "宽度（英寸）", "9"),
                      GraphParameter("height_in", "高度（英寸）", "6"),
                      GraphParameter("dpi", "PNG 分辨率", "300"),
                  ), "乙酰化酶"),
        GraphSpec("enzyme_scatter_protein", "乙酰化酶 · 蛋白表达散点", "external",
                  "读取人工注释的 16 列散点信息工作簿；高亮由表中颜色定义。", (
                      GraphParameter("title", "图标题", "Protein expression changes in acetylation enzymes"),
                      UP_FC, DOWN_FC, P_THRESHOLD,
                      GraphParameter("width_in", "宽度（英寸）", "9"),
                      GraphParameter("height_in", "高度（英寸）", "6"),
                      GraphParameter("dpi", "PNG 分辨率", "300"),
                  ), "乙酰化酶"),
        GraphSpec("enzyme_scatter_acetyl", "乙酰化酶 · 乙酰化散点", "external",
                  "读取人工注释的 16 列散点信息工作簿；高亮由表中颜色定义。", (
                      GraphParameter("title", "图标题", "Acetylation changes in acetylation enzymes"),
                      UP_FC, DOWN_FC, P_THRESHOLD,
                      GraphParameter("width_in", "宽度（英寸）", "9"),
                      GraphParameter("height_in", "高度（英寸）", "6"),
                      GraphParameter("dpi", "PNG 分辨率", "300"),
                  ), "乙酰化酶"),
    ))
    # Keep font size in the shared graph catalog so the desktop form and saved
    # presets expose the same setting for every renderer.  site_count only
    # prepares data and does not draw a figure.
    def font_default(key: str) -> str:
        if key in ("go_bubble", "kegg_bubble"):
            return "12"
        if key.endswith(("_pca", "_pearson")):
            return "8"
        if key.endswith("_rsd"):
            return "10"
        return "11"

    from app.paper_style import STYLE_FIELDS
    return tuple(
        replace(spec, parameters=tuple(parameter_metadata(p, spec.key) for p in spec.parameters + (
            GraphParameter("font_size", "字体大小（pt）", "9"),
        ) + STYLE_FIELDS)) if spec.key != "site_count" else spec
        for spec in specs
    )


def _run_graph_impl(spec_key: str, source: GraphSource,
              settings: dict[str, str] | None = None,
              cancel_event: threading.Event | None = None) -> RunResult:
    spec = next((item for item in catalog() if item.key == spec_key), None)
    if spec is None:
        raise PipelineError(f"未知图形模块：{spec_key}")
    from app.paper_style import KEYS
    values = {field.key: field.default for field in spec.parameters if field.key not in KEYS}
    if settings:
        unexpected = set(settings) - set(values)
        if unexpected:
            raise PipelineError("未知绘图参数：" + "、".join(sorted(unexpected)))
        values.update(settings)
    try:
        values = {p.key: p.validate(values[p.key]) for p in spec.parameters if p.key not in KEYS}
    except ValueError as exc:
        raise PipelineError(str(exc)) from exc
    if spec_key == "volcano":
        from app.proteomics import run_volcano
        return run_volcano(source.protein_dir, values, cancel_event=cancel_event)
    if spec_key == "acetyl_volcano":
        from app.acetylation import run_acetyl_volcano
        return run_acetyl_volcano(source.acetyl_dir, values, cancel_event=cancel_event)
    if spec_key == "site_count":
        from app.graph_site import run_site_count
        return run_site_count(source.external_file, cancel_event)
    if spec_key == "site_volcano":
        from app.graph_site import run_site_volcano
        return run_site_volcano(source.site_dir, values, cancel_event)
    if spec_key == "external_venn":
        from app.graph_external_venn import run_external_venn
        return run_external_venn(source.external_file, source.external_file_2,
                                 values, cancel_event)
    if spec_key in {"go_bubble", "kegg_bubble"}:
        from app.enrichment import run_enrichment_graph
        return run_enrichment_graph(spec_key.split("_")[0], source.enrichment_path,
                                    values, cancel_event)
    if spec_key.startswith("enzyme_"):
        from app.graph_enzyme import run_enzyme_graph
        return run_enzyme_graph(spec_key[len("enzyme_"):], source.external_file,
                                values, cancel_event)
    for dataset in ("protein", "acetyl"):
        prefix = f"{dataset}_"
        if spec_key.startswith(prefix):
            from app.graph_matrix import run_matrix_graph
            directory = source.protein_dir if dataset == "protein" else source.acetyl_dir
            mode = values.pop('matrix_source', '本软件分析结果')
            rules = values.pop('matrix_import', '{}')
            if mode == '自定义文件':
                from app.matrix_input import options
                return run_matrix_graph(spec_key[len(prefix):], directory, dataset,
                                        values, cancel_event, input_options=options(rules))
            return run_matrix_graph(spec_key[len(prefix):], directory, dataset,
                                    values, cancel_event)
    if spec_key in {"nine_quadrant", "gene_venn", "composition", "de_bar", "de_venn"}:
        from app.graph_joint import run_joint_graph
        return run_joint_graph(spec_key, source.protein_dir, source.acetyl_dir,
                               values, cancel_event)
    raise PipelineError(f"图形模块未接入运行器：{spec_key}")


@output_session
def run_graph(spec_key: str, source: GraphSource,
              settings: dict[str, str] | None = None,
              cancel_event: threading.Event | None = None) -> RunResult:
    """Execute the catalog contract and record the exact effective parameters."""
    from app.runtime_progress import emit
    emit('绘图：'+spec_key, 'app/graphs.py → run_graph')
    from app.module_contracts import get_module
    import json
    from pathlib import Path
    spec = next((item for item in catalog() if item.key == spec_key), None)
    if spec is None: raise PipelineError("未知图形模块："+spec_key)
    report = None
    from app.matrix_input import is_matrix
    custom_matrix = is_matrix(spec_key) and (settings or {}).get('matrix_source')=='自定义文件'
    if spec.source_kind in ("protein", "acetyl") and not custom_matrix:
        source_dir = source.protein_dir if spec.source_kind=="protein" else source.acetyl_dir
        if Path(source_dir).is_dir():
            from app.result_sources import resolve_result_dir
            source_dir = resolve_result_dir(source_dir, ("preprocess" if spec.source_kind=="protein" else "acetyl",))
        if (Path(source_dir)/"run_info.tsv").is_file():
            from app.preflight import check_dataset_graphs
            chart = "volcano" if spec_key in ("volcano","acetyl_volcano") else spec_key.split("_",1)[1]
            report = check_dataset_graphs(spec.source_kind,(chart,),source_dir,{chart:settings or {}},cancel_event)
            report.require()
    from app.paper_style import style_scope, strip_settings, attach_export_record
    # Validate shared fields before creating any output or launching R.
    values = {p.key:p.default for p in spec.parameters}; values.update(settings or {})
    with style_scope(values):
        result = _run_graph_impl(spec_key, source, strip_settings(settings or {}), cancel_event)
    if spec_key != "site_count": result = attach_export_record(result, values)
    if isinstance(result, RunResult) and (result.run_dir/"run_info.tsv").is_file():
        contract = get_module(spec_key)
        file = result.run_dir/"module.json"
        if not file.exists():
            with file.open("x",encoding="utf-8") as handle:
                json.dump({"schema_version":1,"contract":contract.manifest(),
                           "effective_parameters":contract.validate_settings(settings)},handle,ensure_ascii=False,indent=2)
        files={**result.files,"模块与参数规范":file}
        if report is not None and not (result.run_dir/"preflight.json").exists():
            from app.preflight import write_report
            _,page=write_report(result.run_dir,report)
            files["运行前检查"]=page
        result=RunResult(result.run_dir,result.metrics,files,result.log)
    return result
