"""Preprocessing Up/Down chart: verified counts, fresh outputs and style."""

from __future__ import annotations

import csv
import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from openpyxl import Workbook

from app.proteomics import PipelineError, RunResult
from app.preprocess_summary import render_preprocess_summary


class PreprocessSummaryTests(unittest.TestCase):
    @staticmethod
    def _source(
        root: Path, dataset: str, up: int, down: int, *,
        name: str | None = None, extra_metrics: dict[str, str] | None = None,
        uncorrected_directions: tuple[str, ...] | None = None,
    ) -> RunResult:
        folder = root / (name or f"{dataset}-source")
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
        if extra_metrics:
            info.update(extra_metrics)
        for filename, key in tracked.items():
            path = folder / filename
            if filename == "ace_pro_merged.xlsx" and uncorrected_directions is not None:
                book = Workbook()
                sheet = book.active
                sheet.title = "未校正补充比较"
                sheet.append(["Gene name", "原阈值判定"])
                for idx, verdict in enumerate(uncorrected_directions, 1):
                    sheet.append([f"G{idx}", verdict])
                book.save(path)
            else:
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
                    self.assertIn("#f94040", svg.lower())
                    self.assertIn("#90bff9", svg.lower())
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

    def test_stacked_protein_and_acetyl_bars_record_sources_and_final_totals(self) -> None:
        with tempfile.TemporaryDirectory(prefix="proms-summary-stacked-") as name:
            root = Path(name)
            with patch("app.preprocess_summary.RUNS_DIR", root / "runs"):
                pro = self._source(
                    root, "protein", 97, 364, name="protein-stacked",
                    extra_metrics={
                        "case_specific_rows": "46", "control_specific_rows": "182",
                        "final_up_rows": "143", "final_down_rows": "546",
                    },
                )
                pro_result = render_preprocess_summary(pro, "protein", font_size=9.0)
                self.assertEqual(pro_result.metrics["chart_style"], "stacked")
                self.assertEqual(pro_result.metrics["final_up_rows"], "143")
                self.assertEqual(pro_result.metrics["final_down_rows"], "546")
                with pro_result.files["柱状图数据"].open(encoding="utf-8-sig", newline="") as handle:
                    rows = list(csv.DictReader(handle))
                self.assertEqual(
                    [(r["group"], r["source"], int(r["count"]), int(r["total"])) for r in rows],
                    [
                        ("Up", "conventional", 97, 143),
                        ("Up", "group_specific", 46, 143),
                        ("Down", "conventional", 364, 546),
                        ("Down", "group_specific", 182, 546),
                    ],
                )
                pro_svg = pro_result.files["上下调柱状图 SVG"].read_text(encoding="utf-8")
                self.assertIn("Conventional DE", pro_svg)
                self.assertIn("Group-specific", pro_svg)
                self.assertIn("143", pro_svg)
                self.assertIn("546", pro_svg)
                with Image.open(pro_result.files["上下调柱状图 PNG"]) as image:
                    self.assertEqual(image.size, (1740, 1320))

                ace = self._source(
                    root, "acetyl", 11, 1659, name="acetyl-stacked",
                    extra_metrics={
                        "case_specific_rows": "127", "control_specific_rows": "985",
                        "uncorrected_rows": "147",
                        "uncorrected_up_rows": "11", "uncorrected_down_rows": "76",
                        "final_up_rows": "149", "final_down_rows": "2720",
                    },
                )
                ace_result = render_preprocess_summary(ace, "acetyl", font_size=9.0)
                self.assertEqual(ace_result.metrics["chart_style"], "stacked")
                self.assertEqual(ace_result.metrics["final_up_rows"], "149")
                self.assertEqual(ace_result.metrics["final_down_rows"], "2720")
                with ace_result.files["柱状图数据"].open(encoding="utf-8-sig", newline="") as handle:
                    ace_rows = list(csv.DictReader(handle))
                self.assertEqual(
                    [(r["group"], r["source"], int(r["count"]), int(r["total"])) for r in ace_rows],
                    [
                        ("Up", "corrected", 11, 149),
                        ("Up", "group_specific", 127, 149),
                        ("Up", "uncorrected", 11, 149),
                        ("Down", "corrected", 1659, 2720),
                        ("Down", "group_specific", 985, 2720),
                        ("Down", "uncorrected", 76, 2720),
                    ],
                )
                ace_svg = ace_result.files["上下调柱状图 SVG"].read_text(encoding="utf-8")
                self.assertIn("Corrected DE", ace_svg)
                self.assertIn("Group-specific", ace_svg)
                self.assertIn("Uncorrected DE", ace_svg)
                self.assertIn(">2720</text>", ace_svg)
                self.assertNotIn(" + ", ace_svg)

                # Intermediate v2026.12.01.8 acetyl manifest without uncorrected_up/down keys.
                ace_mid = self._source(
                    root, "acetyl", 5, 20, name="acetyl-intermediate",
                    extra_metrics={
                        "case_specific_rows": "3", "control_specific_rows": "7",
                        "uncorrected_rows": "4",
                    },
                    uncorrected_directions=("上调", "下调", "下调", "未达阈值"),
                )
                mid_result = render_preprocess_summary(ace_mid, "acetyl", font_size=9.0)
                self.assertEqual(mid_result.metrics["uncorrected_up_rows"], "1")
                self.assertEqual(mid_result.metrics["uncorrected_down_rows"], "2")
                self.assertEqual(mid_result.metrics["final_up_rows"], "9")
                self.assertEqual(mid_result.metrics["final_down_rows"], "29")

                bad = self._source(
                    root, "protein", 5, 6, name="protein-bad-final",
                    extra_metrics={
                        "case_specific_rows": "2", "control_specific_rows": "3",
                        "final_up_rows": "99", "final_down_rows": "9",
                    },
                )
                with self.assertRaisesRegex(PipelineError, "最终上调合计"):
                    render_preprocess_summary(bad, "protein")


if __name__ == "__main__":
    unittest.main()
