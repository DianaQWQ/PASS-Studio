"""Focused checks for the dynamic Python PCA redraw renderer."""

from __future__ import annotations

import csv
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree

try:
    from PIL import Image
except ImportError:  # The packaged app installs Pillow; minimal dev venv may not.
    Image = None


@unittest.skipUnless(Image is not None, "Pillow is not installed")
class PcaStyleTests(unittest.TestCase):
    def test_dynamic_scores_and_non_overwrite(self) -> None:
        from app.pca_style import pca_display_pc1_flipped, render_pca_style

        with tempfile.TemporaryDirectory(prefix="proms-pca-test-") as folder:
            root = Path(folder)
            source = root / "scores.csv"
            with source.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.writer(handle)
                writer.writerow(("sample", "group", "PC1", "PC2",
                                 "variance_pc1_percent", "variance_pc2_percent"))
                writer.writerows((
                    ("样本 A1", "Drug & A", -12, -2, 64.2, 11.7),
                    ("样本 A2", "Drug & A", -10, 1, 64.2, 11.7),
                    ("样本 A3", "Drug & A", -11, 3, 64.2, 11.7),
                    ("Control 1", "Control", 9, -3, 64.2, 11.7),
                    ("Control 2", "Control", 10, 0, 64.2, 11.7),
                    ("Control 3", "Control", 11, 2, 64.2, 11.7),
                ))
            original_csv = source.read_bytes()
            self.assertTrue(pca_display_pc1_flipped(
                source, case_group="Drug & A", control_group="Control"))
            self.assertFalse(pca_display_pc1_flipped(
                source, case_group="Control", control_group="Drug & A"))
            result = render_pca_style(source, root / "figures", title="动态 PCA",
                                      case_group="Drug & A",
                                      control_group="Control", flip_pc1=True)
            self.assertEqual(source.read_bytes(), original_csv)
            self.assertEqual(set(result), {"png", "pdf", "svg"})
            for path in result.values():
                self.assertTrue(path.is_file())
            with Image.open(result["png"]) as image:
                self.assertEqual(image.size, (1500, 1290))
                for resolution in image.info["dpi"]:
                    self.assertAlmostEqual(resolution, 300, places=2)
            self.assertTrue(result["pdf"].read_bytes().startswith(b"%PDF"))
            svg = result["svg"].read_text(encoding="utf-8")
            self.assertIn("Drug &amp; A", svg)
            self.assertIn("样本 A1", svg)
            self.assertIn("PC1 (64.2%)", svg)
            self.assertIn("display_pc1_flipped=true", svg)
            self.assertIn("font-size:8pt", svg)
            larger = render_pca_style(
                source, root / "larger-font", title="动态 PCA",
                case_group="Drug & A", control_group="Control",
                font_size=12)
            self.assertIn("font-size:12pt",
                          larger["svg"].read_text(encoding="utf-8"))
            self.assertNotEqual(result["png"].read_bytes(),
                                larger["png"].read_bytes())
            with self.assertRaisesRegex(ValueError, "字体大小"):
                render_pca_style(source, root / "invalid-font", title="动态 PCA",
                                 font_size=0)
            circles = ElementTree.fromstring(svg).findall(
                ".//{http://www.w3.org/2000/svg}circle")
            blue = [float(node.attrib["cx"]) for node in circles
                    if node.attrib.get("fill") == "#2a78d6" and
                    abs(float(node.attrib.get("r", "0")) - 18) < 0.1]
            red = [float(node.attrib["cx"]) for node in circles
                   if node.attrib.get("fill") == "#e34948" and
                   abs(float(node.attrib.get("r", "0")) - 18) < 0.1]
            self.assertEqual((len(blue), len(red)), (3, 3))
            self.assertGreater(sum(blue) / 3, sum(red) / 3)
            unflipped = render_pca_style(
                source, root / "unflipped", title="动态 PCA",
                case_group="Drug & A", control_group="Control")
            unflipped_svg = ElementTree.parse(unflipped["svg"]).getroot()
            unflipped_circles = unflipped_svg.findall(
                ".//{http://www.w3.org/2000/svg}circle")
            unflipped_blue = [float(node.attrib["cx"])
                              for node in unflipped_circles
                              if node.attrib.get("fill") == "#2a78d6" and
                              abs(float(node.attrib.get("r", "0")) - 18) < 0.1]
            unflipped_red = [float(node.attrib["cx"])
                             for node in unflipped_circles
                             if node.attrib.get("fill") == "#e34948" and
                             abs(float(node.attrib.get("r", "0")) - 18) < 0.1]
            self.assertLess(sum(unflipped_blue) / 3, sum(unflipped_red) / 3)
            self.assertIn("display_pc1_flipped=false",
                          unflipped["svg"].read_text(encoding="utf-8"))
            self.assertEqual(source.read_bytes(), original_csv)
            original = result["png"].read_bytes()
            with self.assertRaises(FileExistsError):
                render_pca_style(source, root / "figures", title="动态 PCA")
            self.assertEqual(original, result["png"].read_bytes())


if __name__ == "__main__":
    unittest.main()
