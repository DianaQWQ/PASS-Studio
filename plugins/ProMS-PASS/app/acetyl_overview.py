"""Format the acetylation overview without rewriting the quantitative sheets."""

from copy import copy
from io import BytesIO
from pathlib import Path
from shutil import copyfileobj
from unicodedata import east_asian_width
from zipfile import ZipFile

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.styles.stylesheet import apply_stylesheet
from openpyxl.worksheet.page import PageMargins


_SHEET = "乙酰化统计总览"
_SPECIFIC_LABEL = "组特异检出"
_SHEET_PART = "xl/worksheets/sheet1.xml"
_STYLE_PART = "xl/styles.xml"
_HEADER = ("类别", "统计项目", "合计", "实验组", "对照组", "说明")
_FONT = "Microsoft YaHei"
_INK = "233B50"
_MUTED = "4E6374"
_LINE = "D4E1E9"


def _write_overview(sheet, statistics):
    def entry(section, label):
        return statistics[section, label]

    def total(section, label):
        return entry(section, label)[0]

    def cell(row, column, value, *, bold=False, color=_INK, center=False,
             size=10, wrap=False, indent=0):
        item = sheet.cell(row, column, value)
        if isinstance(value, str):
            item.data_type = "s"
        item.font = Font(name=_FONT, size=size, bold=bold, color=color)
        item.alignment = Alignment(horizontal="center" if center else
                                   "right" if isinstance(value, int) else "left",
                                   vertical="center", wrap_text=wrap, indent=indent)
        if isinstance(value, int):
            item.number_format = "#,##0"
        return item

    def fill(row, first, last, color):
        tint = PatternFill("solid", fgColor=color)
        for col in range(first, last + 1):
            sheet.cell(row, col).fill = tint

    def note(row, value, *, first=2, last=7):
        sheet.merge_cells(start_row=row, start_column=first, end_row=row, end_column=last)
        cell(row, first, value, color=_MUTED, wrap=True)
        span = sum(widths[col - 1] for col in range(first, last + 1))
        length = sum(2 if east_asian_width(char) in "WF" else 1 for char in value)
        lines = max(1, (length + int(span) - 7) // (int(span) - 6))
        sheet.row_dimensions[row].height = max(17, lines * 15 + 2)

    def section(row, title):
        fill(row, 2, 7, "E6EFF5")
        cell(row, 2, title, bold=True)
        sheet.row_dimensions[row].height = 22
        sheet.row_dimensions[row + 1].height = 5

    def header(row, first, labels):
        fill(row, first, first + len(labels) - 1, "F0F3F5")
        for col, label in enumerate(labels, first):
            cell(row, col, label, bold=True, center=(col != first))

    def body(row, first, values, *, shade=False, bold=False, colors=None):
        if shade:
            fill(row, first, first + len(values) - 1, "F7FAFC")
        for col, value in enumerate(values, first):
            tone = colors.get(col, _INK) if colors else _INK
            cell(row, col, value, bold=bold, color=tone)

    widths = (2, 30, 14, 13, 15, 14, 16)
    for col, width in zip("ABCDEFG", widths):
        sheet.column_dimensions[col].width = width
    sheet.column_dimensions["H"].width = 2
    sheet.sheet_format.defaultRowHeight = 17
    sheet.sheet_view.showGridLines = False
    sheet.sheet_view.zoomScale = 100
    sheet.sheet_properties.tabColor = "336B87"
    cell(2, 2, _SHEET, size=14, bold=True)
    sheet.row_dimensions[2].height = 26
    for col in range(2, 8):
        sheet.cell(2, col).border = Border(bottom=Side(style="thin", color=_LINE))
    groups = entry("样本对应", "组别名称")[3]
    note(3, f"{groups}　每组 3 个样本，计数单位为基因")

    section(5, "差异比较")
    header(7, 2, ("比较口径", "基因数", "上调", "下调", "未达阈值", "无法计算"))
    comparison_metrics = ("比较基因数", "上调", "下调", "未达阈值", "FC 或 P 值不可计算")
    direction_colors = {4: "A04448", 5: "336B87"}
    corrected = tuple(total("校正后比较", key) for key in comparison_metrics)
    supplemental = tuple(total("未校正补充比较", key) for key in comparison_metrics)
    specific_total, case_specific, control_specific, _ = entry(_SPECIFIC_LABEL, _SPECIFIC_LABEL)
    body(8, 2, ("蛋白校正后比较", *corrected), shade=True, colors=direction_colors)
    body(9, 2, (_SPECIFIC_LABEL, specific_total, case_specific, control_specific),
         colors=direction_colors)
    body(10, 2, ("未校正补充比较", *supplemental), shade=True, colors=direction_colors)
    final_up = corrected[1] + case_specific + supplemental[1]
    final_down = corrected[2] + control_specific + supplemental[2]
    fill(11, 2, 7, "E6EFF5")
    body(11, 2, ("最终合计（三项来源）", None, final_up, final_down),
         bold=True, colors=direction_colors)
    note(12, "最终合计汇总上方三项。实验组特异计入上调，对照组特异计入下调。")
    up = entry("原始 P 值判定", "上调")[3]
    down = entry("原始 P 值判定", "下调")[3]
    note(13, f"差异比较阈值为上调 {up}，下调 {down}。无法计算指 FC 或 P 值缺失。")
    raw_test = entry("未校正补充比较", "比较基因数")[3].replace("；", "，").replace("log2", "log₂")
    note(14, f"补充比较按原始强度计算，{raw_test}。")

    section(16, _SPECIFIC_LABEL)
    header(18, 2, ("统计项目", "实验组", "对照组", "合计"))
    specific = (_SPECIFIC_LABEL, "本组 2/3 检出", "本组 3/3 检出", "同一位点重复检出",
                "有蛋白校正支持", "有 NCBI GeneID")
    for index, key in enumerate(specific):
        row = 19 + index
        summed, case, control, _ = entry(_SPECIFIC_LABEL, key)
        label = "有效 NCBI GeneID（去重）" if key == "有 NCBI GeneID" else key
        body(row, 2, (label, case, control, summed), shade=(index % 2 == 0), bold=(index == 0))
    for row, content in (
        (19, "本组原始检出至少 2 次，另一组 0 次。"),
        (21, "同一赖氨酸位点在本组至少检出 2 次，另一组 0 次。"),
        (23, "本组有效校正值和另一组蛋白定量各至少 2 个，仅供复核。"),
    ):
        sheet.merge_cells(start_row=row, start_column=6, end_row=row + 1, end_column=7)
        cell(row, 6, content, color=_MUTED, wrap=True, indent=1)

    section(26, "筛选与校正质控")
    header(28, 2, ("筛选与统计", "基因数"))
    header(28, 5, ("校正后重复", "实验组", "对照组"))
    screening = ("预处理总表", "校正后未进入比较", "可做原始强度比较", "其余重复不足")
    available = ("FC 可计算", "FC 不可计算", "P 值可计算", "P 值不可计算", "原始 P < 0.05")
    for row, key in enumerate((*screening, *available), 29):
        category = "前处理" if key in screening else "校正后统计"
        label = {"预处理总表": "预处理总基因", "可做原始强度比较": "原始强度可比较"}.get(key, key)
        body(row, 2, (label, total(category, key)), shade=(row % 2 == 1), bold=(row == 29))
    for row, key in enumerate(("2/3 有效", "3/3 有效"), 29):
        _, case, control, _ = entry("校正后有效重复", key)
        body(row, 5, (key, case, control), shade=(row % 2 == 1))
    note(31, "按校正后可比较基因统计。", first=5)

    section(39, "校正后 FC 区间")
    header(41, 2, ("上调 FC 区间", "基因数"))
    header(41, 5, ("下调 FC 区间", None, "基因数"))
    for row, (up_bin, down_bin) in enumerate(zip(
        ("1.5 ≤ FC < 2", "2 ≤ FC < 3", "FC ≥ 3"),
        ("0 < FC ≤ 0.2", "0.2 < FC ≤ 0.4", "0.4 < FC ≤ 0.667"),
    ), 42):
        body(row, 2, (up_bin, total("校正后上调 FC 区间", up_bin)), shade=(row % 2 == 0))
        sheet.merge_cells(start_row=row, start_column=5, end_row=row, end_column=6)
        body(row, 5, (down_bin,), shade=(row % 2 == 0))
        if row % 2 == 0:
            fill(row, 6, 7, "F7FAFC")
        cell(row, 7, total("校正后下调 FC 区间", down_bin))

    section(46, "样本对应")
    for row, key in enumerate(("组别名称", "样本 1", "样本 2", "样本 3"), 48):
        cell(row, 2, key, bold=(row == 45))
        note(row, entry("样本对应", key)[3], first=3)

    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 1
    sheet.page_margins = PageMargins(left=.25, right=.25, top=.25, bottom=.25)


def format_acetyl_overview(source: Path, target: Path) -> None:
    """Create a new workbook by replacing only the first sheet and extending styles."""
    book = load_workbook(source, read_only=True, data_only=True)
    try:
        if book.sheetnames[0] != _SHEET:
            raise ValueError(f"缺少首张工作表「{_SHEET}」")
        rows = iter(book[_SHEET].values)
        if next(rows) != _HEADER:
            raise ValueError(f"「{_SHEET}」统计字段不符合预期")
        aliases = {"原始特异检出": _SPECIFIC_LABEL}
        statistics = {
            (aliases.get(section, section), aliases.get(label, label)): (total, case, control, note)
            for section, label, total, case, control, note in rows
        }
    finally:
        book.close()

    with ZipFile(source) as original, BytesIO() as formatted:
        layout = Workbook()
        apply_stylesheet(original, layout)
        _write_overview(layout.active, statistics)
        layout.save(formatted)
        # The styled sheet uses inline text. All original shared strings and data sheets
        # can stay in the archive with their original precision and style indexes.
        with ZipFile(formatted) as overview, ZipFile(target, mode="x") as new:
            for item in original.infolist():
                if item.filename in (_SHEET_PART, _STYLE_PART):
                    new.writestr(copy(item), overview.read(item.filename))
                else:
                    with original.open(item) as src, new.open(copy(item), mode="w") as dest:
                        copyfileobj(src, dest)
