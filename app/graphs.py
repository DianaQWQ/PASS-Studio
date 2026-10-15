"""Declarative catalog and dispatcher for independently runnable graphs.

Every graph module returns a RunResult backed by a fresh runs/ directory.
The catalog holds only user-facing choices; calculations live in their modules.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass

from app.proteomics import CONFIG_DIR, PipelineError, RunResult, read_settings


@dataclass(frozen=True)
class GraphParameter:
    key: str
    label: str
    default: str
    choices: tuple[str, ...] = ()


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
        ("pca", "PCA 主成分图", "保留蛋白的六样本矩阵；log2 后按行均值填补，再进行 PCA。",
         "Principal component analysis", "5", "4.3",
         (GraphParameter("ellipse_level", "椭圆置信水平", "0.85"),)),
        ("pearson", "Pearson 相关热图", "六样本两两 Pearson 相关系数。",
         "Pearson correlation", "5", "4.5", ()),
        ("rsd", "RSD 箱线图", "每组三个重复均为正数时计算标准差 / 均值。",
         "RSD boxplot", "5", "4.2", ()),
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
            description=f"读取已完成的{label}预处理结果，使用原有火山图参数和计算流程。",
            parameters=_volcano_parameters(
                None if dataset == "protein" else "乙酰化组火山图"
            ), category="差异表达",
        ))
        for key, name, description, english, width, height, parameters in matrix:
            style = (
                GraphParameter("title", "图标题",
                               f"{'Proteome' if dataset == 'protein' else 'Acetylome'} — {english}"),
                GraphParameter("width_in", "宽度（英寸）", width),
                GraphParameter("height_in", "高度（英寸）", height),
                GraphParameter("dpi", "PNG 分辨率", "300"),
            )
            specs.append(GraphSpec(
                key=f"{dataset}_{key}", label=f"{label} · {name}",
                source_kind=dataset, description=description,
                parameters=style + parameters, category="样本质量与差异",
            ))
    specs.extend((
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
                  _joint_style("Proteomics vs Acetylomics: dataset composition", "7.2", "5.1"),
                  "联合分析"),
        GraphSpec("de_bar", "蛋白 × 乙酰化 · 差异上下调柱图", "protein+acetyl",
                  "动态统计各组差异基因。",
                  (UP_FC, DOWN_FC, P_THRESHOLD) +
                  _joint_style("Differential genes", "8.5", "7.4"),
                  "联合分析"),
        GraphSpec("de_venn", "蛋白 × 乙酰化 · 差异基因 Venn", "protein+acetyl",
                  "动态绘制差异基因交并集。",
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
    return tuple(specs)


def run_graph(spec_key: str, source: GraphSource,
              settings: dict[str, str] | None = None,
              cancel_event: threading.Event | None = None) -> RunResult:
    spec = next((item for item in catalog() if item.key == spec_key), None)
    if spec is None:
        raise PipelineError(f"未知图形模块：{spec_key}")
    values = {field.key: field.default for field in spec.parameters}
    if settings:
        unexpected = set(settings) - set(values)
        if unexpected:
            raise PipelineError("未知绘图参数：" + "、".join(sorted(unexpected)))
        values.update(settings)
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
    if spec_key.startswith("enzyme_"):
        from app.graph_enzyme import run_enzyme_graph
        return run_enzyme_graph(spec_key[len("enzyme_"):], source.external_file,
                                values, cancel_event)
    for dataset in ("protein", "acetyl"):
        prefix = f"{dataset}_"
        if spec_key.startswith(prefix):
            from app.graph_matrix import run_matrix_graph
            directory = source.protein_dir if dataset == "protein" else source.acetyl_dir
            return run_matrix_graph(spec_key[len(prefix):], directory, dataset,
                                    values, cancel_event)
    if spec_key in {"nine_quadrant", "gene_venn", "composition", "de_bar", "de_venn"}:
        from app.graph_joint import run_joint_graph
        return run_joint_graph(spec_key, source.protein_dir, source.acetyl_dir,
                               values, cancel_event)
    raise PipelineError(f"图形模块未接入运行器：{spec_key}")
