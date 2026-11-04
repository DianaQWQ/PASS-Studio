"""Compatibility and dependency checks for catalog-driven batch stages."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import presets
from app.graphs import catalog
from app.graph_joint import _settings as joint_settings
from app.graph_matrix import run_matrix_graph
from app.proteomics import RunResult


class GraphPresetTests(unittest.TestCase):
    def test_font_size_reaches_joint_and_matrix_bridges(self) -> None:
        self.assertEqual(joint_settings({"font_size": "18"})["font_size"], "18")
        with self.assertRaisesRegex(Exception, "font_size"):
            joint_settings({"font_size": "37"})
        with (patch("app.graph_matrix.load_preprocess_result") as loader,
              patch("app.graph_matrix._run_python_pca") as renderer):
            run_matrix_graph("pca", "source", "protein", {"font_size": "14"})
            renderer.assert_called_once()
            self.assertEqual(renderer.call_args.args[2]["font_size"], "14")

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="proms-graph-preset-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        for key, path in (("RUNS_DIR", self.root / "runs"),
                          ("PRESETS_DIR", self.root / "presets")):
            context = patch.object(presets, key, path)
            context.start()
            self.addCleanup(context.stop)

    def test_catalog_stages_have_unique_keys_and_valid_dependencies(self) -> None:
        graphs = catalog()
        self.assertEqual(len({graph.key for graph in graphs}), len(graphs))
        for graph in graphs:
            self.assertIn(graph.key, presets.STAGES)
            self.assertTrue(presets.STAGES[graph.key].required_inputs)
        self.assertLess(list(presets.STAGES).index("site_count"),
                        list(presets.STAGES).index("site_volcano"))

    def test_v3_graph_settings_and_v2_preset_both_load(self) -> None:
        graph_preset = presets.WorkflowPreset(
            name="Graph recipe", stages=("protein_pca",),
            design_file="bundled:sample-design.csv", analysis={}, plot={},
            graph_settings={"protein_pca": {"ellipse_level": "0.9"}},
        )
        path = presets.save_preset(graph_preset)
        self.assertEqual(json.loads(path.read_text(encoding="utf-8"))
                         ["schema_version"], presets.PRESET_SCHEMA_VERSION)
        legacy = {
            "schema_version": 2, "name": "Old four stages",
            "stages": ["preprocess", "acetyl", "volcano", "acetyl_volcano"],
            "design_file": "bundled:sample-design.csv",
            "analysis": {"case_group": "SCRaV"},
            "plot": {"title": "Protein"},
            "acetyl_plot": {"title": "Acetyl"},
        }
        old_path = self.root / "presets" / "old-v2.json"
        old_path.write_text(json.dumps(legacy), encoding="utf-8")
        original = old_path.read_bytes()
        loaded = {entry.name: entry for entry in presets.load_presets()}
        self.assertEqual(loaded["Graph recipe"].graph_settings,
                         graph_preset.graph_settings)
        self.assertEqual(loaded["Old four stages"].graph_settings, {})
        self.assertEqual(old_path.read_bytes(), original)

    def test_site_count_result_flows_to_site_volcano(self) -> None:
        ace = self.root / "ace.xlsx"
        ace.touch()
        calls = []

        def fake_run(key, source, settings, cancel_event=None):
            calls.append((key, source, settings))
            result_dir = self.root / key
            result_dir.mkdir()
            return RunResult(result_dir, {}, {}, "")

        preset = presets.WorkflowPreset(
            name="Site chain", stages=("site_count", "site_volcano"),
            design_file="bundled:sample-design.csv", analysis={}, plot={},
        )
        with patch.object(presets, "run_graph", side_effect=fake_run):
            result = presets.run_batch(
                preset, [presets.BatchItem(label="a", ace_file=str(ace))])
        self.assertEqual(result.status, "complete")
        self.assertEqual([call[0] for call in calls],
                         ["site_count", "site_volcano"])
        self.assertEqual(calls[0][1].external_file, str(ace))
        self.assertEqual(calls[1][1].site_dir, str(self.root / "site_count"))

    def test_unified_volcano_settings_override_legacy_preset_style(self) -> None:
        calls = []

        def fake_plot(source, settings, cancel_event=None):
            calls.append((source, settings))
            directory = self.root / f"plot-{len(calls)}"
            directory.mkdir()
            return RunResult(directory, {}, {}, "")

        preset = presets.WorkflowPreset(
            name="Unified figures", stages=("volcano", "acetyl_volcano"),
            design_file="bundled:sample-design.csv", analysis={},
            plot={"title": "Old protein title", "point_size": "1.2"},
            acetyl_plot={"title": "Old acetyl title", "point_size": "1.2"},
            graph_settings={
                "volcano": {"title": "New protein title"},
                "acetyl_volcano": {"point_size": "2.0"},
            },
        )
        with (patch.object(presets, "run_volcano", side_effect=fake_plot),
              patch.object(presets, "run_acetyl_volcano", side_effect=fake_plot)):
            result = presets.run_batch(preset, [presets.BatchItem(
                label="paired", preprocess_dir="old-protein",
                acetyl_dir="old-acetyl",
            )])
        self.assertEqual(result.status, "complete")
        self.assertEqual(calls[0][1], {"title": "New protein title",
                                       "point_size": "1.2"})
        self.assertEqual(calls[1][1], {"title": "Old acetyl title",
                                       "point_size": "2.0"})


if __name__ == "__main__":
    unittest.main()
