"""Compare local GO and KEGG rendering with and without source metadata."""
import csv
import json
import tempfile
import unittest
from pathlib import Path

from openpyxl import Workbook
from PIL import Image

from app.graphs import GraphSource, run_graph
from app.results_library import ResultsLibrary


HEAD = ("Category", "Term", "Count", "P-Value", "Benjamini", "Fold Enrichment")
GO = ("GOTERM_BP_DIRECT", "GO:0000001~alpha", 3, .01, .95, 2)
KEGG = ("KEGG_PATHWAY", "dre00010:delta", 8, .01, .9, 6)
CHART_METADATA = ("species", "id_type", "background", "dataset")


class EnrichmentSourceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.path = self.folder / "paired.xlsx"
        book = Workbook()
        book.active.title = "Up"
        book.create_sheet("Down")
        for sheet in book:
            sheet.append(HEAD)
            sheet.append(GO)
            sheet.append(KEGG)
        book.save(self.path)
        book.close()

    def test_both_renderers_keep_plot_values_and_images_with_unknown_metadata(self):
        library = ResultsLibrary(self.folder / "results")
        for key, term in (("go_bubble", "GO:0000001"), ("kegg_bubble", "dre00010")):
            settings = dict(selection_mode="指定通路 ID", term_ids=term, direction="Down",
                            benjamini_threshold=".05", top_n="1", dpi="72")
            source = GraphSource(enrichment_path=str(self.path))
            with library.execution_scope(project="验收", dataset="其他", title=key, folder_name="同名") as first:
                custom = run_graph(key, source, settings)
            with library.execution_scope(project="验收", dataset="其他", title=key) as auto:
                original = run_graph(key, source, {**settings, "species": "Danio rerio", "dataset": "蛋白组",
                    "id_type": "REFSEQ_PROTEIN", "background": "DAVID 默认背景"})
            self.assertIn(key, auto.folder.name)
            self.assertEqual(first.folder.name, "同名" if key == "go_bubble" else "同名_2")
            self.assertEqual(json.loads((first.folder / "task.json").read_text("utf-8"))["title"], key)
            self.assertTrue((first.folder / "完整结果").is_dir())
            self.assertTrue((first.folder / "图表").is_dir())
            for result in (custom, original):
                with result.files["绘图条目 CSV"].open(encoding="utf-8-sig", newline="") as stream:
                    row, = csv.DictReader(stream)
                if result is custom:
                    self.assertTrue(all(row[field] == "" for field in CHART_METADATA))
                    custom_row = row
                else:
                    self.assertEqual(custom_row, {**row, **dict.fromkeys(CHART_METADATA, "")})
            with Image.open(custom.files["图形 PNG"]) as before, Image.open(original.files["图形 PNG"]) as after:
                self.assertEqual(before.size, after.size)
                self.assertEqual(before.tobytes(), after.tobytes())

    def test_requested_folder_uses_existing_windows_component_rules(self):
        library = ResultsLibrary(self.folder / "results")
        with library.execution_scope(project="验收", dataset="其他", title="GO 图", folder_name=r"..\CON") as task:
            self.assertEqual(task.folder.parent, library.project_folder("验收") / "其他")
            self.assertNotIn("\\", task.folder.name)
            self.assertNotIn("/", task.folder.name)
