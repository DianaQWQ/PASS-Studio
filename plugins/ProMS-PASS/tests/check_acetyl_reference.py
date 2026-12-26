"""Check an acetylation run against the independently corrected workbook.

The reference workbook is read only. The new workbook keeps the reference's
30 data fields, renames its first field to identify the ACE accession, and
appends the protein accession used for correction.
"""

import argparse
import csv
import math
from pathlib import Path

from openpyxl import load_workbook


REFERENCE_SHEETS = (
    "Filter_Summary",
    "Merged_Data",
    "All_Summary",
    "All_Filtered",
    "Up_Summary",
    "Up (FC>=1.5 & P<0.05)",
    "Down_Summary",
    "Down (FC<=0.667 & P<0.05)",
)
DATA_SHEETS = tuple(REFERENCE_SHEETS[i] for i in (1, 3, 5, 7))
RUN_SHEETS = (
    "乙酰化统计总览",
    *DATA_SHEETS,
    "实验组特异检出",
    "对照组特异检出",
    "未校正补充比较",
)
EXPECTED_ACCESSION_MISMATCHES = 598


def fail(message):
    raise AssertionError(message)


def numeric(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def missing(value):
    return value is None or value == "" or value == "N/A"


def data_rows(book, sheet):
    rows = book[sheet].iter_rows(values_only=False)
    header = tuple(cell.value for cell in next(rows))
    data = []
    for excel_row, row in enumerate(rows, start=2):
        if all(cell.value is None for cell in row):
            continue
        if len(row) < 30 or missing(row[1].value):
            fail(f"{sheet} row {excel_row}: missing Gene name or data fields")
        data.append((excel_row, row))
    return header, data


def check_value(reference, actual, sheet, excel_row, column):
    if missing(reference) and missing(actual):
        return 0.0
    if numeric(reference) and numeric(actual):
        if not math.isfinite(reference) or not math.isfinite(actual):
            fail(f"{sheet} row {excel_row} column {column}: nonfinite value")
        error = abs(reference - actual)
        # Raw intensity sums may be large; all later values have six-decimal
        # rounding except for the unrounded t-test P-value.
        tolerance = 1e-12 if column == 30 else 1e-6 if 5 <= column <= 10 else 5e-7
        if error > tolerance:
            fail(
                f"{sheet} row {excel_row} column {column}: "
                f"reference={reference!r}, actual={actual!r}, error={error:g}"
            )
        return error
    if reference != actual:
        fail(
            f"{sheet} row {excel_row} column {column}: "
            f"reference={reference!r}, actual={actual!r}"
        )
    return 0.0


def read_manifest(path):
    if not path.is_file():
        fail(f"Missing manifest: {path}")
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, delimiter="\t")
        if reader.fieldnames != ["key", "value"]:
            fail(f"Manifest must have key and value columns: {path}")
        values = {}
        for row in reader:
            key = row["key"]
            if key in values:
                fail(f"Duplicate manifest key: {key}")
            values[key] = row["value"]
    if values.get("status") != "complete":
        fail(f"Manifest status is not complete: {values.get('status')!r}")
    return values


def read_best_protein(path):
    book = load_workbook(path, read_only=True, data_only=True)
    try:
        if "Normalized_FC_Pval" not in book:
            fail("Protein workbook has no Normalized_FC_Pval sheet")
        rows = book["Normalized_FC_Pval"].iter_rows(values_only=True)
        header = next(rows)
        expected = (
            "Protein accession", "Gene name", "LFQ intensity SCRaV_1",
            "LFQ intensity SCRaV_2", "LFQ intensity SCRaV_3",
            "LFQ intensity Con_1", "LFQ intensity Con_2",
            "LFQ intensity Con_3",
        )
        if tuple(header[i] for i in (0, 2, 4, 5, 6, 7, 8, 9)) != expected:
            fail("Protein workbook columns differ from the corrected baseline")
        best = {}
        for row in rows:
            gene = row[2]
            if missing(gene):
                continue
            total = sum(value if numeric(value) else 0 for value in row[4:10])
            # The baseline uses strict >, so the first row wins a tie.
            if gene not in best or total > best[gene][0]:
                best[gene] = (total, row[0])
        return {gene: item[1] for gene, item in best.items()}
    finally:
        book.close()


