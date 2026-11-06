"""Focused Tk smoke checks for the dataset-first graph workbench."""

from __future__ import annotations

import tempfile
import threading
import time
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from app import data_workflow as workflow
from app.graph_ui import GraphPanel
from app.graphs import GraphParameter, GraphSpec
from app.proteomics import PipelineError, RunResult


class DatasetGraphPanelTests(unittest.TestCase):
    def setUp(self) -> None:
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest("Tk display is unavailable")
        self.root.withdraw()
        self.root.running = False
        self.root.cancel_event = threading.Event()
        self.root.close_after_cancel = False
        self.root.preprocess_dir_var = tk.StringVar(master=self.root, value="protein-result")
        self.root.acetyl_preprocess_dir_var = tk.StringVar(master=self.root, value="acetyl-result")
        self.root.site_dir_var = tk.StringVar(master=self.root, value="site-result")
        self.opened = []
        self.root._open_path = self.opened.append
        self.panel = GraphPanel(self.root, self.root)
        self.panel.pack(fill="both", expand=True)
        self.root.geometry("1250x850")
        self.root.update()

    def tearDown(self) -> None:
        if hasattr(self, "root"):
            self.root.destroy()

    def pump_until_complete(self) -> None:
        deadline = time.monotonic() + 4
        while self.root.running and time.monotonic() < deadline:
            self.root.update()
            time.sleep(0.01)
        self.root.update()
        self.assertFalse(self.root.running, "graph worker did not finish")

    def test_dataset_switch_retains_independent_chart_settings_and_sources(self) -> None:
        self.assertEqual(self.panel.dataset_key, "protein")
        self.assertEqual(set(self.panel.chart_vars), {
            "volcano", "pca", "pearson", "rsd", "heatmap_six", "heatmap_mean",
        })
        self.assertTrue(self.panel.select_dataset("protein", "my-protein", ("pca",)))
        self.assertEqual([key for key, var in self.panel.chart_vars.items() if var.get()], ["pca"])
        self.panel.parameter_vars["font_size"].set("17")
        self.panel._edit_chart("pearson")
        self.panel.parameter_vars["font_size"].set("21")
        self.panel._edit_chart("pca")
        self.assertEqual(self.panel.parameter_vars["font_size"].get(), "17")
        self.assertTrue(self.panel.select_dataset("acetyl", "my-acetyl", ("pca",)))
        self.panel.parameter_vars["font_size"].set("31")
        self.panel.select_dataset("protein", chart_keys=("pca",))
        self.assertEqual(self.panel.parameter_vars["font_size"].get(), "17")
        self.assertEqual(self.panel.source_vars["protein_dir"].get(), "my-protein")
        self.assertEqual(self.panel.source_vars["acetyl_dir"].get(), "my-acetyl")
        specialist_keys = {spec.key for spec in self.panel.legacy.modules.values()}
        self.assertIn("go_bubble", specialist_keys)
        self.assertNotIn("protein_pca", specialist_keys)
        self.assertNotIn("acetyl_pca", specialist_keys)

    def test_david_handoff_and_legacy_chart_selection(self) -> None:
        self.assertTrue(self.panel.select_module(
            "go_bubble", source_values={"enrichment_path": "david-go.csv"},
            parameter_values={"species": "human", "font_size": "14"},
        ))
        self.assertEqual(self.panel.notebook.select(), str(self.panel.legacy))
        self.assertEqual(self.panel.active_key, "go_bubble")
        self.assertEqual(self.panel.parameter_vars["species"].get(), "human")
        self.assertEqual(self.panel.parameter_vars["font_size"].get(), "14")
        self.assertEqual(self.panel.source_vars["enrichment_path"].get(), "david-go.csv")
        self.assertTrue(self.panel.select_module("acetyl_rsd", source_values={"acetyl_dir": "acetyl-output"}))
        self.assertEqual(self.panel.notebook.select(), str(self.panel.batch_frame))
        self.assertEqual(self.panel.dataset_key, "acetyl")
        self.assertEqual(self.panel.active_key, "acetyl_rsd")
        self.panel.module_var.set(next(spec.label for spec in self.panel.legacy.modules.values() if spec.key == "kegg_bubble"))
        self.panel._module_changed()
        self.assertEqual(self.panel.active_key, "kegg_bubble")

    def test_run_actions_remain_visible_below_the_scrollable_form(self) -> None:
        actions = self.panel.batch_actions
        self.assertIsNot(actions.master, self.panel.chart_settings_box.master)
        self.assertEqual(int(actions.grid_info()["row"]), 1)
        self.root.deiconify()
        for size in ("1240x840", "1050x700"):
            with self.subTest(size=size):
                self.root.geometry(size)
                self.root.update()
                button = self.panel.batch_run_button
                self.assertTrue(button.winfo_viewable())
                self.assertGreaterEqual(button.winfo_rooty(), self.root.winfo_rooty())
                self.assertLessEqual(
                    button.winfo_rooty() + button.winfo_height(),
                    self.root.winfo_rooty() + self.root.winfo_height(),
                )

    def test_dynamic_ubiquitin_adapter_uses_same_ui_and_only_declared_charts(self) -> None:
        with patch.dict(workflow._ADAPTERS, workflow._ADAPTERS.copy()):
            workflow.register_dataset_adapter(
                workflow.DatasetSpec("ui_ubiquitin", "模拟泛素化组", "ubiquitin_dir", ("pca",), "测试独立数据适配器"),
                runner=lambda *_args, **_kwargs: None,
                capabilities={"pca": (GraphParameter("font_size", "字体大小（pt）", "12"),)},
            )
            self.panel.refresh_catalog()
            self.assertIn("模拟泛素化组", self.panel.dataset_combo.cget("values"))
            self.assertTrue(self.panel.select_dataset("ui_ubiquitin", "ubiquitin-input", ("pca",)))
            self.assertEqual(tuple(self.panel.chart_vars), ("pca",))
            self.assertEqual(self.panel.source_vars["ubiquitin_dir"].get(), "ubiquitin-input")
            self.assertEqual(tuple(self.panel.parameter_vars), ("font_size",))
            self.assertEqual(self.panel.active_key, "")
            # New fields do not leak into the legacy GraphSource constructor.
            self.assertNotIn("ubiquitin_dir", self.panel.legacy.source_vars)
            with patch("app.graph_ui.messagebox.showinfo") as info:
                self.panel._use_dataset_current()
            info.assert_called_once()
            self.assertTrue(self.panel.select_module("go_bubble"))

    def test_background_batch_status_preview_and_output_actions(self) -> None:
        with tempfile.TemporaryDirectory(prefix="proms-ui-batch-") as folder:
            output = Path(folder)
            results = {}
            for chart, color in (("volcano", "red"), ("pca", "blue")):
                png = output / f"{chart}.png"
                Image.new("RGB", (160, 100), color).save(png)
                results[chart] = RunResult(output, {}, {f"{chart} PNG": png}, "ok")
            summary = output / "summary.json"
            summary.write_text("{}", encoding="utf-8")
            calls = []

            def fake_batch(dataset, charts, source, settings, cancel_event=None, progress=None):
                calls.append((threading.get_ident(), dataset, charts, source, settings, cancel_event))
                items = tuple(workflow.GraphBatchItem(chart, "complete", results[chart]) for chart in charts)
                for done, item in enumerate(items, 1):
                    progress(done, len(items), item)
                return workflow.GraphBatchResult(output, "complete", items, summary, "two graphs completed")

            self.panel.select_dataset("protein", output, ("volcano", "pca"))
            self.panel._edit_chart("pca")
            self.panel.parameter_vars["font_size"].set("19")
            with patch.object(workflow, "run_dataset_graphs", side_effect=fake_batch):
                self.panel._start_batch()
                self.assertTrue(self.root.running)
                self.pump_until_complete()
            self.assertNotEqual(calls[0][0], threading.get_ident())
            self.assertEqual(calls[0][1:4], ("protein", ("volcano", "pca"), str(output)))
            self.assertEqual(calls[0][4]["pca"]["font_size"], "19")
            self.assertIs(calls[0][5], self.root.cancel_event)
            self.assertEqual(self.panel.results_table.set("pca", "status"), "完成")
            self.panel.results_table.selection_set("pca")
            self.panel._result_selected()
            self.assertEqual(self.panel.batch_preview.image_path, output / "pca.png")
            self.panel.batch_preview.actual_size()
            self.panel.batch_preview.zoom_in()
            self.assertGreater(self.panel.batch_preview.scale, 1)
            labels = [button.cget("text") for button in self.panel.batch_file_actions.winfo_children()]
            self.assertIn("图片格式 / 数据 / 附件…", labels)
            attachments=[label for label,path,raw in self.panel.batch_file_actions.available_actions]
            self.assertIn("绘图汇总", attachments)
            self.assertIn("pca PNG", attachments)
            self.panel.batch_preview.clear()

    def test_cancel_uses_shared_application_event(self) -> None:
        with tempfile.TemporaryDirectory(prefix="proms-ui-cancel-") as folder:
            output = Path(folder)

            def fake_batch(_dataset, charts, _source, _settings, cancel_event=None, progress=None):
                self.assertTrue(cancel_event.wait(2))
                items = tuple(workflow.GraphBatchItem(chart, "cancelled", error="已取消") for chart in charts)
                return workflow.GraphBatchResult(output, "cancelled", items, output / "summary.json", "cancelled")

            self.panel.select_dataset("protein", output, ("pca", "rsd"))
            with patch.object(workflow, "run_dataset_graphs", side_effect=fake_batch):
                self.panel._start_batch()
                self.panel.request_cancel()
                self.assertTrue(self.root.cancel_event.is_set())
                self.pump_until_complete()
            self.assertEqual(self.panel.results_table.set("pca", "status"), "已取消")
            self.assertEqual(str(self.panel.batch_cancel_button.cget("state")), "disabled")

    def test_real_batch_cancellation_marks_unstarted_charts_without_changing_attempted_statuses(self) -> None:
        # Exercise the real queue and its progress callback: core intentionally
        # omits unstarted charts from GraphBatchResult.items after cancellation.
        for cancelled_chart in ("volcano", "pca"):
            with self.subTest(cancelled_chart=cancelled_chart):
                with tempfile.TemporaryDirectory(prefix="proms-ui-real-cancel-") as folder:
                    output = Path(folder)

                    def render(_dataset, chart, _source, _settings, cancel_event):
                        if chart == cancelled_chart:
                            cancel_event.set()
                            raise PipelineError("本次绘图已取消。")
                        return RunResult(output, {}, {}, "completed before cancellation")

                    self.panel.select_dataset("protein", output, ("volcano", "pca", "pearson"))
                    with patch.object(workflow, "RUNS_DIR", output / "runs"), patch.object(
                        workflow, "run_dataset_graph", side_effect=render,
                    ) as renderer:
                        self.panel._start_batch()
                        self.pump_until_complete()
                    attempted = ("volcano",) if cancelled_chart == "volcano" else ("volcano", "pca")
                    self.assertEqual(tuple(item.chart_key for item in self.panel.batch_result.items), attempted)
                    self.assertEqual(renderer.call_count, len(attempted))
                    for chart in ("volcano", "pca", "pearson"):
                        expected = "已取消" if chart == cancelled_chart else "完成" if chart in attempted else "未运行"
                        self.assertEqual(self.panel.results_table.set(chart, "status"), expected)
                        self.assertEqual(self.panel.chart_status_vars[chart].get(), expected)

    def test_injected_catalog_and_runner_keep_original_panel_contract(self) -> None:
        spec = GraphSpec("custom", "自定义图形", "protein", "测试", (GraphParameter("font_size", "字体", "10"),))
        panel = GraphPanel(self.root, self.root, catalog=lambda: (spec,), runner=lambda *_args, **_kwargs: None)
        try:
            self.assertTrue(panel.select_module("custom", parameter_values={"font_size": "15"}))
            self.assertEqual(panel.active_key, "custom")
            self.assertEqual(panel.parameter_vars["font_size"].get(), "15")
            panel._module_changed()
            self.assertEqual(panel.parameter_vars["font_size"].get(), "15")
        finally:
            panel.destroy()


if __name__ == "__main__":
    unittest.main()
