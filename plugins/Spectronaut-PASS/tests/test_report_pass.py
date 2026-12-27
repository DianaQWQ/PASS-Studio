"""Offline regression tests for automatic input routing."""
import sys
import tempfile
import unittest
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root), str(root / 'runtime')]

import pyarrow as pa
import pyarrow.parquet as pq
from report_io import load_report_source
from spectronaut_io import dataset_summary_payload
from pipeline import _compute_identification_bar_series
from analysis_engine import AnalysisConfig, filter_and_prepare_table


class ReportPassTests(unittest.TestCase):
    def test_matrix_with_precursors_and_contaminant(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp) / "global" / "search"
            folder.mkdir(parents=True)
            names = ["C1", "C2", "P1", "P2"]
            cols = "\t".join("heart_" + s + "_human.d" for s in names)
            (folder / "report.pg_matrix.tsv").write_text(
                "Protein.Group\tProtein.Names\tGenes\tN.Sequences\t" + cols +
                "\nA\tA_HUMAN\tA\t1\t1\t\t4\t5\nB;cRAP-B\tB_HUMAN\tB\t2\t2\t2\t3\t4\n")
            (folder / "report.pr_matrix.tsv").write_text(
                "Stripped.Sequence\t"+cols+"\nAAA\t1\t\t3\t4\nAAA\t2\t3\t\t5\nBBB\t\t1\t3\t4\n")
            ds = load_report_source(temp)
            self.assertEqual(ds.source_kind, "diann_matrix")
            self.assertEqual(ds.sample_names, names)
            self.assertEqual(ds.suggested_groups, ["C","C","P","P"])
            self.assertEqual(ds.upstream_audit["peptides_quantified"], 2)
            self.assertEqual(ds.upstream_audit["contaminant_count"], 1)
            self.assertNotIn("MaxLFQ", ds.upstream_audit["lfq_method"])
            cfg = AnalysisConfig([("P","C")],dataset_summary_payload(ds)["samples"])
            table = filter_and_prepare_table(ds,cfg)
            self.assertEqual(table.matrix.shape, (1,4))
            _, peptides = _compute_identification_bar_series(ds,table,["C","P"])
            self.assertEqual(peptides[1], [2,1,2,2,2])
            with self.assertRaises(ValueError):
                load_report_source(folder/"report.pr_matrix.tsv")

    def test_long_format_dedup_and_filter(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/"report.parquet"
            data = {"Protein.Group":["A","A","B","C","A"],"Run":["C1"]*4+["P1"],
                    "PG.MaxLFQ":[5.,5.,20.,30.,7.],"Global.PG.Q.Value":[0.,0.,.02,0.,0.],
                    "Global.Q.Value":[0.,0.,0.,.03,0.],"PG.Q.Value":[.02,.02,.02,.01,.01]}
            pq.write_table(pa.table(data),path)
            ds = load_report_source(path)
            self.assertEqual(ds.matrix.tolist(), [[5.,7.]])
            self.assertEqual(ds.upstream_audit["engine"], "DIA-NN")
            data["PG.MaxLFQ"][1] = 6.
            pq.write_table(pa.table(data),path)
            with self.assertRaisesRegex(ValueError,"不同"):
                load_report_source(path)
            data["Channel"] = ["L","H","H","H","H"]
            pq.write_table(pa.table(data),path)
            with self.assertRaisesRegex(ValueError,"多通道"):
                load_report_source(path)
