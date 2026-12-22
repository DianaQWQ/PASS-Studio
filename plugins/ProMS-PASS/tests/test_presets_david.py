"""DAVID preset routing and ephemeral credential checks."""

from __future__ import annotations

import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from app import presets
from app.proteomics import PipelineError, RunResult


class DavidPresetTests(unittest.TestCase):
    def test_batch_forwards_saved_direct_mode_to_formal_runner(self):
        source=self.root/'existing-protein';source.mkdir()
        chart=self.root/'chart.csv';chart.write_text('Category,Term\n',encoding='utf-8')
        preset=self._preset('david_enrichment')
        preset=replace(preset,david_settings={**preset.david_settings,'connection_mode':'direct'})
        with patch.object(presets,'run_david_analysis',return_value=self._result('david',files={'GO Chart':chart,'KEGG Chart':chart})) as runner:
            result=presets.run_batch(preset,[presets.BatchItem(label='direct',preprocess_dir=str(source))],david_email='example@example.invalid')
        self.assertEqual(result.status,'complete')
        self.assertEqual(runner.call_args.kwargs['connection_mode'],'direct')
        saved=json.loads((result.run_dir/'preset.json').read_text(encoding='utf-8'))
        self.assertEqual(saved['david_settings']['connection_mode'],'direct')

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="proms-preset-david-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        for name in ("RUNS_DIR", "PRESETS_DIR"):
            target = self.root / name.lower()
            change = patch.object(presets, name, target)
            change.start()
            self.addCleanup(change.stop)
        self.design = self.root / "design.csv"
        self.design.write_text("sample,group\n", encoding="utf-8")

    def _preset(self, *stages: str, dataset: str = "protein") -> presets.WorkflowPreset:
        return presets.WorkflowPreset(
            name="DAVID preset", stages=stages, design_file=str(self.design),
            analysis={"case_group": "A"}, plot={"title": "Volcano"},
            david_settings={
                "dataset": dataset, "direction": "up", "species": "Danio rerio",
                "ease_threshold": "0.05", "min_count": "2",
            } if "david_enrichment" in stages else {},
        )

    def _result(self, stage: str, *, files: dict | None = None,
                metrics: dict | None = None) -> RunResult:
        folder = self.root / f"result-{stage}"
        folder.mkdir(exist_ok=True)
        return RunResult(
            folder, metrics or {"stage": stage, "status": "complete"},
            files or {}, "",
        )

    def test_preprocess_david_go_kegg_use_separate_outputs_without_saving_email(self) -> None:
        email = "registered@example.org"
        source = self.root / "protein.xlsx"
        source.touch()
        centered = self.root / "centered.xlsx"
        centered.touch()
        go_chart = self.root / "go_chart.csv"
        kegg_chart = self.root / "kegg_chart.csv"
        go_chart.touch()
        kegg_chart.touch()
        summary_data=self.root/'summary.csv'
        summary_data.write_text('group,count\nUp,1\nDown,2\n',encoding='utf-8')
        summary_result=self._result('summary',files={'柱状图数据':summary_data})
        called: list[tuple] = []

        def fake_preprocess(*args: object, **_kwargs: object) -> RunResult:
            return self._result("preprocess", files={"中心化结果表": centered})

        def fake_david(*args: object, **kwargs: object) -> RunResult:
            called.append(("david", args, kwargs))
            return self._result("david", files={
                "GO Chart": go_chart, "KEGG Chart": kegg_chart,
            }, metrics={
                "stage": "david-enrichment", "status": "complete",
                "species": "Danio rerio", "dataset": "protein", "direction": "up",
            })

        def fake_graph(key: str, graph_source: object, settings: dict,
                       **_kwargs: object) -> RunResult:
            called.append((key, graph_source.enrichment_path, settings))
            return self._result(key)

        with (
            patch.object(presets, "run_preprocess", side_effect=fake_preprocess),
            patch.object(presets, "render_preprocess_summary", return_value=summary_result) as summary,
            patch.object(presets, "run_david_analysis", side_effect=fake_david),
            patch.object(presets, "run_graph", side_effect=fake_graph),
        ):
            result = presets.run_batch(
                self._preset("preprocess", "david_enrichment", "go_bubble", "kegg_bubble"),
                [presets.BatchItem(label="sample", protein_file=str(source))],
                david_email=email,
            )
        self.assertEqual(result.status, "complete")
        summary.assert_called_once()
        self.assertEqual(summary.call_args.args[1], 'protein')
        self.assertEqual(summary.call_args.args[0].run_dir,self.root/'result-preprocess')
        self.assertEqual(called[0][0], "david")
        self.assertEqual(called[0][1][:5], (
            str(self.root / "result-preprocess"), "protein", "up",
            "Danio rerio", email,
        ))
        self.assertEqual(called[0][2]["ease_threshold"], 0.05)
        self.assertEqual(called[1][0:2], ("go_bubble", str(go_chart)))
        self.assertEqual(called[2][0:2], ("kegg_bubble", str(kegg_chart)))
        for call in called[1:]:
            self.assertEqual(call[2]["species"], "Danio rerio")
            self.assertEqual(call[2]["dataset"], "蛋白组")
            self.assertEqual(call[2]["direction"], "Up")
        for path in result.run_dir.rglob("*"):
            if path.is_file():
                self.assertNotIn(email, path.read_text(encoding="utf-8-sig"))

    def test_acetyl_existing_result_is_selected(self) -> None:
        acetyl_dir = self.root / "existing-acetyl"
        acetyl_dir.mkdir()
        go_chart = self.root / "go.csv"
        kegg_chart = self.root / "kegg.csv"
        go_chart.touch()
        kegg_chart.touch()
        calls = []

        def fake_david(*args: object, **_kwargs: object) -> RunResult:
            calls.append(args)
            return self._result("david", files={"GO Chart": go_chart,
                                                "KEGG Chart": kegg_chart})

        with patch.object(presets, "run_david_analysis", side_effect=fake_david):
            result = presets.run_batch(
                self._preset("david_enrichment", dataset="acetyl"),
                [presets.BatchItem(label="A", acetyl_dir=str(acetyl_dir))],
                david_email="registered@example.org",
            )
        self.assertEqual(result.status, "complete")
        self.assertEqual(calls[0][0], str(acetyl_dir))
        self.assertEqual(calls[0][1], "acetyl")

    def test_failed_david_blocks_graphs_and_redacts_email(self) -> None:
        email = "registered@example.org"
        protein_dir = self.root / "existing-protein"
        protein_dir.mkdir()

        def fail(*_args: object, **_kwargs: object) -> RunResult:
            raise PipelineError(f"DAVID rejected {email}", log=f"request {email}")

        with (
            patch.object(presets, "run_david_analysis", side_effect=fail),
            patch.object(presets, "run_graph") as graph,
        ):
            result = presets.run_batch(
                self._preset("david_enrichment", "go_bubble", "kegg_bubble"),
                [presets.BatchItem(label="A", preprocess_dir=str(protein_dir))],
                david_email=email,
            )
        self.assertEqual(result.status, "failed")
        graph.assert_not_called()
        self.assertIn("[邮箱已隐藏]", result.log)
        self.assertNotIn(email, result.log)
        for path in result.run_dir.rglob("*"):
            if path.is_file():
                self.assertNotIn(email, path.read_text(encoding="utf-8-sig"))

    def test_manual_chart_path_remains_available(self) -> None:
        chart = self.root / "manual_chart.csv"
        chart.touch()
        calls = []

        def fake_graph(key: str, graph_source: object, _settings: dict,
                       **_kwargs: object) -> RunResult:
            calls.append((key, graph_source.enrichment_path))
            return self._result(key)

        with patch.object(presets, "run_graph", side_effect=fake_graph):
            result = presets.run_batch(
                self._preset("go_bubble", "kegg_bubble"),
                [presets.BatchItem(label="A", enrichment_path=str(chart))],
            )
        self.assertEqual(result.status, "complete")
        self.assertEqual(calls, [("go_bubble", str(chart)),
                                 ("kegg_bubble", str(chart))])

    def test_preset_json_excludes_email_field(self) -> None:
        path = presets.save_preset(self._preset("david_enrichment"))
        payload = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(payload["david_settings"]["species"], "Danio rerio")
        self.assertNotIn("email", json.dumps(payload))
        self.assertEqual(presets.load_presets()[0].stages,
                         ("david_enrichment",))
        with self.assertRaises(PipelineError):
            presets.save_preset(presets.WorkflowPreset(
                name="email field", stages=("david_enrichment",),
                design_file=str(self.design), analysis={}, plot={},
                david_settings={**self._preset("david_enrichment").david_settings,
                                "email": "registered@example.org"},
            ))


if __name__ == "__main__":
    unittest.main()
