"""Successful plot outputs are saved once per task on the Tk thread."""

from __future__ import annotations

import tempfile
import threading
import time
import tkinter as tk
from tkinter import ttk
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from app import data_workflow as workflow
from app.graph_ui import GraphPanel, LegacyGraphPanel, _result_dataset
from app.graphs import GraphSpec
from app.preset_ui import PresetPanel
from app.presets import BatchItemResult, BatchResult
from app.proteomics import CONFIG_DIR, RunResult, read_settings


def open_attachment(frame,label):
    next(b for b in frame.winfo_children() if isinstance(b,ttk.Button) and b.cget('text')=='图片格式 / 数据 / 附件…').invoke()
    dialog=next(w for w in frame.winfo_children() if isinstance(w,tk.Toplevel))
    table=next(w for w in dialog.winfo_children() if isinstance(w,ttk.Treeview))
    table.selection_set(next(i for i in table.get_children() if table.item(i)['values'][0]==label))
    next(b for b in dialog.winfo_children() if isinstance(b,ttk.Button)).invoke()
    dialog.destroy()


class ResultsPlotIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        try:
            self.app = tk.Tk()
        except tk.TclError:
            self.skipTest("Tk display is unavailable")
        self.app.withdraw()
        self.addCleanup(self.app.destroy)
        self.app.running = False
        self.app.close_after_cancel = False
        self.app.cancel_event = threading.Event()
        self.app.project_name_var = tk.StringVar(master=self.app, value="项目甲")
        for name in ("preprocess_dir_var", "acetyl_preprocess_dir_var", "site_dir_var"):
            setattr(self.app, name, tk.StringVar(master=self.app, value="selected-input"))
        self.opened = []
        self.raw_opened = []
        self.app._open_path = self.opened.append
        self.app._open_raw_path = self.raw_opened.append
        self.saved = []
        self.temp = tempfile.TemporaryDirectory(prefix="proms-results-ui-")
        self.addCleanup(self.temp.cleanup)
        self.output = Path(self.temp.name)
        self.images = self.output / "项目结果" / "图片"
        self.images.mkdir(parents=True)

    def save(self, *args, **kwargs):
        self.saved.append((threading.get_ident(), args, kwargs))
        return {"id": "saved", "image_folder": str(self.images)}

    def result(self, name="plot", dataset="protein", *, image=True) -> RunResult:
        directory = self.output / name
        directory.mkdir(exist_ok=True)
        target = directory / ("result.png" if image else "data.csv")
        if image:
            Image.new("RGB", (30, 20), "blue").save(target)
        else:
            target.write_text("x,y\n1,2\n", encoding="utf-8")
        return RunResult(directory, {"dataset": dataset}, {"图片" if image else "输出数据": target}, "done")

    def pump(self):
        deadline = time.monotonic() + 5
        while self.app.running and time.monotonic() < deadline:
            self.app.update()
            time.sleep(0.01)
        self.app.update()
        self.assertFalse(self.app.running)

    def preset_panel(self) -> PresetPanel:
        self.app.design_var = tk.StringVar(master=self.app, value=str(CONFIG_DIR / "sample-design.csv"))
        for attribute, filename in (("analysis_vars", "analysis-defaults.csv"),
                                    ("plot_vars", "plot-starter.csv"),
                                    ("acetyl_plot_vars", "plot-starter.csv")):
            setattr(self.app, attribute, {
                key: tk.StringVar(master=self.app, value=value)
                for key, value in read_settings(CONFIG_DIR / filename).items()
            })
        with patch("app.preset_ui.load_presets", return_value=[]):
            panel = PresetPanel(self.app, self.app)
        for key, var in panel.stage_vars.items():
            var.set(key in {"preprocess", "acetyl_pca", "protein_pca"})
        panel._append_row({"label": "同名样本", "protein_file": "input.xlsx"})
        return panel

    def test_legacy_single_result_uses_actual_dataset_and_project_snapshot(self):
        result = self.result(dataset="acetyl")
        self.app.record_result = self.save
        spec = GraphSpec("custom", "GO 图", "enrichment", "test", ())
        panel = LegacyGraphPanel(self.app, self.app, catalog=lambda: (spec,),
                                 runner=lambda *_args, **_kwargs: result)
        panel.source_vars["enrichment_path"].set("input.csv")
        panel._start()
        self.app.project_name_var.set("项目乙")
        self.pump()
        self.assertEqual(len(self.saved), 1)
        thread, args, kwargs = self.saved[0]
        self.assertEqual(thread, threading.get_ident())
        self.assertIs(args[0], result)
        self.assertEqual(kwargs["project"], "项目甲")
        self.assertEqual(kwargs["dataset"], "乙酰化组")
        self.assertEqual(kwargs["task_key"], str(result.run_dir))
        self.assertIn("乙酰化组", kwargs["label"])
        buttons = {button.cget("text"): button for button in panel.file_actions.winfo_children()}
        buttons["打开图片目录"].invoke()
        open_attachment(panel.file_actions,'打开原始技术结果')
        self.assertEqual(self.opened, [self.images])
        self.assertEqual(self.raw_opened, [result.run_dir])

    def test_dataset_batches_archive_success_once_for_partial_and_cancelled(self):
        self.app.record_results = self.save
        panel = GraphPanel(self.app, self.app)
        result = self.result(dataset="protein")
        for status in ("partial", "cancelled"):
            with self.subTest(status=status):
                self.saved.clear()
                self.app.project_name_var.set("项目甲")
                batch_dir = self.output / status
                batch_dir.mkdir()
                payload = workflow.GraphBatchResult(
                    batch_dir, status,
                    (workflow.GraphBatchItem("pca", "complete", result),
                     workflow.GraphBatchItem("rsd", "cancelled" if status == "cancelled" else "failed", error="stopped")),
                    batch_dir / "summary.csv", "done",
                )
                panel.select_dataset("protein", self.output, ("pca", "rsd", "pearson"))
                with patch.object(workflow, "run_dataset_graphs", return_value=payload):
                    panel._start_batch()
                    self.app.project_name_var.set("项目乙")
                    self.pump()
                self.assertEqual(len(self.saved), 1)
                thread, args, kwargs = self.saved[0]
                self.assertEqual(thread, threading.get_ident())
                self.assertEqual(len(args[0]), 1)
                self.assertIs(args[0][0][1], result)
                self.assertIn("蛋白组", args[0][0][0])
                self.assertEqual(kwargs["project"], "项目甲")
                self.assertEqual(kwargs["status"], status)
                self.assertEqual(kwargs["task_key"], str(batch_dir))
                self.assertEqual(panel.results_table.set("pearson", "status"), "未运行")
                buttons = {button.cget("text"): button for button in panel.batch_file_actions.winfo_children()}
                buttons["打开图片目录"].invoke()
                open_attachment(panel.batch_file_actions,'打开本批次原始技术结果')
                self.assertEqual(self.opened[-1], self.images)
                self.assertEqual(self.raw_opened[-1], batch_dir)

    def test_preset_keeps_completed_stages_and_data_outputs_in_mixed_batch(self):
        self.app.record_results = self.save
        panel = self.preset_panel()
        data = self.result("preprocess", "protein", image=False)
        acetyl = self.result("acetyl-pca", "acetyl")
        protein = self.result("protein-pca", "protein")
        for status in ("partial", "cancelled"):
            with self.subTest(status=status):
                self.saved.clear()
                self.app.project_name_var.set("项目甲")
                batch_dir = self.output / ("preset-" + status)
                batch_dir.mkdir()
                summary = batch_dir / "summary.csv"
                summary.write_text("status\n" + status, encoding="utf-8")
                payload = BatchResult(batch_dir, status, (
                    BatchItemResult(1, "同名样本", "cancelled" if status == "cancelled" else "failed",
                                    {"preprocess": data, "acetyl_pca": acetyl}),
                    BatchItemResult(2, "同名样本", "complete", {"protein_pca": protein}),
                ), summary, "retained results")
                with patch("app.preset_ui.run_batch", return_value=payload):
                    panel._start()
                    self.app.project_name_var.set("项目乙")
                    self.pump()
                self.assertEqual(len(self.saved), 1)
                thread, args, kwargs = self.saved[0]
                self.assertEqual(thread, threading.get_ident())
                labels = [label for label, _result in args[0]]
                self.assertEqual(len(labels), 3)
                self.assertEqual(len(set(labels)), 3)
                self.assertIn(data, [result for _label, result in args[0]])
                self.assertTrue(any("乙酰化组" in label for label in labels))
                self.assertEqual(kwargs["dataset"], "批处理")
                self.assertEqual(kwargs["project"], "项目甲")
                self.assertEqual(kwargs["status"], status)
                self.assertEqual(kwargs["task_key"], str(batch_dir))
                self.assertEqual(kwargs["title"], panel._run_preset.name)
                panel._open_batch_folder()
                panel._open_batch_raw_folder()
                self.assertEqual(self.opened[-1], self.images)
                self.assertEqual(self.raw_opened[-1], batch_dir)

    def test_legacy_injected_app_without_hooks_uses_original_result(self):
        del self.app.project_name_var
        del self.app._open_raw_path
        result = self.result()
        spec = GraphSpec("custom", "自定义图", "protein", "test", ())
        panel = GraphPanel(self.app, self.app, catalog=lambda: (spec,),
                           runner=lambda *_args, **_kwargs: result)
        panel._start()
        self.pump()
        self.assertIs(panel.result, result)
        buttons = {button.cget("text"): button for button in panel.file_actions.winfo_children()}
        buttons["打开图片目录"].invoke()
        open_attachment(panel.file_actions,'打开原始技术结果')
        self.assertEqual(self.opened, [result.run_dir, result.run_dir])

    def test_cancelled_batch_saves_before_close_and_restores_project_controls(self):
        order = []
        self.app.capture_project = lambda: "已捕获项目"
        self.app._set_project_controls = lambda busy: order.append(("controls", busy))
        self.app.record_results = lambda *args, **kwargs: (order.append(("saved", kwargs["project"])) or {"image_folder": self.images})
        panel = GraphPanel(self.app, self.app)
        result = self.result()
        payload = workflow.GraphBatchResult(self.output, "cancelled", (
            workflow.GraphBatchItem("pca", "complete", result),
        ), self.output / "summary.csv", "cancelled")
        panel.select_dataset("protein", self.output, ("pca", "rsd"))
        self.app.close_after_cancel = True
        with patch.object(workflow, "run_dataset_graphs", return_value=payload), patch.object(
            self.app, "destroy", side_effect=lambda: order.append(("closed", True)),
        ):
            panel._start_batch()
            self.pump()
        self.assertIn(("saved", "已捕获项目"), order)
        self.assertIn(("controls", False), order)
        self.assertLess(order.index(("saved", "已捕获项目")), order.index(("closed", True)))

    def test_failed_archive_hook_does_not_discard_successful_graph(self):
        self.app.record_result = lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("copy failed"))
        result = self.result()
        spec = GraphSpec("custom", "自定义图", "protein", "test", ())
        panel = LegacyGraphPanel(self.app, self.app, catalog=lambda: (spec,),
                                 runner=lambda *_args, **_kwargs: result)
        panel._start()
        self.pump()
        self.assertIs(panel.result, result)
        self.assertIsNone(panel.result_entry)
        self.assertIn("完成", panel.status_var.get())

    def test_dataset_inference_covers_joint_site_and_external(self):
        self.assertEqual(_result_dataset(source_kind="protein+acetyl"), "联合")
        self.assertEqual(_result_dataset(module_key="site_count", source_kind="external"), "乙酰化组")
        self.assertEqual(_result_dataset(source_kind="external_pair"), "其他")
        self.assertEqual(_result_dataset(module_key="enzyme_scatter_acetyl", source_kind="external"), "乙酰化组")
        self.assertEqual(_result_dataset(module_key="enzyme_scatter_protein", source_kind="external"), "蛋白组")
        actual = RunResult(self.output, {"dataset": "acetyl"}, {}, "")
        self.assertEqual(_result_dataset(actual, source_kind="protein"), "乙酰化组")


if __name__ == "__main__":
    unittest.main()
