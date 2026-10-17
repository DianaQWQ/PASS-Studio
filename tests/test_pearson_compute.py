"""Verify Python Pearson pairwise calculations, ordering and source safety."""

from __future__ import annotations

import csv
import hashlib
import statistics
import tempfile
import unittest
from pathlib import Path

from openpyxl import Workbook

from app.pearson_compute import compute_pearson_data
from app.proteomics import PipelineError, RunResult


_ACETYL_SAMPLES = ("SCRaV_1", "SCRaV_2", "SCRaV_3", "Con_1", "Con_2", "Con_3")
_PROTEIN_SAMPLES = ("Case_1", "Control_1", "Case_2", "Control_2", "Case_3", "Control_3")
_VALUES = (
    (1, 2, 3, 4, 5, 6),
    (2, 4, 7, 8, 11, 13),
    (3, None, 1, 6, None, 2),
    (4, 8, 0, 12, 10, 9),
)


def _md5(path: Path) -> str:
    return hashlib.md5(path.read_bytes()).hexdigest()


def _source(root: Path, dataset: str) -> RunResult:
    root.mkdir()
    acetyl = dataset == "acetyl"
    samples = _ACETYL_SAMPLES if acetyl else _PROTEIN_SAMPLES
    columns = ([sample + "_sum" for sample in samples] if acetyl else
               ["LFQ intensity " + sample for sample in samples])
    normalized = (["Corrected_" + sample for sample in samples] if acetyl else
                  ["Normalized " + sample for sample in samples])
    identifier = "ACE protein accession" if acetyl else "Protein accession"
    sheet = "Merged_Data" if acetyl else "Normalized_FC_Pval"
    fc = "FC (Corrected)" if acetyl else "FC (Case/Control)"
    p = "P-value (Corrected)" if acetyl else "P-value"
    if not acetyl:
        design = root / "sample-design.csv"
        with design.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(("column", "group"))
            writer.writerows((column, "Case" if index % 2 == 0 else "Control")
                             for index, column in enumerate(columns))
        analysis = root / "analysis.csv"
        with analysis.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(("key", "value"))
            writer.writerows((("case_group", "Case"),
                              ("control_group", "Control")))
    workbook = root / ("ace_pro_merged.xlsx" if acetyl else "pro_centered.xlsx")
    book = Workbook()
    work = book.active
    work.title = sheet
    work.append([identifier, "Gene name", *columns, *normalized, fc, p])
    for index, values in enumerate(_VALUES, start=1):
        work.append([f"id{index}", f"gene{index}", *values,
                     *([999] * 6), 1.5, 0.03])
    decoy = book.create_sheet("All_Filtered" if acetyl else "All")
    decoy.append([identifier, "Gene name", *columns, *normalized, fc, p])
    decoy.append(["wrong", "wrong", *([0] * 12), 1.5, 0.03])
    book.save(workbook)
    (root / "run_info.tsv").write_text("key\tvalue\nstatus\tcomplete\n",
                                       encoding="utf-8")
    metrics = {
        "status": "complete",
        "stage": "acetyl" if acetyl else "preprocess",
        "module": "acetylation" if acetyl else "preprocess",
        "workbook_md5" if acetyl else "pro_centered_md5": _md5(workbook),
    }
    if not acetyl:
        metrics.update({"analysis_copy_md5": _md5(analysis),
                        "design_md5": _md5(design)})
    return RunResult(root, metrics, {}, "")


def _csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), list(reader)


class PearsonComputeTests(unittest.TestCase):
    def test_protein_pairwise_complete_order_and_non_overwrite(self) -> None:
        with tempfile.TemporaryDirectory(prefix="proms-pearson-") as folder:
            root = Path(folder)
            source = _source(root / "source", "protein")
            output = root / "plot"
            output.mkdir()
            workbook = source.run_dir / "pro_centered.xlsx"
            original_hash = _md5(workbook)
            result, info = compute_pearson_data(source, "protein", output)
            header, rows = _csv(result)
            self.assertEqual(header, ["sample_y", "sample_x", "group_y",
                                      "group_x", "pearson_r", "complete_pairs"])
            self.assertEqual(len(rows), 36)
            self.assertEqual([(row["sample_y"], row["sample_x"])
                              for row in rows[:6]],
                             [(sample, "Case_1") for sample in _PROTEIN_SAMPLES])
            self.assertEqual((rows[1]["group_y"], rows[1]["group_x"]),
                             ("Control", "Case"))
            self.assertEqual(int(rows[1]["complete_pairs"]), 3)
            self.assertAlmostEqual(float(rows[1]["pearson_r"]),
                                   statistics.correlation([1, 2, 4], [2, 4, 8]),
                                   places=14)
            self.assertEqual(int(rows[2]["complete_pairs"]), 4)
            self.assertAlmostEqual(float(rows[2]["pearson_r"]),
                                   statistics.correlation([1, 2, 3, 4], [3, 7, 1, 0]),
                                   places=14)
            self.assertEqual(info["source_rows"], "4")
            self.assertEqual(info["features_used"], "4")
            self.assertEqual(info["plotted_rows"], "36")
            self.assertEqual(info["source_sheet"], "Normalized_FC_Pval")
            self.assertEqual(info["case_group"], "Case")
            original_csv = result.read_bytes()
            with self.assertRaises(FileExistsError):
                compute_pearson_data(source, "protein", output)
            self.assertEqual(result.read_bytes(), original_csv)
            self.assertEqual(_md5(workbook), original_hash)
            with self.assertRaisesRegex(PipelineError, "不能位于预处理结果目录内"):
                compute_pearson_data(source, "protein", source.run_dir)
            self.assertFalse((source.run_dir / "plot_data.csv").exists())

    def test_acetyl_uses_merged_sheet_and_rejects_changed_source(self) -> None:
        with tempfile.TemporaryDirectory(prefix="proms-pearson-") as folder:
            root = Path(folder)
            source = _source(root / "source", "acetyl")
            output = root / "plot"
            output.mkdir()
            result, info = compute_pearson_data(source, "acetyl", output)
            self.assertEqual(info["source_sheet"], "Merged_Data")
            self.assertEqual(info["source_rows"], "4")
            self.assertEqual(_csv(result)[1][0]["sample_x"], "SCRaV_1")
            self.assertEqual(_csv(result)[1][0]["complete_pairs"], "4")
            with (source.run_dir / "ace_pro_merged.xlsx").open("ab") as handle:
                handle.write(b"changed")
            second = root / "second"
            second.mkdir()
            with self.assertRaisesRegex(PipelineError, "已发生变化"):
                compute_pearson_data(source, "acetyl", second)
            self.assertFalse((second / "plot_data.csv").exists())

    def test_undefined_correlation_rejected_before_write(self) -> None:
        with tempfile.TemporaryDirectory(prefix="proms-pearson-") as folder:
            root = Path(folder)
            source = _source(root / "source", "acetyl")
            workbook = source.run_dir / "ace_pro_merged.xlsx"
            from openpyxl import load_workbook
            book = load_workbook(workbook)
            work = book["Merged_Data"]
            sample_column = 3  # SCRaV_1_sum, the first intensity column.
            for row in range(2, 6):
                work.cell(row, sample_column).value = 1
            book.save(workbook)
            source.metrics["workbook_md5"] = _md5(workbook)
            output = root / "plot"
            output.mkdir()
            with self.assertRaisesRegex(PipelineError, "无法定义"):
                compute_pearson_data(source, "acetyl", output)
            self.assertFalse((output / "plot_data.csv").exists())


if __name__ == "__main__":
    unittest.main()
