import csv
import tempfile
import tkinter as tk
import unittest
from pathlib import Path

from openpyxl import Workbook

from app.enrichment import _select, read_david
from app.enrichment_picker import EnrichmentTermPicker
from app.graph_ui import LegacyGraphPanel


HEAD = ("Category", "Term", "Count", "P-Value", "Benjamini", "Fold Enrichment")
GO = ("GOTERM_BP_DIRECT", "GO:0000001~alpha", 3, .01, .95, 2)
CC = ("GOTERM_CC_DIRECT", "GO:0000002~beta", 4, .01, .25, 3)
DOWN = ("GOTERM_MF_DIRECT", "GO:0000003~gamma", 5, .01, .5, 4)
KEGG = ("KEGG_PATHWAY", "dre00010:delta", 8, .01, .9, 6)


class EnrichmentPickerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.root = tk.Tk()
        self.addCleanup(self.root.destroy)
        self.root.withdraw()
        self.root.running = False
        for name in ("preprocess_dir_var", "acetyl_preprocess_dir_var", "site_dir_var"):
            setattr(self.root, name, tk.StringVar(self.root))
        self.panel = LegacyGraphPanel(self.root, self.root)
        self.workbook = self.folder / "mixed.xlsx"
        book = Workbook()
        book.active.title = "Up"
        for title, rows in (("Up", [GO, CC, KEGG, GO]), ("Down", [DOWN])):
            sheet = book[title] if title in book else book.create_sheet(title)
            sheet.append(HEAD)
            for row in rows:
                sheet.append(row)
        book.save(self.workbook)
        book.close()

    def choose(self, key, path, direction="Up", ids=""):
        self.panel.select_module(key, source_values={"enrichment_path": str(path)}, parameter_values={
            "selection_mode": "指定通路 ID", "direction": direction, "term_ids": ids,
        })

    def open_picker(self):
        self.panel._pick_enrichment_terms()
        return next(w for w in self.panel.winfo_children() if isinstance(w, EnrichmentTermPicker))

    def text_table(self, name, rows, delimiter=","):
        path = self.folder / name
        with path.open("x", newline="", encoding="utf-8") as stream:
            writer = csv.writer(stream, delimiter=delimiter)
            writer.writerow(HEAD)
            writer.writerows(rows)
        return path

    def test_search_preserves_checks_cancel_preserves_field_and_apply_uses_original_id_selector(self):
        self.choose("go_bubble", self.workbook, ids="go:0000001;GO:9999999")
        variable = self.panel.parameter_vars["term_ids"]
        picker = self.open_picker()
        self.assertIn("go:9999999", self.panel.term_picker_status.get())
        self.assertEqual(picker.checked, {"go:0000001"})
        self.assertEqual(len(picker.table.get_children()), 3)
        picker.search.set("BETA")
        self.assertEqual(len(picker.table.get_children()), 1)
        picker._toggle(picker.table.get_children()[0])
        picker.search.set("GO:0000001")
        self.assertIn("已选 2 个", picker.summary.get())
        self.assertEqual([picker.table.item(i, "text") for i in picker.table.get_children()], ["☑", "☑"])
        picker._toggle(picker.table.get_children()[0])
        self.assertEqual(picker.checked, {"go:0000002"})
        picker.destroy()
        self.assertEqual(variable.get(), "go:0000001;GO:9999999")

        picker = self.open_picker()
        picker._toggle("1")
        picker._apply()
        self.assertEqual(variable.get(), "GO:0000001, GO:0000002")
        self.assertEqual(self.panel.saved_settings["go_bubble"]["term_ids"], variable.get())
        source, _ = read_david(self.workbook, "go", direction="Up", dataset="", species="", background="")
        settings = dict(selection_mode="指定通路 ID", term_ids=variable.get(), benjamini_threshold=".05", top_n="1")
        self.assertEqual([r["term_id"] for r in _select(source, settings)], ["GO:0000001", "GO:0000002", "GO:0000001"])
        self.panel.parameter_vars["selection_mode"].set("每类前 N")
        self.assertFalse(self.panel._term_picker_area.winfo_manager())

    def test_direction_file_and_kind_reload_with_current_page_feedback(self):
        self.choose("go_bubble", self.workbook, "Down")
        picker = self.open_picker()
        self.assertEqual(picker.ids, {"go:0000003": "GO:0000003"})
        picker.destroy()
        self.panel.parameter_vars["direction"].set("Up")
        picker = self.open_picker()
        self.assertEqual(set(picker.ids), {"go:0000001", "go:0000002"})
        picker.destroy()
        path = self.text_table("alternate.tsv", [KEGG], "\t")
        self.panel.source_vars["enrichment_path"].set(str(path))
        self.panel._pick_enrichment_terms()
        self.assertIn("没有可勾选", self.panel.term_picker_status.get())
        self.choose("kegg_bubble", path)
        picker = self.open_picker()
        self.assertEqual(picker.ids, {"dre00010": "dre00010"})
        picker.destroy()
        self.panel.source_vars["enrichment_path"].set(str(path.with_name("missing.csv")))
        self.panel._pick_enrichment_terms()
        self.assertIn("无法读取当前富集表", self.panel.term_picker_status.get())
        self.assertIn("missing.csv", self.panel.term_picker_status.get())

    def test_go_folder_infers_missing_category_without_taking_kegg(self):
        folder = self.folder / "go"
        folder.mkdir()
        self.text_table("go/BP.csv", [("", *GO[1:]), KEGG])
        self.choose("go_bubble", folder)
        picker = self.open_picker()
        self.assertEqual(picker.ids, {"go:0000001": "GO:0000001"})
        picker.destroy()
