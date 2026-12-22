"""Read Parquet in batches and export one workbook per source."""

import base64
import json
import math
import multiprocessing as mp
import os
import queue
import sys
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from datetime import date, time, timedelta
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP64_LIMIT, ZIP_DEFLATED, ZipFile

import pyarrow as pa
import pyarrow.parquet as pq
import xlsxwriter

MAX_DATA_ROWS = 1_048_575
MAX_COLUMNS = 16_384
BATCH_SIZE = 8192
MAX_WORKERS = 4
EXCEL_MIN_NORMAL = sys.float_info.min
EXCEL_MAX_NUMBER = 9.99999999999999e307


class Cancelled(Exception):
    """The user cancelled the current export."""


@dataclass(frozen=True)
class SheetSlice:
    number: int
    row_groups: tuple[int, ...]
    skip: int
    count: int


def inspect_source(path):
    path = Path(path).resolve(strict=True)
    with pq.ParquetFile(path) as source:
        columns = [
            {"name": field.name, "type": str(field.type)} for field in source.schema_arrow
        ]
        total = source.metadata.num_rows
    return {
        "path": str(path), "name": path.name, "bytes": path.stat().st_size,
        "total": total, "columns": len(columns), "sheets": max(1, math.ceil(total / MAX_DATA_ROWS)),
    }


def _float_cell(value):
    magnitude = abs(value)
    if not math.isfinite(value) or 0 < magnitude < EXCEL_MIN_NORMAL or magnitude > EXCEL_MAX_NUMBER:
        return str(value)
    return value


