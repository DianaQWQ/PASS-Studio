"""End-to-end Report PASS analysis orchestrator."""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from uuid import uuid4
from typing import Any, Callable

import numpy as np

from analysis_engine import (
    AnalysisConfig,
    filter_and_prepare_table,
    run_comparison,
)
from cytoscape_ppi import CytoscapeSession
from enrichment_ppi import query_string_ppi, run_enrichment_for_direction
from excel_export import (
    export_centered_workbook,
    export_de_workbook,
    export_enrichment_workbook,
    export_multi_comparison_summary,
    export_ppi_workbook,
)
from figures import (
    draw_all_comparable_heatmap,
    draw_enrichment_bubble,
    draw_group_identification_bar,
    draw_intensity_boxplot,
    draw_pca_plot,
    draw_pearson_heatmap,
    draw_ppi_network,
    draw_volcano_plot,
)
from report_v12 import ReportComparison, generate_v12_report
from report_dataset import ReportDataset
from report_io import load_report_source


class CancelledError(Exception):
    """Raised when the user cancels the active analysis job."""


def _safe_name(text: str, max_len: int = 36) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|]+', "_", text).strip(" ._") or "comparison"
    return cleaned[:max_len].rstrip(" ._") or "comparison"


def _compute_identification_bar_series(
    ds: ReportDataset,
    table: Any,
    groups_order: list[str],
) -> tuple[tuple[list[str], list[int], list[str]], tuple[list[str], list[int], list[str]]]:
    """Build (labels, values, bar_groups) for Protein Groups and Peptides bar charts.

    Bar 0 is always ``Total``, followed by EVERY individual sample ordered by group
    so each sample bar is colored by its experimental group and displays its exact value.
    """
    grp_col_indices = {
        g: [j for j, sg in enumerate(table.sample_groups) if sg == g]
        for g in groups_order
    }
    ordered_cols = [j for g in groups_order for j in grp_col_indices[g]]

    # 1. Protein groups: Total unique detected across all ordered samples + each sample's detected count
    prot_labels: list[str] = []
    prot_values: list[int] = []
    prot_groups: list[str] = []
    if ordered_cols:
        sub_all = table.matrix[:, ordered_cols]
        total_prot = int((np.isfinite(sub_all) & (sub_all > 0)).any(axis=1).sum())
        prot_labels.append("Total")
        prot_values.append(total_prot)
        prot_groups.append("Total")
        for g in groups_order:
            for j in grp_col_indices[g]:
                col = table.matrix[:, j]
                det = int((np.isfinite(col) & (col > 0)).sum())
                prot_labels.append(table.sample_names[j])
                prot_values.append(det)
                prot_groups.append(g)

    # 2. Peptides: Total quantified from overview + each sample's exact count from RunIdentifications.tsv
    run_pep_map: dict[str, int] = {}
    for row in (ds.run_identifications or []):
        fn = (row.get("FileName") or row.get("Run") or "").strip()
        raw_p = (row.get("Peptides") or "").strip().replace(",", "")
        if fn and raw_p:
            try:
                val = int(float(raw_p))
            except ValueError:
                continue
            key = re.sub(r"\.(d|raw|mzml|wiff)$", "", fn, flags=re.I).lower()
            run_pep_map[key] = val

    pep_labels: list[str] = []
    pep_values: list[int] = []
    pep_groups: list[str] = []
    pep_total = ds.upstream_audit.get("peptides_quantified")
    if run_pep_map:
        sample_peps: list[tuple[str, int, str]] = []
        for g in groups_order:
            for j in grp_col_indices[g]:
                rc = re.sub(r"_pg_quantity$", "", table.raw_columns[j], flags=re.I).lower()
                if ds.source_kind.startswith("diann_"):
                    rc = re.sub(r"\.(d|raw|mzml|wiff)$", "", re.split(r"[/\\]", rc)[-1])
                if rc in run_pep_map:
                    sample_peps.append((table.sample_names[j], run_pep_map[rc], g))
        if sample_peps:
            pep_labels, pep_values, pep_groups = (list(values) for values in zip(*sample_peps))
    if pep_total and int(pep_total) > 0:
        pep_labels.insert(0, "Total")
        pep_values.insert(0, int(pep_total))
        pep_groups.insert(0, "Total")

    return (prot_labels, prot_values, prot_groups), (pep_labels, pep_values, pep_groups)


