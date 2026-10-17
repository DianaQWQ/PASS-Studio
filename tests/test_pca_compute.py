"""Meaningful checks for Python PCA feature selection and verified sources."""

from __future__ import annotations

import csv
import hashlib
import statistics
import tempfile
import unittest
from pathlib import Path

from openpyxl import Workbook

from app.pca_compute import compute_pca_scores
from app.proteomics import PipelineError, RunResult


PROTEIN_COLUMNS = [f"LFQ intensity {name}" for name in
                   ("Case_1", "Case_2", "Case_3", "Control_1", "Control_2", "Control_3")]
ACETYL_SAMPLES = ("SCRaV_1", "SCRaV_2", "SCRaV_3", "Con_1", "Con_2", "Con_3")
ABUNDANCES = (
    (4, 8, 16, 2, 4, 8),
    (2, 4, 8, 16, 8, 4),
    (0, 1, 2, 0, 1, 2),
    (0, 0, 0, 0, 0, 0),
    (1, 1, 1, 1, 1, 1),
    (0, 1, 0, 0, 1, 0),
)


def _md5(path: Path) -> str:
    return hashlib.md5(path.read_bytes()).hexdigest()


def _workbook(path: Path, sheet: str, columns: list[str], *, acetyl: bool) -> None:
    book = Workbook()
    worksheet = book.active
    worksheet.title = sheet
    identifier = "ACE protein accession" if acetyl else "Protein accession"
    normalized = ([f"Corrected_{name}" for name in ACETYL_SAMPLES]
                  if acetyl else [f"Normalized {name.removeprefix('LFQ intensity ')}"
                                  for name in columns])
    fc = "FC (Corrected)" if acetyl else "FC (Case/Control)"
    p = "P-value (Corrected)" if acetyl else "P-value"
    worksheet.append([identifier, "Gene name", *columns, *normalized, fc, p])
    for index, values in enumerate(ABUNDANCES, start=1):
        worksheet.append([f"id{index}", f"gene{index}", *values,
                          *([999] * 6), 1.5, 0.03])
    if acetyl:
        decoy = book.create_sheet("Merged_Data")
        decoy.append([identifier, "Gene name", *columns, *normalized, fc, p])
        decoy.append(["wrong-sheet", "wrong", *([0] * 12), 1.5, 0.03])
    book.save(path)


def _protein_source(root: Path) -> RunResult:
    root.mkdir()
    design = root / "sample-design.csv"
    with design.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(("column", "group"))
        writer.writerows((column, "Case" if index < 3 else "Control")
                         for index, column in enumerate(PROTEIN_COLUMNS))
    analysis = root / "analysis.csv"
    with analysis.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(("key", "value"))
        writer.writerows((key, value) for key, value in
                         (("case_group", "Case"), ("control_group", "Control")))
    workbook = root / "pro_centered.xlsx"
    _workbook(workbook, "Normalized_FC_Pval", PROTEIN_COLUMNS, acetyl=False)
    (root / "run_info.tsv").write_text("key\tvalue\nstatus\tcomplete\n",
                                       encoding="utf-8")
    return RunResult(
        run_dir=root,
        metrics={"status": "complete", "stage": "preprocess",
                 "module": "preprocess", "analysis_copy_md5": _md5(analysis),
                 "design_md5": _md5(design), "pro_centered_md5": _md5(workbook)},
        files={"中心化结果表": workbook},
        log="",
    )


def _acetyl_source(root: Path) -> RunResult:
    root.mkdir()
    workbook = root / "ace_pro_merged.xlsx"
    columns = [name + "_sum" for name in ACETYL_SAMPLES]
    _workbook(workbook, "All_Filtered", columns, acetyl=True)
    (root / "run_info.tsv").write_text("key\tvalue\nstatus\tcomplete\n",
                                       encoding="utf-8")
    return RunResult(
        run_dir=root,
        metrics={"status": "complete", "stage": "acetyl",
                 "module": "acetylation", "workbook_md5": _md5(workbook)},
        files={"乙酰化结果 Excel": workbook},
        log="",
    )


class PcaComputeTests(unittest.TestCase):
    def test_protein_selection_imputation_and_non_overwrite(self) -> None:
        with tempfile.TemporaryDirectory(prefix="proms-pca-compute-") as folder:
            root = Path(folder)
            source = _protein_source(root / "source")
            output = root / "plot"
            output.mkdir()
            workbook_bytes = (source.run_dir / "pro_centered.xlsx").read_bytes()
            scores_path, info = compute_pca_scores(source, "protein", output)
            with scores_path.open("r", encoding="utf-8", newline="") as handle:
                scores = list(csv.DictReader(handle))
            self.assertEqual(len(scores), 6)
            self.assertEqual(info["features_used"], "3")
            self.assertEqual(info["features_dropped_after_selection"], "1")
            self.assertEqual(info["source_rows"], "6")
            self.assertEqual([row["sample"] for row in scores],
                             [name.removeprefix("LFQ intensity ")
                              for name in PROTEIN_COLUMNS])
            self.assertEqual([row["group"] for row in scores],
                             ["Case"] * 3 + ["Control"] * 3)
            self.assertLess(statistics.fmean(float(row["PC1"])
                                             for row in scores[:3]), 0)
            self.assertAlmostEqual(sum(float(row["PC1"]) for row in scores), 0)
            self.assertAlmostEqual(sum(float(row["PC2"]) for row in scores), 0)
            self.assertAlmostEqual(float(scores[0]["variance_pc1_percent"]),
                                   50.205346554, places=5)
            self.assertAlmostEqual(float(scores[0]["variance_pc2_percent"]),
                                   33.333333333, places=5)
            self.assertAlmostEqual(float(scores[0]["PC1"]),
                                   -0.207804483, places=5)
            original_csv = scores_path.read_bytes()
            with self.assertRaises(FileExistsError):
                compute_pca_scores(source, "protein", output)
            self.assertEqual(scores_path.read_bytes(), original_csv)
            self.assertEqual((source.run_dir / "pro_centered.xlsx").read_bytes(),
                             workbook_bytes)
            with self.assertRaisesRegex(PipelineError, "不能位于预处理结果目录内"):
                compute_pca_scores(source, "protein", source.run_dir)
            self.assertFalse((source.run_dir / "plot_data.csv").exists())

    def test_acetyl_uses_filtered_sheet_and_rejects_changed_workbook(self) -> None:
        with tempfile.TemporaryDirectory(prefix="proms-pca-compute-") as folder:
            root = Path(folder)
            source = _acetyl_source(root / "source")
            output = root / "plot"
            output.mkdir()
            scores_path, info = compute_pca_scores(source, "acetyl", output)
            self.assertEqual(info["source_sheet"], "All_Filtered")
            self.assertEqual(info["source_rows"], "6")
            self.assertEqual(info["features_used"], "3")
            self.assertTrue(scores_path.is_file())
            with (source.run_dir / "ace_pro_merged.xlsx").open("ab") as handle:
                handle.write(b"changed")
            second = root / "second"
            second.mkdir()
            with self.assertRaisesRegex(PipelineError, "已发生变化"):
                compute_pca_scores(source, "acetyl", second)
            self.assertFalse((second / "plot_data.csv").exists())


if __name__ == "__main__":
    unittest.main()
