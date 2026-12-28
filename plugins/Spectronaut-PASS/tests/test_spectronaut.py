"""Unit and integration tests for Spectronaut PASS v2.0."""

from __future__ import annotations

import base64
import io
import json
import math
import re
import sys
import tempfile
import unittest
import zipfile
import zlib
from pathlib import Path

import numpy as np

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
RUNTIME_DIR = PLUGIN_ROOT / "runtime"
if RUNTIME_DIR.is_dir() and str(RUNTIME_DIR) not in sys.path:
    sys.path.insert(0, str(RUNTIME_DIR))
if str(PLUGIN_ROOT) not in sys.path:
    sys.path.insert(0, str(PLUGIN_ROOT))

import pyarrow as pa  # noqa: E402
import pyarrow.parquet as pq  # noqa: E402

from analysis_engine import (  # noqa: E402
    AnalysisConfig,
    bh_fdr,
    filter_and_prepare_table,
    run_comparison,
    student_t_two_sided_p,
    ttest_log2,
)
from cytoscape_ppi import (  # noqa: E402
    build_cy_json,
    cytoscape_status,
    filter_main_component,
    make_uniform_incircle_style,
)
from pipeline import run_spectronaut_pipeline  # noqa: E402
from report_io import load_report_source  # noqa: E402


