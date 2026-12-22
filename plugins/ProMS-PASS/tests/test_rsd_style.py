"""Focused checks for the Python two-panel RSD figure."""

from __future__ import annotations

import csv
import importlib.util
import tempfile
import unittest
from pathlib import Path


@unittest.skipUnless(importlib.util.find_spec("matplotlib") is not None,
                     "Matplotlib is not installed")
class RsdStyleTests(unittest.TestCase):
    @staticmethod
    def _write_data(path: Path) -> None:
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(("feature_id", "gene", "group", "RSD_percent"))
            for index, value in enumerate((1, 2, 3, 4, 5, 6, 7, 8, 9, 100), 1):
                writer.writerow((f"P{index}", f"G{index}", "SCRaV", value))
            for index, value in enumerate((2, 3, 4, 5, 6, 7), 1):
                writer.writerow((f"C{index}", f"H{index}", "Con", value))

    def test_figure_outputs_quartiles_and_non_overwrite(self) -> None:
        from app.rsd_style import _summary, _tick_step, render_rsd_style
        import numpy as np
        from PIL import Image

        with tempfile.TemporaryDirectory(prefix="proms-rsd-style-") as folder:
            root = Path(folder)
            source = root / "data.csv"
            self._write_data(source)
            original = source.read_bytes()
            q1, median, q3, whisker_low, whisker_high, outliers = _summary(
                np.asarray((1, 2, 3, 4, 5, 6, 7, 8, 9, 100), dtype=float))
            self.assertEqual((q1, median, q3, whisker_low, whisker_high),
                             (3.25, 5.5, 7.75, 1.0, 9.0))
            self.assertEqual(outliers.tolist(), [100.0])
            self.assertEqual(_tick_step(24), 5)
            self.assertEqual(_tick_step(95), 25)

            output = render_rsd_style(source, root / "figure")
            self.assertEqual(set(output), {"png", "pdf", "svg"})
            self.assertEqual(source.read_bytes(), original)
            for path in output.values():
                self.assertTrue(path.is_file())
            with Image.open(output["png"]) as image:
                self.assertEqual(image.size, (1260, 1140))
                self.assertAlmostEqual(image.info["dpi"][0], 300, places=2)
            self.assertTrue(output["pdf"].read_bytes().startswith(b"%PDF"))
            svg = output["svg"].read_text(encoding="utf-8")
            self.assertIn("n = 10", svg)
            self.assertIn("n = 6", svg)
            self.assertIn("Q1 = 3.25%", svg)
            self.assertIn("Q3 = 7.75%", svg)
            self.assertIn("5.50%", svg)
            self.assertIn("#2166ac", svg)
            self.assertIn("#d6604d", svg)
            self.assertIn("RSD (%)", svg)
            larger = render_rsd_style(source, root / "larger-font", font_size=15)
            self.assertNotEqual(svg, larger["svg"].read_text(encoding="utf-8"))
            self.assertNotEqual(output["png"].read_bytes(),
                                larger["png"].read_bytes())
            with self.assertRaisesRegex(ValueError, "字体大小"):
                render_rsd_style(source, root / "invalid-font", font_size=True)
            self.assertFalse((root / "invalid-font").exists())

            before = {kind: path.read_bytes() for kind, path in output.items()}
            with self.assertRaises(FileExistsError):
                render_rsd_style(source, root / "figure")
            self.assertEqual(before,
                             {kind: path.read_bytes() for kind, path in output.items()})
            self.assertEqual(source.read_bytes(), original)

    def test_rejects_missing_group_and_invalid_values(self) -> None:
        from app.rsd_style import render_rsd_style

        with tempfile.TemporaryDirectory(prefix="proms-rsd-style-") as folder:
            root = Path(folder)
            source = root / "data.csv"
            with source.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.writer(handle)
                writer.writerow(("feature_id", "gene", "group", "RSD_percent"))
                writer.writerow(("P1", "G1", "SCRaV", 5))
            with self.assertRaises(ValueError):
                render_rsd_style(source, root / "missing-group")
            with source.open("a", encoding="utf-8", newline="") as handle:
                csv.writer(handle).writerow(("P2", "G2", "Con", "nan"))
            with self.assertRaises(ValueError):
                render_rsd_style(source, root / "invalid")
            self.assertFalse((root / "missing-group").exists())
            self.assertFalse((root / "invalid").exists())


if __name__ == "__main__":
    unittest.main()
