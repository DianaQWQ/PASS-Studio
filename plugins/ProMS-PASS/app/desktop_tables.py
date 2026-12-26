"""Bounded, read-only table browsing. Search and sort never alter source files."""
from __future__ import annotations

from collections import OrderedDict
import csv
from datetime import date, datetime
from itertools import islice
import math
from pathlib import Path
import threading

from openpyxl.utils import get_column_letter

from app.xlsx_reader import load_workbook
from app.proteomics import PipelineError

TABLE_EXTENSIONS = {'.xlsx', '.csv', '.tsv', '.txt'}
OVERVIEW_SHEETS = ('蛋白组统计总览', '乙酰化统计总览')
PRIMARY_DATA_SHEETS = ('All', 'All_Filtered', 'Merged_Data')
MAX_ROWS = 100_000
MAX_CELLS = 1_000_000
MAX_COLUMNS = 256


def _default_sheet(sheets):
    if sheets and sheets[0] in OVERVIEW_SHEETS:
        for candidate in PRIMARY_DATA_SHEETS:
            if candidate in sheets:
                return candidate
    return sheets[0]


def _read_overview_rows(source, cap):
    raw_rows = []
    first_col = None
    last_col = -1
    truncated = False
    limit = min(cap, MAX_ROWS)
    for raw in source:
        populated = [i for i, value in enumerate(raw) if value not in (None, '')]
        if not populated:
            continue
        if len(raw_rows) >= limit:
            truncated = True
            break
        first_col = populated[0] if first_col is None else min(first_col, populated[0])
        last_col = max(last_col, populated[-1])
        raw_rows.append(raw)
    if not raw_rows or first_col is None:
        return [], [], False, False, limit
    column_truncated = (last_col - first_col + 1) > MAX_COLUMNS
    end_col = min(last_col + 1, first_col + MAX_COLUMNS)
    names = [f'{get_column_letter(index + 1)} 列' for index in range(first_col, end_col)]
    row_cap = min(cap, MAX_ROWS, max(1, MAX_CELLS // len(names)))
    if len(raw_rows) > row_cap:
        raw_rows = raw_rows[:row_cap]
        truncated = True
    rows = [
        [_value(raw[i]) if i < len(raw) else None for i in range(first_col, end_col)]
        for raw in raw_rows
    ]
    return names, rows, truncated, column_truncated, row_cap


def _value(value):
    if value is None or isinstance(value, (str, bool, int)): return value
    if isinstance(value, float): return value if math.isfinite(value) else str(value)
    if isinstance(value, (date, datetime)): return value.isoformat()
    return str(value)


class TableStore:
    def __init__(self):
        self.cache = OrderedDict()
        self.lock = threading.RLock()

    def _read(self, path, sheet, header, cap):
        if path.suffix.lower() not in TABLE_EXTENSIONS or not path.is_file():
            raise PipelineError("仅支持存在的 XLSX、CSV、TSV 或制表符文本表格。")
        if path.stat().st_size > 512 * 1024**2:
            raise PipelineError("文件超过 512 MiB 预览上限，请在外部程序中查看。")
        book = handle = None
        try:
            if path.suffix.lower() == '.xlsx':
                book = load_workbook(path, read_only=True, data_only=True)
                sheets = book.sheetnames
                actual = sheet or _default_sheet(sheets)
                if actual not in sheets: raise PipelineError("工作表已不存在，请重新选择。")
                source = book[actual].iter_rows(min_row=header, max_col=MAX_COLUMNS + 1, values_only=True)
            else:
                with path.open('rb') as raw: sample = raw.read(4096)
                try: sample.decode('utf-8-sig'); encoding = 'utf-8-sig'
                except UnicodeDecodeError: encoding = 'gb18030'
                handle = path.open('r', encoding=encoding, newline='')
                source = csv.reader(handle, delimiter=',' if path.suffix.lower() == '.csv' else '\t')
                source = islice(source, header - 1, None)
                sheets = ['数据']; actual = '数据'
                if sheet and sheet != actual: raise PipelineError("文本文件只有一个数据表。")
            names = list(next(source, ()))
            while names and names[-1] in (None, ''): names.pop()
            if not names:
                if path.suffix.lower() == '.xlsx' and actual in OVERVIEW_SHEETS and header == 1:
                    names, rows, truncated, column_truncated, row_cap = _read_overview_rows(source, cap)
                    if names:
                        return {'path': str(path), 'sheets': sheets, 'sheet': actual, 'header_row': header,
                                'columns': names, 'rows': rows, 'truncated': truncated, 'column_truncated': column_truncated,
                                'scan_limit': row_cap, 'read_rows': len(rows)}
                raise PipelineError("所选表头为空，请调整表头行。")
            column_truncated = len(names) > MAX_COLUMNS
            names = [str(x).strip() if x not in (None, '') else f'未命名列 {i+1}' for i, x in enumerate(names[:MAX_COLUMNS])]
            row_cap = min(cap, MAX_ROWS, max(1, MAX_CELLS // len(names)))
            rows = []
            truncated = False
            for raw in source:
                if not any(value not in (None, '') for value in raw): continue
                if len(rows) >= row_cap: truncated = True; break
                rows.append([_value(raw[i]) if i < len(raw) else None for i in range(len(names))])
            return {'path': str(path), 'sheets': sheets, 'sheet': actual, 'header_row': header,
                    'columns': names, 'rows': rows, 'truncated': truncated, 'column_truncated': column_truncated,
                    'scan_limit': row_cap, 'read_rows': len(rows)}
        finally:
            if book: book.close()
            if handle: handle.close()

    def view(self, source, values=None, *, preview=False):
        values = values or {}
        path = Path(source).expanduser().resolve()
        if not path.is_file(): raise PipelineError("数据表不存在，请重新选择文件。")
        header = int(values.get('header_row', 1))
        if not 1 <= header <= 1000: raise PipelineError("表头行须在 1–1000。")
        cap = 50 if preview else MAX_ROWS
        stat = path.stat()
        key = (str(path), stat.st_size, stat.st_mtime_ns, str(values.get('sheet', '')), header, cap)
        with self.lock:
            table = self.cache.get(key)
            if table is None:
                table = self._read(path, str(values.get('sheet', '')), header, cap)
                self.cache[key] = table
                while len(self.cache) > 3: self.cache.popitem(last=False)
            self.cache.move_to_end(key)
        rows = table['rows']
        query = str(values.get('query', '')).strip().casefold()
        column = int(values.get('search_column', -1))
        if column < -1 or column >= len(table['columns']): raise PipelineError("搜索列已变化，请重新选择。")
        if len(query) > 200: raise PipelineError("搜索词过长。")
        if query:
            rows = [row for row in rows if any(query in str(v if v is not None else '').casefold()
                    for v in (row if column == -1 else [row[column]]))]
        sort = int(values.get('sort_column', -1))
        if sort < -1 or sort >= len(table['columns']): raise PipelineError("排序列无效。")
        if sort >= 0:
            def order(row):
                value = row[sort]
                if isinstance(value, (int, float)) and not isinstance(value, bool): return (0, value)
                # CSV has no cell types; numeric strings sort numerically for browsing only.
                try:
                    number = float(str(value))
                    if math.isfinite(number): return (0, number)
                except (ValueError, TypeError): pass
                return (1, str(value).casefold())
            populated = [r for r in rows if r[sort] not in (None, '')]
            rows = sorted(populated, key=order, reverse=values.get('sort_direction') == 'desc') + [r for r in rows if r[sort] in (None, '')]
        size = max(1, min(200, int(values.get('limit', 50))))
        offset = max(0, int(values.get('offset', 0)))
        # A saved page may no longer exist after a filter changes.
        offset = min(offset, max(0, ((len(rows) - 1) // size) * size))
        result = {k: v for k, v in table.items() if k != 'rows'}
        result.update(rows=rows[offset:offset+size], total=len(rows), offset=offset, limit=size)
        return result


def sample_preview(table, dataset, analysis):
    """Describe only the previewed rows; never present this as full-file QC."""
    prefixes = ('LFQ intensity ',) if dataset == 'protein' else ('Intensity ',)
    samples = []
    for i, column in enumerate(table['columns']):
        prefix = next((p for p in prefixes if column.startswith(p)), None)
        if not prefix: continue
        name = column[len(prefix):]
        case, control = (analysis.get('case_group', 'SCRaV'), analysis.get('control_group', 'Con')) if dataset == 'protein' else ('SCRaV', 'Con')
        group = case if name == case or name.startswith(case + '_') else control if name == control or name.startswith(control + '_') else ''
        counts = dict(missing=0, zeros=0, positive=0, invalid=0)
        for row in table['rows']:
            value = row[i]
            if value is None or str(value).strip().upper() in {'', 'NA', 'N/A'}: counts['missing'] += 1
            else:
                try:
                    number = float(value)
                    key = 'invalid' if isinstance(value, bool) or not math.isfinite(number) or number < 0 else 'zeros' if number == 0 else 'positive'
                except (ValueError, TypeError): key = 'invalid'
                counts[key] += 1
        samples.append({'column': column, 'sample': name, 'group': group, **counts})
    return samples
