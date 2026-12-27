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
    sheet = book.add_worksheet("蛋白组统计总览")
    sheet.hide_gridlines(2)
    widths = [2, 34, 15, 15, 15, 15, 18, 2]
    for idx, w in enumerate(widths):
        sheet.set_column(idx, idx, w)

    sheet.set_row(1, 28)
    sheet.merge_range("B2:G2", "Report PASS 蛋白组统计总览", fmts["title"])
    sheet.merge_range("B3:G3", f"实验组 {comp.case_group}，对照组 {comp.control_group}。计数单位为蛋白组条目。", fmts["note"])

    sheet.set_row(4, 22)
    sheet.merge_range("B5:G5", "差异与最终合计", fmts["band"])
    sheet.write_row(5, 1, ["比较口径", "条目数", "上调", "下调", "未达阈值", "无法计算"], fmts["sub_header"])

    sheet.write(6, 1, "常规差异比较", fmts["stripe"])
    sheet.write(6, 2, s["kept_rows"], fmts["num_int"])
    sheet.write(6, 3, s["up_rows"], fmts["up_int"])
    sheet.write(6, 4, s["down_rows"], fmts["down_int"])
    sheet.write(6, 5, s["not_significant_rows"], fmts["num_int"])
    sheet.write(6, 6, s["not_computable_rows"], fmts["num_int"])

    spec_total = s["case_specific_rows"] + s["control_specific_rows"]
    sheet.write(7, 1, "组特异检出", fmts["cell"])
    sheet.write(7, 2, spec_total, fmts["num_int"])
    sheet.write(7, 3, s["case_specific_rows"], fmts["up_int"])
    sheet.write(7, 4, s["control_specific_rows"], fmts["down_int"])
    sheet.write(7, 5, "", fmts["cell"])
    sheet.write(7, 6, "", fmts["cell"])

    sheet.write(8, 1, "最终合计（含组特异）", fmts["band"])
    sheet.write(8, 2, "", fmts["band"])
    sheet.write(8, 3, s["final_up_rows"], fmts["up_int"])
    sheet.write(8, 4, s["final_down_rows"], fmts["down_int"])
    sheet.write(8, 5, "", fmts["band"])
    sheet.write(8, 6, "", fmts["band"])

    sig_label = "BH-FDR" if cfg.significance_metric == "bh_fdr" else "原始 P"
    test_label = "Welch t 检验" if cfg.ttest_method == "welch" else "双侧等方差 t 检验"
    sheet.merge_range("B10:G10", "实验组特异计入上调，对照组特异计入下调。组特异按原始定量值检出判定。", fmts["note"])
    sheet.merge_range(
        "B11:G11",
        f"常规比较每组至少 {cfg.min_nonzero_per_group} 个正值；上调 FC ≥ {cfg.up_fc}，下调 0 < FC ≤ {cfg.down_fc}，"
        f"显著性标准：{test_label} {sig_label} < {cfg.p_threshold}。",
        fmts["note"],
    )

    sheet.set_row(12, 22)
    sheet.merge_range("B13:G13", "组特异检出明细统计", fmts["band"])
    sheet.write_row(13, 1, ["统计项目", comp.case_group, comp.control_group, "合计"], fmts["sub_header"])
    sheet.write_row(14, 1, ["组特异检出总数", s["case_specific_rows"], s["control_specific_rows"], spec_total], fmts["cell"])
    sheet.write_row(15, 1, ["本组恰有 2 次检出", s["case_specific_two"], s["control_specific_two"], s["case_specific_two"] + s["control_specific_two"]], fmts["stripe"])
    gt3_case = s["case_specific_rows"] - s["case_specific_two"]
    gt3_ctrl = s["control_specific_rows"] - s["control_specific_two"]
    sheet.write_row(16, 1, ["本组至少 3 次检出", gt3_case, gt3_ctrl, gt3_case + gt3_ctrl], fmts["cell"])

    sheet.set_row(18, 22)
    sheet.merge_range("B19:G19", "筛选与质控", fmts["band"])
    sheet.write_row(19, 1, ["统计项目", "数量"], fmts["sub_header"])
    qc_rows = [
        ("过滤后总蛋白组条目", s["input_rows"]),
        ("进入常规比较条目", s["kept_rows"]),
        ("未进入常规比较条目", s["removed_rows"]),
        ("所有样本均检出条目", s["no_zero_rows"]),
        ("部分样本缺失条目", s["partial_zero_rows"]),
        ("所有样本均未检出条目", s["all_zero_rows"]),
        ("原始定量缺失单元格", s["missing_intensity_cells"]),
    ]
    for offset, (label, val) in enumerate(qc_rows, start=20):
        sheet.write(offset, 1, label, fmts["stripe"] if offset % 2 == 0 else fmts["cell"])
        sheet.write(offset, 2, val, fmts["num_int"])

    row0 = 29
    sheet.set_row(row0 - 1, 22)
    sheet.merge_range(f"B{row0}:G{row0}", "样本分组对应", fmts["band"])
    sheet.write(row0, 1, "样本序号", fmts["sub_header"])
    sheet.merge_range(f"C{row0+1}:D{row0+1}", f"实验组 ({comp.case_group})", fmts["sub_header"])
    sheet.merge_range(f"E{row0+1}:G{row0+1}", f"对照组 ({comp.control_group})", fmts["sub_header"])
    n_max = max(len(comp.case_samples), len(comp.control_samples))
    for k in range(n_max):
        r = row0 + 1 + k
        fmt = fmts["stripe"] if k % 2 == 0 else fmts["cell"]
        sheet.write(r, 1, f"样本 {k + 1}", fmt)
        c_name = comp.case_samples[k] if k < len(comp.case_samples) else ""
        t_name = comp.control_samples[k] if k < len(comp.control_samples) else ""
        sheet.merge_range(f"C{r+1}:D{r+1}", c_name, fmt)
        sheet.merge_range(f"E{r+1}:G{r+1}", t_name, fmt)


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
        if table.removed_audit:
            rm_headers = ["protein_group_id", "protein_accession", "gene_id", "protein_description", "reason"]
            rm_rows = [[r[k] for k in rm_headers] for r in table.removed_audit]
            _write_table_sheet(book, "污染物与内标过滤审计", rm_headers, rm_rows, fmts, freeze_col=2)
    return path


