"""Compare one ProMS PASS run with the existing protein workbooks."""

import argparse
import math
from pathlib import Path

from openpyxl import load_workbook


def fail(message):
    raise AssertionError(message)


def sheet_rows(path, sheet):
    book = load_workbook(path, read_only=True, data_only=True)
    return list(book[sheet].values)


def choose_sheet(path, prefix):
    book = load_workbook(path, read_only=True, data_only=True)
    matches = [name for name in book.sheetnames if name.startswith(prefix)]
    if len(matches) != 1:
        fail(f"Expected one {prefix} sheet in {path}, found {matches}")
    return list(book[matches[0]].values)


def compare(run, centered_reference, de_reference):
    old = sheet_rows(centered_reference, "Normalized_FC_Pval")
    new = sheet_rows(run / "pro_centered.xlsx", "Normalized_FC_Pval")
    if len(old) != len(new):
        fail(f"Centered row counts differ: {len(old)-1} versus {len(new)-1}")
    if old[0] != new[0]:
        fail("Centered table headers differ")
    max_p_error = 0.0
    for excel_row, (left, right) in enumerate(zip(old[1:], new[1:]), start=2):
        for column, (a, b) in enumerate(zip(left[:17], right[:17]), start=1):
            if isinstance(a, (int, float)) and isinstance(b, (int, float)):
                if not math.isclose(a, b, abs_tol=1e-9, rel_tol=0):
                    fail(f"Value differs at row {excel_row}, column {column}")
            elif a != b:
                fail(f"Value differs at row {excel_row}, column {column}")
        p_old, p_new = left[17], right[17]
        if isinstance(p_old, (int, float)) and isinstance(p_new, (int, float)):
            error = abs(p_old - p_new)
            max_p_error = max(max_p_error, error)
            if error > 1e-12:
                fail(f"P-value differs at row {excel_row}: {error}")
        elif p_old != p_new:
            fail(f"P-value status differs at row {excel_row}")

    de_all = sheet_rows(run / "pro_DE.xlsx", "All")
    expected_ids = [
        row[0] for row in old[1:]
        if sum(isinstance(x, (int, float)) and x > 0 for x in row[4:7]) >= 2
        and sum(isinstance(x, (int, float)) and x > 0 for x in row[7:10]) >= 2
    ]
    if [row[0] for row in de_all[1:]] != expected_ids:
        fail("All sheet does not match the two-nonzero-per-group rule")
    for name in ("Up", "Down"):
        current = sheet_rows(run / "pro_DE.xlsx", name)
        reference = choose_sheet(de_reference, name)
        if [row[0] for row in current[1:]] != [row[0] for row in reference[1:]]:
            fail(f"{name} membership or ordering differs")
    for name in ("protein_volcano.pdf", "protein_volcano.png", "run_info.tsv"):
        if not (run / name).is_file():
            fail(f"Missing output: {name}")
    print(
        f"PASS: centered {len(new)-1}, kept {len(de_all)-1}, "
        f"Up {len(sheet_rows(run / 'pro_DE.xlsx', 'Up'))-1}, "
        f"Down {len(sheet_rows(run / 'pro_DE.xlsx', 'Down'))-1}; "
        f"max P error {max_p_error:.3g}"
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--reference-centered", type=Path, required=True)
    parser.add_argument("--reference-de", type=Path, required=True)
    args = parser.parse_args()
    compare(args.run, args.reference_centered, args.reference_de)


if __name__ == "__main__":
    main()