def _make_synthetic_bps_zip(dest: Path) -> Path:
    """Create a realistic Bruker ProteoScape STORED ZIP with nested reports ZIP."""
    n_prot = 80
    rng = np.random.default_rng(42)

    accs = [f"P{10000 + i}" for i in range(n_prot)]
    genes = [f"Gene{i}" for i in range(n_prot)]
    names = [f"GENE{i}_MOUSE" for i in range(n_prot)]
    descs = [f"Synthetic protein {i}" for i in range(n_prot)]

    # Inject 2 contaminants, 1 iRT, 1 decoy
    accs[0], genes[0], names[0] = "con_KRT1", "KRT1", "con_KRT1"
    accs[1], genes[1], names[1] = "con_INT-STD1", "ALB", "con_INT-STD1"
    accs[2], genes[2], names[2] = "Biognosys_iRT", "iRT-Kit_WR_fusion", "iRT-Kit_WR_fusion"
    accs[3], genes[3], names[3] = "REV__P99999", "RevProt", "REV__TEST"

    cols: dict[str, list] = {
        "protein_group_id": [str(i) for i in range(n_prot)],
        "protein_group_name": accs,
        "protein_accession": accs,
        "protein_name": names,
        "gene_id": genes,
        "protein_description": descs,
    }

    sample_cols = [
        "20260811_1ul_DIA_Ctrl_1_Slot1-1_1_101_pg_quantity",
        "20260811_1ul_DIA_Ctrl_2_Slot1-2_1_102_pg_quantity",
        "20260811_1ul_DIA_Ctrl_3_Slot1-3_1_103_pg_quantity",
        "20260811_1ul_DIA_Treat_1_Slot1-4_1_104_pg_quantity",
        "20260811_1ul_DIA_Treat_2_Slot1-5_1_105_pg_quantity",
        "20260811_1ul_DIA_Treat_3_Slot1-6_1_106_pg_quantity",
    ]
    base = rng.uniform(80.0, 600.0, size=n_prot)
    mat = np.zeros((n_prot, 6), dtype=float)
    for j in range(6):
        noise = rng.lognormal(0.0, 0.08, size=n_prot)
        mat[:, j] = base * noise

    # Rows 10..19 strongly Up (FC ~ 3.0)
    mat[10:20, 3:6] *= 3.0
    # Rows 20..29 strongly Down (FC ~ 0.3)
    mat[20:30, 3:6] *= 0.3
    # Row 30 Case-specific (Ctrl all NaN)
    mat[30, 0:3] = np.nan
    # Row 31 Control-specific (Treat all NaN)
    mat[31, 3:6] = np.nan
    # Row 32 only 1 valid in Ctrl -> Exclude_NotComparable
    mat[32, 0:2] = np.nan

    for j, cname in enumerate(sample_cols):
        cols[cname] = [None if math.isnan(v) else float(v) for v in mat[:, j]]

    pq_buf = io.BytesIO()
    pq.write_table(pa.table(cols), pq_buf)
    pq_bytes = pq_buf.getvalue()

    nested_buf = io.BytesIO()
    with zipfile.ZipFile(nested_buf, "w", compression=zipfile.ZIP_DEFLATED) as nzf:
        nzf.writestr(
            "demo_ExperimentSetupOverview_BGS Factory Settings.txt",
            "Spectronaut 20.4.260109.92449\n"
            "Protein LFQ Method:\tMaxLFQ\n"
            "Cross-Run Normalization:\tTrue\n"
            "Normalization Strategy:\tLocal Normalization\n"
            "Imputation Strategy:\tNone\n"
            "FASTA Files:\tfixed_fasta.fasta (21898 entries)\n",
        )
        nzf.writestr(
            "demo_AnalysisOverview.txt",
            "Protein Groups Quantified:\t80\n"
            "Peptides Quantified:\t1200\n"
            "Precursors Quantified:\t1500\n"
            "Data Completeness:\t95.0%\n",
        )
        nzf.writestr(
            "demo_ConditionSetup.tsv",
            "Run\tCondition\tReplicate\n"
            "20260811_1ul_DIA_Ctrl_1_Slot1-1_1_101\tNot Defined\t1\n",
        )
        nzf.writestr(
            "demo_AnalysisLog.txt",
            "2026-08-14 Performing Local Normalization...\n"
            "2026-08-14 Resetting existing imputation...\n",
        )
    nested_bytes = nested_buf.getvalue()

    with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_STORED) as zf:
        zf.writestr(
            "metadata.csv",
            "processing_run_uuid,name,caller_system_operation,workflow_template_uuid,workflow_template_name,workflow_user_counter\n"
            "11111111-2222-3333-4444-555555555555,demo_mouse_dia,com.bruker.lsms.mbr,f1a96b3f,dia-PASEF-LFQ Spectronaut® 20 Quant,1\n",
        )
        zf.writestr("summary-results.proteinpgquantity.parquet", pq_bytes)
        precursor = io.BytesIO()
        pq.write_table(pa.table({"stripped_sequence": ["PEPTIDE"],
                                **{col.replace("_pg_quantity", "_precursor_quantity"): [float(i + 1)]
                                   for i, col in enumerate(sample_cols)}}), precursor)
        zf.writestr("summary-results.peptideprecursorquantity.parquet", precursor.getvalue(),
                    compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("spectronaut-combine.spectronautreports.zip", nested_bytes)
    return dest


class SpectronautTests(unittest.TestCase):
    def test_exact_ttest_and_bh_fdr(self):
        # Known exact t-test values: t=0 -> p=1; df=4, t=2.7764451051977987 -> p=0.05
        self.assertAlmostEqual(student_t_two_sided_p(0.0, 10.0), 1.0, places=12)
        self.assertAlmostEqual(student_t_two_sided_p(2.7764451051977987, 4.0), 0.05, places=10)
        self.assertAlmostEqual(student_t_two_sided_p(-2.7764451051977987, 4.0), 0.05, places=10)
        self.assertAlmostEqual(student_t_two_sided_p(2.2281388519649385, 10.0), 0.05, places=10)

        rng = np.random.default_rng(123)
        try:
            from scipy import stats  # type: ignore
        except ImportError:
            stats = None

        for _ in range(30):
            n1 = int(rng.integers(2, 9))
            n2 = int(rng.integers(2, 9))
            a = rng.uniform(10.0, 1000.0, size=n1)
            b = rng.uniform(10.0, 1000.0, size=n2)
            for eq in (True, False):
                t_val, p_val, _df = ttest_log2(a, b, equal_var=eq)
                self.assertTrue(0.0 <= p_val <= 1.0)
                if stats is not None:
                    ref = stats.ttest_ind(np.log2(a), np.log2(b), equal_var=eq)
                    self.assertAlmostEqual(t_val, float(ref.statistic), places=11)
                    self.assertAlmostEqual(p_val, float(ref.pvalue), places=11)

        # BH FDR monotonicity & exactness
        pvals = np.array([0.001, 0.04, np.nan, 0.01, 0.5])
        adj = bh_fdr(pvals)
        self.assertTrue(np.isnan(adj[2]))
        self.assertAlmostEqual(float(adj[0]), 0.004, places=12)
        self.assertAlmostEqual(float(adj[3]), 0.02, places=12)
        self.assertAlmostEqual(float(adj[1]), 0.04 * 4 / 3, places=12)
        self.assertAlmostEqual(float(adj[4]), 0.5, places=12)

    def test_bps_zip_streaming_audit_and_pipeline_v12_integrity(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            zip_path = _make_synthetic_bps_zip(tmp_path / "artifact-export-demo.zip")

            ds = load_report_source(zip_path)
            self.assertEqual(ds.source_kind, "bps_zip")
            self.assertEqual(ds.upstream_audit["engine"], "Spectronaut")
            self.assertEqual(ds.project_name, "demo_mouse_dia")
            self.assertEqual(ds.species["latin"], "Mus musculus")
            self.assertEqual(ds.matrix.shape, (80, 6))
            self.assertEqual(ds.upstream_audit["contaminant_count"], 2)
            self.assertEqual(ds.upstream_audit["irt_count"], 1)
            self.assertEqual(ds.upstream_audit["decoy_count"], 1)
            self.assertEqual(ds.upstream_audit["lfq_method"], "MaxLFQ")
            self.assertTrue(ds.upstream_audit["cross_run_normalized"])

            # Verify ProMS PASS preprocessing & stats
            assignments = [
                {"column": c, "name": n, "group": "Ctrl" if "Ctrl" in n else "Treat", "included": True}
                for c, n in zip(ds.raw_sample_columns, ds.sample_names)
            ]
            cfg = AnalysisConfig(
                comparisons=[("Treat", "Ctrl")],
                sample_assignments=assignments,
                remove_contaminants=True,
                remove_irt=True,
                remove_decoys=True,
                enrichment_mode="none",
                enable_ppi=False,
                project_title="小鼠蛋白组合成验证项目",
            )
            table = filter_and_prepare_table(ds, cfg)
            self.assertEqual(table.matrix.shape, (76, 6))  # 80 - 2 contam - 1 iRT - 1 decoy
            self.assertEqual(len(table.removed_audit), 4)

            comp = run_comparison(table, "Treat", "Ctrl", cfg)
            self.assertEqual(int(np.sum(comp.up_mask)), 10)
            self.assertEqual(int(np.sum(comp.down_mask)), 10)
            self.assertEqual(int(np.sum(comp.case_specific_mask)), 1)
            self.assertEqual(int(np.sum(comp.control_specific_mask)), 1)

            # Verify row centering identity: FC == mean(case_centered_pos)/mean(ctrl_centered_pos)
            case_idx = [i for i, g in enumerate(comp.sample_groups) if g == "Treat"]
            ctrl_idx = [i for i, g in enumerate(comp.sample_groups) if g == "Ctrl"]
            for i in np.where(comp.keep_mask)[0]:
                c_pos = comp.centered_matrix[i, case_idx]
                t_pos = comp.centered_matrix[i, ctrl_idx]
                c_pos = c_pos[c_pos > 0]
                t_pos = t_pos[t_pos > 0]
                ratio = float(np.mean(c_pos) / np.mean(t_pos))
                self.assertAlmostEqual(float(comp.fc[i]), ratio, places=5)
                self.assertTrue(math.isfinite(float(comp.p_value[i])) and 0.0 <= float(comp.p_value[i]) <= 1.0)

            # Run full pipeline (offline mode) and verify Excel + Figures + V12 HTML ZIP offsets!
            out_dir = tmp_path / "out"
            out_dir.mkdir()
            res = run_spectronaut_pipeline(zip_path, out_dir, cfg, dataset=ds)
            self.assertEqual(len(res["deliverables"]), 1)
            deliv = res["deliverables"][0]
            report_path = Path(deliv["report_html"])
            self.assertTrue(report_path.is_file())
            self.assertTrue(Path(deliv["de_excel"]).is_file())
            from report_delivery import FOLDERS
            self.assertTrue(report_path.name.endswith("_Results.html"))
            self.assertEqual({p.name for p in report_path.parent.iterdir() if p.is_dir()},
                             {name for name, _ in FOLDERS})
            self.assertTrue((report_path.parent / "01_原始数据" / "report_proteins_matrix.tsv").is_file())
            peptide_rows = (report_path.parent / "01_原始数据" / "report_peptides_matrix.tsv").read_text(encoding="utf8").splitlines()
            self.assertEqual(peptide_rows[0].split("\t"),
                             ["stripped_sequence", *(c.replace("_pg_quantity", "_precursor_quantity")
                                                     for c in table.raw_columns)])
            self.assertEqual(peptide_rows[1].split("\t"), ["PEPTIDE", "1.0", "2.0", "3.0", "4.0", "5.0", "6.0"])

            self.assertTrue(Path(deliv["enrichment_excel"]).is_file())
            self.assertTrue(Path(deliv["ppi_excel"]).is_file())

            # Validate embedded ZIP & raw-deflate byte offsets inside V12 HTML!
            html = report_path.read_text(encoding="utf-8")
            m_pay = re.search(r'<script id="payload"[^>]*>([^<]+)</script>', html)
            m_dat = re.search(r'<script id="data" type="application/json">(.+?)</script>', html, re.S)
            self.assertIn('<meta name="report-template" content="spectronaut-pass-v12"/>', html)
            self.assertIsNotNone(m_pay, "Missing <script id='payload'> in V12 HTML")
            self.assertIsNotNone(m_dat, "Missing <script id='data'> in V12 HTML")

            zip_bytes = base64.b64decode(m_pay.group(1).strip())
            data_obj = json.loads(m_dat.group(1))
            meta = data_obj["meta"]
            self.assertGreater(len(meta), 5)

            with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
                self.assertIsNone(zf.testzip())
                self.assertNotIn('id="findfile"', html)
                self.assertNotIn('id="trace"', html)
                self.assertIn("附件中心", html)
                self.assertFalse(any(n.lower().endswith((".png", ".svg", ".d")) or ".d/" in n.lower() for n in zf.namelist()))
                self.assertTrue(all(n.endswith(".pdf") for n in zf.namelist()))
                self.assertIn('id="kegg"', html)
                self.assertEqual(len(list(report_path.parent.rglob("*.csv"))), 1)
                for n in zf.namelist():
                    self.assertEqual(zf.read(n), (report_path.parent / n).read_bytes())
                buttons = re.findall(r'class="getpdf" data-file="(\d+)"', html)
                self.assertEqual(len(buttons), html.count("<figure "))
                self.assertGreater(len(buttons), 3)
                for index in buttons:
                    self.assertTrue(zf.read(meta[int(index)][0]).startswith(b"%PDF"))
                for entry in meta:
                    fname, start, length = entry[0], int(entry[1]), int(entry[2])
                    raw_slice = zip_bytes[start : start + length]
                    decompressed = zlib.decompress(raw_slice, -15)
                    expected = zf.read(fname)
                    self.assertEqual(
                        decompressed,
                        expected,
                        f"Raw-deflate slice mismatch for {fname!r}",
                    )

    def test_multiple_comparisons_share_one_report_without_retired_figures(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = _make_synthetic_bps_zip(root / "artifact-export-demo.zip")
            ds = load_report_source(source)
            ds.run_identifications = [
                {"Run": column.removesuffix("_pg_quantity"), "Peptides": str(500 + index)}
                for index, column in enumerate(ds.raw_sample_columns)
            ]
            assignments = [
                {"column": col, "name": name, "group": ("A", "B", "C")[i // 2], "included": True}
                for i, (col, name) in enumerate(zip(ds.raw_sample_columns, ds.sample_names))
            ]
            cfg = AnalysisConfig(
                comparisons=[("B", "A"), ("C", "B")],
                sample_assignments=assignments, enrichment_mode="none", enable_ppi=False,
            )
            result = run_spectronaut_pipeline(source, root, cfg, dataset=ds)
            report = Path(result["report_html"])
            self.assertEqual(list(Path(result["run_dir"]).rglob("*.html")), [report])
            self.assertEqual([item["label"] for item in result["deliverables"]], ["B vs A", "C vs B"])
            self.assertEqual({item["report_html"] for item in result["deliverables"]}, {str(report)})
            self.assertEqual(len(list(report.parent.rglob("*.xlsx"))), 6)
            page = report.read_text(encoding="utf-8")
            self.assertIn('href="#comparison-1">B vs A', page)
            self.assertIn('href="#comparison-2">C vs B', page)
            payload = re.search(r'<script id="payload"[^>]*>([^<]+)</script>', page)
            with zipfile.ZipFile(io.BytesIO(base64.b64decode(payload.group(1)))) as archive:
                pn = [Path(entry).name for entry in archive.namelist() if entry.endswith(".pdf")]
                self.assertEqual(sum(name.startswith(("01_", "02_", "05_")) for name in pn), 3)
                self.assertEqual(len(pn), page.count('<figure '))
                self.assertEqual(len(pn), len(set(pn)))
                for suffix in ("_B_vs_A.pdf", "_C_vs_B.pdf"):
                    self.assertEqual(sum(name.startswith(("03_", "04_")) and name.endswith(suffix) for name in pn), 2)
                self.assertFalse(any(name.endswith((".png", ".svg")) for name in archive.namelist()))
                blocked = r"RSD|^00[ab]_|绘图数据|过滤审计|^run_summary|^upstream_audit|\.cys$"
                self.assertFalse(any(re.search(blocked, f.name) for f in Path(result["run_dir"]).rglob("*")))

    @unittest.skipUnless((PLUGIN_ROOT / "cytoscape").is_dir(), "Portable Cytoscape is tested in the Windows package")
    def test_cytoscape_bundled_install(self):
        status = cytoscape_status()
        self.assertTrue(status["available"])
        self.assertTrue(status["bundled"])
        self.assertTrue(status["has_jre"])

    def test_cytoscape_ppi_helpers(self):
        ppi = {
            "status": "complete",
            "score_threshold": 0.70,
            "nodes": [
                {"gene": "HubA", "degree": 2, "direction": "Up", "log2_fc": 1.2},
                {"gene": "NodeB", "degree": 1, "direction": "Up", "log2_fc": 0.9},
                {"gene": "NodeC", "degree": 1, "direction": "Up", "log2_fc": 0.8},
                {"gene": "IsoX", "degree": 1, "direction": "Up", "log2_fc": 0.7},
                {"gene": "IsoY", "degree": 1, "direction": "Up", "log2_fc": 0.7},
            ],
            "edges": [
                {"source": "HubA", "target": "NodeB", "combined_score": 0.85},
                {"source": "HubA", "target": "NodeC", "combined_score": 0.72},
                {"source": "IsoX", "target": "IsoY", "combined_score": 0.90},
            ],
        }
        main_only = filter_main_component(ppi)
        self.assertEqual(len(main_only["nodes"]), 3)
        self.assertEqual(len(main_only["edges"]), 2)
        self.assertEqual(main_only["dropped_node_count"], 2)
        self.assertEqual(main_only["total_component_count"], 2)

        cy_json = build_cy_json(main_only, "TestNet")
        self.assertEqual(len(cy_json["elements"]["nodes"]), 3)
        self.assertEqual(len(cy_json["elements"]["edges"]), 2)
        self.assertIn("label_font_size", cy_json["elements"]["nodes"][0]["data"])

        # Style mapping with varying degrees
        style = make_uniform_incircle_style("TestStyle", "up", 1.0, 2.0, 2, score_floor=0.70)
        vps = {m["visualProperty"] for m in style["mappings"]}
        self.assertIn("NODE_LABEL", vps)
        self.assertIn("NODE_FILL_COLOR", vps)
        self.assertIn("EDGE_WIDTH", vps)
        defaults = {d["visualProperty"]: d["value"] for d in style["defaults"]}
        self.assertEqual(defaults["NODE_LABEL_POSITION"], "C,C,c,0.00,0.00")

        # Edge case: uniform degree (e.g. 2-node pair) must NOT emit degenerate continuous mapping
        style_flat = make_uniform_incircle_style("FlatStyle", "down", 1.0, 1.0, 1, score_floor=0.40)
        flat_vps = {m["visualProperty"] for m in style_flat["mappings"]}
        self.assertNotIn("NODE_FILL_COLOR", flat_vps)


if __name__ == "__main__":
    unittest.main()
