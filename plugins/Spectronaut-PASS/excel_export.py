"""ProMS PASS style Excel workbook exporters using XlsxWriter."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np
import xlsxwriter

from analysis_engine import AnalysisConfig, ComparisonResult, FilteredProteinTable
from report_dataset import ReportDataset


def _safe_num(value: Any) -> Any:
    if value is None:
        return ""
    if isinstance(value, (float, np.floating)):
        v = float(value)
        return v if math.isfinite(v) else ""
    if isinstance(value, (int, np.integer)):
        return int(value)
    return value


def _make_formats(book: xlsxwriter.Workbook) -> dict[str, Any]:
    base = {"font_name": "Microsoft YaHei", "font_size": 10, "valign": "vcenter", "font_color": "#233B50"}
    return {
        "header": book.add_format({**base, "bold": True, "font_color": "#FFFFFF", "bg_color": "#1E4B6E", "text_wrap": True}),
        "sub_header": book.add_format({**base, "bold": True, "bg_color": "#EEF4F8", "border": 1, "border_color": "#D4E1E9"}),
        "band": book.add_format({**base, "bold": True, "bg_color": "#E4EFF7"}),
        "title": book.add_format({**base, "bold": True, "font_size": 14, "bottom": 1, "bottom_color": "#1E4B6E"}),
        "note": book.add_format({**base, "font_color": "#4E6374", "text_wrap": True}),
        "cell": book.add_format(base),
        "stripe": book.add_format({**base, "bg_color": "#F7FAFC"}),
        "num_int": book.add_format({**base, "num_format": "#,##0", "align": "right"}),
        "num_dec": book.add_format({**base, "num_format": "0.0000", "align": "right"}),
        "num_sci": book.add_format({**base, "num_format": "0.00E+00", "align": "right"}),
        "up_int": book.add_format({**base, "bold": True, "font_color": "#A73755", "num_format": "#,##0", "align": "right"}),
        "down_int": book.add_format({**base, "bold": True, "font_color": "#075F9E", "num_format": "#,##0", "align": "right"}),
    }


def _write_table_sheet(
    book: xlsxwriter.Workbook,
    title: str,
    headers: list[str],
    rows: list[list[Any]],
    fmts: dict[str, Any],
    *,
    freeze_col: int = 2,
) -> None:
    safe_title = title[:31]
    sheet = book.add_worksheet(safe_title)
    sheet.hide_gridlines(2)
    sheet.freeze_panes(1, freeze_col)
    sheet.set_row(0, 30)
    sheet.write_row(0, 0, headers, fmts["header"])
    for r_idx, row in enumerate(rows, start=1):
        sheet.write_row(r_idx, 0, [_safe_num(v) for v in row])
    if rows:
        sheet.autofilter(0, 0, len(rows), len(headers) - 1)
    for col_i, h in enumerate(headers):
        low = h.lower()
        if "description" in low or "描述" in h or "term_name" in low or "通路" in h:
            width = 44
        elif "gene" in low or "成员" in h:
            width = 24
        elif "accession" in low or "编号" in h:
            width = 22
        else:
            width = min(28, max(13, len(h) + 4))
        sheet.set_column(col_i, col_i, width)


def _comparison_row_headers(comp: ComparisonResult) -> list[str]:
    fc_col = f"FC ({comp.case_group}/{comp.control_group})"
    return [
        "Protein accession",
        "Gene name",
        "Protein description",
        "All protein accessions",
        *[f"Raw {s}" for s in comp.sample_names],
        *[f"Normalized {s}" for s in comp.sample_names],
        f"Valid_{comp.case_group}",
        f"Valid_{comp.control_group}",
        f"Mean_{comp.case_group}",
        f"Mean_{comp.control_group}",
        fc_col,
        "log2FC",
        "t-statistic",
        "P-value",
        "BH-FDR",
        "Classification",
    ]


def _comparison_rows(table: FilteredProteinTable, comp: ComparisonResult, mask: np.ndarray | None = None) -> list[list[Any]]:
    indices = np.arange(len(table.accessions)) if mask is None else np.flatnonzero(mask)
    rows: list[list[Any]] = []
    for i in indices:
        raw_vals = [None if not np.isfinite(comp.raw_matrix[i, j]) else round(float(comp.raw_matrix[i, j]), 4) for j in range(len(comp.sample_names))]
        cent_vals = [float(comp.centered_matrix[i, j]) for j in range(len(comp.sample_names))]
        rows.append([
            table.primary_accessions[i],
            table.primary_genes[i],
            table.descriptions[i],
            table.accessions[i],
            *raw_vals,
            *cent_vals,
            int(comp.case_nonzero[i]),
            int(comp.control_nonzero[i]),
            _safe_num(round(float(comp.case_mean_raw[i]), 4) if np.isfinite(comp.case_mean_raw[i]) else None),
            _safe_num(round(float(comp.control_mean_raw[i]), 4) if np.isfinite(comp.control_mean_raw[i]) else None),
            _safe_num(comp.fc[i]),
            _safe_num(round(float(comp.log2_fc[i]), 6) if np.isfinite(comp.log2_fc[i]) else None),
            _safe_num(round(float(comp.t_stat[i]), 6) if np.isfinite(comp.t_stat[i]) else None),
            _safe_num(comp.p_value[i]),
            _safe_num(comp.bh_q[i]),
            comp.classification[i],
        ])
    return rows


def _write_overview_sheet(
    book: xlsxwriter.Workbook,
    comp: ComparisonResult,
    cfg: AnalysisConfig,
    fmts: dict[str, Any],
) -> None:
    s = comp.summary
    sheet = book.add_worksheet("蛋白统计总览")
    sheet.hide_gridlines(2)
    for idx, width in enumerate((2, 34, 15, 15, 15, 15, 18)):
        sheet.set_column(idx, idx, width)
    sheet.set_row(1, 28)
    sheet.merge_range("B2:G2", "蛋白统计总览", fmts["title"])
    samples = f"{comp.label}  ｜  {comp.case_group}：{'、'.join(comp.case_samples)}  ｜  {comp.control_group}：{'、'.join(comp.control_samples)}"
    sheet.set_row(2, 29 if len(samples) > 78 else 19)
    sheet.merge_range("B3:G3", samples + "  ｜  单位：蛋白", fmts["note"])
    sheet.set_row(4, 22)
    sheet.merge_range("B5:G5", "差异分析结果", fmts["band"])
    sheet.write_row(5, 1, ["项目", "条目数", "上调", "下调"], fmts["sub_header"])
    rows = [
        ("常规差异比较", s["kept_rows"], s["up_rows"], s["down_rows"]),
        (f"组特异检出（{comp.case_group} / {comp.control_group}）",
         s["case_specific_rows"] + s["control_specific_rows"], s["case_specific_rows"], s["control_specific_rows"]),
        ("最终合计（含组特异）", s["final_up_rows"] + s["final_down_rows"], s["final_up_rows"], s["final_down_rows"]),
    ]
    for i, (label, count, up, down) in enumerate(rows, 6):
        sheet.write(i, 1, label, fmts["band"] if i == 8 else fmts["cell"])
        sheet.write(i, 2, count, fmts["num_int"])
        sheet.write(i, 3, up, fmts["up_int"])
        sheet.write(i, 4, down, fmts["down_int"])
    sheet.merge_range("B10:G10", f"过滤后 {s['input_rows']:,} 个蛋白，其中 {s['kept_rows']:,} 个进入常规比较。", fmts["note"])
    sig = "BH-FDR" if cfg.significance_metric == "bh_fdr" else "原始 P"
    test = "Welch t 检验" if cfg.ttest_method == "welch" else "双侧等方差 t 检验"
    sheet.set_row(10, 29)
    sheet.merge_range("B11:G11",
                      f"常规比较每组至少 {cfg.min_nonzero_per_group} 个正值。上调 FC ≥ {cfg.up_fc}，"
                      f"下调 0 < FC ≤ {cfg.down_fc}，{test}，{sig} < {cfg.p_threshold}。", fmts["note"])


def export_centered_workbook(
    path: Path,
    ds: ReportDataset,
    table: FilteredProteinTable,
    comp: ComparisonResult,
) -> Path:
    """Export pro_centered equivalent: Normalized_FC_Pval + Spectronaut upstream audit + Run IDs + Filter audit."""
    with xlsxwriter.Workbook(path, {"nan_inf_to_errors": False, "strings_to_formulas": False, "strings_to_urls": False}) as book:
        fmts = _make_formats(book)
        headers = _comparison_row_headers(comp)
        rows = _comparison_rows(table, comp, mask=None)
        _write_table_sheet(book, "Normalized_FC_Pval", headers, rows, fmts)

        audit = ds.upstream_audit
        audit_rows = [
            ["项目名称", ds.project_name],
            ["处理批次 UUID", ds.run_uuid],
            ["工作流模板", ds.workflow_name],
            ["上游引擎", audit.get("engine", "Spectronaut")],
            ["版本", audit.get("engine_version", audit.get("spectronaut_version", ""))],
            ["输入筛选", audit.get("filter_rule", "")],
            ["分析日期", audit.get("analysis_date", "")],
            ["FASTA 数据库", f"{audit.get('fasta_file', '')} ({audit.get('fasta_entries') or ''})"],
            ["蛋白定量方法", audit.get("lfq_method", "")],
            ["跨样本归一化", audit.get("normalization", "")],
            ["缺失值填补策略", audit.get("imputation", "")],
            ["数据完整度 (Overview)", audit.get("data_completeness_overview", "")],
            ["定量前体数", audit.get("precursors_quantified", "")],
            ["定量肽段数", audit.get("peptides_quantified", "")],
            ["定量蛋白组数", audit.get("protein_groups_quantified", "")],
            ["剔除污染/iRT/诱饵数", len(table.removed_audit)],
            ["跨样本中位数 CV (%)", audit.get("sample_median_cv_pct", "")],
        ]
        _write_table_sheet(book, "上游审计", ["审计项目", "参数与核查结果"], audit_rows, fmts, freeze_col=1)

        if ds.run_identifications:
            ri_headers = list(ds.run_identifications[0].keys())
            ri_rows = [[row.get(k, "") for k in ri_headers] for row in ds.run_identifications]
            _write_table_sheet(book, "单针鉴定统计", ri_headers, ri_rows, fmts, freeze_col=2)

        if table.removed_audit:
            rm_headers = ["protein_group_id", "protein_accession", "gene_id", "protein_description", "reason"]
            rm_rows = [[r[k] for k in rm_headers] for r in table.removed_audit]
            _write_table_sheet(book, "过滤审计", rm_headers, rm_rows, fmts, freeze_col=2)
    return path


def export_de_workbook(
    path: Path,
    table: FilteredProteinTable,
    comp: ComparisonResult,
    cfg: AnalysisConfig,
) -> Path:
    """Export pro_DE equivalent: 蛋白组统计总览 + All + Up + Down + 实验组特异检出 + 对照组特异检出."""
    with xlsxwriter.Workbook(path, {"nan_inf_to_errors": False, "strings_to_formulas": False, "strings_to_urls": False}) as book:
        fmts = _make_formats(book)
        _write_overview_sheet(book, comp, cfg, fmts)

        headers = _comparison_row_headers(comp)
        _write_table_sheet(book, "All", headers, _comparison_rows(table, comp, comp.keep_mask), fmts)
        _write_table_sheet(book, "Up", headers, _comparison_rows(table, comp, comp.up_mask), fmts)
        _write_table_sheet(book, "Down", headers, _comparison_rows(table, comp, comp.down_mask), fmts)
        _write_table_sheet(book, "实验组特异检出", headers, _comparison_rows(table, comp, comp.case_specific_mask), fmts)
        _write_table_sheet(book, "对照组特异检出", headers, _comparison_rows(table, comp, comp.control_specific_mask), fmts)
    return path


def _write_delivery_sheet(book, title, heading, note, headers, rows, formats, widths, numeric=None):
    sheet = book.add_worksheet(title)
    sheet.hide_gridlines(2)
    sheet.freeze_panes(4, 0)
    sheet.set_row(0, 27)
    sheet.set_row(1, 24)
    sheet.set_row(3, 23)
    last = len(headers) - 1
    sheet.merge_range(0, 0, 0, last, heading, formats["header"])
    sheet.merge_range(1, 0, 1, last, note, formats["note"])
    sheet.write_row(3, 0, headers, formats["header"])
    if rows:
        sheet.autofilter(3, 0, len(rows) + 3, last)
        for row_number, row in enumerate(rows, 4):
            for column, value in enumerate(row):
                sheet.write(row_number, column, _safe_num(value),
                            formats[(numeric or {}).get(column, "cell")])
    for column, width in enumerate(widths):
        sheet.set_column(column, column, width)


def enrichment_rows(enrichment, cutoff):
    rows = []
    for direction, label in (("up", "上调"), ("down", "下调")):
        block = enrichment.get(direction) or {}
        for term in [*(block.get("go_all") or []), *(block.get("kegg_all") or [])]:
            rows.append([label, *(term.get(k) for k in ("category", "term_id", "term_name", "count",
                                                        "fold_enrichment", "p_value", "genes"))])
    category_order = {"BP": 0, "CC": 1, "MF": 2, "KEGG": 3}
    rows.sort(key=lambda r: (r[0] != "上调", category_order.get(r[1], 4),
                             float(r[6]) if r[6] is not None else math.inf))
    significant = [r for r in rows if r[6] is not None and math.isfinite(float(r[6])) and float(r[6]) < cutoff]
    return significant, rows


def export_enrichment_workbook(path: Path, enrichment: dict[str, Any], *, cutoff=0.05, label="") -> Path:
    significant, all_terms = enrichment_rows(enrichment, cutoff)
    raw_note = f"原始 P < {cutoff:g} · 上调 {sum(r[0]=='上调' for r in significant)} 条，下调 {sum(r[0]=='下调' for r in significant)} 条"
    missing_kegg = [d for d in ("上调", "下调") if not any(r[0] == d and r[1] == "KEGG" for r in significant)]
    if missing_kegg and any((enrichment.get(k) or {}).get("status") == "complete" for k in ("up", "down")):
        raw_note += f" · {'、'.join(missing_kegg)}无显著 KEGG 条目"
    headers = ["方向", "类别", "条目 ID", "条目名称", "命中数", "富集倍数", "原始 P 值", "命中蛋白或基因"]
    with xlsxwriter.Workbook(path, {"strings_to_formulas": False, "strings_to_urls": False}) as book:
        fmts = _make_formats(book)
        for title, note, rows in (("显著富集结果", raw_note, significant),
                                  ("筛选前条目", f"共 {len(all_terms)} 条 GO 和 KEGG 结果", all_terms)):
            _write_delivery_sheet(book, title, f"{label} · {title}" if label else title, note, headers, rows,
                                  fmts, [10, 10, 16, 53, 10, 12, 15, 62], {5: "num_dec", 6: "num_sci"})
    return path


def export_ppi_workbook(path: Path, ppi: dict[str, Any], *, label="") -> Path:
    nodes, edges = [], []
    for key, direction in (("up", "上调"), ("down", "下调")):
        block = ppi.get(key) or {}
        nodes.extend([direction, *(n.get(k) for k in ("gene", "accession", "degree", "fc", "p_value",
                                                     "string_id", "description"))] for n in block.get("nodes") or [])
        edges.extend([direction, *(e.get(k) for k in ("source", "target", "combined_score", "experimental_score",
                                                     "database_score", "textmining_score", "string_id_a",
                                                     "string_id_b"))] for e in block.get("edges") or [])
    node_headers = ["方向", "基因", "UniProt 编号", "连接数", "FC", "原始 P 值", "STRING ID", "蛋白描述"]
    edge_headers = ["方向", "基因 A", "基因 B", "综合得分", "实验得分", "数据库得分", "文本挖掘得分", "STRING ID A", "STRING ID B"]
    with xlsxwriter.Workbook(path, {"strings_to_formulas": False, "strings_to_urls": False}) as book:
        fmts = _make_formats(book)
        for title, headers, rows, widths, formats, units in (
            ("蛋白节点", node_headers, nodes, [10, 14, 17, 10, 12, 15, 23, 50], {4: "num_dec", 5: "num_sci"}, "个节点"),
            ("互作边", edge_headers, edges, [10, 14, 14, 13, 13, 15, 17, 23, 23],
             {i: "num_dec" for i in (3, 4, 5, 6)}, "条互作"),
        ):
            note = " · ".join(f"{direction} {sum(row[0]==direction for row in rows)} {units}"
                              for direction in ("上调", "下调"))
            _write_delivery_sheet(book, title, f"{label} · {title}" if label else title, note, headers, rows,
                                  fmts, widths, formats)
    return path


def export_multi_comparison_summary(
    path: Path,
    table: FilteredProteinTable,
    comparisons: list[ComparisonResult],
) -> Path:
    """Export cross-comparison summary Excel when multiple comparisons are run."""
    with xlsxwriter.Workbook(path, {"nan_inf_to_errors": False, "strings_to_formulas": False, "strings_to_urls": False}) as book:
        fmts = _make_formats(book)
        sum_headers = ["比较对", "实验组样本数", "对照组样本数", "可比较蛋白组", "常规上调", "常规下调", "实验组特异", "对照组特异", "最终上调合计", "最终下调合计"]
        sum_rows = [
            [
                c.label, len(c.case_samples), len(c.control_samples),
                c.summary["kept_rows"], c.summary["up_rows"], c.summary["down_rows"],
                c.summary["case_specific_rows"], c.summary["control_specific_rows"],
                c.summary["final_up_rows"], c.summary["final_down_rows"],
            ]
            for c in comparisons
        ]
        _write_table_sheet(book, "多组比较方向汇总", sum_headers, sum_rows, fmts, freeze_col=1)

        wide_headers = ["Protein accession", "Gene name", "Protein description"]
        for c in comparisons:
            wide_headers.extend([f"{c.label} FC", f"{c.label} log2FC", f"{c.label} P-value", f"{c.label} BH-FDR", f"{c.label} 分类"])
        wide_rows = []
        for i in range(len(table.accessions)):
            row: list[Any] = [table.primary_accessions[i], table.primary_genes[i], table.descriptions[i]]
            for c in comparisons:
                row.extend([
                    _safe_num(c.fc[i]),
                    _safe_num(round(float(c.log2_fc[i]), 6) if np.isfinite(c.log2_fc[i]) else None),
                    _safe_num(c.p_value[i]),
                    _safe_num(c.bh_q[i]),
                    c.classification[i],
                ])
            wide_rows.append(row)
        _write_table_sheet(book, "全蛋白多组比较总表", wide_headers, wide_rows, fmts, freeze_col=2)
    return path
