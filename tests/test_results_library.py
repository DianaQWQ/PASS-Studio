"""Storage tests use disposable local runs and never touch the user's figures."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shutil
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

try:
    from app.results_library import ResultsLibrary, native_path
except ModuleNotFoundError:
    # Permit verification of this new module before deploying it to the app.
    spec = importlib.util.spec_from_file_location(
        "results_library_under_test", Path(__file__).resolve().parents[1] / "app" / "results_library.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    ResultsLibrary = module.ResultsLibrary
    native_path = module.native_path


class ResultsLibraryTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="proms-results-library-")
        self.addCleanup(self.temporary.cleanup)
        self.library = ResultsLibrary(Path(self.temporary.name) / "项目结果")
        self.root = self.library.root.parent
        self.runs = self.root / "runs"
        # The test TEMP itself can be deeply nested. Cover Windows long paths
        # during fixture cleanup too, without changing the displayed paths.
        self.temporary.name = os.fspath(self.root)

    def result(self, name="protein-pca", *, extra=None):
        folder = self.runs / name
        folder.mkdir(parents=True)
        files = {}
        for extension, text in (("png", b"PNG-result"), ("pdf", b"PDF-result"), ("svg", b"<svg/>")):
            file = folder / ("technical_plot." + extension)
            file.write_bytes(text)
            files["图像 " + extension.upper()] = file
        (folder / "run_info.tsv").write_text("key\tvalue\nstatus\tcomplete\ndataset\tprotein\nstage\tpca\n", encoding="utf-8")
        (folder / "settings.csv").write_text("key,value\ntitle,标题\n", encoding="utf-8")
        (folder / "plot_data.csv").write_text("x,y\n1,2\n", encoding="utf-8")
        files["绘图数据 CSV"] = folder / "plot_data.csv"
        if extra:
            files.update(extra(folder))
        return SimpleNamespace(run_dir=folder, metrics={"status": "complete", "dataset": "protein"}, files=files, log="done")

    def archive(self, result, **kwargs):
        options = {"project": "毕设项目", "dataset": "protein", "title": "初次绘图", "label": "PCA 主成分图"}
        options.update(kwargs)
        return self.library.archive_result(result, **options)

    @staticmethod
    def hashes(root):
        return {path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
                for path in root.rglob("*") if path.is_file()}

    def test_constructor_and_empty_reads_do_not_create_root(self):
        self.assertFalse(self.library.root.exists())
        self.assertEqual(self.library.list_tasks(), [])
        self.assertIsNone(self.library.find_source(self.runs / "missing"))
        self.assertFalse(self.library.root.exists())
        self.assertEqual(self.library.project_folder("项目"), self.library.root / "项目")

    def test_public_native_path_reads_and_previews_very_long_output_paths(self):
        result = self.result()
        nested = self.root / ("long-parent-" + "a" * 60) / ("long-parent-" + "b" * 60)
        library = ResultsLibrary(nested)
        task = library.archive_result(result, project="长路径项目", dataset="protein", title="路径长度验证")
        png = next(image for image in task["images"] if image.endswith(".png"))
        self.assertGreater(len(png), 260)
        self.assertTrue(native_path(png).is_file())
        self.assertEqual(native_path(png).read_bytes(), b"PNG-result")
        self.assertEqual(str(native_path(png)), png)
        self.assertNotIn("\\\\?\\", png)
        self.assertEqual(library.list_tasks()[0]["status"], "complete")

    def test_archive_has_chinese_hierarchy_formats_data_and_source_chain(self):
        result = self.result()
        before = self.hashes(self.runs)
        task = self.archive(result)
        folder = Path(task["folder"])
        self.assertEqual(folder.parent, self.library.root / "毕设项目" / "蛋白组")
        self.assertIn("初次绘图", folder.name)
        self.assertEqual(Path(task["image_folder"]), folder / "图片" / "PNG")
        for extension in ("PNG", "PDF", "SVG"):
            image = folder / "图片" / extension / ("PCA 主成分图." + extension.lower())
            self.assertIn(str(image), task["images"])
            self.assertTrue(image.is_file())
        self.assertTrue((folder / "数据与参数" / "PCA 主成分图 · 绘图数据 CSV.csv").is_file())
        self.assertEqual(task["source_dirs"], [str(result.run_dir)])
        self.assertEqual(task["status"], "complete")
        self.assertEqual(self.hashes(self.runs), before)
        self.assertTrue((folder / "task.json").is_file())
        self.assertTrue((folder / "结果说明.html").is_file())
        self.assertEqual(self.library.find_source(result.run_dir)["id"], task["id"])

    def test_source_snapshots_and_input_excel_are_not_copied_output_excel_is(self):
        def extra(folder):
            (folder / "source").mkdir()
            snapshot = folder / "source" / "original.xlsx"
            snapshot.write_bytes(b"original workbook")
            raw = folder / "input.xlsx"
            raw.write_bytes(b"raw workbook")
            output = folder / "annotated_results.xlsx"
            output.write_bytes(b"output workbook")
            undeclared = folder / "unlisted.xlsx"
            undeclared.write_bytes(b"not an output")
            (folder / "credentials.json").write_text('{"secret":"must not be read"}')
            return {"原始快照": snapshot, "原始 Excel": raw, "注释结果 Excel": output}
        result = self.result(extra=extra)
        result.metrics["input_file"] = str(result.run_dir / "input.xlsx")
        before = self.hashes(self.runs)
        task = self.archive(result)
        records = task["records"][0]["files"]
        copied = {Path(record["source"]).name for record in records if record.get("copied")}
        self.assertIn("annotated_results.xlsx", copied)
        self.assertTrue(copied.isdisjoint({"original.xlsx", "input.xlsx", "unlisted.xlsx", "credentials.json"}))
        self.assertEqual(self.hashes(self.runs), before)

    def test_idempotence_survives_restart_and_corrupt_or_missing_index(self):
        result = self.result()
        task = self.archive(result, task_key="stable-version")
        (self.library.root / "index.json").write_text("{broken", encoding="utf-8")
        restarted = ResultsLibrary(self.library.root)
        again = restarted.archive_result(result, project="different", dataset="other", title="retry", task_key="stable-version")
        self.assertEqual(again["id"], task["id"])
        (self.library.root / "index.json").unlink()
        self.assertEqual(restarted.list_tasks()[0]["id"], task["id"])
        self.assertEqual(len(list(self.library.root.glob("*/*/*/task.json"))), 1)

    def test_independent_versions_and_duplicate_labels_do_not_overwrite(self):
        result = self.result()
        first = self.archive(result)
        second = self.archive(result)
        self.assertNotEqual(first["folder"], second["folder"])
        multi = self.library.archive_results([("同名图", result), ("同名图", result)],
                                            project="项目", dataset="protein", title="两张图")
        pngs = [Path(image).name for image in multi["images"] if image.endswith(".png")]
        self.assertEqual(pngs, ["同名图.png", "同名图_2.png"])
        self.assertEqual(len(self.library.list_tasks()), 3)

    def test_moved_library_rebases_outputs_preserves_sources_without_rewriting(self):
        result = self.result()
        original = self.archive(result, task_key="portable")
        before_source = self.hashes(self.runs)
        moved_root = self.root / "迁移后的成果库"
        shutil.copytree(self.library.root, moved_root)
        moved_manifest = moved_root / Path(original["folder"]).relative_to(self.library.root) / "task.json"
        manifest_bytes = moved_manifest.read_bytes()
        shutil.rmtree(self.library.root)
        moved = ResultsLibrary(moved_root)
        task = moved.list_tasks()[0]
        self.assertEqual(task["id"], original["id"])
        self.assertTrue(Path(task["folder"]).is_relative_to(moved_root))
        self.assertTrue(all(type(self.root)(image).is_file() for image in task["images"]))
        self.assertTrue(Path(task["image_folder"]).is_relative_to(moved_root))
        copied = [file for record in task["records"] for file in record["files"] if file.get("copied")]
        self.assertTrue(all(type(self.root)(file["path"]).is_file() for file in copied))
        self.assertEqual(task["source_dirs"], [str(result.run_dir)])
        self.assertEqual(moved.find_source(result.run_dir)["id"], task["id"])
        repeated = moved.archive_result(result, project="p", dataset="d", title="retry", task_key="portable")
        self.assertEqual(repeated["id"], task["id"])
        self.assertEqual(len(moved.list_tasks()), 1)
        self.assertEqual(moved_manifest.read_bytes(), manifest_bytes)
        self.assertEqual(self.hashes(self.runs), before_source)

    def test_concurrent_instances_use_one_task_for_same_key_without_losing_others(self):
        result = self.result()
        def save(index):
            instance = ResultsLibrary(self.library.root)
            return instance.archive_result(result, project="并发项目", dataset="protein", title="并发任务", task_key="shared" if index < 8 else str(index))
        with ThreadPoolExecutor(max_workers=6) as executor:
            tasks = list(executor.map(save, range(12)))
        self.assertEqual(len({task["id"] for task in tasks[:8]}), 1)
        self.assertEqual(len(self.library.list_tasks()), 5)
        self.assertEqual(len(json.loads((self.library.root / "index.json").read_text(encoding="utf-8"))["tasks"]), 5)
        self.assertFalse(list(self.library.root.glob("*/*/.pending-*")))

    def test_missing_declared_output_is_visible_and_not_complete(self):
        result = self.result()
        result.files["缺少输出"] = result.run_dir / "missing.png"
        task = self.archive(result)
        self.assertEqual(task["status"], "partial")
        self.assertTrue(any("missing.png" in warning for warning in task["warnings"]))
        self.assertEqual(ResultsLibrary(self.library.root).list_tasks()[0]["status"], "partial")

    def test_copy_failure_has_no_published_task_or_index_entry(self):
        result = self.result()
        target = self.library.__class__.__module__ + ".shutil.copyfile"
        with patch(target, side_effect=OSError("disk failure")):
            with self.assertRaisesRegex(OSError, "disk failure"):
                self.archive(result)
        self.assertEqual(self.library.list_tasks(), [])
        self.assertFalse(list(self.library.root.glob("*/*/.pending-*")))

    def test_html_escapes_text_and_encodes_image_links(self):
        task = self.archive(self.result(), project='项目<script>alert(1)</script>', title='<img src=x onerror="bad">', label="图#1")
        report = (type(self.root)(task["folder"]) / "结果说明.html").read_text(encoding="utf-8")
        self.assertEqual(report.count("<script>"), 1)
        self.assertIn("项目&lt;script&gt;alert(1)&lt;/script&gt;", report)
        self.assertNotIn('<img src=x onerror="bad">', report)
        self.assertIn("&lt;img", report)
        self.assertIn("%23", report)
        self.assertEqual(task["name_mapping"]["title"], '<img src=x onerror="bad">')

    def test_reserved_invalid_names_and_sanitization_collisions(self):
        result = self.result()
        first = self.archive(result, project="CON", dataset="组:一", title="A/B")
        second = self.archive(result, project="CON", dataset="组?一", title="A?B")
        self.assertNotEqual(Path(first["folder"]).parent, Path(second["folder"]).parent)
        self.assertNotEqual(self.library.project_folder("A/B"), self.library.project_folder("A?B"))
        self.assertNotEqual(self.library.project_folder("CON").name.upper(), "CON")
        for task in (first, second):
            for component in Path(task["folder"]).relative_to(self.library.root).parts:
                self.assertFalse(set('<>:"/\\|?*') & set(component))

    def test_dataset_aliases_share_chinese_folder_and_filter_custom_values_survive(self):
        result = self.result()
        english = self.archive(result, dataset="protein")
        chinese = self.archive(result, dataset="蛋白组")
        self.assertEqual(english["dataset"], "protein")
        self.assertEqual(chinese["dataset"], "protein")
        self.assertEqual(Path(english["folder"]).parent, Path(chinese["folder"]).parent)
        self.assertEqual(Path(chinese["folder"]).parent.name, "蛋白组")
        self.assertEqual(len(self.library.list_tasks(dataset="protein")), 2)
        self.assertEqual(len(self.library.list_tasks(dataset="蛋白组")), 2)
        acetyl = self.archive(result, dataset="乙酰化组")
        self.assertEqual(acetyl["dataset"], "acetyl")
        self.assertEqual(Path(acetyl["folder"]).parent.name, "乙酰化组")
        custom = self.archive(result, dataset="新数据集 A")
        self.assertEqual(custom["dataset"], "新数据集 A")
        self.assertEqual(len(self.library.list_tasks(dataset="新数据集 A")), 1)

    def test_filters_newest_order_and_missing_after_restart(self):
        first = self.archive(self.result("first"), project="一", title="早期 PCA")
        second = self.archive(self.result("second"), project="二", dataset="acetyl", title="晚期热图")
        self.assertEqual(self.library.list_tasks()[0]["id"], second["id"])
        self.assertEqual([task["id"] for task in self.library.list_tasks(project="一", query="pca")], [first["id"]])
        self.assertEqual([task["id"] for task in self.library.list_tasks(dataset="acetyl")], [second["id"]])
        for image in second["images"]:
            Path(image).unlink()
        self.assertEqual(ResultsLibrary(self.library.root).list_tasks()[0]["status"], "missing")

    def test_legacy_only_indexes_marked_immediate_runs_preserves_every_byte(self):
        result = self.result()
        ignored = self.runs / "unmarked" / "nested"
        ignored.mkdir(parents=True)
        (ignored / "run_info.tsv").write_text("key\tvalue\nstatus\tcomplete\n")
        (self.runs / "unmarked" / "secret.txt").write_text("do not inspect")
        before = self.hashes(self.runs)
        self.assertEqual(self.library.import_legacy(self.runs), 1)
        task = self.library.list_tasks()[0]
        self.assertTrue(task["legacy"])
        self.assertEqual(task["folder"], str(result.run_dir))
        self.assertEqual(task["dataset"], "protein")
        self.assertEqual(task["title"], "PCA 主成分图")
        self.assertEqual(task["image_folder"], str(result.run_dir))
        self.assertEqual(len(task["images"]), 3)
        self.assertEqual(ResultsLibrary(self.library.root).import_legacy(self.runs), 0)
        self.assertEqual(self.hashes(self.runs), before)
        self.assertFalse(list(self.library.root.rglob("*.png")))

    def test_bad_legacy_record_remains_browsable_as_missing(self):
        broken = self.runs / "broken"
        broken.mkdir(parents=True)
        (broken / "run_info.tsv").write_text("wrong columns\nbroken", encoding="utf-8")
        self.assertEqual(self.library.import_legacy(self.runs), 1)
        task = self.library.list_tasks()[0]
        self.assertEqual(task["status"], "missing")
        self.assertTrue(any("运行记录无法读取" in warning for warning in task["warnings"]))

    def test_new_multi_chart_batch_is_not_reimported_as_legacy(self):
        result = self.result()
        batch = self.runs / "plot-batch-current"
        batch.mkdir()
        (batch / "run_info.tsv").write_text("key\tvalue\nstage\tplot_batch\nstatus\tcomplete\n", encoding="utf-8")
        self.archive(result, task_key=str(batch))
        self.assertEqual(self.library.import_legacy(self.runs), 0)
        self.assertEqual(len(self.library.list_tasks()), 1)

    def test_legacy_accepts_software_folder_runs_folder_and_single_marked_run(self):
        first = self.result("first")
        self.assertEqual(self.library.import_legacy(self.root), 1)
        self.assertIsNotNone(self.library.find_source(first.run_dir))
        self.assertEqual(self.library.import_legacy(self.runs), 0)
        second = self.result("second")
        self.assertEqual(self.library.import_legacy(second.run_dir), 1)
        self.assertEqual(self.library.import_legacy(self.root), 0)
        self.assertEqual(len(self.library.list_tasks()), 2)

    def test_batch_legacy_missing_and_external_references_are_visible(self):
        result = self.result()
        batch = self.runs / "batch-001"
        batch.mkdir()
        outside = self.root / "outside"
        outside.mkdir()
        (outside / "credentials.png").write_bytes(b"private")
        summary = {"status": "complete", "dataset_key": "protein", "items": [
            {"chart_key": "pca", "status": "complete", "result": {"run_dir": str(result.run_dir), "metrics": {}, "files": {"Missing PDF": str(result.run_dir / "gone.pdf")}}},
            {"chart_key": "rsd", "status": "complete", "result": {"run_dir": str(self.runs / "absent"), "metrics": {}}},
            {"chart_key": "outside", "status": "complete", "result": {"run_dir": str(outside)}},
            {"chart_key": "failed", "status": "failed", "error": "No input", "result": None},
            {"chart_key": "bad", "status": "complete", "result": {"run_dir": []}},
        ]}
        (batch / "batch_summary.json").write_text(json.dumps(summary), encoding="utf-8")
        before = self.hashes(self.runs)
        self.library.import_legacy(self.runs)
        task = self.library.find_source(batch)
        self.assertEqual(task["status"], "partial")
        self.assertTrue(any("gone.pdf" in warning for warning in task["warnings"]))
        self.assertTrue(any("absent" in warning for warning in task["warnings"]))
        self.assertTrue(any("目录之外" in warning for warning in task["warnings"]))
        self.assertFalse(any("credentials" in image for image in task["images"]))
        self.assertEqual(self.hashes(self.runs), before)

    def test_empty_archive_is_rejected_without_creating_files(self):
        with self.assertRaisesRegex(ValueError, "没有可保存"):
            self.library.archive_results([], project="p", dataset="d", title="t")
        self.assertFalse(self.library.root.exists())


if __name__ == "__main__":
    unittest.main()