def compare(run, reference, protein=None):
    run_book = load_workbook(run / "ace_pro_merged.xlsx", read_only=True, data_only=True)
    reference_book = load_workbook(reference, read_only=True, data_only=True)
    try:
        if tuple(run_book.sheetnames) != RUN_SHEETS:
            fail(f"Unexpected run sheet names/order: {run_book.sheetnames}")
        if tuple(reference_book.sheetnames) != REFERENCE_SHEETS:
            fail(f"Unexpected reference sheet names/order: {reference_book.sheetnames}")

        data = {}
        max_error = 0.0
        for sheet in DATA_SHEETS:
            reference_header, reference_rows = data_rows(reference_book, sheet)
            current_header, current_rows = data_rows(run_book, sheet)
            if len(reference_header) != 30 or len(current_header) != 31:
                fail(f"{sheet}: expected 30 reference and 31 run columns")
            if reference_header[0] != "Protein accession":
                fail(f"{sheet}: unexpected reference accession header")
            if current_header[0] != "ACE protein accession":
                fail(f"{sheet}: unexpected ACE accession header")
            if current_header[1:30] != reference_header[1:30]:
                fail(f"{sheet}: legacy column headers differ")
            if current_header[30] != "Correction protein accession":
                fail(f"{sheet}: correction accession column missing")
            if len(reference_rows) != len(current_rows):
                fail(f"{sheet}: row count {len(current_rows)} != {len(reference_rows)}")
            if [row[1].value for _, row in current_rows] != [
                row[1].value for _, row in reference_rows
            ]:
                fail(f"{sheet}: gene membership or ordering differs")
            for (_, old), (excel_row, new) in zip(reference_rows, current_rows):
                for column in range(1, 31):
                    max_error = max(
                        max_error,
                        check_value(old[column - 1].value, new[column - 1].value,
                                    sheet, excel_row, column),
                    )
                if sheet != "Merged_Data":
                    for index in (28, 29):
                        cell = new[index]
                        if cell.data_type != "n" or not numeric(cell.value):
                            fail(f"{sheet} row {excel_row}: FC/P must be Excel numeric")
            data[sheet] = (reference_rows, current_rows)

        merged_ref, merged = data["Merged_Data"]
        matched = 0
        mismatched_accessions = 0
        expected_protein = read_best_protein(protein) if protein else None
        for (_, old), (excel_row, new) in zip(merged_ref, merged):
            gene = new[1].value
            has_reference_protein = all(not missing(old[i].value) for i in range(16, 22))
            chosen = new[30].value
            if has_reference_protein:
                matched += 1
                if missing(chosen):
                    fail(f"Merged_Data row {excel_row}: missing correction protein accession")
                if chosen != new[0].value:
                    mismatched_accessions += 1
            elif not missing(chosen):
                fail(f"Merged_Data row {excel_row}: unmatched gene has protein accession")
            if expected_protein is not None and chosen != expected_protein.get(gene):
                fail(
                    f"Merged_Data row {excel_row}: selected protein accession "
                    f"{chosen!r} != {expected_protein.get(gene)!r}"
                )
        if mismatched_accessions != EXPECTED_ACCESSION_MISMATCHES:
            fail(
                f"ACE/protein accession mismatch count {mismatched_accessions} "
                f"!= {EXPECTED_ACCESSION_MISMATCHES}"
            )

        values = read_manifest(run / "run_info.tsv")
        expected_counts = {
            "input_rows": sum(int(old[3].value) for _, old in merged_ref),
            "gene_rows": len(merged),
            "matched_rows": matched,
            "kept_rows": len(data["All_Filtered"][1]),
            "up_rows": len(data[DATA_SHEETS[2]][1]),
            "down_rows": len(data[DATA_SHEETS[3]][1]),
        }
        for key, expected in expected_counts.items():
            try:
                actual = int(values[key])
            except (KeyError, TypeError, ValueError) as error:
                fail(f"Manifest has no valid {key}: {error}")
            if actual != expected:
                fail(f"Manifest {key}={actual} != {expected}")

        print(
            f"PASS: sites {expected_counts['input_rows']}, "
            f"genes {len(merged)}, matched {matched}, "
            f"kept {expected_counts['kept_rows']}, "
            f"Up {expected_counts['up_rows']}, Down {expected_counts['down_rows']}; "
            f"accession differences {mismatched_accessions}; "
            f"max numeric error {max_error:.3g}"
        )
    finally:
        run_book.close()
        reference_book.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, required=True, help="Acetylation run directory")
    parser.add_argument("--reference", type=Path, required=True,
                        help="Independently corrected ace_pro_merged_corrected.xlsx")
    parser.add_argument("--protein", type=Path,
                        help="Optional pro_centered.xlsx for independent isoform checks")
    args = parser.parse_args()
    compare(args.run, args.reference, args.protein)


if __name__ == "__main__":
    main()
