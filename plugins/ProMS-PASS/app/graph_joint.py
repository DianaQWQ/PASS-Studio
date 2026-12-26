"""One-run bridge for joint proteomics/acetylomics figure modules."""

from __future__ import annotations

from app.output_paths import output_session

import hashlib
import subprocess
import tempfile
import threading
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from app.acetylation import (
    _r_error,
    _start_process,
)
from app.proteomics import (
    PROJECT_DIR,
    RUNS_DIR,
    PipelineError,
    RunResult,
    _verified_result,
    _write_settings,
    find_rscript,
)

JOINT_KINDS = frozenset(
    {"nine_quadrant", "gene_venn", "composition", "de_bar", "de_venn"}
)
JOINT_FILES = {
    "图形 PNG": "graph.png",
    "图形 PDF": "graph.pdf",
    "绘图数据 CSV": "plot_data.csv",
    "汇总 CSV": "summary.csv",
    "参数快照 CSV": "settings.csv",
    "运行日志": "graph.log",
}
DEFAULT_SETTINGS = {
    "up_fc": "1.5",
    "down_fc": "0.667",
    "p_threshold": "0.05",
    "label_count": "3",
}
OPTIONAL_SETTINGS = {"title", "width_in", "height_in", "dpi", "font_size"}
GENE_LIST_NAME = "九象限基因列表.xlsx"
QUADRANT_ORDER = tuple(f'{pro}_{ace}' for pro in ('Up', 'Mid', 'Down')
                       for ace in ('Up', 'Mid', 'Down'))
GENE_LIST_COLUMNS = (
    ('所属象限', 'quadrant'), ('基因名', 'gene'),
    ('蛋白组蛋白编号', 'pro_accession'), ('乙酰化蛋白编号', 'ace_accession'),
    ('蛋白组 FC', 'pro_fc'), ('蛋白组 P 值', 'pro_p'),
    ('矫正后乙酰化 FC', 'ace_fc'), ('矫正后乙酰化 P 值', 'ace_p'),
    ('蛋白组 log2FC', 'log2_pro_fc'), ('矫正后乙酰化 log2FC', 'log2_ace_fc'),
)


from app.david_timing import timed_step

@timed_step('九象限Excel导出')
def _write_gene_list(plot_data: Path, destination: Path) -> None:
    """Export every plotted row; only group its existing quadrant, without recalculation."""
    if destination.exists():
        raise FileExistsError(destination)
    import csv
    import math
    from openpyxl import Workbook
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.utils import get_column_letter
    with plot_data.open(encoding='utf-8-sig', newline='') as stream:
        rows = list(csv.DictReader(stream))
    order = {value: index for index, value in enumerate(QUADRANT_ORDER)}
    rows.sort(key=lambda row: order.get(row['quadrant'], len(order)))
    book = Workbook(write_only=True)
    sheet = book.create_sheet('全部绘图基因')
    sheet.freeze_panes = 'A2'
    sheet.auto_filter.ref = f'A1:J{len(rows) + 1}'
    for column in range(1, 11):
        sheet.column_dimensions[get_column_letter(column)].width = 24
    sheet.append([title for title, key in GENE_LIST_COLUMNS])
    for row in rows:
        cells = []
        for index, (title, key) in enumerate(GENE_LIST_COLUMNS):
            value = row[key]
            if index >= 4:
                number = float(value) if value else None
                value = number if number is None or math.isfinite(number) else value
            cell = WriteOnlyCell(sheet, value=value)
            if isinstance(value, str):
                cell.data_type = 's'
            cells.append(cell)
        sheet.append(cells)
    with destination.open('xb') as stream:
        book.save(stream)


def _md5(path: Path) -> str:
    digest = hashlib.md5()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _settings(values: dict[str, str]) -> dict[str, str]:
    if not isinstance(values, dict):
        raise PipelineError("跨组图形参数必须是 key,value 字典。")
    unknown = set(values) - set(DEFAULT_SETTINGS) - OPTIONAL_SETTINGS
    if unknown:
        raise PipelineError("未知的跨组图形参数：" + "、".join(sorted(unknown)))
    selected = DEFAULT_SETTINGS | {key: str(value).strip() for key, value in values.items()}
    try:
        up = float(selected["up_fc"])
        down = float(selected["down_fc"])
        p_value = float(selected["p_threshold"])
        labels = float(selected["label_count"])
    except ValueError as exc:
        raise PipelineError("FC、P 值和标签数量必须是数字。") from exc
    if not (up > 1 and 0 < down < 1 and 0 < p_value < 1):
        raise PipelineError(
            "参数范围：up_fc > 1、0 < down_fc < 1、0 < p_threshold < 1。"
        )
    if labels != int(labels) or not 0 <= labels <= 10:
        raise PipelineError("label_count 必须是 0 到 10 的整数。")
    for key in ("width_in", "height_in"):
        if key in values:
            try:
                dimension = float(values[key])
            except ValueError as exc:
                raise PipelineError(f"{key} 必须是数字。") from exc
            if not 2 <= dimension <= 30:
                raise PipelineError(f"{key} 必须在 2 到 30 英寸之间。")
    if "dpi" in values:
        try:
            dpi = float(values["dpi"])
        except ValueError as exc:
            raise PipelineError("dpi 必须是数字。") from exc
        if dpi != int(dpi) or not 72 <= dpi <= 1200:
            raise PipelineError("dpi 必须是 72 到 1200 的整数。")
    if "font_size" in values:
        try:
            font_size = float(values["font_size"])
        except ValueError as exc:
            raise PipelineError("font_size 必须是数字。") from exc
        if not 6 <= font_size <= 36:
            raise PipelineError("font_size 必须在 6 到 36 pt 之间。")
    selected.update({key: str(value).strip() for key, value in values.items()
                     if key in OPTIONAL_SETTINGS})
    return selected


