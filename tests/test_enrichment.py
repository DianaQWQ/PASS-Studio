"""DAVID import regression tests for source preservation and explicit selection."""

from __future__ import annotations

import csv
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from app import enrichment
from app.proteomics import PipelineError


HEADERS = [
    "Category", "Term", "Count", "List Total", "Pop Hits", "Pop Total",
    "P-Value", "Benjamini", "Fold Enrichment", "Bonferroni", "FDR",
    "Fisher Exact", "Full Term", "User Ids",
]


class EnrichmentTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="proms-david-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def _chart(self, name: str, rows: list[list[str]]) -> Path:
        path = self.root / name
        with path.open("x", encoding="utf-8-sig", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(HEADERS)
            writer.writerows(rows)
        return path

    def test_go_import_keeps_all_rows_and_explicit_ids_choose_only_requested(self) -> None:
        source = self._chart("BP.csv", [
            ["GOTERM_BP_DIRECT", "first", "4", "10", "6", "100", ".001", ".01", "3", "", "", "", "GO:0000001~first", "A,B"],
            ["GOTERM_BP_DIRECT", "second", "3", "10", "5", "100", ".03", ".12", "2", "", "", "", "GO:0000002~second", "C,D"],
        ])
        original = source.read_bytes()
        with patch.object(enrichment, "RUNS_DIR", self.root / "runs"):
            result = enrichment.run_enrichment_graph("go", source, {
                "species": "Danio rerio", "dataset": "蛋白组", "direction": "Up",
                "background": "DAVID 默认背景", "selection_mode": "指定通路 ID",
                "term_ids": "GO:0000002", "top_n": "10",
                "benjamini_threshold": ".05",
            })
        self.assertEqual(source.read_bytes(), original)
        self.assertEqual(result.metrics["total_terms"], "2")
        self.assertEqual(result.metrics["selected_terms"], "1")
        with result.files["绘图条目 CSV"].open(encoding="utf-8-sig", newline="") as handle:
            selected = list(csv.DictReader(handle))
        self.assertEqual(selected[0]["term_id"], "GO:0000002")
        self.assertTrue(all(path.is_file() for path in result.files.values()))
        self.assertEqual(result.metrics["plot_engine"], "R/ggplot2")
        self.assertTrue(result.metrics["r_version"])
        self.assertTrue(result.metrics["ggplot2_version"])

    def test_kegg_threshold_does_not_include_nonsignificant_term(self) -> None:
        source = self._chart("KEGG.csv", [
            ["KEGG_PATHWAY", "Mismatch repair", "4", "10", "6", "100", ".001", ".01", "4", "", "", "", "dre03430:Mismatch repair", "A,B"],
            ["KEGG_PATHWAY", "Cell cycle", "3", "10", "5", "100", ".03", ".12", "2", "", "", "", "dre04110:Cell cycle", "C,D"],
        ])
        records, _ = enrichment.read_david(
            source, "kegg", dataset="蛋白组", direction="Up",
            species="Danio rerio", background="DAVID 默认背景",
        )
        selected = enrichment._select(records, {
            "selection_mode": "Benjamini 阈值", "benjamini_threshold": ".05",
            "top_n": "10",
        })
        self.assertEqual([row["term_id"] for row in selected], ["dre03430"])
        self.assertEqual([row["selected"] for row in records], ["true", "false"])

    def test_r_kegg_exports_preserve_zero_values_and_repeated_labels(self) -> None:
        source = self._chart("chart.csv", [
            ["KEGG_PATHWAY", "Repeated label", "0", "10", "6", "100", "0", "0", "0", "", "", "", "schu03430:Repeated label", ""],
            ["KEGG_PATHWAY", "Repeated label", "3", "10", "5", "100", ".03", ".12", "2", "", "", "", "schu04110:Repeated label", "A,B"],
        ])
        original = source.read_bytes()
        with patch.object(enrichment, "RUNS_DIR", self.root / "runs"):
            result = enrichment.run_enrichment_graph("kegg", source, {
                "species": "Siniperca chuatsi", "selection_mode": "每类前 N",
                "font_size": "16", "width_in": "6", "height_in": "4", "dpi": "72",
            })
        self.assertEqual(source.read_bytes(), original)
        self.assertEqual(result.metrics["plot_engine"], "R/ggplot2")
        self.assertEqual(result.metrics["selected_terms"], "2")
        self.assertEqual(result.metrics["font_size"], "16")
        with result.files["绘图条目 CSV"].open(encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(rows[0]["benjamini"], "0.0")
        self.assertEqual(rows[0]["count"], "0")
        self.assertEqual(len({row["term_id"] for row in rows}), 2)
        self.assertTrue(all(path.is_file() and path.stat().st_size for path in result.files.values()))

    def test_r_failure_and_cancellation_cannot_mark_run_complete(self) -> None:
        source = self._chart("chart.csv", [
            ["GOTERM_BP_DIRECT", "first", "4", "10", "6", "100", ".001", ".01", "3", "", "", "", "GO:0000001~first", "A,B"],
        ])
        original = source.read_bytes()
        for cancel in (False, True):
            with self.subTest(cancel=cancel):
                event = threading.Event()
                runs = self.root / ("cancelled" if cancel else "failed")

                def fail(*_args):
                    if cancel:
                        event.set()
                    raise PipelineError("renderer stopped", "R diagnostic")

                with patch.object(enrichment, "RUNS_DIR", runs), patch.object(
                    enrichment, "render_enrichment_r", side_effect=fail,
                ):
                    with self.assertRaises(PipelineError):
                        enrichment.run_enrichment_graph("go", source, {
                            "species": "Siniperca chuatsi",
                        }, cancel_event=event)
                manifest = next(runs.glob("*/run_info.tsv"))
                with manifest.open(encoding="utf-8-sig", newline="") as handle:
                    values = dict(csv.reader(handle, delimiter="\t"))
                self.assertEqual(values["status"], "cancelled" if cancel else "failed")
                self.assertIn("R diagnostic", (manifest.parent / "graph.log").read_text(encoding="utf-8"))
        self.assertEqual(source.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
