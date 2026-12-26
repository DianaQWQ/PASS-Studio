"""Adapter routing and batch recovery without rerunning heavy renderers."""

from __future__ import annotations

import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from app import data_workflow as workflow
from app.graphs import GraphParameter, GraphSource, catalog
from app.proteomics import PipelineError, RunResult


class DatasetWorkflowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.adapters = dict(workflow._ADAPTERS)
        self.charts = dict(workflow._CHART_REGISTRY)

    def tearDown(self) -> None:
        workflow._ADAPTERS.clear()
        workflow._ADAPTERS.update(self.adapters)
        workflow._CHART_REGISTRY.clear()
        workflow._CHART_REGISTRY.update(self.charts)

    def test_two_datasets_share_eight_chart_keys_and_preserve_all_legacy_parameters(self) -> None:
        self.assertEqual([s.key for s in workflow.dataset_catalog()], ["protein", "acetyl"])
        old = {s.key: s for s in catalog()}
        for dataset in workflow.dataset_catalog():
            charts = workflow.chart_catalog(dataset.key)
            self.assertEqual(tuple(s.key for s in charts), dataset.supported_charts)
            self.assertEqual([c.key for c in charts], [
                "volcano", "pca", "pearson", "rsd", "intensity_boxplot",
                "sample_detection", "heatmap_six", "heatmap_mean",
            ])
            for chart in charts:
                legacy_key = workflow.resolve_graph_key(dataset.key, chart.key)
                self.assertEqual(workflow.dataset_from_legacy_graph(legacy_key), (dataset.key, chart.key))
                self.assertEqual(workflow.chart_parameters(dataset.key, chart.key), old[legacy_key].parameters)
        self.assertEqual([s.key for s in workflow.chart_catalog("protein")],
                         [s.key for s in workflow.chart_catalog("acetyl")])

    def test_special_catalog_keeps_joint_and_external_workflows(self) -> None:
        special = {s.key for s in workflow.special_chart_catalog()}
        self.assertEqual(special, {s.key for s in catalog()} - workflow._SINGLE_DATASET_LEGACY_KEYS)
        self.assertIn("nine_quadrant", special)
        self.assertIn("go_bubble", special)
        self.assertIsNone(workflow.dataset_from_legacy_graph("nine_quadrant"))

    def test_existing_runner_receives_correct_source_and_dataset_defaults(self) -> None:
        event = threading.Event()
        for dataset in ("protein", "acetyl"):
            with self.subTest(dataset=dataset), patch.object(workflow, "run_graph") as run:
                actual = workflow.run_dataset_graph(dataset, "volcano", "selected-run", {"title": "My plot"}, event)
                self.assertIs(actual, run.return_value)
                values = {p.key: p.default for p in workflow.chart_parameters(dataset, "volcano")}
                values["title"] = "My plot"
                run.assert_called_once_with(workflow.resolve_graph_key(dataset, "volcano"),
                                            GraphSource(**{f"{dataset}_dir": "selected-run"}), values, event)

    def test_unknown_dataset_chart_and_parameter_are_rejected_before_dispatch(self) -> None:
        with patch.object(workflow, "run_graph") as run:
            for dataset, chart, settings in (("missing", "pca", {}),
                                               ("protein", "missing", {}),
                                               ("acetyl", "pca", {"typo": "1"})):
                with self.subTest(dataset=dataset, chart=chart), self.assertRaises(PipelineError):
                    workflow.run_dataset_graph(dataset, chart, "source", settings)
            run.assert_not_called()

    def test_future_ubiquitination_has_its_own_runner_and_explicit_capabilities(self) -> None:
        runner = Mock(return_value=RunResult(Path("new-output"), {}, {}, "custom"))
        parameter = GraphParameter("normalization", "Normalization", "site")
        workflow.register_dataset_adapter(workflow.DatasetSpec(
            "ubiquitin", "泛素化组", "ubiquitin_dir", ("pca",), "Independent format"
        ), runner=runner, capabilities={"pca": (parameter,)})
        event = threading.Event()
        with patch.object(workflow, "run_graph") as legacy:
            result = workflow.run_dataset_graph("ubiquitin", "pca", "ub-data", {}, event)
            self.assertEqual(result.log, "custom")
            runner.assert_called_once_with("pca", "ub-data", {"normalization": "site"}, cancel_event=event)
            legacy.assert_not_called()
        self.assertEqual([s.key for s in workflow.chart_catalog("ubiquitin")], ["pca"])
        with self.assertRaises(PipelineError):
            workflow.run_dataset_graph("ubiquitin", "volcano", "ub-data")
        with self.assertRaises(PipelineError):
            workflow.resolve_graph_key("ubiquitin", "pca")

    def test_new_dataset_cannot_masquerade_as_acetyl_or_register_incomplete_capabilities(self) -> None:
        spec = workflow.DatasetSpec("ubiquitin", "泛素化组", "acetyl_dir", ("pca",))
        with self.assertRaises(PipelineError):
            workflow.register_dataset_adapter(spec, {"pca": "acetyl_pca"})
        with self.assertRaises(PipelineError):
            workflow.register_dataset_adapter(spec, runner=Mock())
        self.assertNotIn("ubiquitin", {s.key for s in workflow.dataset_catalog()})

    def test_adapter_can_register_a_new_chart_without_adding_it_to_other_datasets(self) -> None:
        workflow.register_dataset_adapter(workflow.DatasetSpec(
            "custom", "Custom", "custom_dir", ("site_profile",)
        ), runner=Mock(), capabilities={"site_profile": workflow.ChartSpec(
            "site_profile", "Site profile", "A custom chart", (GraphParameter("bins", "Bins", "20"),)
        )})
        self.assertEqual(workflow.chart_catalog("custom")[0].key, "site_profile")
        self.assertNotIn("site_profile", {s.key for s in workflow.chart_catalog("protein")})
        with self.assertRaises(PipelineError):
            workflow.register_dataset_adapter(workflow.DatasetSpec("custom", "Again", "custom_dir", ("pca",)),
                                              runner=Mock(), capabilities={"pca": ()})


class BatchWorkflowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.source = self.root / "input"
        self.source.mkdir()
        self.input_file = self.source / "original.csv"
        self.input_file.write_text("original", encoding="utf-8")
        self.runs = self.root / "runs"
        self.runs_patch = patch.object(workflow, "RUNS_DIR", self.runs)
        self.runs_patch.start()

    def tearDown(self) -> None:
        self.runs_patch.stop()
        self.temp.cleanup()

    def result(self, key: str) -> RunResult:
        return RunResult(self.runs / key, {"status": "complete"}, {"PNG": self.runs / key / "plot.png"}, f"log {key}")

    def test_batch_continues_after_failure_and_records_defaults_parameters_and_index(self) -> None:
        progress = Mock()
        with patch.object(workflow, "run_dataset_graph", side_effect=[
            self.result("first"), PipelineError("invalid matrix", "diagnostic log"), self.result("third")
        ]) as run:
            batch = workflow.run_dataset_graphs("protein", ("volcano", "pca", "pearson"), self.source,
                                                {"volcano": {"title": "Custom"}}, progress=progress)
        self.assertEqual(run.call_count, 3)
        self.assertEqual(batch.status, "partial")
        self.assertEqual([i.status for i in batch.items], ["complete", "failed", "complete"])
        self.assertEqual(progress.call_count, 3)
        self.assertEqual(progress.call_args.args[:2], (3, 3))
        self.assertIn("diagnostic log", batch.log)
        summary = json.loads(batch.summary_file.read_text(encoding="utf-8"))
        self.assertEqual(summary["items"][1]["error"], "invalid matrix")
        parameters = json.loads((batch.run_dir / "plot_parameters.json").read_text(encoding="utf-8"))
        self.assertEqual(parameters["charts"]["volcano"]["settings"]["title"], "Custom")
        self.assertIn("font_size", parameters["charts"]["volcano"]["settings"])
        self.assertTrue((batch.run_dir / "batch_index.csv").is_file())
        self.assertTrue((batch.run_dir / "run_info.tsv").is_file())
        self.assertEqual(self.input_file.read_text(encoding="utf-8"), "original")

    def test_cancellation_during_chart_stops_queue_and_keeps_prior_success(self) -> None:
        event = threading.Event()
        def draw(dataset, chart, source, settings, cancel):
            if chart == "pca":
                event.set()
                raise PipelineError("cancelled")
            return self.result(chart)
        with patch.object(workflow, "run_dataset_graph", side_effect=draw) as run:
            batch = workflow.run_dataset_graphs("acetyl", ("volcano", "pca", "pearson"),
                                                self.source, {}, event)
        self.assertEqual(run.call_count, 2)
        self.assertEqual(batch.status, "cancelled")
        self.assertEqual([i.status for i in batch.items], ["complete", "cancelled"])
        summary = json.loads(batch.summary_file.read_text(encoding="utf-8"))
        self.assertEqual(summary["unstarted_chart_keys"], ["pearson"])

    def test_already_cancelled_batch_never_calls_renderer(self) -> None:
        event = threading.Event()
        event.set()
        with patch.object(workflow, "run_dataset_graph") as run:
            batch = workflow.run_dataset_graphs("protein", ("pca", "pearson"), self.source, {}, event)
        run.assert_not_called()
        self.assertEqual(batch.status, "cancelled")

    def test_batch_parameter_error_is_isolated_and_subsequent_chart_runs(self) -> None:
        with patch.object(workflow, "run_graph", return_value=self.result("pearson")) as run:
            batch = workflow.run_dataset_graphs("protein", ("pca", "pearson"), self.source,
                                                {"pca": {"misspelled": "1"}})
        self.assertEqual(batch.status, "partial")
        self.assertEqual(run.call_count, 1)
        self.assertIn("未知绘图参数", batch.items[0].error)

    def test_each_batch_gets_a_unique_directory_and_invalid_selection_creates_nothing(self) -> None:
        for keys in ((), ("pca", "pca"), ("missing",)):
            with self.assertRaises(PipelineError):
                workflow.run_dataset_graphs("protein", keys, self.source, {})
        self.assertTrue(all(p.suffix==".log" for p in self.runs.rglob("*") if p.is_file()))
        with patch.object(workflow, "run_dataset_graph", return_value=self.result("pca")):
            first = workflow.run_dataset_graphs("protein", ("pca",), self.source, {})
            second = workflow.run_dataset_graphs("protein", ("pca",), self.source, {})
        self.assertNotEqual(first.run_dir, second.run_dir)
        self.assertEqual(first.status, "complete")
        self.assertEqual(first.run_dir.name, '批量绘图记录')

    def test_empty_source_and_malformed_settings_fail_before_creating_output(self) -> None:
        for source in ("", "   ", None):
            with self.subTest(source=source), self.assertRaises(PipelineError):
                workflow.run_dataset_graphs("protein", ("pca",), source, {})
        for settings in ([], "wrong", {"pca": None}, {"pca": []}, {"pca": {1: "bad key"}}, {1: {}}):
            with self.subTest(settings=settings), self.assertRaises(PipelineError):
                workflow.run_dataset_graphs("protein", ("pca",), self.source, settings)
        self.assertTrue(all(p.suffix==".log" for p in self.runs.rglob("*") if p.is_file()))


if __name__ == "__main__":
    unittest.main()
