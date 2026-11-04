"""Dataset choices keep legacy presets and batch inputs compatible."""

from __future__ import annotations

import csv
import json
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from tkinter import ttk
from unittest.mock import patch

from app import data_workflow, presets
from app.preset_ui import CSV_FIELDS, GRAPH_SPECS, PresetPanel
from app.proteomics import CONFIG_DIR, read_settings


def descendants(widget):
    for child in widget.winfo_children():
        yield child
        yield from descendants(child)


class DatasetPresetWidgetTests(unittest.TestCase):
    def setUp(self) -> None:
        try:
            self.app = tk.Tk()
        except tk.TclError:
            self.skipTest("Tk display is unavailable")
        self.app.withdraw()
        self.addCleanup(self.app.destroy)
        self.app.running = False
        self.app.close_after_cancel = False
        self.app.design_var = tk.StringVar(master=self.app, value=str(CONFIG_DIR / "sample-design.csv"))
        for attribute, filename in (("analysis_vars", "analysis-defaults.csv"),
                                    ("plot_vars", "plot-starter.csv"),
                                    ("acetyl_plot_vars", "plot-starter.csv")):
            setattr(self.app, attribute, {
                key: tk.StringVar(master=self.app, value=value)
                for key, value in read_settings(CONFIG_DIR / filename).items()
            })
        self.preset_reader = patch("app.preset_ui.load_presets", return_value=[])
        self.preset_reader.start()
        self.addCleanup(self.preset_reader.stop)
        self.panel = PresetPanel(self.app, self.app)
        self.panel.pack(fill="both", expand=True)
        self.app.update_idletasks()

    def choose(self, *keys: str) -> None:
        for key, variable in self.panel.stage_vars.items():
            variable.set(key in keys)
        self.panel._update_dependencies()

    def switch(self, dataset_key: str) -> None:
        spec = next(spec for spec in self.panel.dataset_specs if spec.key == dataset_key)
        self.panel.graph_dataset_var.set(spec.label)
        self.panel.graph_dataset_combo.event_generate("<<ComboboxSelected>>")
        self.app.update_idletasks()

    def test_mixed_dataset_choices_and_parameters_survive_switching(self) -> None:
        self.choose()
        self.assertEqual(len(self.panel.dataset_graph_buttons), 6)
        self.panel.dataset_graph_buttons["volcano"].invoke()
        self.switch("acetyl")
        self.panel.dataset_graph_buttons["pca"].invoke()
        self.panel.graph_settings = {
            "volcano": {"title": "Protein volcano"},
            "acetyl_pca": {"title": "Acetyl PCA", "ellipse_level": "0.91"},
        }
        original_settings = {key: value.copy() for key, value in self.panel.graph_settings.items()}
        for _ in range(3):
            self.switch("protein")
            self.assertTrue(self.panel.stage_vars["volcano"].get())
            self.assertFalse(self.panel.stage_vars["protein_pca"].get())
            self.switch("acetyl")
            self.assertTrue(self.panel.stage_vars["acetyl_pca"].get())
            self.assertFalse(self.panel.stage_vars["acetyl_volcano"].get())
        snapshot = self.panel._snapshot("Mixed figures")
        self.assertEqual(snapshot.stages, ("volcano", "acetyl_pca"))
        self.assertEqual(snapshot.graph_settings, original_settings)
        self.assertIn("蛋白组", self.panel.graph_summary_var.get())
        self.assertIn("乙酰化组", self.panel.graph_summary_var.get())
        self.assertNotIn("gene_annotation", self.panel.stage_vars)
        self.assertFalse(self.panel.stage_vars["david_enrichment"].get())
        self.assertEqual(set(self.panel.special_graph_keys).intersection(
            {"volcano", "acetyl_volcano", "protein_pca", "acetyl_pca"}), set())
        with tempfile.TemporaryDirectory(prefix="proms-mixed-preset-ui-") as folder:
            with patch.object(presets, "PRESETS_DIR", Path(folder)):
                saved = presets.save_preset(snapshot)
                reloaded = presets.load_presets()[0]
            self.assertEqual(json.loads(saved.read_text(encoding="utf-8"))["schema_version"], presets.PRESET_SCHEMA_VERSION)
            self.assertEqual(reloaded.stages, snapshot.stages)
            self.assertEqual(reloaded.graph_settings, original_settings)

    def test_graph_parameter_dialog_keeps_each_dataset_values(self) -> None:
        self.app.geometry("1100x850")
        self.app.deiconify()
        self.app.update()
        self.choose("volcano", "acetyl_pca")
        self.panel.graph_settings = {
            "volcano": {"title": "Old protein title"},
            "acetyl_pca": {"title": "Old acetyl title", "ellipse_level": "0.91"},
            "nine_quadrant": {"label_count": "5"},
        }
        errors = []

        def edit_dialog() -> None:
            dialog = next(child for child in self.app.winfo_children() if isinstance(child, tk.Toplevel))
            try:
                dialog.update_idletasks()
                chooser = next(child for child in descendants(dialog) if isinstance(child, ttk.Combobox))

                def entries():
                    return [child for child in descendants(dialog)
                            if isinstance(child, ttk.Entry) and not isinstance(child, ttk.Combobox)]

                entries()[0].delete(0, "end")
                entries()[0].insert(0, "New protein title")
                chooser.set(GRAPH_SPECS["acetyl_pca"].label)
                chooser.event_generate("<<ComboboxSelected>>")
                self.assertEqual(entries()[0].get(), "Old acetyl title")
                ellipse_index = [parameter.key for parameter in
                                 GRAPH_SPECS["acetyl_pca"].parameters].index("ellipse_level")
                ellipse_entry = entries()[ellipse_index]
                self.assertEqual(ellipse_entry.get(), "0.91")
                ellipse_entry.delete(0, "end")
                ellipse_entry.insert(0, "0.93")
                chooser.set(GRAPH_SPECS["volcano"].label)
                chooser.event_generate("<<ComboboxSelected>>")
                self.assertEqual(entries()[0].get(), "New protein title")
                next(child for child in descendants(dialog)
                     if isinstance(child, ttk.Button) and child.cget("text") == "保存参数").invoke()
            except BaseException as exc:
                errors.append(exc)
                dialog.destroy()

        self.app.after(25, edit_dialog)
        self.panel._edit_graph_settings()
        if errors:
            raise errors[0]
        self.assertEqual(self.panel.graph_settings["volcano"]["title"], "New protein title")
        self.assertEqual(self.panel.graph_settings["acetyl_pca"]["title"], "Old acetyl title")
        self.assertEqual(self.panel.graph_settings["acetyl_pca"]["ellipse_level"], "0.93")
        self.assertEqual(self.panel.graph_settings["nine_quadrant"], {"label_count": "5"})

    def test_builtin_and_v2_presets_load_without_rewriting(self) -> None:
        for preset in presets.built_in_presets():
            self.panel.presets["fixture"] = preset
            self.panel.preset_var.set("fixture")
            self.panel._select_preset()
            self.assertEqual(self.panel._selected_stages(), preset.stages)
        with tempfile.TemporaryDirectory(prefix="proms-legacy-preset-ui-") as folder:
            path = Path(folder) / "legacy.json"
            path.write_text(json.dumps({
                "schema_version": 2, "name": "Old four stages",
                "stages": ["preprocess", "acetyl", "volcano", "acetyl_volcano"],
                "design_file": "bundled:sample-design.csv",
                "analysis": read_settings(CONFIG_DIR / "analysis-defaults.csv"),
                "plot": {"title": "Old protein"},
                "acetyl_plot": {"title": "Old acetyl"},
            }), encoding="utf-8")
            original = path.read_bytes()
            with patch.object(presets, "PRESETS_DIR", Path(folder)):
                loaded = presets.load_presets()[0]
            self.panel.presets["legacy"] = loaded
            self.panel.preset_var.set("legacy")
            self.panel._select_preset()
            self.switch("acetyl")
            self.switch("protein")
            snapshot = self.panel._snapshot("Old four stages")
            self.assertEqual(snapshot.stages, loaded.stages)
            self.assertEqual(snapshot.plot["title"], "Old protein")
            self.assertEqual(snapshot.acetyl_plot["title"], "Old acetyl")
            self.assertEqual(path.read_bytes(), original)

    def test_batch_fields_follow_producers_and_preserve_hidden_csv_values(self) -> None:
        self.choose("preprocess", "volcano")
        self.assertEqual(self.panel._required_input_fields(), ("label", "protein_file"))
        self.choose("volcano", "acetyl_pca")
        self.assertEqual(self.panel._required_input_fields(),
                         ("label", "preprocess_dir", "acetyl_dir"))
        self.choose("preprocess", "acetyl", "acetyl_pca")
        self.assertEqual(self.panel._required_input_fields(), ("label", "protein_file", "ace_file"))
        self.choose("site_count", "site_volcano")
        self.assertEqual(self.panel._required_input_fields(), ("label", "ace_file"))
        self.choose("volcano")
        row = {field: "" for field in CSV_FIELDS}
        row.update(label="Saved inputs", preprocess_dir="protein-results", ace_file="hidden-sites.xlsx")
        self.panel._append_row(row)
        self.assertEqual(self.panel.table.cget("displaycolumns"), ("status", "label", "preprocess_dir"))
        self.assertEqual(self.panel.rows[self.panel.table.get_children()[0]]["ace_file"], "hidden-sites.xlsx")

        errors = []

        def accept_row() -> None:
            dialog = next(child for child in self.app.winfo_children() if isinstance(child, tk.Toplevel))
            try:
                entries = [child for child in descendants(dialog) if isinstance(child, ttk.Entry)]
                self.assertEqual(len(entries), 2)
                next(child for child in descendants(dialog)
                     if isinstance(child, ttk.Button) and child.cget("text") == "保存此行").invoke()
            except BaseException as exc:
                errors.append(exc)
                dialog.destroy()

        self.app.after(25, accept_row)
        edited = self.panel._row_dialog(row)
        if errors:
            raise errors[0]
        self.assertIsNotNone(edited)
        self.assertEqual(edited["ace_file"], "hidden-sites.xlsx")
        with tempfile.TemporaryDirectory(prefix="proms-batch-csv-ui-") as folder:
            path = Path(folder) / "batch.csv"
            with patch("app.preset_ui.filedialog.asksaveasfilename", return_value=str(path)):
                self.panel._export_csv()
            with path.open(encoding="utf-8-sig", newline="") as handle:
                reader = csv.DictReader(handle)
                self.assertEqual(tuple(reader.fieldnames), CSV_FIELDS)
                self.assertEqual(next(reader)["ace_file"], "hidden-sites.xlsx")
            with patch("app.preset_ui.filedialog.askopenfilename", return_value=str(path)):
                self.panel._import_csv()
            self.assertEqual(len(self.panel.rows), 2)
            self.assertTrue(all(item["ace_file"] == "hidden-sites.xlsx"
                                for item in self.panel.rows.values()))

    def test_new_dataset_runner_without_legacy_batch_stage_does_not_crash(self) -> None:
        with patch.dict(data_workflow._ADAPTERS):
            data_workflow.register_dataset_adapter(
                data_workflow.DatasetSpec("ubiquitin_fixture", "泛素测试组", "ubiquitin_dir", ("pca",)),
                runner=lambda *_args, **_kwargs: None,
                capabilities={"pca": ()},
            )
            panel = PresetPanel(self.app, self.app)
            try:
                panel.graph_dataset_var.set("泛素测试组")
                panel._switch_graph_dataset()
                panel._update_dependencies()
                self.assertEqual(panel.dataset_graph_keys, ())
                self.assertTrue(panel.dataset_graph_buttons["pca"].instate(("disabled",)))
                self.assertIn("尚未接入批次清单", panel.graph_dataset_info_var.get())
                self.assertEqual(panel._selected_stages(), ("preprocess", "volcano"))
            finally:
                panel.destroy()

    def test_add_current_keeps_dataset_source_without_selected_chart_and_special_inputs(self) -> None:
        from app.graph_ui import GraphPanel

        for attribute, value in (
            ("input_var", ""), ("acetyl_input_var", ""), ("protein_centered_var", ""),
            ("preprocess_dir_var", "protein-result"),
            ("acetyl_preprocess_dir_var", "acetyl-result"), ("site_dir_var", "site-result"),
        ):
            setattr(self.app, attribute, tk.StringVar(master=self.app, value=value))
        self.app.graph_panel = GraphPanel(self.app, self.app)
        graph = self.app.graph_panel
        for dataset, source_field in (("protein", "preprocess_dir"), ("acetyl", "acetyl_dir")):
            selected_source = "manually-selected-" + dataset
            self.assertTrue(graph.select_dataset(dataset, selected_source, ("volcano",)))
            for variable in graph.chart_vars.values():
                variable.set(False)
            graph._chart_toggled("volcano")
            self.assertEqual(graph.active_key, "")
            self.panel._add_current()
            added = self.panel.rows[self.panel.table.get_children()[-1]]
            self.assertEqual(added[source_field], selected_source)
        for key, source, target_field in (
            ("site_count", "selected-sites.xlsx", "ace_file"),
            ("enzyme_coverage", "selected-counts.csv", "enzyme_coverage_file"),
            ("enzyme_scatter_protein", "selected-points.xlsx", "enzyme_points_file"),
        ):
            self.assertTrue(graph.select_module(key, source_values={"external_file": source}))
            self.panel._add_current()
            added = self.panel.rows[self.panel.table.get_children()[-1]]
            self.assertEqual(added[target_field], source)
            self.assertEqual(added["external_file"], source)
        self.assertTrue(graph.select_module("external_venn", source_values={
            "external_file": "selected-a.xlsx", "external_file_2": "selected-b.xlsx",
        }))
        self.panel._add_current()
        added = self.panel.rows[self.panel.table.get_children()[-1]]
        self.assertEqual(added["external_file"], "selected-a.xlsx")
        self.assertEqual(added["external_file_2"], "selected-b.xlsx")


if __name__ == "__main__":
    unittest.main()