def run_report_pipeline(
    source_path: str | Path,
    output_root: str | Path,
    cfg: AnalysisConfig,
    *,
    dataset: ReportDataset | None = None,
    progress: Callable[[str, int, str], None] = lambda *_: None,
    cancelled: Callable[[], bool] = lambda: False,
) -> dict[str, Any]:
    """Execute full Spectronaut analysis pipeline and return structured deliverable paths."""

    def check_cancel() -> None:
        if cancelled():
            raise CancelledError("用户取消了分析任务。")

    out_base = Path(output_root).expanduser().resolve()
    if not out_base.is_dir():
        raise ValueError(f"输出目录不存在：{out_base}")
    if not cfg.comparisons:
        raise ValueError("请至少添加一个实验组 vs 对照组比较对。")

    check_cancel()
    if dataset is None:
        progress("loading", 5, "正在识别 DIA-NN / Spectronaut 数据源…")
        ds = load_report_source(source_path, progress=lambda _s, msg: progress("loading", 8, msg))
    else:
        ds = dataset

    check_cancel()
    progress("filtering", 12, "正在执行污染物/iRT 过滤与矩阵准备…")
    table = filter_and_prepare_table(ds, cfg)

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    run_dir = out_base / f"{_safe_name(ds.project_name, 28)}_Report_{stamp}"
    try:
        run_dir.mkdir()
    except FileExistsError:
        run_dir = out_base / f"{run_dir.name}_{uuid4().hex[:8]}"
        run_dir.mkdir()

    # Write manifest / upstream audit JSON
    (run_dir / "upstream_audit.json").write_text(
        json.dumps(ds.upstream_audit, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    check_cancel()
    progress("global_qc", 16, "正在生成全样本检出柱状图和信号强度箱线图…")
    g_dir = run_dir / "00_全样本质控"
    unique_groups = list(dict.fromkeys(table.sample_groups))
    protein, peptide = _compute_identification_bar_series(ds, table, unique_groups)
    batch_figures = {
        "id_protein": draw_group_identification_bar(
            protein[0], protein[1], "Identified Protein Groups", g_dir,
            stem="全样本_蛋白组检出数量", groups=protein[2],
        ),
        "intensity": draw_intensity_boxplot(
            table.matrix, table.primary_accessions, table.primary_genes,
            table.sample_names, table.sample_groups, g_dir, stem="全样本_信号强度箱线图",
        ),
    }
    if peptide[0]:
        batch_figures["id_peptide"] = draw_group_identification_bar(
            peptide[0], peptide[1], "Identified Peptides", g_dir,
            stem="全样本_肽段检出数量", groups=peptide[2],
        )

    report_comparisons: list[ReportComparison] = []
    deliverables: list[dict[str, Any]] = []
    n_comp = len(cfg.comparisons)
    cy_session: CytoscapeSession | None = None

    try:
        for idx, (case_g, ctrl_g) in enumerate(cfg.comparisons):
            check_cancel()
            base_pct = 18 + int(76 * idx / n_comp)
            span_pct = max(10, int(76 / n_comp))
            comp_label = f"{case_g} vs {ctrl_g}"
            comp_dir = run_dir if n_comp == 1 else (run_dir / _safe_name(f"{idx + 1:02d}_{case_g}_vs_{ctrl_g}", 32))
            fig_dir = comp_dir / "figures"
            tab_dir = comp_dir / "tables"
            fig_dir.mkdir(parents=True, exist_ok=True)
            tab_dir.mkdir(parents=True, exist_ok=True)

            progress("stats", base_pct, f"[{comp_label}] 正在执行 ProMS PASS 差异统计与质控计算…")
            comp = run_comparison(table, case_g, ctrl_g, cfg)

            # Collect foreground genes (conventional DE + group-specific, matching ProMS PASS)
            up_idx = np.flatnonzero(comp.up_mask | comp.case_specific_mask)
            dn_idx = np.flatnonzero(comp.down_mask | comp.control_specific_mask)
            bg_idx = np.flatnonzero(comp.keep_mask | comp.case_specific_mask | comp.control_specific_mask)

            up_genes = [table.primary_genes[i] for i in up_idx]
            up_accs = [table.primary_accessions[i] for i in up_idx]
            dn_genes = [table.primary_genes[i] for i in dn_idx]
            dn_accs = [table.primary_accessions[i] for i in dn_idx]
            bg_genes = [table.primary_genes[i] for i in bg_idx]
            bg_accs = [table.primary_accessions[i] for i in bg_idx]

            # Enrichment (Up & Down)
            check_cancel()
            progress("enrichment", base_pct + int(span_pct * 0.25), f"[{comp_label}] 正在执行 GO / KEGG 功能富集（{cfg.enrichment_mode}）…")
            species_latin = cfg.species_latin or ds.species.get("latin", "Mus musculus")
            species_taxid = int(cfg.species_taxid or ds.species.get("taxid", 10090))

            enr_up = run_enrichment_for_direction(
                "up", up_genes, up_accs, bg_genes, bg_accs,
                mode=cfg.enrichment_mode, species_latin=species_latin, species_taxid=species_taxid,
                david_email=cfg.david_email, local_path=cfg.local_enrichment_path,
                fdr_cutoff=cfg.enrichment_fdr, top_n=cfg.enrichment_top_n,
                connection_mode=cfg.connection_mode,
            )
            check_cancel()
            enr_dn = run_enrichment_for_direction(
                "down", dn_genes, dn_accs, bg_genes, bg_accs,
                mode=cfg.enrichment_mode, species_latin=species_latin, species_taxid=species_taxid,
                david_email=cfg.david_email, local_path=cfg.local_enrichment_path,
                fdr_cutoff=cfg.enrichment_fdr, top_n=cfg.enrichment_top_n,
                connection_mode=cfg.connection_mode,
            )
            comp.enrichment = {"up": enr_up, "down": enr_dn}

            # PPI Networks (split into dedicated Up PPI & Down PPI)
            check_cancel()
            if cfg.enable_ppi:
                progress("ppi", base_pct + int(span_pct * 0.42), f"[{comp_label}] 正在分别构建上调与下调 STRING 蛋白互作网络（PPI）…")

                def _collect_genes(mask_primary: np.ndarray, specific: np.ndarray) -> dict[str, dict[str, Any]]:
                    idxs = np.flatnonzero(mask_primary | specific)
                    out_map: dict[str, dict[str, Any]] = {}
                    for i in idxs:
                        g = table.primary_genes[i]
                        if not g:
                            continue
                        lfc = float(comp.log2_fc[i]) if np.isfinite(comp.log2_fc[i]) else 0.0
                        direction = "Up" if (comp.up_mask[i] or comp.case_specific_mask[i]) else "Down"
                        if g not in out_map or abs(lfc) > abs(out_map[g]["log2_fc"]):
                            out_map[g] = {
                                "direction": direction,
                                "specific": bool(specific[i]),
                                "log2_fc": lfc,
                                "fc": float(comp.fc[i]) if np.isfinite(comp.fc[i]) else 1.0,
                                "p_value": float(comp.p_value[i]) if np.isfinite(comp.p_value[i]) else 1.0,
                                "accession": table.primary_accessions[i],
                                "description": table.descriptions[i],
                            }
                    return out_map

                up_gene_dirs = _collect_genes(comp.up_mask, comp.case_specific_mask)
                dn_gene_dirs = _collect_genes(comp.down_mask, comp.control_specific_mask)
                ppi_up = query_string_ppi(
                    up_gene_dirs,
                    species_taxid=species_taxid,
                    score_threshold=cfg.ppi_score_threshold,
                    max_genes=cfg.ppi_max_genes,
                    connection_mode=cfg.connection_mode,
                )
                check_cancel()
                ppi_dn = query_string_ppi(
                    dn_gene_dirs,
                    species_taxid=species_taxid,
                    score_threshold=cfg.ppi_score_threshold,
                    max_genes=cfg.ppi_max_genes,
                    connection_mode=cfg.connection_mode,
                )
                # Record the same ordered symbols as the network request, without user credentials.
                from enrichment_ppi import _clean_genes
                for block, candidates in ((ppi_up, up_gene_dirs), (ppi_dn, dn_gene_dirs)):
                    for node in block.get("nodes", []):
                        if candidates.get(node["gene"], {}).get("specific"):
                            node.update(fc="", log2_fc="", p_value="", direction="组特异")
                    if block.get("submitted"):
                        ranked = sorted(candidates, key=lambda g: abs(candidates[g]["log2_fc"]), reverse=True)
                        block["submitted_genes"] = _clean_genes(ranked[:cfg.ppi_max_genes], limit=cfg.ppi_max_genes)
                any_ok = ppi_up.get("status") == "complete" or ppi_dn.get("status") == "complete"
                comp.ppi = {
                    "status": "complete" if any_ok else (ppi_up.get("status") or ppi_dn.get("status") or "empty"),
                    "up": ppi_up,
                    "down": ppi_dn,
                }
            else:
                skipped_box = {"status": "skipped", "message": "已关闭在线 STRING PPI 网络查询。", "nodes": [], "edges": []}
                comp.ppi = {"status": "skipped", "up": dict(skipped_box), "down": dict(skipped_box)}

            # Figures
            check_cancel()
            progress("figures", base_pct + int(span_pct * 0.56), f"[{comp_label}] 正在绘制 PCC、PCA、火山图和差异热图…")
            fig_paths = {
                "pcc": draw_pearson_heatmap(comp.pearson, fig_dir),
                "pca": draw_pca_plot(comp.pca, fig_dir),
                "volcano": draw_volcano_plot(table, comp, cfg, fig_dir),
                "all_heatmap": draw_all_comparable_heatmap(table, comp, fig_dir),
            }

            check_cancel()
            progress("figures", base_pct + int(span_pct * 0.72), f"[{comp_label}] 正在绘制 GO / KEGG 富集气泡图与上下调 PPI 网络图…")
            fig_paths["up_go"] = draw_enrichment_bubble(
                enr_up["go_selected"], enr_up["go_all"], "go", "GO Enrichment", fig_dir, "10_上调_GO富集气泡图"
            )
            fig_paths["down_go"] = draw_enrichment_bubble(
                enr_dn["go_selected"], enr_dn["go_all"], "go", "GO Enrichment", fig_dir, "11_下调_GO富集气泡图"
            )
            fig_paths["up_kegg"] = draw_enrichment_bubble(
                enr_up["kegg_selected"], enr_up["kegg_all"], "kegg", "KEGG Enrichment", fig_dir, "12_上调_KEGG富集气泡图"
            )
            fig_paths["down_kegg"] = draw_enrichment_bubble(
                enr_dn["kegg_selected"], enr_dn["kegg_all"], "kegg", "KEGG Enrichment", fig_dir, "13_下调_KEGG富集气泡图"
            )
            has_ppi_work = (
                (comp.ppi.get("up", {}).get("status") == "complete" and comp.ppi.get("up", {}).get("edges"))
                or (comp.ppi.get("down", {}).get("status") == "complete" and comp.ppi.get("down", {}).get("edges"))
            )
            rendered_with_cy = False
            if cfg.use_cytoscape and has_ppi_work:
                try:
                    if cy_session is None:
                        cy_session = CytoscapeSession(
                            cancelled=cancelled,
                            log=lambda m: progress("ppi_render", base_pct + int(span_pct * 0.74), f"[{comp_label}] {m}"),
                        )
                    cy_session.ensure_ready()
                    cy_session.reset_session()
                    coll_name = _safe_name(f"{case_g}_vs_{ctrl_g}", 28)
                    fig_paths["ppi_up"] = cy_session.render_network(
                        comp.ppi["up"], fig_dir, stem="14_上调蛋白互作网络_PPI",
                        direction_mode="up", collection_name=coll_name,
                    )
                    fig_paths["ppi_down"] = cy_session.render_network(
                        comp.ppi["down"], fig_dir, stem="15_下调蛋白互作网络_PPI",
                        direction_mode="down", collection_name=coll_name,
                    )
                    cys_file = cy_session.save_session(fig_dir / f"PPI_Cytoscape_{coll_name}.cys")
                    if cys_file is not None:
                        if "png" in fig_paths["ppi_up"]:
                            fig_paths["ppi_up"]["cys"] = cys_file
                        elif "png" in fig_paths["ppi_down"]:
                            fig_paths["ppi_down"]["cys"] = cys_file
                    rendered_with_cy = True
                except Exception as exc:
                    progress("ppi_render", base_pct + int(span_pct * 0.76), f"[{comp_label}] Cytoscape 绘图异常，回退 Matplotlib：{exc}")
                    if cy_session is not None:
                        cy_session.close()
                        cy_session = None
            if not rendered_with_cy:
                fig_paths["ppi_up"] = draw_ppi_network(
                    comp.ppi["up"], fig_dir, stem="14_上调蛋白互作网络_PPI", direction_mode="up"
                )
                fig_paths["ppi_down"] = draw_ppi_network(
                    comp.ppi["down"], fig_dir, stem="15_下调蛋白互作网络_PPI", direction_mode="down"
                )

            # Excel Data Tables
            check_cancel()
            progress("tables", base_pct + int(span_pct * 0.84), f"[{comp_label}] 正在导出 ProMS PASS 规范 Excel 数据表…")
            excel_paths: dict[str, Path] = {}
            excel_paths["centered"] = export_centered_workbook(
                tab_dir / f"蛋白定量与标准化表_{_safe_name(case_g)}_vs_{_safe_name(ctrl_g)}.xlsx",
                ds, table, comp,
            )
            excel_paths["de"] = export_de_workbook(
                tab_dir / f"差异分析明细_{_safe_name(case_g)}_vs_{_safe_name(ctrl_g)}.xlsx",
                table, comp, cfg,
            )
            if enr_up["go_all"] or enr_up["kegg_all"] or enr_dn["go_all"] or enr_dn["kegg_all"]:
                excel_paths["enrichment"] = export_enrichment_workbook(
                    tab_dir / f"GO与KEGG富集汇总_{_safe_name(case_g)}_vs_{_safe_name(ctrl_g)}.xlsx",
                    comp.enrichment,
                )
            if comp.ppi.get("status") == "complete":
                excel_paths["ppi"] = export_ppi_workbook(
                    tab_dir / f"PPI互作网络明细_{_safe_name(case_g)}_vs_{_safe_name(ctrl_g)}.xlsx",
                    comp.ppi,
                )

            report_comparisons.append(ReportComparison(comp, fig_paths, excel_paths))

            deliverables.append({
                "label": comp_label,
                "dir": str(comp_dir),
                "de_excel": str(excel_paths["de"]),
                "centered_excel": str(excel_paths["centered"]),
                "enrichment_excel": str(excel_paths.get("enrichment", "")),
                "ppi_excel": str(excel_paths.get("ppi", "")),
                "summary": comp.summary,
                "enrichment_status": {"up": enr_up["status"], "down": enr_dn["status"]},
                "ppi_status": comp.ppi.get("status", "skipped"),
            })

    finally:
        if cy_session is not None:
            cy_session.close()

    multi_excel = ""
    if len(report_comparisons) > 1:
        progress("tables", 96, "正在汇总多组比较总表…")
        m_path = export_multi_comparison_summary(
            run_dir / "多组比较总汇总.xlsx", table, [item.comparison for item in report_comparisons]
        )
        multi_excel = str(m_path)

    check_cancel()
    progress("report", 98, "正在生成 V12 整合离线报告…")
    report_html = generate_v12_report(
        run_dir / f"{_safe_name(ds.project_name)}_分析报告_V12.html",
        ds, table, cfg, batch_figures, report_comparisons, Path(multi_excel) if multi_excel else None,
    )
    for item in deliverables:
        item["report_html"] = str(report_html)

    result_manifest = {
        "report_html": str(report_html),
        "run_dir": str(run_dir),
        "project_name": ds.project_name,
        "source_path": ds.source_path,
        "generated_at": datetime.now().isoformat(),
        "multi_summary_excel": multi_excel,
        "deliverables": deliverables,
    }
    (run_dir / "run_summary.json").write_text(
        json.dumps(result_manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    progress("done", 100, "分析完成，已生成 1 份 V12 整合报告及配套数据表。")
    return result_manifest


# Existing launchers and automation may still import this name.
run_spectronaut_pipeline = run_report_pipeline
