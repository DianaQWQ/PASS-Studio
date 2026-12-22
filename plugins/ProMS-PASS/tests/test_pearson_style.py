"""Focused checks for the Python Pearson reference heatmap."""

from __future__ import annotations

import csv
import importlib.util
import tempfile
import unittest
from pathlib import Path


@unittest.skipUnless(importlib.util.find_spec("matplotlib") is not None,
                     "Matplotlib is not installed")
class PearsonStyleTests(unittest.TestCase):
    @staticmethod
    def _write_data(path: Path, *, missing: bool = False) -> None:
        samples = ("Case_1", "Case_2", "Control_1", "Control_2")
        groups = ("Case", "Case", "Control", "Control")
        matrix = (
            (1.0, 0.98, 0.85, 0.84),
            (0.98, 1.0, 0.86, 0.83),
            (0.85, 0.86, 1.0, 0.99),
            (0.84, 0.83, 0.99, 1.0),
        )
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(("sample_y", "sample_x", "group_y", "group_x",
                             "pearson_r", "complete_pairs"))
            for j, sample_x in enumerate(samples):
                for i, sample_y in enumerate(samples):
                    if missing and i == 1 and j == 2:
                        continue
                    writer.writerow((sample_y, sample_x, groups[i], groups[j],
                                     matrix[i][j], 42))

    def test_reference_format_dynamic_groups_and_non_overwrite(self) -> None:
        from app.pearson_style import render_pearson_style
        from PIL import Image

        with tempfile.TemporaryDirectory(prefix="proms-pearson-style-") as folder:
            root = Path(folder)
            source = root / "plot_data.csv"
            self._write_data(source)
            original = source.read_bytes()
            outputs = render_pearson_style(
                source, root / "figure", case_group="Case", control_group="Control"
            )
            self.assertEqual(set(outputs), {"png", "pdf", "svg"})
            self.assertEqual(source.read_bytes(), original)
            with Image.open(outputs["png"]) as image:
                self.assertTrue(abs(image.size[0] - 8 / 2.54 * 600) <= 1)
                self.assertTrue(abs(image.size[1] - 7 / 2.54 * 600) <= 1)
                self.assertAlmostEqual(image.info["dpi"][0], 600, places=2)
            self.assertTrue(outputs["pdf"].read_bytes().startswith(b"%PDF"))
            svg = outputs["svg"].read_text(encoding="utf-8")
            for label in ("Group", "Case_1", "Control_2", "0.84", "1.00", "0.830"):
                self.assertIn(label, svg)
            self.assertIn("#9bc7b7", svg)
            self.assertIn("#e5ad8b", svg)
            larger = render_pearson_style(
                source, root / "larger-font", case_group="Case",
                control_group="Control", font_size=12)
            self.assertNotEqual(svg, larger["svg"].read_text(encoding="utf-8"))
            self.assertNotEqual(outputs["png"].read_bytes(),
                                larger["png"].read_bytes())
            with self.assertRaisesRegex(ValueError, "字体大小"):
                render_pearson_style(source, root / "invalid-font",
                                     case_group="Case", control_group="Control",
                                     font_size=float("nan"))
            self.assertFalse((root / "invalid-font").exists())

            saved = {extension: path.read_bytes() for extension, path in outputs.items()}
            with self.assertRaises(FileExistsError):
                render_pearson_style(source, root / "figure",
                                     case_group="Case", control_group="Control")
            self.assertEqual(saved,
                             {extension: path.read_bytes() for extension, path in outputs.items()})
            self.assertEqual(source.read_bytes(), original)

    def test_rejects_incomplete_matrix_without_output(self) -> None:
        from app.pearson_style import render_pearson_style

        with tempfile.TemporaryDirectory(prefix="proms-pearson-style-") as folder:
            root = Path(folder)
            source = root / "plot_data.csv"
            self._write_data(source, missing=True)
            with self.assertRaisesRegex(ValueError, "缺少样本配对"):
                render_pearson_style(source, root / "figure",
                                     case_group="Case", control_group="Control")
            self.assertFalse((root / "figure").exists())


if __name__ == "__main__":
    unittest.main()
