"""Import DAVID Functional Annotation Charts and render GO/KEGG with R.

This first stage consumes DAVID exports. It never changes the source workbook
and does not claim to rerun DAVID's enrichment statistics.
"""

from __future__ import annotations

from app.output_paths import output_session

import csv
import hashlib
import json
import math
import re
import shutil
import threading
from datetime import datetime
from itertools import islice
from pathlib import Path
from uuid import uuid4

from app.xlsx_reader import load_workbook

from app.proteomics import PipelineError, RUNS_DIR, RunResult
from app.enrichment_r import plot_settings, render_enrichment_r


REQUIRED = {"Category", "Term", "Count", "P-Value", "Benjamini", "Fold Enrichment"}
FIELDS = (
    "dataset", "direction", "species", "id_type", "background", "category",
    "term_id", "term_name", "count", "list_total", "pop_hits", "pop_total",
    "ease_p", "benjamini", "fold_enrichment", "user_ids", "source_file",
    "source_sheet", "source_row", "selected",
)
GO_CATEGORIES = ("BP", "CC", "MF")
SELECTION_MODES = ("Benjamini 阈值", "每类前 N", "指定通路 ID")


def _files(source: str | Path) -> list[Path]:
    path = Path(source).expanduser().resolve()
    if path.is_file():
        candidates = [path]
    elif path.is_dir():
        candidates = sorted(
            p for p in path.iterdir()
            if p.is_file() and p.suffix.lower() in {".xlsx", ".csv", ".tsv"}
            and not p.name.startswith("~$")
        )
    else:
        raise PipelineError(f"DAVID 导出文件或目录不存在：{path}")
    if not candidates:
        raise PipelineError("没有找到 DAVID Excel/CSV/TSV 导出表。")
    bad = [p.name for p in candidates if p.suffix.lower() not in {".xlsx", ".csv", ".tsv"}]
    if bad:
        raise PipelineError("不支持的 DAVID 文件格式：" + "、".join(bad))
    return candidates


def _chart_workbook(path):
    try:
        return load_workbook(path, read_only=True, data_only=True)
    except Exception as exc:
        raise PipelineError(f"无法读取 Excel：{path.name}：{exc}") from exc


def _has_paired_sheets(book):
    return {"up", "down"} <= {name.casefold() for name in book.sheetnames}


def chart_has_paired_sheets(source: str | Path) -> bool:
    """Inspect workbook sheet names without loading any chart rows."""
    for path in _files(source):
        if path.suffix.lower() == ".xlsx":
            book = _chart_workbook(path)
            try:
                if _has_paired_sheets(book):
                    return True
            finally:
                book.close()
    return False


def _tables(path: Path, direction: str | None = None, input_sheet: str = ''):
    if path.suffix.lower() == ".xlsx":
        book = _chart_workbook(path)
        try:
            paired = _has_paired_sheets(book)
            wanted = (direction or "").casefold()
            if paired and wanted not in {"up", "down"}:
                raise PipelineError("上下调双表请分别选择 Up 或 Down 出图；不能合并两次富集统计。")
            if input_sheet and input_sheet not in book.sheetnames:
                raise PipelineError('不存在所选富集工作表：'+input_sheet)
            if input_sheet and paired and input_sheet.casefold()!=wanted:
                raise PipelineError('所选工作表与 Up/Down 方向不一致，请明确选择同一方向。')
            for sheet in book:
                if input_sheet and sheet.title != input_sheet: continue
                if paired and sheet.title.casefold() != wanted:
                    continue
                rows = sheet.iter_rows(values_only=True)
                # Only DAVID Chart tables need a full scan. Workbooks may also
                # contain large quantification/detail sheets unrelated to GO.
                head = list(islice(rows, 25))
                if _header(head) is not None:
                    yield sheet.title, head + list(rows)
                else:
                    yield sheet.title, head
        finally:
            book.close()
    else:
        delimiter = "\t" if path.suffix.lower() == ".tsv" else ","
        try:
            with path.open("r", encoding="utf-8-sig", newline="") as handle:
                yield "", list(csv.reader(handle, delimiter=delimiter))
        except (OSError, UnicodeError, csv.Error) as exc:
            raise PipelineError(f"无法读取文本导出表：{path.name}：{exc}") from exc


