"""Help must describe the selected module without running or changing an analysis."""
import tempfile
import unittest
from pathlib import Path

from app.graphs import catalog, GraphSpec
from app.module_help import graph_help, topic_help


class ModuleHelpTests(unittest.TestCase):
    def test_every_shipped_graph_has_specific_rules_and_code_sources(self):
        for spec in catalog():
            with self.subTest(module=spec.key):
                document = graph_help(spec)
                self.assertTrue(document.sources)
                self.assertNotIn("尚未提供详细算法", document.text())
                self.assertIn("计算与筛选规则", document.text())
                self.assertIn(spec.label, document.title)

    def test_saved_protein_thresholds_are_read_instead_of_default_or_live_form(self):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / "analysis.csv"
            source.write_text("key,value\nup_fc,2.2\ndown_fc,0.4\np_threshold,0.01\nmin_nonzero_per_group,3\n",
                              encoding="utf-8")
            before = source.read_bytes()
            spec = next(spec for spec in catalog() if spec.key == "volcano")
            text = graph_help(spec, {"font_size": "17"}, source_dir=temp).text()
            self.assertIn("FC ≥ 2.2", text)
            self.assertIn("FC ≤ 0.4", text)
            self.assertIn("P < 0.01", text)
            self.assertIn("字体大小（pt）：17", text)
            self.assertEqual(before, source.read_bytes())

    def test_missing_source_and_invalid_draft_settings_do_not_block_help(self):
        spec = next(spec for spec in catalog() if spec.key == "protein_heatmap_six")
        text = graph_help(spec, {"top_n": "还没填好"}, source_dir="missing-result").text()
        self.assertIn("尚未读取到完整来源参数", text)
        self.assertIn("还没填好", text)

    def test_non_significance_selection_and_strict_site_boundaries_are_explicit(self):
        specs = {spec.key: spec for spec in catalog()}
        self.assertIn("不应用 Benjamini 截断", graph_help(specs["go_bubble"]).text())
        self.assertIn("FC > fc_threshold", graph_help(specs["site_volcano"]).text())
        self.assertIn("FC < 1/fc_threshold", graph_help(specs["site_volcano"]).text())
        self.assertIn("任一组至少 2", graph_help(specs["protein_pca"]).text())
        self.assertIn("0 仍参与", graph_help(specs["protein_pearson"]).text())

    def test_unknown_extension_does_not_claim_builtin_statistics(self):
        custom = GraphSpec("future_chart", "扩展图", "external", "自定义输入")
        document = graph_help(custom)
        self.assertIn("尚未提供详细算法", document.text())
        self.assertFalse(document.sources)

    def test_contact_details_are_excluded_from_parameter_copy(self):
        self.assertNotIn("private@example.invalid",
                         topic_help("david", {"email": "private@example.invalid"}).text())


if __name__ == "__main__":
    unittest.main()
