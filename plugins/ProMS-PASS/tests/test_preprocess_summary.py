"""Preprocessing Up/Down chart: verified counts, fresh outputs and style."""

from __future__ import annotations

import csv
import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from app.proteomics import PipelineError, RunResult
from app.preprocess_summary import render_preprocess_summary


class PreprocessSummaryTests(unittest.TestCase):
    @staticmethod
    def _source(root: Path, dataset: str, up: int, down: int) -> RunResult:
        folder = root / f"{dataset}-source"
        folder.mkdir()
        if dataset == "protein":
            module, stage = "preprocess", "preprocess"
            tracked = {
                "pro_DE.xlsx": "pro_DE_md5",
                "pro_centered.xlsx": "pro_centered_md5",
                "volcano_input.csv": "volcano_input_md5",
            }
        else:
            module, stage = "acetylation", "acetyl"
            tracked = {
                "ace_pro_merged.xlsx": "workbook_md5",
                "acetyl_results.csv": "csv_md5",
            }
        info = {
            "status": "complete", "module": module, "stage": stage,
            "kept_rows": str(up + down + 10),
            "up_rows": str(up), "down_rows": str(down),
        }
        for filename, key in tracked.items():
            path = folder / filename
            path.write_bytes(f"example {filename}".encode())
            info[key] = hashlib.md5(path.read_bytes()).hexdigest()
        with (folder / "run_info.tsv").open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle, delimiter="\t")
            writer.writerow(("key", "value"))
            writer.writerows(info.items())
        return RunResult(run_dir=folder, metrics=info, files={}, log="")

    def test_protein_and_acetyl_charts_use_manifest_counts_without_editing_source(self) -> None:
        with tempfile.TemporaryDirectory(prefix="proms-summary-") as name:
            root = Path(name)
            with patch("app.preprocess_summary.RUNS_DIR", root / "runs"):
                for dataset, up, down in (("protein", 55, 407), ("acetyl", 11, 1429)):
                    source = self._source(root, dataset, up, down)
                    originals = {path.name: path.read_bytes()
                                 for path in source.run_dir.iterdir()}
                    result = render_preprocess_summary(source, dataset, font_size=14)
                    self.assertNotEqual(result.run_dir, source.run_dir)
                    self.assertEqual(result.metrics["font_size_pt"], "14.0")
                    self.assertEqual(result.metrics["renderer"], "python")
                    self.assertEqual(result.metrics["up_rows"], str(up))
                    self.assertEqual(result.metrics["down_rows"], str(down))
                    self.assertIn(('蛋白组' if dataset=='protein' else '乙酰化'), result.run_dir.name)
                    self.assertTrue(result.run_dir.name.endswith('预处理上下调柱图'))
                    self.assertEqual({path.name for path in result.run_dir.iterdir() if path.name != "module-timing.log"},
                                     {"graph.png", "graph.pdf", "graph.svg",
                                      "plot_data.csv", "run_info.tsv"})
                    with result.files["柱状图数据"].open(encoding="utf-8-sig", newline="") as handle:
                        rows = list(csv.DictReader(handle))
                    self.assertEqual([(row["group"], int(row["count"])) for row in rows],
                                     [("Up", up), ("Down", down)])
                    with Image.open(result.files["上下调柱状图 PNG"]) as image:
                        self.assertEqual(image.size, (1740, 1320))
                        self.assertAlmostEqual(image.info["dpi"][0], 300, places=1)
                    self.assertTrue(result.files["上下调柱状图 PDF"].read_bytes().startswith(b"%PDF"))
                    svg = result.files["上下调柱状图 SVG"].read_text(encoding="utf-8")
                    self.assertIn("Up", svg)
                    self.assertIn("Down", svg)
                    self.assertIn("#d65f5f", svg.lower())
                    self.assertIn("#4878d0", svg.lower())
                    self.assertEqual(originals, {path.name: path.read_bytes()
                                                 for path in source.run_dir.iterdir()})
                    again = render_preprocess_summary(source, dataset)
                    self.assertNotEqual(result.run_dir, again.run_dir)

    def test_rejects_bad_fonts_and_modified_results_before_creating_output(self) -> None:
        with tempfile.TemporaryDirectory(prefix="proms-summary-invalid-") as name:
            root = Path(name)
            source = self._source(root, "protein", 2, 3)
            with patch("app.preprocess_summary.RUNS_DIR", root / "runs"):
                for invalid in (5.9, 36.1, float("nan"), "large"):
                    with self.assertRaises(PipelineError):
                        render_preprocess_summary(source, "protein", font_size=invalid)
                with self.assertRaises(PipelineError):
                    render_preprocess_summary(source, "other")
                (source.run_dir / "pro_DE.xlsx").write_bytes(b"changed")
                with self.assertRaises(PipelineError):
                    render_preprocess_summary(source, "protein")
                self.assertTrue(all(p.suffix==".log" for p in (root/"runs").rglob("*") if p.is_file()))


if __name__ == "__main__":
    unittest.main()