def _header(rows: list[tuple | list]) -> tuple[int, dict[str, int]] | None:
    for index, row in enumerate(rows[:25]):
        columns = {str(value).strip(): col for col, value in enumerate(row) if value is not None}
        if REQUIRED.issubset(columns):
            return index, columns
    return None


def _value(row: tuple | list, columns: dict[str, int], name: str) -> str:
    index = columns.get(name)
    if index is None or index >= len(row) or row[index] is None:
        return ""
    return str(row[index]).strip()


def _number(value: str, label: str, source: str) -> float:
    try:
        result = float(value)
    except ValueError as exc:
        raise PipelineError(f"{source} 的 {label} 不是数字：{value!r}") from exc
    if not math.isfinite(result):
        raise PipelineError(f"{source} 的 {label} 不是有限数字。")
    return result


def _category(raw: str, kind: str, path: Path, sheet: str) -> str | None:
    upper = raw.upper().strip()
    is_kegg = "KEGG" in upper or upper == "PATHWAY"
    if kind == "go":
        if is_kegg:
            return None
        for category in GO_CATEGORIES:
            if upper == category or f"_{category}_" in f"_{upper}_":
                return category
        fallback = (path.stem + " " + sheet).upper()
        for category in GO_CATEGORIES:
            if re.search(rf"\b{category}\b", fallback):
                return category
        return None
    return "KEGG" if is_kegg else None


def _term(full: str, short: str, kind: str) -> tuple[str, str]:
    candidate = full or short
    if kind == "go":
        match = re.search(r"(GO:\d+)(?:\s*~\s*(.*))?", candidate, re.IGNORECASE)
    else:
        match = re.match(r"\s*([A-Za-z]{2,8}\d{5})(?:\s*:\s*(.*))?", candidate)
    if not match:
        return "", short or candidate
    return match.group(1), (match.group(2) or short or candidate).strip()


from app.david_timing import timed_step

@timed_step('读取GO/KEGG通路结果')
def read_david(source: str | Path, kind: str, *, dataset: str, direction: str,
               species: str, background: str,
               id_type: str = "OFFICIAL_GENE_SYMBOL",
               cancel_event: threading.Event | None = None,
               input_sheet: str = '') -> tuple[list[dict[str, str]], list[Path]]:
    """Read all matching DAVID chart rows; empty GO subcategories are allowed."""
    if kind not in {"go", "kegg"}:
        raise PipelineError("富集类型必须为 GO 或 KEGG。")
    files = _files(source)
    records: list[dict[str, str]] = []
    found_header = False
    for path in files:
        if cancel_event is not None and cancel_event.is_set():
            raise PipelineError("DAVID 导入已取消。")
        for sheet, rows in _tables(path, direction, input_sheet):
            match = _header(rows)
            if match is None:
                continue
            found_header = True
            header_row, columns = match
            for position, row in enumerate(rows[header_row + 1:], start=header_row + 2):
                if not any(value is not None and str(value).strip() for value in row):
                    continue
                category = _category(_value(row, columns, "Category"), kind, path, sheet)
                if category is None:
                    continue
                source_cell = f"{path.name}/{sheet or 'CSV'} 第 {position} 行"
                term_id, term_name = _term(
                    _value(row, columns, "Full Term"),
                    _value(row, columns, "Term"), kind,
                )
                if not term_id or not term_name:
                    raise PipelineError(f"{source_cell} 缺少有效通路 ID 或名称。")
                count = _number(_value(row, columns, "Count"), "Count", source_cell)
                ease = _number(_value(row, columns, "P-Value"), "P-Value", source_cell)
                adjusted = _number(_value(row, columns, "Benjamini"), "Benjamini", source_cell)
                fold = _number(_value(row, columns, "Fold Enrichment"), "Fold Enrichment", source_cell)
                if count < 0 or count != int(count) or not 0 <= ease <= 1 or not 0 <= adjusted <= 1 or fold < 0:
                    raise PipelineError(f"{source_cell} 的计数、P 值或 Fold Enrichment 超出有效范围。")
                records.append({
                    "dataset": dataset, "direction": direction, "species": species,
                    "id_type": id_type, "background": background,
                    "category": category, "term_id": term_id, "term_name": term_name,
                    "count": str(int(count)),
                    "list_total": _value(row, columns, "List Total"),
                    "pop_hits": _value(row, columns, "Pop Hits"),
                    "pop_total": _value(row, columns, "Pop Total"),
                    "ease_p": str(ease), "benjamini": str(adjusted),
                    "fold_enrichment": str(fold),
                    "user_ids": _value(row, columns, "User Ids"),
                    "source_file": path.name, "source_sheet": sheet,
                    "source_row": str(position), "selected": "false",
                })
    if not found_header:
        raise PipelineError("没有找到 DAVID Functional Annotation Chart 表头。")
    return records, files