def _new_run_dir(kind):
    from app.output_paths import new_run_dir
    return new_run_dir(kind, dataset='', root=RUNS_DIR, defer_timing=True)


def _verify_inputs(protein_dir: str | Path, acetyl_dir: str | Path,
                   kind: str = "nine_quadrant") -> tuple[RunResult, RunResult]:
    def locate(value, filename):
        folder = Path(value).expanduser().resolve()
        if not folder.is_dir():
            raise PipelineError(f"输入目录不存在：{folder}")
        if not (folder / filename).is_file():
            # Retain task/root-directory selection without consulting task records.
            candidates = sorted({file.parent for depth in range(1, 4)
                                 for file in folder.glob('*/' * depth + filename)
                                 if file.is_file()})
            if len(candidates) > 1:
                raise PipelineError(f"{folder} 中有多份 {filename}，请选择具体目录：" +
                                    '、'.join(str(p) for p in candidates))
            if candidates:
                folder = candidates[0]
        return RunResult(folder, {}, {}, '')
    protein_file = 'pro_centered.xlsx' if kind in {'gene_venn', 'composition'} else 'pro_DE.xlsx'
    return locate(protein_dir, protein_file), locate(acetyl_dir, 'ace_pro_merged.xlsx')


def composition_site_file(acetyl_dir: Path) -> Path:
    """Prefer standalone Excel inputs, then a verified preprocessing result."""
    direct = acetyl_dir / "ace.xlsx"
    if direct.is_file():
        return direct
    from app.acetylation import load_acetyl_preprocess_result
    from app.rsd_compute import find_ace_site_input
    try:
        return find_ace_site_input(load_acetyl_preprocess_result(acetyl_dir))
    except PipelineError as exc:
        raise PipelineError(
            "数据组成柱图找不到可核对的原始位点表。请在乙酰化目录提供 ace.xlsx，"
            "或恢复预处理时使用的原始位点表。"
        ) from exc


@output_session
def run_joint_graph(
    kind: str,
    protein_dir: str | Path,
    acetyl_dir: str | Path,
    settings: dict[str, str],
    cancel_event: threading.Event | None = None,
) -> RunResult:
    """Render one graph directly from user-selected Excel directories.

    kind: nine_quadrant, gene_venn, composition, de_bar, or de_venn.
    Protein duplicate genes use the largest sum of six raw LFQ intensities
    within the analysis-ready All sheet, with the first row winning ties.
    """
    if kind not in JOINT_KINDS:
        raise PipelineError("不支持的跨组图形类型：" + str(kind))
    selected = _settings(settings)
    protein, acetyl = _verify_inputs(protein_dir, acetyl_dir, kind)
    if cancel_event is not None and cancel_event.is_set():
        raise PipelineError("本次绘图已取消。")

    site_file = composition_site_file(acetyl.run_dir) if kind == "composition" else None
    executable = find_rscript()
    script = PROJECT_DIR / "scripts" / "run_graph_joint.R"
    if not script.is_file():
        raise PipelineError(f"R 绘图脚本不存在：{script}")
    run_dir = _new_run_dir(kind)
    with tempfile.TemporaryDirectory(prefix="proms-pass-graph-") as temp_name:
        settings_file = Path(temp_name) / "settings.csv"
        _write_settings(settings_file, selected)
        command = [
            str(executable), "--vanilla", str(script), kind,
            str(protein.run_dir), str(acetyl.run_dir),
            str(settings_file), str(run_dir),
        ]
        if site_file is not None:
            command.append(str(site_file))
        from app.david_timing import span
        with span("R子进程", "联合图R绘制", location="scripts/run_graph_joint.R") as timing:
            try:
                process = _start_process(command, executable)
            except OSError as exc:
                raise PipelineError(f"无法启动 Rscript：{exc}") from exc
            with process:
                while True:
                    try:
                        log, _ = process.communicate(timeout=0.25)
                        break
                    except subprocess.TimeoutExpired:
                        if cancel_event is not None and cancel_event.is_set():
                            process.terminate()
                            try:
                                log, _ = process.communicate(timeout=5)
                            except subprocess.TimeoutExpired:
                                process.kill()
                                log, _ = process.communicate()
                            (run_dir / "graph.log").write_text(
                                log or "", encoding="utf-8"
                            )
                            raise PipelineError(
                                "本次绘图已取消；没有 complete 标记的输出不可使用。",
                                log or "",
                            )
                return_code = process.returncode
            if return_code != 0: timing["status"] = "failed"
    log = log or ""
    (run_dir / "graph.log").write_text(log, encoding="utf-8")
    if return_code != 0:
        raise PipelineError(_r_error(log, return_code), log)
    result = _verified_result(
        run_dir, JOINT_FILES, log, expected_stage="graph_joint"
    )
    if result.metrics.get("kind") != kind:
        raise PipelineError("结果图形类型与请求不一致。", log)
    for key, label in (
        ("png_md5", "图形 PNG"),
        ("pdf_md5", "图形 PDF"),
        ("data_md5", "绘图数据 CSV"),
        ("summary_md5", "汇总 CSV"),
        ("settings_copy_md5", "参数快照 CSV"),
    ):
        expected = result.metrics.get(key, "").lower()
        if len(expected) != 32 or expected != _md5(result.files[label]):
            raise PipelineError(f"图形结果校验失败：{result.files[label]}", log)
    if kind == 'nine_quadrant':
        gene_list = run_dir / GENE_LIST_NAME
        _write_gene_list(result.files['绘图数据 CSV'], gene_list)
        result = RunResult(result.run_dir, result.metrics,
                           {**result.files, '九象限基因列表 Excel': gene_list}, result.log)
    return result
