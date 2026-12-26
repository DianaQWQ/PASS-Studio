"""Check RSD calculation, group filtering, provenance, and non-overwrite."""

from __future__ import annotations

import csv
import hashlib
import tempfile
import unittest
from pathlib import Path

from openpyxl import Workbook

from app.matrix_input import RSD_COMPANY
from app.proteomics import PipelineError, RunResult
from app.rsd_compute import compute_rsd_data, read_qc_input


_SAMPLES = ("SCRaV_1", "SCRaV_2", "SCRaV_3", "Con_1", "Con_2", "Con_3")
_VALUES = (
    (1, 2, 3, 2, 2, 2),  # Case 50%, control 0%.
    (1, 0, 3, 3, 4, 5),  # Only control 25%.
    (0, 0, 0, 0, 0, 0),  # Neither group.
    (10, 10, 10, 0, 0, 0),  # Only case 0%.
)


def _md5(path: Path) -> str:
    return hashlib.md5(path.read_bytes()).hexdigest()


def _source(root: Path, dataset: str) -> RunResult:
    root.mkdir()
    acetyl = dataset == "acetyl"
    identifier = "ACE protein accession" if acetyl else "Protein accession"
    sheet = "Merged_Data" if acetyl else "Normalized_FC_Pval"
    if acetyl:
        columns = [sample + "_sum" for sample in _SAMPLES]
        normalized = ["Corrected_" + sample for sample in _SAMPLES]
        fc, p = "FC (Corrected)", "P-value (Corrected)"
    else:
        # Deliberately interleave groups to check membership, not position.
        samples = ("SCRaV_1", "Con_1", "SCRaV_2", "Con_2", "SCRaV_3", "Con_3")
        columns = ["LFQ intensity " + sample for sample in samples]
        normalized = ["Normalized " + sample for sample in samples]
        fc, p = "FC (SCRaV/Con)", "P-value"
        design = root / "sample-design.csv"
        with design.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(("column", "group"))
            writer.writerows((column, "SCRaV" if index % 2 == 0 else "Con")
                             for index, column in enumerate(columns))
        analysis = root / "analysis.csv"
        with analysis.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(("key", "value"))
            writer.writerows((key, value) for key, value in
                             (("case_group", "SCRaV"), ("control_group", "Con")))
    workbook = root / ("ace_pro_merged.xlsx" if acetyl else "pro_centered.xlsx")
    book = Workbook()
    work = book.active
    work.title = sheet
    work.append([identifier, "Gene name", *columns, *normalized, fc, p])
    for index, group_values in enumerate(_VALUES, start=1):
        values = (group_values if acetyl else
                  (group_values[0], group_values[3], group_values[1],
                   group_values[4], group_values[2], group_values[5]))
        work.append([f"id{index}", None if index == 2 else f"gene{index}",
                     *values, *([999] * 6), 1.5, 0.03])
    decoy = book.create_sheet("All_Filtered" if acetyl else "All")
    decoy.append([identifier, "Gene name", *columns, *normalized, fc, p])
    decoy.append(["wrong-sheet", "wrong", *([0] * 12), 1.5, 0.03])
    book.save(workbook)
    (root / "run_info.tsv").write_text("key\tvalue\nstatus\tcomplete\n",
                                       encoding="utf-8")
    metrics = {"status": "complete",
               "stage": "acetyl" if acetyl else "preprocess",
               "module": "acetylation" if acetyl else "preprocess",
               "workbook_md5" if acetyl else "pro_centered_md5": _md5(workbook)}
    if not acetyl:
        metrics.update({"analysis_copy_md5": _md5(analysis),
                        "design_md5": _md5(design)})
    return RunResult(root, metrics, {}, "")


