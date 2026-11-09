"""Exercise the source switch and compare actual local GO and KEGG runs."""
import csv
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from openpyxl import Workbook
from PIL import Image

from app.graph_ui import CHART_METADATA, CUSTOM_CHART, RESULT_CHART
from app.graphs import GraphSource, run_graph
from app.main import ProMSApp
from app.proteomics import RunResult
from app.results_library import ResultsLibrary
from test_enrichment_picker import HEAD, GO, KEGG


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

    def test_modes_keep_separate_inputs_metadata_and_direction_through_project_reload(self):
        app = ProMSApp()
        self.addCleanup(app.destroy)
        app.withdraw()
        app.project_name_var.set("验收")
        app.results_library = ResultsLibrary(self.folder / "results")
        app._show_page("gallery")
        graph = app.graph_panel
        graph.select_module("go_bubble", source_values={"enrichment_path": str(self.path)},
                            parameter_values={"direction": "Down", "term_ids": "GO:0000001"})
        panel = graph.legacy
        self.assertEqual(panel.enrichment_mode.get(), CUSTOM_CHART)
        self.assertTrue(panel.enrichment_direction_row.winfo_manager())
        panel.enrichment_output_name.set("通路图")
        external = self.folder / "internal.xlsx"
        external.write_bytes(self.path.read_bytes())
        metrics = dict(status="complete", stage="david-enrichment", dataset="acetyl", direction="both",
                       species="Danio rerio", id_type="ENTREZ_GENE_ID", background_label="自定义背景",
                       go_terms="2", up_status="complete", up_go_terms="1", down_status="complete", down_go_terms="1")
        app.david_panel = SimpleNamespace(result=RunResult(self.folder, metrics, {"GO Chart": external}, ""),
                                          _history_project="验收")
        panel.enrichment_mode.set(RESULT_CHART)
        panel.david_result_button.invoke()
        self.assertEqual(panel.source_vars["enrichment_path"].get(), str(external))
        self.assertEqual(panel.parameter_vars["direction"].get(), "Up")
        self.assertEqual(str(panel.enrichment_entry["state"]), "readonly")
        self.assertIn("Danio rerio · 编号：ENTREZ_GENE_ID", panel.enrichment_metadata.get())
        self.assertIn("自定义背景 · 数据：乙酰化组", panel.enrichment_metadata.get())
        self.assertFalse(panel.enrichment_folder_row.winfo_manager())
        panel.enrichment_mode.set(CUSTOM_CHART)
        self.assertEqual(panel.source_vars["enrichment_path"].get(), str(self.path))
        self.assertEqual(panel.parameter_vars["direction"].get(), "Down")
        self.assertEqual(panel.enrichment_output_name.get(), "通路图")
        effective = panel._enrichment_settings({key: value.get() for key, value in panel.parameter_vars.items()})
        self.assertTrue(all(effective[key] == "" for key in CHART_METADATA))
        app.david_panel = None
        state = app.capture_workspace()
        app.apply_workspace(state)
        panel = app.graph_panel.legacy
        self.assertEqual(panel.enrichment_mode.get(), CUSTOM_CHART)
        self.assertEqual(panel.parameter_vars["term_ids"].get(), "GO:0000001")
        self.assertEqual(panel.enrichment_output_name.get(), "通路图")
        panel.enrichment_mode.set(RESULT_CHART)
        self.assertEqual(panel.source_vars["enrichment_path"].get(), str(external))
        self.assertEqual(panel.parameter_vars["direction"].get(), "Up")
        self.assertIn("Danio rerio", panel.enrichment_metadata.get())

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
