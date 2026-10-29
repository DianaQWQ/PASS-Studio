"""Project preferences, restart discovery and results preview integration."""

from __future__ import annotations

import csv
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

import app.main as main
import app.results_history_ui as history
from app.proteomics import RunResult
from app.results_library import ResultsLibrary, native_path


class ResultsHistoryUITests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory(prefix="proms-results-history-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.runs_patch = patch.object(main, "RUNS_DIR", self.root / "runs")
        self.runs_patch.start()
        self.addCleanup(self.runs_patch.stop)
        self.apps = []
        self.addCleanup(self._destroy_apps)

    def _destroy_apps(self) -> None:
        for app in self.apps:
            try:
                if app.winfo_exists():
                    app.destroy()
            except main.tk.TclError:
                pass

    def _app(self):
        app = main.ProMSApp()
        app.withdraw()
        self.apps.append(app)
        return app

    def _result(self, name: str, dataset: str = "protein") -> RunResult:
        folder = self.root / "runs" / name
        folder.mkdir(parents=True)
        png = folder / "graph.png"
        Image.new("RGB", (1600, 1000), "white").save(png)
        data = folder / "plot_data.csv"
        data.write_text("group,value\nexample,1\n", encoding="utf-8")
        info = {"status": "complete", "module": "graph", "dataset": dataset}
        with (folder / "run_info.tsv").open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle, delimiter="\t")
            writer.writerow(("key", "value"))
            writer.writerows(info.items())
        return RunResult(folder, info, {"PNG": png, "数据": data}, "complete")

    def test_initialization_only_reads_preferences_and_writes_no_outputs(self):
        app = self._app()
        self.assertEqual(app.project_name_var.get(), "默认项目")
        self.assertEqual(app.results_library.root, self.root / "项目结果")
        self.assertFalse((self.root / "runs").exists())
        self.assertFalse((self.root / "项目结果").exists())
        self.assertFalse((self.root / "workspace-settings.json").exists())
        self.assertNotIn("history", app.nav_buttons)

    def test_deep_library_image_remains_previewable(self):
        app = self._app()
        deep = self.root / ("deep-" + "a" * 65) / ("deep-" + "b" * 65)
        self.addCleanup(lambda: shutil.rmtree(native_path(deep), ignore_errors=True))
        app.results_library = ResultsLibrary(deep)
        entry = app.record_result(self._result("deep-source"), dataset="protein", title="深层路径成果")
        self.assertIsNotNone(entry)
        self.assertGreater(len(entry["images"][0]), 260)
        app.show_advanced_results()
        app.update()
        self.assertEqual(app.history_panel.selected_entry["id"], entry["id"])
        self.assertIsNotNone(app.history_panel.preview.image_path)
        self.assertTrue(app.history_panel.preview.image_path.is_file())

    def test_legacy_task_can_be_organized_without_changing_original(self):
        app = self._app()
        result = self._result("old-pca")
        original = result.files["PNG"].read_bytes()
        app.show_advanced_results()
        panel = app.history_panel
        panel.import_legacy()
        self.assertTrue(panel.selected_entry["legacy"])
        panel.organize_legacy()
        archived = panel.selected_entry
        self.assertFalse(archived["legacy"])
        self.assertEqual(archived["project"], "默认项目")
        self.assertEqual(native_path(archived["images"][0]).read_bytes(), original)
        self.assertEqual(result.files["PNG"].read_bytes(), original)
        self.assertTrue(native_path(archived["image_folder"]).is_dir())

    def test_history_lists_named_figures_instead_of_format_duplicates(self):
        app = self._app()
        result = self._result('named')
        metrics = {**result.metrics, 'stage':'graph_matrix', 'module':'graph_matrix', 'kind':'heatmap_mean'}
        with (result.run_dir / 'run_info.tsv').open('w', encoding='utf-8', newline='') as stream:
            writer = csv.writer(stream, delimiter='\t')
            writer.writerow(('key','value'))
            writer.writerows(metrics.items())
        for extension in ('pdf','svg'):
            path = result.run_dir / ('graph.' + extension)
            path.write_bytes(extension.encode())
            result.files[extension.upper()] = path
        result = RunResult(result.run_dir, metrics, result.files, '')
        app.record_result(result, dataset='protein', title='热图')
        panel = app.show_advanced_results()
        app.update()
        self.assertEqual(panel.image_list.size(), 1)
        self.assertIn('差异热图_组均值', panel.image_list.get(0))
        self.assertIn('两组', panel.caption_var.get())
        selected = panel.task_tree.selection()[0]
        self.assertEqual(int(panel.task_tree.item(selected, 'values')[-1]), 1)
        self.assertEqual(str(panel.format_buttons['.svg'].cget('state')), 'normal')

    def test_frozen_defaults_are_stable_user_paths_without_creating_them(self):
        user_home = self.root / "user"
        local = self.root / "local-appdata"
        settings, library = main._workspace_paths(
            self.root / "version-one" / "runs", frozen=True,
            home=user_home, local_appdata=local,
        )
        next_version = main._workspace_paths(
            self.root / "version-two" / "runs", frozen=True,
            home=user_home, local_appdata=local,
        )
        self.assertEqual(settings, local / "ProMS PASS" / "workspace-settings.json")
        self.assertEqual(library, user_home / "Documents" / "ProMS PASS 结果")
        self.assertEqual((settings, library), next_version)
        self.assertFalse(user_home.exists())
        self.assertFalse(local.exists())

    def test_preferences_and_saved_tasks_survive_app_restart(self):
        app = self._app()
        app.project_name_var.set("课题 A")
        self.assertTrue(app._save_project())
        custom_root = self.root / "my-results"
        custom_root.mkdir()
        with patch.object(main.filedialog, "askdirectory", return_value=str(custom_root)):
            self.assertTrue(app.choose_results_root())
        source = self._result("protein-example")
        entry = app.record_result(source, dataset="protein", title="火山图", label="火山图")
        self.assertIsNotNone(entry)
        app.destroy()
        reopened = self._app()
        self.assertEqual(reopened.project_name_var.get(), "课题 A")
        self.assertEqual(reopened.results_library.root, custom_root)
        reopened.show_advanced_results()
        panel = reopened.history_panel
        self.assertEqual(len(panel.task_tree.get_children()), 1)
        self.assertEqual(panel.selected_entry["id"], entry["id"])
        self.assertTrue(panel.preview.image_path.is_file())

    def test_starting_with_unsaved_project_restores_that_project_after_restart(self):
        app = self._app()
        app.project_name_var.set("直接运行的课题")
        self.assertEqual(app.capture_project(), "直接运行的课题")
        entry = app.record_result(self._result("unsaved-project"), dataset="protein", title="图形")
        app.destroy()
        reopened = self._app()
        self.assertEqual(reopened.project_name_var.get(), "直接运行的课题")
        reopened.show_advanced_results()
        self.assertEqual(reopened.history_panel.selected_entry["id"], entry["id"])

    def test_history_filters_preview_and_missing_image_message(self):
        app = self._app()
        app.project_name_var.set("A")
        first = app.record_result(self._result("one"), dataset="protein", title="火山图")
        app.record_result(self._result("two", "acetyl"), dataset="acetyl", title="PCA")
        app.record_result(self._result("three"), dataset="protein", title="其他项目", project="B")
        app.show_advanced_results()
        panel = app.history_panel
        self.assertEqual(len(panel.task_tree.get_children()), 2)
        panel.query_var.set("火山图")
        panel.refresh()
        self.assertEqual(len(panel.task_tree.get_children()), 1)
        self.assertEqual(panel.selected_entry["id"], first["id"])
        # Give the existing zoom widget real geometry, then exercise its controls.
        app.deiconify()
        app.update()
        fitted_scale = panel.preview.scale
        panel.preview.zoom_in()
        app.update()
        self.assertGreater(panel.preview.scale, fitted_scale)
        panel.preview.actual_size()
        self.assertAlmostEqual(panel.preview.scale, 1.0)
        image_path = panel.preview.image_path
        image_path.unlink()
        panel.refresh()
        self.assertIsNone(panel.preview.image_path)
        self.assertIn("缺失", panel.detail_var.get())
        panel.query_var.set("")
        panel.current_project_only.set(False)
        panel.refresh()
        self.assertEqual(len(panel.task_tree.get_children()), 3)
        panel.dataset_var.set("乙酰化组")
        panel.refresh()
        self.assertEqual(len(panel.task_tree.get_children()), 1)
        self.assertEqual(panel.selected_entry["dataset"], "acetyl")

    def test_archive_uses_task_project_snapshot_and_failure_keeps_source(self):
        app = self._app()
        app.project_name_var.set("运行项目")
        app.capture_project()
        app.running = True
        app.project_name_var.set("后来输入")
        self.assertFalse(app._save_project())
        result = self._result("snapshot")
        entry = app.record_result(result, dataset="protein", title="快照")
        self.assertEqual(entry["project"], "运行项目")
        before = result.files["PNG"].read_bytes()
        with patch.object(app.results_library, "archive_results", side_effect=OSError("disk full")):
            self.assertIsNone(app.record_result(result, dataset="protein", title="仍然完成"))
        self.assertEqual(before, result.files["PNG"].read_bytes())
        self.assertIn("历史记录更新失败", app.workspace_notice_var.get())
        app.running = False

    def test_result_directory_redirects_but_original_directory_action_does_not(self):
        app = self._app()
        result = self._result("redirect")
        entry = app.record_result(result, dataset="protein", title="图形")
        with patch.object(app, "_open_raw_path") as opener:
            app._open_path(result.run_dir)
            opener.assert_called_once_with(Path(entry["image_folder"]))
        app.show_advanced_results()
        panel = app.history_panel
        with patch.object(app, "_open_raw_path") as opener:
            panel._open_source()
            opener.assert_called_once_with(result.run_dir)

    def test_legacy_import_indexes_without_moving_or_changing_original(self):
        result = self._result("old-run")
        original = {path.name: path.read_bytes() for path in result.run_dir.iterdir()}
        app = self._app()
        app.show_advanced_results()
        # Legacy records can use their own historical project label.
        panel = app.history_panel
        panel.import_legacy()
        self.assertFalse(panel.current_project_only.get())
        entries = list(panel.entries.values())
        self.assertEqual(len(entries), 1)
        self.assertTrue(entries[0]["legacy"])
        self.assertEqual(Path(entries[0]["folder"]), result.run_dir)
        self.assertEqual(original, {path.name: path.read_bytes() for path in result.run_dir.iterdir()})
        panel.import_legacy()
        self.assertEqual(len(panel.entries), 1)

    def test_preprocess_completion_archives_data_and_summary_as_one_task(self):
        app = self._app()
        app.project_name_var.set("预处理课题")
        app.capture_project()
        app.running = True
        app.active_task_title = "蛋白组预处理 · example"
        result = self._result("preprocess-data")
        chart = self._result("preprocess-summary")
        summary = RunResult(chart.run_dir, chart.metrics,
                            {"上下调柱状图 PNG": chart.files["PNG"]}, "summary")
        app.after_cancel(app.poll_after_id)
        app.events.put(("preprocess", "complete", (result, summary)))
        app._poll_events()
        tasks = app.results_library.list_tasks(project="预处理课题")
        self.assertEqual(len(tasks), 1)
        self.assertEqual(set(tasks[0]["source_dirs"]), {str(result.run_dir), str(summary.run_dir)})
        self.assertEqual(app.preprocess_dir_var.get(), str(result.run_dir))
        self.assertFalse(app.running)
        self.assertEqual(str(app.project_name_entry.cget("state")), "normal")
        self.assertEqual(app.preview.image_path, summary.files["上下调柱状图 PNG"])

    def test_preprocess_finished_result_is_archived_before_close(self):
        app = self._app()
        app.capture_project()
        app.running = True
        app.close_after_cancel = True
        result = self._result("completed-before-close")
        app.after_cancel(app.poll_after_id)
        app.events.put(("preprocess", "complete", (result, RuntimeError("summary failed"))))
        with patch.object(app, "destroy") as closed:
            app._poll_events()
        closed.assert_called_once()
        tasks = app.results_library.list_tasks(project="默认项目")
        self.assertEqual(len(tasks), 1)
        self.assertEqual(tasks[0]["status"], "partial")

    def test_user_can_select_previous_versions_runs_without_copying_images(self):
        result = self._result("previous-version")
        app = self._app()
        app.runs_dir = self.root / "new-version" / "runs"
        app.show_advanced_results()
        panel = app.history_panel
        self.assertEqual(len(panel.entries), 0)
        with patch.object(history.filedialog, "askdirectory", return_value=str(result.run_dir.parent)):
            panel.choose_legacy_root()
        self.assertEqual(len(panel.entries), 1)
        self.assertTrue(panel.selected_entry["legacy"])
        self.assertEqual(panel.preview.image_path, result.files["PNG"])
        self.assertFalse(panel.current_project_only.get())

    def test_global_location_changes_future_outputs_and_refreshes_existing_history(self):
        app = self._app()
        old = app.record_result(self._result("old-location"), dataset="protein", title="旧图")
        original = native_path(old["images"][0]).read_bytes()
        app.show_advanced_results()
        panel = app.history_panel
        app._show_page("gallery")
        selected = self.root / "自定义成果"
        selected.mkdir()
        with patch.object(main.filedialog, "askdirectory", return_value=str(selected)):
            app.results_location_button.invoke()
        self.assertEqual(app.results_root_var.get(), str(selected))
        self.assertEqual(panel.library_path_var.get(), str(selected))
        self.assertEqual(panel.entries, {})
        self.assertEqual(native_path(old["images"][0]).read_bytes(), original)
        entry = app.record_result(self._result("new-location"), dataset="protein", title="新图")
        self.assertTrue(native_path(entry["folder"]).is_relative_to(selected))
        self.assertEqual(len(panel.entries), 1)
        app.destroy()
        reopened = self._app()
        self.assertEqual(reopened.results_root_var.get(), str(selected))
        reopened.show_advanced_results()
        self.assertEqual(reopened.history_panel.selected_entry["id"], entry["id"])

    def test_location_cancel_busy_and_preference_failure_preserve_current_root(self):
        app = self._app()
        initial = app.results_library.root
        with patch.object(main.filedialog, "askdirectory", return_value=""):
            self.assertFalse(app.choose_results_root())
        self.assertFalse(app.workspace_settings_path.exists())
        app.capture_project()
        app.running = True
        with patch.object(main.filedialog, "askdirectory") as dialog:
            self.assertFalse(app.choose_results_root())
            dialog.assert_not_called()
        self.assertEqual(str(app.results_location_button.cget("state")), "disabled")
        app.running = False
        app._set_project_controls(False)
        with patch.object(main.filedialog, "askdirectory", return_value=str(self.root / "other")), \
             patch.object(app, "_write_workspace_settings", side_effect=OSError("disk unavailable")):
            self.assertFalse(app.choose_results_root())
        self.assertEqual(app.results_library.root, initial)
        self.assertEqual(app.results_root_var.get(), str(initial))
        self.assertEqual(str(app.results_location_button.cget("state")), "normal")

    def test_location_selector_stays_visible_at_minimum_window_size(self):
        app = self._app()
        app.geometry("1200x720")
        app.deiconify()
        for page in ("preprocess", "gallery", "presets", "history"):
            app._show_page(page)
            app.update()
            button = app.results_location_button
            self.assertTrue(button.winfo_viewable(), page)
            self.assertGreaterEqual(button.winfo_rootx(), app.winfo_rootx(), page)
            self.assertLessEqual(button.winfo_rootx() + button.winfo_width(),
                                 app.winfo_rootx() + app.winfo_width(), page)
            self.assertLessEqual(button.winfo_rooty() + button.winfo_height(),
                                 app.winfo_rooty() + app.winfo_height(), page)
            self.assertGreater(app.page_body.winfo_height(), 400, page)


if __name__ == "__main__":
    unittest.main()
