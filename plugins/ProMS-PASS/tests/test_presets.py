"""Behavioral checks for the preset batch orchestrator.

The R pipelines are replaced with small in-memory stand-ins.  These tests
exercise orchestration and saved run records without processing workbooks.
"""

from __future__ import annotations

import csv
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from app import presets
from app.proteomics import PipelineError, RunResult


class PresetBatchTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="proms-preset-test-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        for key, folder in (
            ("RUNS_DIR", self.root / "runs"),
            ("PRESETS_DIR", self.root / "presets"),
        ):
            context = patch.object(presets, key, folder)
            context.start()
            self.addCleanup(context.stop)
        self.protein = self._file("protein.xlsx")
        self.ace = self._file("acetyl.xlsx")
        self.design = self._file("design.csv")
        # These orchestration tests isolate rendering just as they isolate R.
        context = patch.object(presets, "render_preprocess_summary", side_effect=self._summary)
        context.start()
        self.addCleanup(context.stop)

    def _summary(self, source, dataset, *, sample_qc=(), cancel_event=None):
        folder = self.root / (source.run_dir.name + "-summary")
        folder.mkdir(exist_ok=True)
        data = folder / "plot_data.csv"
        data.write_text("group,count\nUp,1\nDown,2\n", encoding="utf-8")
        return RunResult(folder, {"stage":"summary_bar", "dataset":dataset, "status":"complete"},
                         {"柱状图数据":data}, "")

    def _file(self, name: str) -> Path:
        path = self.root / name
        path.write_bytes(b"fixture")
        return path

    def _preset(self, *stages: str, name: str = "Example") -> presets.WorkflowPreset:
        return presets.WorkflowPreset(
            name=name,
            stages=stages,
            design_file=str(self.design),
            analysis={"case_group": "SCRaV", "control_group": "Con"},
            plot={"title": "Test plot"},
            acetyl_plot={"title": "Acetyl plot"},
        )

    def _result(self, stage: str) -> RunResult:
        folder = self.root / f"fake-{stage}"
        folder.mkdir(exist_ok=True)
        centered = folder / "pro_centered.xlsx"
        if stage == "preprocess":
            centered.touch()
        return RunResult(
            run_dir=folder,
            metrics={"stage": stage, "status": "complete"},
            files={"中心化结果表": centered} if stage == "preprocess" else {},
            log="",
        )

    def test_combined_workflow_orders_stages_and_passes_outputs(self) -> None:
        """The dependent stages must consume this row's preprocessing output."""
        called: list[tuple[str, tuple[object, ...]]] = []
        preprocess_result = self._result("preprocess")

        def preprocess(*args: object, **_kwargs: object) -> RunResult:
            called.append(("preprocess", args))
            return preprocess_result

        def volcano(*args: object, **_kwargs: object) -> RunResult:
            called.append(("volcano", args))
            return self._result("volcano")

        def acetyl(*args: object, **_kwargs: object) -> RunResult:
            called.append(("acetyl", args))
            return self._result("acetyl")

        def acetyl_volcano(*args: object, **_kwargs: object) -> RunResult:
            called.append(("acetyl_volcano", args))
            return self._result("acetyl_volcano")

        with (
            patch.object(presets, "run_preprocess", side_effect=preprocess),
            patch.object(presets, "run_volcano", side_effect=volcano),
            patch.object(presets, "run_acetyl_preprocess", side_effect=acetyl),
            patch.object(presets, "run_acetyl_volcano", side_effect=acetyl_volcano),
        ):
            result = presets.run_batch(
                self._preset("preprocess", "acetyl", "volcano", "acetyl_volcano"),
                [presets.BatchItem(label="A", protein_file=str(self.protein),
                                   ace_file=str(self.ace))],
            )

        self.assertEqual(result.status, "complete")
        self.assertEqual([stage for stage, _ in called],
                         ["preprocess", "acetyl", "volcano", "acetyl_volcano"])
        self.assertEqual(Path(called[0][1][0]), self.protein)
        self.assertEqual(Path(called[1][1][0]), self.ace)
        self.assertEqual(Path(called[1][1][1]),
                         preprocess_result.files["中心化结果表"])
        self.assertEqual(Path(called[2][1][0]), preprocess_result.run_dir)
        self.assertEqual(Path(called[3][1][0]), self.root / "fake-acetyl")
        self.assertEqual(called[3][1][1], {"title": "Acetyl plot"})
        self.assertEqual(set(result.items[0].stage_results),
                         {"preprocess", "preprocess_summary", "acetyl", "acetyl_summary", "volcano", "acetyl_volcano"})
        self.assertTrue(result.summary_file.is_file())
        self.assertTrue((result.run_dir / "run_info.tsv").is_file())
        self.assertTrue((result.run_dir / "preset.json").is_file())

    def test_failure_is_recorded_and_next_row_runs(self) -> None:
        first = self._file("first.xlsx")
        second = self._file("second.xlsx")
        seen: list[Path] = []

        def preprocess(source: str, *_args: object, **_kwargs: object) -> RunResult:
            seen.append(Path(source))
            if Path(source) == first:
                raise PipelineError("synthetic failure")
            return self._result("preprocess")

        with patch.object(presets, "run_preprocess", side_effect=preprocess):
            result = presets.run_batch(
                self._preset("preprocess"),
                [presets.BatchItem(label="fails", protein_file=str(first)),
                 presets.BatchItem(label="succeeds", protein_file=str(second))],
            )

        self.assertEqual(seen, [first, second])
        self.assertEqual(result.status, "partial")
        self.assertEqual([item.status for item in result.items],
                         ["failed", "complete"])
        self.assertEqual(result.items[0].failed_stage, "preprocess")
        self.assertIn("synthetic failure", result.items[0].error)
        with result.summary_file.open("r", encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(len(rows), 2)
        self.assertEqual([(row["index"], row["label"], row["status"])
                          for row in rows],
                         [("1", "fails", "failed"),
                          ("2", "succeeds", "complete")])
        self.assertEqual(rows[0]["failed_stage"], "preprocess")
        self.assertIn("synthetic failure", rows[0]["error"])
        self.assertEqual(rows[1]["preprocess_run_dir"],
                         str(result.items[1].stage_results["preprocess"].run_dir))

    def test_volcano_failure_does_not_block_independent_acetyl_stage(self) -> None:
        """A protein plot failure must leave the acetyl plot branch intact."""
        preprocess_result = self._result("preprocess")
        acetyl_result = self._result("acetyl")
        seen: list[str] = []

        def preprocess(*_args: object, **_kwargs: object) -> RunResult:
            seen.append("preprocess")
            return preprocess_result

        def volcano(*_args: object, **_kwargs: object) -> RunResult:
            seen.append("volcano")
            raise PipelineError("synthetic plot failure")

        def acetyl(*args: object, **_kwargs: object) -> RunResult:
            seen.append("acetyl")
            self.assertEqual(Path(args[1]),
                             preprocess_result.files["中心化结果表"])
            return acetyl_result

        def acetyl_volcano(*args: object, **_kwargs: object) -> RunResult:
            seen.append("acetyl_volcano")
            self.assertEqual(Path(args[0]), acetyl_result.run_dir)
            return self._result("acetyl_volcano")

        with (
            patch.object(presets, "run_preprocess", side_effect=preprocess),
            patch.object(presets, "run_volcano", side_effect=volcano),
            patch.object(presets, "run_acetyl_preprocess", side_effect=acetyl),
            patch.object(presets, "run_acetyl_volcano", side_effect=acetyl_volcano),
        ):
            result = presets.run_batch(
                self._preset("preprocess", "acetyl", "volcano", "acetyl_volcano"),
                [presets.BatchItem(label="one", protein_file=str(self.protein),
                                   ace_file=str(self.ace))],
            )

        self.assertEqual(seen, ["preprocess", "acetyl", "volcano", "acetyl_volcano"])
        self.assertEqual(result.status, "partial")
        self.assertEqual(result.items[0].status, "partial")
        self.assertEqual(result.items[0].failed_stage, "volcano")
        self.assertIn("synthetic plot failure", result.items[0].error)
        self.assertEqual(set(result.items[0].stage_results),
                         {"preprocess", "preprocess_summary", "acetyl", "acetyl_summary", "acetyl_volcano"})
        summary = result.summary_file.read_text(encoding="utf-8-sig")
        self.assertIn(str(acetyl_result.run_dir), summary)

    def test_acetyl_failure_only_blocks_its_plot_even_with_old_result_path(self) -> None:
        """A stale acetyl directory cannot replace a failed fresh result."""
        old_acetyl = self.root / "old-acetyl"
        old_acetyl.mkdir()
        with (
            patch.object(presets, "run_preprocess", return_value=self._result("preprocess")),
            patch.object(presets, "run_acetyl_preprocess",
                         side_effect=PipelineError("acetyl failed")),
            patch.object(presets, "run_volcano", return_value=self._result("volcano")) as volcano,
            patch.object(presets, "run_acetyl_volcano") as acetyl_volcano,
        ):
            result = presets.run_batch(
                self._preset("preprocess", "acetyl", "volcano", "acetyl_volcano"),
                [presets.BatchItem(label="A", protein_file=str(self.protein),
                                   ace_file=str(self.ace), acetyl_dir=str(old_acetyl))],
            )
        volcano.assert_called_once()
        acetyl_volcano.assert_not_called()
        self.assertEqual(result.items[0].failed_stage, "acetyl")
        self.assertEqual(set(result.items[0].stage_results), {"preprocess", "preprocess_summary", "volcano"})

    def test_existing_acetyl_result_can_be_plotted_without_preprocessing(self) -> None:
        old_acetyl = self.root / "old-acetyl"
        old_acetyl.mkdir()
        with patch.object(presets, "run_acetyl_volcano",
                          return_value=self._result("acetyl_volcano")) as plot:
            result = presets.run_batch(
                self._preset("acetyl_volcano"),
                [presets.BatchItem(label="A", acetyl_dir=str(old_acetyl))],
            )
        self.assertEqual(result.status, "complete")
        self.assertEqual(Path(plot.call_args.args[0]), old_acetyl)
        self.assertEqual(plot.call_args.args[1], {"title": "Acetyl plot"})
        with result.summary_file.open("r", encoding="utf-8-sig", newline="") as handle:
            row = next(csv.DictReader(handle))
        self.assertEqual(row["acetyl_dir"], str(old_acetyl))
        self.assertEqual(row["acetyl_volcano_run_dir"],
                         str(result.items[0].stage_results["acetyl_volcano"].run_dir))

    def test_preprocess_failure_blocks_both_dependent_stages(self) -> None:
        """External fallback fields must not conceal failure in this row."""
        old_result = self.root / "old-preprocess"
        old_result.mkdir()
        old_centered = self._file("old-protein-centered.xlsx")
        with (
            patch.object(presets, "run_preprocess",
                         side_effect=PipelineError("preprocessing failed")),
            patch.object(presets, "run_volcano") as volcano,
            patch.object(presets, "run_acetyl_preprocess") as acetyl,
            patch.object(presets, "run_acetyl_volcano") as acetyl_volcano,
        ):
            result = presets.run_batch(
                self._preset("preprocess", "acetyl", "volcano", "acetyl_volcano"),
                [presets.BatchItem(
                    label="one", protein_file=str(self.protein),
                    ace_file=str(self.ace), preprocess_dir=str(old_result),
                    protein_centered_file=str(old_centered),
                )],
            )

        volcano.assert_not_called()
        acetyl.assert_not_called()
        acetyl_volcano.assert_not_called()
        self.assertEqual(result.items[0].status, "failed")
        self.assertEqual(result.items[0].failed_stage, "preprocess")
        self.assertEqual(result.items[0].stage_results, {})

    def test_cancellation_prevents_later_stages_and_rows(self) -> None:
        event = threading.Event()
        started: list[str] = []

        def preprocess(*_args: object, **_kwargs: object) -> RunResult:
            started.append("preprocess")
            event.set()
            raise PipelineError("stopped by user")

        with (
            patch.object(presets, "run_preprocess", side_effect=preprocess),
            patch.object(presets, "run_volcano") as volcano,
        ):
            result = presets.run_batch(
                self._preset("preprocess", "volcano"),
                [presets.BatchItem(label="A", protein_file=str(self.protein)),
                 presets.BatchItem(label="B", protein_file=str(self.protein))],
                cancel_event=event,
            )

        self.assertEqual(started, ["preprocess"])
        volcano.assert_not_called()
        self.assertEqual(result.status, "cancelled")
        self.assertEqual(len(result.items), 2)
        self.assertEqual(result.items[0].status, "cancelled")
        self.assertEqual(result.items[1].status, "skipped")
        self.assertTrue(result.summary_file.is_file())

    def test_missing_dependency_is_a_row_failure_without_running_stage(self) -> None:
        for stage in ("volcano", "acetyl", "acetyl_volcano"):
            with self.subTest(stage=stage), \
                 patch.object(presets, "run_volcano") as volcano, \
                 patch.object(presets, "run_acetyl_preprocess") as acetyl, \
                 patch.object(presets, "run_acetyl_volcano") as acetyl_volcano:
                item = (presets.BatchItem(label=stage, ace_file=str(self.ace))
                        if stage == "acetyl" else presets.BatchItem(label=stage))
                result = presets.run_batch(self._preset(stage), [item])
                self.assertEqual(result.status, "failed")
                self.assertEqual(result.items[0].status, "failed")
                self.assertEqual(result.items[0].failed_stage, stage)
                volcano.assert_not_called()
                acetyl.assert_not_called()
                acetyl_volcano.assert_not_called()

    def test_invalid_stages_rejected_before_creating_batch(self) -> None:
        for stages in ((), ("unknown",), ("volcano", "preprocess")):
            with self.subTest(stages=stages):
                with self.assertRaises(PipelineError):
                    presets.run_batch(
                        self._preset(*stages),
                        [presets.BatchItem(label="A", protein_file=str(self.protein))],
                    )
        self.assertTrue(all(p.suffix==".log" for p in (self.root/"runs").rglob("*") if p.is_file()))

    def test_saved_preset_round_trip_and_duplicate_does_not_overwrite(self) -> None:
        original = self._preset("preprocess", "volcano", name="My reusable recipe")
        saved_path = presets.save_preset(original)
        self.assertTrue(saved_path.is_file())
        first_bytes = saved_path.read_bytes()
        self.assertEqual(json.loads(first_bytes)["name"], original.name)
        loaded = [item for item in presets.load_presets()
                  if item.name == original.name]
        self.assertEqual(len(loaded), 1)
        self.assertEqual(tuple(loaded[0].stages), original.stages)
        self.assertEqual(loaded[0].analysis, original.analysis)
        self.assertEqual(loaded[0].plot, original.plot)
        self.assertEqual(loaded[0].acetyl_plot, original.acetyl_plot)
        with self.assertRaises(PipelineError):
            presets.save_preset(original)
        self.assertEqual(saved_path.read_bytes(), first_bytes)

    def test_legacy_v1_preset_loads_in_new_order_without_rewriting_file(self) -> None:
        folder = self.root / "presets"
        folder.mkdir()
        path = folder / "legacy.json"
        payload = {
            "schema_version": 1,
            "name": "Old batch workflow",
            "stages": ["preprocess", "volcano", "acetyl"],
            "design_file": str(self.design),
            "analysis": {"case_group": "SCRaV"},
            "plot": {"title": "Old plot"},
        }
        path.write_text(json.dumps(payload), encoding="utf-8")
        original = path.read_bytes()
        loaded = presets.load_presets()
        self.assertEqual(len(loaded), 1)
        self.assertEqual(loaded[0].stages, ("preprocess", "acetyl", "volcano"))
        self.assertEqual(loaded[0].acetyl_plot, payload["plot"])
        self.assertEqual(path.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
