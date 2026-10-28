"""The unified graph catalog must preserve both existing volcano workflows."""

from __future__ import annotations

import threading
import unittest
from unittest.mock import patch

from app.graphs import GraphSource, catalog, run_graph
from app.proteomics import CONFIG_DIR, PipelineError, read_settings


class VolcanoCatalogTests(unittest.TestCase):
    def test_every_figure_exposes_font_size(self) -> None:
        specs = {spec.key: spec for spec in catalog()}
        self.assertNotIn("font_size", {p.key for p in specs["site_count"].parameters})
        for key, spec in specs.items():
            if key == "site_count":
                continue
            with self.subTest(key=key):
                parameters = {p.key: p.default for p in spec.parameters}
                self.assertIn("font_size", parameters)
                self.assertEqual(len(parameters), len(spec.parameters))
                self.assertEqual(parameters["font_size"], "9")
                self.assertEqual(parameters["paper_style"], "论文统一")

    def test_both_volcanoes_expose_the_original_plot_settings(self) -> None:
        specs = {spec.key: spec for spec in catalog()}
        self.assertEqual(len(specs), len(catalog()))
        starter = read_settings(CONFIG_DIR / "plot-starter.csv")
        for key, source_kind in (("volcano", "protein"),
                                 ("acetyl_volcano", "acetyl")):
            with self.subTest(key=key):
                spec = specs[key]
                self.assertEqual(spec.source_kind, source_kind)
                defaults = {parameter.key: parameter.default
                            for parameter in spec.parameters}
                from app.graph_custom_volcano import CUSTOM_KEYS
                from app.paper_style import KEYS
                defaults={k:v for k,v in defaults.items() if k not in KEYS}
                self.assertEqual(set(defaults) - set(CUSTOM_KEYS), set(starter))
                self.assertTrue(set(CUSTOM_KEYS) <= set(defaults))
                expected = {**starter,"font_size":"9"}
                if key == "acetyl_volcano":
                    expected["title"] = "乙酰化组火山图"
                self.assertEqual({key: value for key, value in defaults.items() if key not in CUSTOM_KEYS}, expected)

    def test_dispatch_uses_the_existing_volcano_runners(self) -> None:
        source = GraphSource(protein_dir="protein-run", acetyl_dir="acetyl-run")
        event = threading.Event()
        for key, module, function, directory in (
            ("volcano", "app.proteomics", "run_volcano", "protein-run"),
            ("acetyl_volcano", "app.acetylation", "run_acetyl_volcano", "acetyl-run"),
        ):
            with self.subTest(key=key), patch(f"{module}.{function}") as runner:
                result = run_graph(key, source, {"title": "Custom"}, event)
                self.assertIs(result, runner.return_value)
                defaults = {field.key: field.default
                            for spec in catalog() if spec.key == key
                            for field in spec.parameters}
                from app.paper_style import strip_settings
                defaults=strip_settings(defaults)
                defaults["title"] = "Custom"
                runner.assert_called_once_with(directory, defaults,
                                               cancel_event=event)

    def test_unknown_volcano_parameter_is_rejected(self) -> None:
        with self.assertRaises(PipelineError):
            run_graph("volcano", GraphSource(), {"not_a_setting": "value"})


if __name__ == "__main__":
    unittest.main()