def term_id_keys(value: str) -> set[str]:
    return {item.casefold() for item in re.split(r"[,;\s]+", value) if item}


@timed_step('GO/KEGG本地绘图筛选')
def _select(records: list[dict[str, str]], settings: dict[str, str]) -> list[dict[str, str]]:
    mode = settings.get("selection_mode", SELECTION_MODES[0])
    if mode not in SELECTION_MODES:
        raise PipelineError("未知的条目选择方式。")
    try:
        threshold = float(settings.get("benjamini_threshold", "1"))
        top_n = int(settings.get("top_n", "10"))
    except ValueError as exc:
        raise PipelineError("Benjamini 阈值和每类前 N 必须是数字。") from exc
    if not 0 < threshold <= 1 or not 1 <= top_n <= 100:
        raise PipelineError("Benjamini 阈值须在 (0,1]；每类前 N 须在 1–100。")
    if mode == SELECTION_MODES[0]:
        selected = [r for r in records if float(r["benjamini"]) <= threshold]
        selected = _top_by_category(selected, top_n)
    elif mode == SELECTION_MODES[1]:
        selected = _top_by_category(records, top_n)
    else:
        ids = term_id_keys(settings.get("term_ids", ""))
        if not ids:
            raise PipelineError("指定通路 ID 模式需要填写 GO:编号或 KEGG 通路 ID。")
        available = {r["term_id"].casefold() for r in records}
        unknown = ids - available
        if unknown:
            raise PipelineError("导出表中没有指定的通路 ID：" + "、".join(sorted(unknown)))
        selected = [r for r in records if r["term_id"].casefold() in ids]
    chosen = {id(record) for record in selected}
    for record in records:
        record["selected"] = "true" if id(record) in chosen else "false"
    return selected


def _top_by_category(records: list[dict[str, str]], limit: int) -> list[dict[str, str]]:
    selected: list[dict[str, str]] = []
    for category in ("BP", "CC", "MF", "KEGG"):
        candidates = [record for record in records if record["category"] == category]
        candidates.sort(key=lambda r: (float(r["benjamini"]), -float(r["fold_enrichment"]), r["term_id"]))
        selected.extend(candidates[:limit])
    return selected