def _excel_value(value):
    if value is None or isinstance(value, (str, bool)):
        return value
    if isinstance(value, float):
        return _float_cell(value)
    if isinstance(value, int):
        return str(value) if abs(value) >= 10 ** 15 else value
    if isinstance(value, bytes):
        return "base64:" + base64.b64encode(value).decode("ascii")
    if isinstance(value, (date, time)):
        return value.isoformat()
    if isinstance(value, (Decimal, timedelta)):
        return str(value)
    if isinstance(value, (dict, list, tuple)):
        return json.dumps(_json_value(value), ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return str(value)


def _json_value(value):
    if isinstance(value, dict):
        return {key: _json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_value(item) for item in value]
    return _excel_value(value)


def _convert_column(column, field_type):
    values = column.to_pylist()
    if pa.types.is_string(field_type) or pa.types.is_large_string(field_type) or pa.types.is_boolean(field_type):
        return values
    if pa.types.is_integer(field_type) and field_type.bit_width <= 32:
        return values
    if pa.types.is_floating(field_type):
        return [None if value is None else _float_cell(value) for value in values]
    return [_excel_value(value) for value in values]


def _rows_from_batch(batch):
    return zip(*(_convert_column(col, field.type) for col, field in zip(batch.columns, batch.schema, strict=True)), strict=True)


def preview_source(path, limit=30):
    with pq.ParquetFile(path) as source:
        columns = [
            {"name": field.name, "type": str(field.type)}
            for field in source.schema_arrow
        ]
        first = next(source.iter_batches(batch_size=limit), None)
        rows = list(_rows_from_batch(first)) if first is not None else []
    return {"columns": columns, "rows": rows}


def _plan_sheets(group_rows, limit):
    """Split contiguous row ranges and record exactly which row groups they touch."""
    total = sum(group_rows)
    if total == 0:
        return [SheetSlice(1, (), 0, 0)]
    slices = []
    group = 0
    group_start = 0
    for number, start in enumerate(range(0, total, limit), start=1):
        while group_start + group_rows[group] <= start:
            group_start += group_rows[group]
            group += 1
        stop = min(start + limit, total)
        last = group
        group_end = group_start + group_rows[group]
        while group_end < stop:
            last += 1
            group_end += group_rows[last]
        slices.append(SheetSlice(number, tuple(range(group, last + 1)), start - group_start, stop - start))
    return slices


def _check_cancel(cancelled):
    if cancelled():
        raise Cancelled()


def _excel_options(work):
    return {
        "constant_memory": True,
        "tmpdir": str(work),
        "use_zip64": True,
        "strings_to_formulas": False,
        "strings_to_urls": False,
    }


def _write_text(worksheet, row, column, value, cell_format=None):
    return worksheet.write_string(row, column, value, cell_format)


def _configure_sheet(book, layout, columns, multiple, header):
    title = f"数据 {layout.number:02}" if multiple else "数据"
    sheet = book.add_worksheet(title)
    sheet.freeze_panes(1, 0)
    sheet.hide_gridlines(2)
    sheet.autofilter(0, 0, layout.count, len(columns) - 1)
    sheet.set_row(0, 36)
    for index, name in enumerate(columns):
        width = min(34, max(14, len(name) + 3))
        sheet.set_column(index, index, width)
    sheet.add_write_handler(str, _write_text)
    if sheet.write_row(0, 0, columns, header):
        raise ValueError("列名超出 Excel 单元格文本长度限制。")
    return sheet


def _formats(book):
    header = book.add_format({
        "bold": True, "font_color": "#FFFFFF", "bg_color": "#21445C",
        "valign": "vcenter", "text_wrap": True,
    })
    blank = book.add_format()
    return header, blank


def _write_sheet(sheet, blank, source, layout, cancelled, notify):
    written = 0
    skip = layout.skip
    if layout.count:
        batches = source.iter_batches(batch_size=BATCH_SIZE, row_groups=layout.row_groups, use_threads=False)
        for batch in batches:
            _check_cancel(cancelled)
            if skip >= batch.num_rows:
                skip -= batch.num_rows
                continue
            batch = batch.slice(skip, min(batch.num_rows - skip, layout.count - written))
            skip = 0
            for row in _rows_from_batch(batch):
                written += 1
                if all(value is None for value in row):
                    sheet.write_blank(written, 0, None, blank)
                elif sheet.write_row(written, 0, row):
                    raise ValueError(f"工作表 {sheet.name} 第 {written + 1:,} 行超出 Excel 单元格限制。")
            notify(written)
            if written == layout.count:
                break
    if written != layout.count:
        raise ValueError(f"工作表 {sheet.name} 应写入 {layout.count:,} 行，实际写入 {written:,} 行。")


def _write_single(path, target, work, layout, columns, multiple, cancelled, notify, packaging):
    with pq.ParquetFile(path) as source, xlsxwriter.Workbook(target, _excel_options(work)) as book:
        header, blank = _formats(book)
        sheet = _configure_sheet(book, layout, columns, multiple, header)
        _write_sheet(sheet, blank, source, layout, cancelled, notify)
        packaging()
    _check_cancel(cancelled)


def _write_part(path, work, layout, columns):
    target = work / f"sheet-{layout.number}.xlsx"
    _write_single(
        path, target, work, layout, columns, True, _process_cancel.is_set,
        lambda written: _process_updates.put((layout.number, written)), lambda: None,
    )
    return target


def _initialize_worker(updates, cancelled):
    global _process_updates, _process_cancel
    _process_updates = updates
    _process_cancel = cancelled


def _copy_part_xml(source, destination, cancelled):
    while block := source.read(1024 * 1024):
        _check_cancel(cancelled)
        destination.write(block)


def _assemble(parts, target, work, layouts, columns, cancelled):
    # Each part has the same formats as the full workbook and uses inline strings,
    # so the sheet XML can be copied without remapping shared strings or styles.
    shell = work / "workbook.xlsx"
    with xlsxwriter.Workbook(shell, _excel_options(work)) as book:
        header, _ = _formats(book)
        for layout in layouts:
            _configure_sheet(book, layout, columns, True, header)
    members = {f"xl/worksheets/sheet{i}.xml": part for i, part in enumerate(parts, start=1)}
    with ZipFile(shell) as template, ZipFile(target, "w", ZIP_DEFLATED) as combined:
        for member in template.namelist():
            _check_cancel(cancelled)
            if member in members:
                part_member = "xl/worksheets/sheet1.xml"
                with (
                    ZipFile(members[member]) as part,
                    part.open(part_member) as data,
                    combined.open(member, "w", force_zip64=part.getinfo(part_member).file_size > ZIP64_LIMIT) as destination,
                ):
                    _copy_part_xml(data, destination, cancelled)
            else:
                combined.writestr(member, template.read(member))


def _write_multiple(path, target, work, layouts, columns, cancelled, progress, total):
    context = mp.get_context("spawn")
    updates = context.Queue()
    process_cancel = context.Event()
    counts = [0] * len(layouts)
    try:
        with ProcessPoolExecutor(
            max_workers=min(len(layouts), MAX_WORKERS, max(1, (os.cpu_count() or 2) - 1)),
            mp_context=context, initializer=_initialize_worker, initargs=(updates, process_cancel),
        ) as pool:
            tasks = [pool.submit(_write_part, path, work, layout, columns) for layout in layouts]
            try:
                while not all(task.done() for task in tasks):
                    _check_cancel(cancelled)
                    for task in tasks:
                        if task.done() and task.exception() is not None:
                            task.result()
                    try:
                        number, written = updates.get(timeout=0.15)
                    except queue.Empty:
                        continue
                    counts[number - 1] = written
                    progress("writing", sum(counts), total)
                parts = [task.result() for task in tasks]
            except BaseException:
                process_cancel.set()
                for task in tasks:
                    task.cancel()
                # Workers must be able to flush progress messages before exiting.
                while not all(task.done() for task in tasks):
                    try:
                        updates.get(timeout=0.15)
                    except queue.Empty:
                        pass
                raise
    finally:
        updates.close()
        updates.join_thread()
    progress("packaging", total, total)
    _assemble(parts, target, work, layouts, columns, cancelled)


def _publish(temporary, folder, stem, cancelled):
    # Windows rename fails if the target already exists. On other platforms use
    # a hard link so an independently created workbook cannot be overwritten.
    version = 1
    while True:
        _check_cancel(cancelled)
        suffix = "" if version == 1 else f" ({version})"
        target = folder / f"{stem}{suffix}.xlsx"
        try:
            if os.name == "nt":
                temporary.rename(target)
            else:
                os.link(temporary, target)
            return target
        except FileExistsError:
            version += 1


def export_workbook(path, folder, progress=lambda *_: None, cancelled=lambda: False, *, row_limit=MAX_DATA_ROWS):
    path = Path(path).resolve(strict=True)
    folder = Path(folder).resolve(strict=True)
    if not folder.is_dir():
        raise ValueError("输出位置必须是文件夹。")
    if not 1 <= row_limit <= MAX_DATA_ROWS:
        raise ValueError("工作表数据行上限无效。")
    _check_cancel(cancelled)
    with pq.ParquetFile(path) as source:
        total = source.metadata.num_rows
        columns = source.schema_arrow.names
        group_rows = [source.metadata.row_group(i).num_rows for i in range(source.num_row_groups)]
    if not 1 <= len(columns) <= MAX_COLUMNS:
        raise ValueError(f"源文件有 {len(columns):,} 列，Excel 支持 1–{MAX_COLUMNS:,} 列。")
    layouts = _plan_sheets(group_rows, row_limit)
    progress("writing", 0, total)
    with TemporaryDirectory(prefix=".parquet-export-", dir=folder) as temp:
        work = Path(temp)
        temporary = work / "export.xlsx"
        if len(layouts) == 1:
            _write_single(
                path, temporary, work, layouts[0], columns, False, cancelled,
                lambda written: progress("writing", written, total),
                lambda: progress("packaging", total, total),
            )
        else:
            _write_multiple(path, temporary, work, layouts, columns, cancelled, progress, total)
        target = _publish(temporary, folder, path.stem, cancelled)
    return {"path": str(target), "rows": total, "sheets": len(layouts)}
