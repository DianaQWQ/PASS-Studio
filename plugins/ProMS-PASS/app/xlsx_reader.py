"""Read XLSX headers without scanning dimensionless worksheets during opening.

openpyxl 3.1.5's read-only dimension discovery consumes sheetData when a
streamed worksheet has no dimension element. Large, unused detail sheets can
therefore delay every workbook open. Inspect start tags only until sheetData;
actual values remain streamed by openpyxl's unchanged worksheet reader.
"""
from openpyxl import load_workbook as _standard_load_workbook
from openpyxl.reader.excel import ExcelReader
from openpyxl.worksheet._read_only import ReadOnlyWorksheet
from openpyxl.worksheet.dimensions import SheetDimension
from openpyxl.xml.functions import iterparse

_DIMENSION = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}dimension'
_DATA = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}sheetData'


class _HeaderWorksheet(ReadOnlyWorksheet):
    def _get_size(self):
        with self._get_source() as source:
            for _, element in iterparse(source, events=('start',)):
                if element.tag == _DIMENSION:
                    bounds = SheetDimension.from_tree(element).boundaries
                    self._min_column, self._min_row, self._max_column, self._max_row = bounds
                    return
                if element.tag == _DATA:
                    # Unknown dimensions are valid for write-only workbooks.
                    # Do not invent a range or discard later columns/rows.
                    return


class _HeaderExcelReader(ExcelReader):
    def read_worksheets(self):
        if not self.read_only:
            return super().read_worksheets()
        for sheet, relationship in self.parser.find_sheets():
            if relationship.target not in self.valid_files:
                continue
            if 'chartsheet' in relationship.Type:
                self.read_chartsheet(sheet, relationship)
                continue
            worksheet = _HeaderWorksheet(self.wb, sheet.name, relationship.target, self.shared_strings)
            worksheet.sheet_state = sheet.state
            self.wb._sheets.append(worksheet)


def load_workbook(filename, read_only=False, keep_vba=False, data_only=False,
                  keep_links=True, rich_text=False):
    """Compatible loader; only read-only header discovery is optimized.

    No library-global patches are installed, so GUI workers and ordinary
    openpyxl users can run concurrently. Caller must still close the workbook.
    """
    if not read_only:
        return _standard_load_workbook(filename, read_only=read_only, keep_vba=keep_vba,
                                       data_only=data_only, keep_links=keep_links, rich_text=rich_text)
    reader = _HeaderExcelReader(filename, read_only=True, keep_vba=keep_vba,
                               data_only=data_only, keep_links=keep_links, rich_text=rich_text)
    reader.read()
    return reader.wb
