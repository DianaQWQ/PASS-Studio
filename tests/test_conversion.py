import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "runtime"))

import pyarrow as pa
import pyarrow.parquet as pq
from openpyxl import load_workbook

from conversion import Cancelled, export_workbook


class ConversionTest(unittest.TestCase):
    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory()
        self.addCleanup(self.scratch.cleanup)
        self.directory = Path(self.scratch.name)
        self.source = self.directory / "心肌.parquet"
        self.rows = [
            (1, "=1+1", [1]),
            (2, "", []),
            (None, None, None),
            (4, "{=SUM(A1)}", [0, 2]),
            (5, "https://example.com", []),
            (6, "0003", [3]),
            (1234567890123456789, "结束", []),
        ]
        table = pa.table(dict(zip(("id", "label", "ptms"), zip(*self.rows, strict=True), strict=True)))
        pq.write_table(table, self.source, row_group_size=2)

    def test_split_retains_order_types_and_all_null_rows(self):
        result = export_workbook(self.source, self.directory, row_limit=3)
        self.assertEqual((result["rows"], result["sheets"]), (7, 3))
        workbook = load_workbook(result["path"], read_only=True)
        self.addCleanup(workbook.close)
        seen = []
        for sheet, count in zip(workbook.worksheets, (3, 3, 1), strict=True):
            rows = list(sheet.iter_rows())
            self.assertEqual(tuple(cell.value for cell in rows[0]), ("id", "label", "ptms"))
            self.assertEqual(len(rows), count + 1)
            self.assertTrue(all(cell.data_type != "f" for row in rows for cell in row))
            seen.extend(tuple(cell.value for cell in row) for row in rows[1:])
        self.assertEqual(seen, [
            (1, "=1+1", "[1]"), (2, "", "[]"), (None, None, None), (4, "{=SUM(A1)}", "[0,2]"),
            (5, "https://example.com", "[]"), (6, "0003", "[3]"), ("1234567890123456789", "结束", "[]"),
        ])
        repeated = export_workbook(self.source, self.directory)
        self.assertEqual(Path(repeated["path"]).name, "心肌 (2).xlsx")

    def test_cancel_does_not_publish_workbook(self):
        stop = False

        def progress(stage, count, _total):
            nonlocal stop
            if stage == "writing" and count:
                stop = True

        with self.assertRaises(Cancelled):
            export_workbook(self.source, self.directory, progress, lambda: stop)
        self.assertEqual(list(self.directory.iterdir()), [self.source])