def export_enrichment_workbook(path: Path, enrichment: dict[str, Any]) -> Path:
    """Export GO & KEGG enrichment summary workbook with Up & Down sheets."""
    headers = [
        "Category", "Term ID", "Term Name", "Count", "List Total",
        "Pop Hits", "Pop Total", "P-Value", "P_adjust (FDR)", "Fold Enrichment", "Member Genes",
    ]
    with xlsxwriter.Workbook(path, {"nan_inf_to_errors": False, "strings_to_formulas": False, "strings_to_urls": False}) as book:
        fmts = _make_formats(book)
        for direction, sheet_title in (("up", "Up_GO_KEGG"), ("down", "Down_GO_KEGG")):
            res = enrichment.get(direction) or {}
            combined = list(res.get("go_all") or []) + list(res.get("kegg_all") or [])
            rows = [
                [
                    r["category"], r["term_id"], r["term_name"], r["count"], r["list_total"],
                    r["pop_hits"], r["pop_total"], r["p_value"], r["p_adjust"],
                    r["fold_enrichment"], r["genes"],
                ]
                for r in combined
            ]
            _write_table_sheet(book, sheet_title, headers, rows, fmts, freeze_col=3)
    return path


def export_ppi_workbook(path: Path, ppi: dict[str, Any]) -> Path:
    """Export STRING PPI Hub nodes & interaction edges workbook (supports split Up/Down PPI)."""
    node_headers = ["Gene", "STRING ID", "Degree", "Direction", "log2FC", "FC", "P-value", "Protein accession", "Protein description"]
    edge_headers = ["Node A", "Node B", "Combined Score", "Experimental", "Database", "Textmining", "STRING ID A", "STRING ID B"]

    def _write_pair(book: xlsxwriter.Workbook, fmts: dict[str, Any], prefix: str, block: dict[str, Any]) -> None:
        node_rows = [
            [n["gene"], n["string_id"], n["degree"], n["direction"], n["log2_fc"], n["fc"], n["p_value"], n["accession"], n["description"]]
            for n in (block.get("nodes") or [])
        ]
        edge_rows = [
            [e["source"], e["target"], e["combined_score"], e["experimental_score"], e["database_score"], e["textmining_score"], e["string_id_a"], e["string_id_b"]]
            for e in (block.get("edges") or [])
        ]
        _write_table_sheet(book, f"{prefix}Hub节点", node_headers, node_rows, fmts, freeze_col=2)
        _write_table_sheet(book, f"{prefix}互作边", edge_headers, edge_rows, fmts, freeze_col=2)

    with xlsxwriter.Workbook(path, {"nan_inf_to_errors": False, "strings_to_formulas": False, "strings_to_urls": False}) as book:
        fmts = _make_formats(book)
        if "up" in ppi or "down" in ppi:
            _write_pair(book, fmts, "上调_", ppi.get("up") or {})
            _write_pair(book, fmts, "下调_", ppi.get("down") or {})
        else:
            _write_pair(book, fmts, "", ppi)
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