def _data(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


class RsdComputeTests(unittest.TestCase):
    def test_sample_plots_use_the_actual_protein_design(self) -> None:
        with tempfile.TemporaryDirectory(prefix="proms-qc-design-") as folder:
            source = _source(Path(folder) / "protein", "protein")
            design = source.run_dir / "sample-design.csv"
            design.write_text("\n".join(design.read_text(encoding="utf-8").splitlines()[:5]) + "\n",
                              encoding="utf-8")
            source.metrics["design_md5"] = _md5(design)
            qc = read_qc_input(source, "protein", sample_plot=True)
            self.assertEqual(qc.matrix.shape, (4, 4))
            self.assertEqual(qc.samples, ["SCRaV_1", "Con_1", "SCRaV_2", "Con_2"])
            with self.assertRaisesRegex(PipelineError, "每组各三个"):
                read_qc_input(source, "protein")

    def test_protein_groupwise_sample_sd_and_non_overwrite(self) -> None:
        with tempfile.TemporaryDirectory(prefix="proms-rsd-compute-") as folder:
            root = Path(folder)
            source = _source(root / "source", "protein")
            output = root / "plot"
            output.mkdir()
            workbook = source.run_dir / "pro_centered.xlsx"
            original_hash = _md5(workbook)
            data_path, metadata = compute_rsd_data(source, "protein", output)
            rows = _data(data_path)
            self.assertEqual(
                [(row["feature_id"], row["group"]) for row in rows],
                [("id1", "SCRaV"), ("id4", "SCRaV"),
                 ("id1", "Con"), ("id2", "Con")],
            )
            self.assertEqual([float(row["RSD_percent"]) for row in rows],
                             [50.0, 0.0, 0.0, 25.0])
            self.assertEqual(rows[-1]["gene"], "id2")
            self.assertEqual(metadata["source_sheet"], "Normalized_FC_Pval")
            self.assertEqual(metadata["source_rows"], "4")
            self.assertEqual(metadata["features_used"], "3")
            self.assertEqual(metadata["features_dropped_after_selection"], "4")
            self.assertEqual(metadata["case_rows"], "2")
            self.assertEqual(metadata["control_rows"], "2")
            coverage = _data(output / "rsd_coverage.csv")
            self.assertEqual([int(row["features"]) for row in coverage[:4]], [1, 0, 1, 2])
            self.assertEqual([int(row["included_in_rsd"]) for row in coverage[:4]], [0, 0, 0, 2])
            original_data = data_path.read_bytes()
            with self.assertRaises(FileExistsError):
                compute_rsd_data(source, "protein", output)
            self.assertEqual(data_path.read_bytes(), original_data)
            self.assertEqual(_md5(workbook), original_hash)
            with self.assertRaisesRegex(PipelineError, "不能位于预处理结果目录内"):
                compute_rsd_data(source, "protein", source.run_dir)
            self.assertFalse((source.run_dir / "plot_data.csv").exists())

    def test_company_reads_verified_sites_and_limits_rsd_values(self) -> None:
        with tempfile.TemporaryDirectory(prefix="proms-rsd-sites-") as folder:
            root = Path(folder)
            source = _source(root / "source", "acetyl")
            upstream = root / "prepared"
            upstream.mkdir()
            workbook = upstream / "ace.xlsx"
            book = Workbook()
            sheet = book.active
            sheet.append(["ACE input"])
            sheet.append(["Protein accession", "Position", "Gene name", "Description",
                          "Protein count", "Peptide count", *["Intensity " + s for s in _SAMPLES]])
            sheet.append(["p1", 2, "g", "", 1, 2, 2, 0, 4, 2, 2, 2])
            sheet.append(["p1", 5, "g", "", 1, 2, 1, None, 10, 2, 2, 2])
            sheet.append([None] * 6 + [3, 0, 14, 4, 4, 4])
            book.save(workbook)
            source.metrics.update(ace_input=str(root / "moved" / "ace.xlsx"),
                                  ace_md5=_md5(workbook), input_rows="2")
            output = root / "plot"
            output.mkdir()
            data_path, metadata = compute_rsd_data(source, "acetyl", output, RSD_COMPANY)
            data = _data(data_path)
            self.assertAlmostEqual(float(data[0]["RSD_percent"]), 100 * 2**0.5 / 3)
            self.assertEqual([(row["feature_id"], row["group"]) for row in data],
                             [("p1:2 (row 3)", "SCRaV"), ("p1:2 (row 3)", "Con"), ("p1:5 (row 4)", "Con")])
            self.assertEqual(Path(metadata["source_workbook"]), workbook.resolve())
            self.assertEqual(metadata["source_rows"], "2")
            coverage = _data(output / "rsd_coverage.csv")
            self.assertEqual((coverage[2]["features"], coverage[2]["included_in_rsd"]), ("2", "1"))

    def test_acetyl_uses_merged_sheet_and_rejects_changed_workbook(self) -> None:
        with tempfile.TemporaryDirectory(prefix="proms-rsd-compute-") as folder:
            root = Path(folder)
            source = _source(root / "source", "acetyl")
            output = root / "plot"
            output.mkdir()
            data_path, metadata = compute_rsd_data(source, "acetyl", output)
            self.assertEqual(metadata["source_sheet"], "Merged_Data")
            self.assertEqual(metadata["source_rows"], "4")
            self.assertEqual(len(_data(data_path)), 4)
            with (source.run_dir / "ace_pro_merged.xlsx").open("ab") as handle:
                handle.write(b"changed")
            second = root / "second"
            second.mkdir()
            with self.assertRaisesRegex(PipelineError, "已发生变化"):
                compute_rsd_data(source, "acetyl", second)
            self.assertFalse((second / "plot_data.csv").exists())

    def test_invalid_abundance_rejected_before_output(self) -> None:
        with tempfile.TemporaryDirectory(prefix="proms-rsd-compute-") as folder:
            root = Path(folder)
            source = _source(root / "source", "acetyl")
            workbook = source.run_dir / "ace_pro_merged.xlsx"
            book = Workbook()
            work = book.active
            work.title = "Merged_Data"
            columns = [sample + "_sum" for sample in _SAMPLES]
            work.append(["ACE protein accession", "Gene name", *columns,
                         *["Corrected_" + sample for sample in _SAMPLES],
                         "FC (Corrected)", "P-value (Corrected)"])
            work.append(["bad", "bad", -1, 2, 3, 4, 5, 6,
                         *([1] * 6), 1.5, 0.03])
            book.save(workbook)
            source.metrics["workbook_md5"] = _md5(workbook)
            output = root / "plot"
            output.mkdir()
            with self.assertRaisesRegex(PipelineError, "有限非负"):
                compute_rsd_data(source, "acetyl", output)
            self.assertFalse((output / "plot_data.csv").exists())


if __name__ == "__main__":
    unittest.main()