def _write_csv(path: Path, records: list[dict[str, str]]) -> None:
    with path.open("x", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(records)


def _new_run_dir(kind, dataset='蛋白组'):
    from app.output_paths import new_run_dir
    return new_run_dir(kind, dataset=dataset, root=RUNS_DIR)


@output_session
def run_enrichment_graph(kind: str, source: str | Path, settings: dict[str, str],
                         cancel_event: threading.Event | None = None) -> RunResult:
    """Import one DAVID export or a folder of GO category exports, then plot."""
    species = settings.get("species", "").strip()
    dataset = settings.get("dataset", "").strip()
    direction = settings.get("direction", "Up").strip()
    background = settings.get("background", "").strip()
    id_type = settings.get("id_type", "")
    if id_type not in {"", "OFFICIAL_GENE_SYMBOL", "ENTREZ_GENE_ID", "REFSEQ_PROTEIN"}:
        raise PipelineError("原分析编号类型无效。")
    settings = {**settings, **plot_settings(kind, settings)}
    records, files = read_david(source, kind, dataset=dataset, direction=direction,
                                species=species, background=background,
                                id_type=id_type,
                                input_sheet=settings.get('input_sheet',''),
                                cancel_event=cancel_event)
    selected = _select(records, settings)
    if cancel_event is not None and cancel_event.is_set():
        raise PipelineError("DAVID 绘图已取消。")
    run_dir = _new_run_dir(kind, dataset)
    source_dir = run_dir / "source"
    source_dir.mkdir()
    source_info = []
    for path in files:
        target = source_dir / path.name
        shutil.copyfile(path, target)
        digest = hashlib.sha256(target.read_bytes()).hexdigest()
        source_info.append({"file": str(path), "snapshot": str(target), "sha256": digest})
    _write_csv(run_dir / "enrichment_all.csv", records)
    _write_csv(run_dir / "plot_data.csv", selected)
    with (run_dir / "settings.json").open("x", encoding="utf-8") as handle:
        json.dump({"kind": kind, "renderer": "R/ggplot2", "settings": settings, "source": source_info},
                  handle, ensure_ascii=False, indent=2)
    metrics = {
        "status": "running", "stage": f"david-{kind}-import-and-plot",
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "species": species, "id_type": id_type,
        "background": background, "dataset": dataset, "direction": direction,
        "total_terms": str(len(records)), "selected_terms": str(len(selected)),
        "benjamini_threshold": settings.get("benjamini_threshold", "1"),
        "selection_mode": settings.get("selection_mode", SELECTION_MODES[0]),
        "top_n": settings.get("top_n", "10"),
    }
    if not selected:
        reason = f"{direction} {kind.upper()}：无符合条件条目；{metrics['selection_mode']}，Benjamini≤{metrics['benjamini_threshold']}，每类最多 {metrics['top_n']}，导入 {len(records)} 条，筛选后 0 条。"
        metrics.update(status="complete", outcome="empty", reason=reason)
        _save_run_record(run_dir, metrics, reason)
        return RunResult(run_dir, metrics, {"全部富集条目 CSV":run_dir/"enrichment_all.csv", "绘图条目 CSV":run_dir/"plot_data.csv", "筛选设置":run_dir/"settings.json"}, reason)
    try:
        details, r_log = render_enrichment_r(
            kind, run_dir / "plot_data.csv", run_dir / f"{kind}_bubble", settings, cancel_event,
        )
        if cancel_event is not None and cancel_event.is_set():
            raise PipelineError("GO/KEGG R 绘图已取消。", r_log)
        metrics.update(details, status="complete")
        log = f"DAVID {kind.upper()}：导入 {len(records)} 项，R 绘图 {len(selected)} 项。\n输出：{run_dir}\n{r_log}"
    except Exception as exc:
        metrics.update(status="cancelled" if cancel_event is not None and cancel_event.is_set() else "failed",
                       plot_engine="R/ggplot2", error=str(exc))
        log = str(exc) + "\n" + getattr(exc, "log", "")
        _save_run_record(run_dir, metrics, log)
        if isinstance(exc, PipelineError):
            raise
        raise PipelineError("R 富集图绘制失败；详情见运行日志。", log) from exc
    _save_run_record(run_dir, metrics, log)
    files_out = {
        "图形 PNG": run_dir / f"{kind}_bubble.png",
        "图形 PDF": run_dir / f"{kind}_bubble.pdf",
        "图形 SVG": run_dir / f"{kind}_bubble.svg",
        "全部富集条目 CSV": run_dir / "enrichment_all.csv",
        "绘图条目 CSV": run_dir / "plot_data.csv",
    }
    return RunResult(run_dir, metrics, files_out, log)


@timed_step('富集绘图记录导出')
def _save_run_record(run_dir: Path, metrics: dict[str, str], log: str) -> None:
    with (run_dir / "run_info.tsv").open("x", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t")
        writer.writerow(("key", "value"))
        writer.writerows(metrics.items())
    (run_dir / "graph.log").write_text(log + "\n", encoding="utf-8")
