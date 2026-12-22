"""Verify that PCA calculation and plotting bypass R and preserve inputs."""

from __future__ import annotations

import csv
import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.graph_matrix import run_matrix_graph
from app.proteomics import RunResult


class PcaIntegrationTests(unittest.TestCase):
    def test_python_is_the_only_pca_pipeline(self) -> None:
        with tempfile.TemporaryDirectory(prefix="proms-pca-integration-") as folder:
            root = Path(folder)
            source_dir = root / "source"
            source_dir.mkdir()
            workbook = source_dir / "pro_centered.xlsx"
            design = source_dir / "sample-design.csv"
            analysis = source_dir / "analysis.csv"
            source_manifest = source_dir / "run_info.tsv"
            workbook.write_bytes(b"verified workbook fixture")
            design.write_text("column,group\nCase_1,Case\n", encoding="utf-8")
            analysis.write_text("key,value\ncase_group,Case\n", encoding="utf-8")
            source_manifest.write_text("key\tvalue\nstatus\tcomplete\n",
                                       encoding="utf-8")
            source_bytes = {path: path.read_bytes()
                            for path in (workbook, design, analysis, source_manifest)}
            source = RunResult(
                run_dir=source_dir,
                metrics={
                    "pro_centered_md5": hashlib.md5(workbook.read_bytes()).hexdigest(),
                    "design_md5": hashlib.md5(design.read_bytes()).hexdigest(),
                    "analysis_copy_md5": hashlib.md5(analysis.read_bytes()).hexdigest(),
                },
                files={"中心化结果表": workbook},
                log="",
            )
            run_dir = root / "run"
            run_dir.mkdir()

            def fake_compute(checked: RunResult, dataset: str,
                             output_dir: Path) -> tuple[Path, dict[str, str]]:
                self.assertIs(checked, source)
                self.assertEqual(dataset, "protein")
                scores = output_dir / "plot_data.csv"
                with scores.open("x", encoding="utf-8", newline="") as handle:
                    writer = csv.writer(handle)
                    writer.writerow(("sample", "group", "PC1", "PC2",
                                     "variance_pc1_percent",
                                     "variance_pc2_percent"))
                    writer.writerows((
                        ("Case_1", "Case", -9, 1, 62.5, 10.8),
                        ("Case_2", "Case", -10, 2, 62.5, 10.8),
                        ("Case_3", "Case", -8, -3, 62.5, 10.8),
                        ("Control_1", "Control", 8, 2, 62.5, 10.8),
                        ("Control_2", "Control", 9, 0, 62.5, 10.8),
                        ("Control_3", "Control", 10, -2, 62.5, 10.8),
                    ))
                return scores, {
                    "case_group": "Case", "control_group": "Control",
                    "source_workbook": str(workbook),
                    "source_sheet": "Normalized_FC_Pval",
                    "features_used": "100", "features_dropped_after_selection": "0",
                    "plotted_rows": "6",
                }

            with (patch("app.graph_matrix.load_preprocess_result",
                        return_value=source),
                  patch("app.graph_matrix._new_pca_run_dir", return_value=run_dir),
                  patch("app.pca_compute.compute_pca_scores",
                        side_effect=fake_compute),
                  patch("app.graph_matrix._run_cli") as r_cli):
                result = run_matrix_graph("pca", source_dir, "protein",
                                          {"title": "PCA check", "ellipse_level": "0.85"})
                r_cli.assert_not_called()

            self.assertEqual(result.files["图像 PNG"].name, "graph.png")
            self.assertEqual(next(iter(result.files.values())),
                             result.files["图像 PNG"])
            self.assertTrue(result.files["图像 PDF"].is_file())
            self.assertTrue(result.files["图像 SVG"].is_file())
            self.assertFalse(any("R 参考图" in label for label in result.files))
            self.assertFalse((run_dir / "graph_python.png").exists())
            self.assertFalse((run_dir / "pca_style_info.tsv").exists())
            for path, content in source_bytes.items():
                self.assertEqual(path.read_bytes(), content)
            with (run_dir / "run_info.tsv").open(
                "r", encoding="utf-8", newline=""
            ) as handle:
                info = dict((row["key"], row["value"])
                            for row in csv.DictReader(handle, delimiter="\t"))
            scores = result.files["绘图数据 CSV"]
            self.assertEqual(info["calculation"], "python")
            self.assertEqual(info["renderer"], "python")
            self.assertEqual(info["plot_data_md5"],
                             hashlib.md5(scores.read_bytes()).hexdigest())
            self.assertEqual(info["graph_png_md5"],
                             hashlib.md5(result.files["图像 PNG"].read_bytes()).hexdigest())
            self.assertEqual(info["ellipse_scale_sd"], "1.5")
            self.assertEqual(info["pc1_display_flipped"], "true")
            self.assertEqual(info["pc1_display_case_side"], "right")


if __name__ == "__main__":
    unittest.main()
