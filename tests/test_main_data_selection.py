"""Preprocessing and plot selection remain independent in the desktop shell."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import app.main as main
from app.proteomics import RunResult


class MainDataSelectionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="proms-workbench-main-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.runs_patch = patch.object(main, "RUNS_DIR", self.root / "runs")
        self.runs_patch.start()
        self.addCleanup(self.runs_patch.stop)
        self.app = main.ProMSApp()
        self.app.withdraw()
        self.addCleanup(self.app.destroy)

    def test_one_preprocessing_entry_preserves_both_input_selections(self):
        self.assertIn("preparation", self.app.nav_buttons)
        self.assertNotIn("preprocess", self.app.nav_buttons)
        self.assertNotIn("acetyl", self.app.nav_buttons)
        self.app.input_var.set("protein-original.xlsx")
        self.app.acetyl_input_var.set("acetyl-original.xlsx")
        self.app._show_page("acetyl")
        self.assertEqual(self.app.current_page, "acetyl")
        self.assertEqual(self.app.preparation_var.get(), "乙酰化组")
        self.app._show_page("preprocess")
        self.assertEqual(self.app.input_var.get(), "protein-original.xlsx")
        self.assertEqual(self.app.acetyl_input_var.get(), "acetyl-original.xlsx")
        self.app.preparation_var.set("乙酰化组")
        self.app._show_page("preparation")
        self.assertEqual(self.app.current_page, "acetyl")

    def test_completed_data_hands_off_without_starting_plot_or_reprocessing(self):
        source = self.root / "previous-protein-result"
        source.mkdir()
        marker = source / "original-results.txt"
        marker.write_text("original results", encoding="utf-8")
        self.app.results["preprocess"] = RunResult(source, {"status": "complete"}, {}, "")
        with patch.object(main, "run_preprocess") as processor:
            self.app._open_graphs_from_preprocess("preprocess")
        self.assertEqual(self.app.current_page, "gallery")
        self.assertEqual(self.app.graph_panel.source_vars["protein_dir"].get(), str(source))
        self.assertFalse(self.app.running)
        processor.assert_not_called()
        self.assertEqual(marker.read_text(encoding="utf-8"), "original results")
        self.app._show_page("preparation")
        self.app._show_page("gallery")
        self.assertEqual(self.app.graph_panel.source_vars["protein_dir"].get(), str(source))


if __name__ == "__main__":
    unittest.main()
