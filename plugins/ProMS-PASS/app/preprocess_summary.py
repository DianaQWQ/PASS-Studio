"""Python summary charts for completed preprocessing results.

The source manifest supplies the already calculated differential counts. This
module renders those counts in a fresh run directory and never edits the
preprocessing result or the reference figure folder.
"""

from __future__ import annotations

from app.output_paths import MODULE_NAMES, child_output, output_session

import csv
from dataclasses import dataclass
import hashlib
import math
from datetime import datetime
from pathlib import Path
from threading import Event

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.legend_handler import HandlerBase
from matplotlib.patches import Rectangle

from app.proteomics import RUNS_DIR, PipelineError, RunResult, _read_manifest
from app.runtime_progress import observed


# Match the red/blue palette and compact white layout used by the original
# figure/VENN BARPLOT/bar_composition-Diana.py reference script.
UP_COLOR = "#F94040"
DOWN_COLOR = "#90BFF9"
UP_SPECIFIC_COLOR = "#FF9393"
DOWN_SPECIFIC_COLOR = "#BDDAFC"
UP_UNCORRECTED_COLOR = "#FFE0E0"
DOWN_UNCORRECTED_COLOR = "#E4EFFF"
OUTPUT_FILES = {
    "上下调柱状图 PNG": "graph.png",
    "上下调柱状图 PDF": "graph.pdf",
    "上下调柱状图 SVG": "graph.svg",
    "柱状图数据": "plot_data.csv",
}
_DATASETS = {
    "protein": ("preprocess", "preprocess", "Proteomics", {
        "pro_DE.xlsx": "pro_DE_md5",
        "pro_centered.xlsx": "pro_centered_md5",
    }),
    "acetyl": ("acetylation", "acetyl", "Acetylomics", {
        "ace_pro_merged.xlsx": "workbook_md5",
        "acetyl_results.csv": "csv_md5",
    }),
}


@dataclass(frozen=True)
class _BarSegment:
    key: str
    legend_label: str
    up_label: str
    down_label: str
    up: int
    down: int
    up_color: str
    down_color: str
    dark: bool = False


@dataclass(frozen=True)
class _SummaryCounts:
    kept: int
    up: int
    down: int
    stacked: bool = False
    case_specific: int = 0
    control_specific: int = 0
    uncorrected_rows: int | None = None
    uncorrected_up: int = 0
    uncorrected_down: int = 0

    @property
    def final_up(self) -> int:
        return self.up + self.case_specific + self.uncorrected_up

    @property
    def final_down(self) -> int:
        return self.down + self.control_specific + self.uncorrected_down

    def segments(self, dataset: str) -> tuple[_BarSegment, ...]:
        if dataset == "acetyl":
            base = _BarSegment(
                "corrected", "Corrected DE", "蛋白校正后比较", "蛋白校正后比较",
                self.up, self.down, UP_COLOR, DOWN_COLOR, dark=True,
            )
            if not self.stacked:
                return (base,)
            return (
                base,
                _BarSegment(
                    "group_specific", "Group-specific", "实验组特异检出", "对照组特异检出",
                    self.case_specific, self.control_specific,
                    UP_SPECIFIC_COLOR, DOWN_SPECIFIC_COLOR,
                ),
                _BarSegment(
                    "uncorrected", "Uncorrected DE", "未校正补充比较", "未校正补充比较",
                    self.uncorrected_up, self.uncorrected_down,
                    UP_UNCORRECTED_COLOR, DOWN_UNCORRECTED_COLOR,
                ),
            )
        base = _BarSegment(
            "conventional", "Conventional DE", "常规差异比较", "常规差异比较",
            self.up, self.down, UP_COLOR, DOWN_COLOR, dark=True,
        )
        if not self.stacked:
            return (base,)
        return (
            base,
            _BarSegment(
                "group_specific", "Group-specific", "实验组特异检出", "对照组特异检出",
                self.case_specific, self.control_specific,
                UP_SPECIFIC_COLOR, DOWN_SPECIFIC_COLOR,
            ),
        )


class _SplitPatch:
    def __init__(self, left_color: str, right_color: str) -> None:
        self.left_color = left_color
        self.right_color = right_color


class _SplitPatchHandler(HandlerBase):
    def create_artists(
        self, legend, orig_handle, xdescent, ydescent, width, height, fontsize, trans
    ):
        half = width / 2.0
        return [
            Rectangle(
                (xdescent, ydescent), half, height,
                facecolor=orig_handle.left_color, edgecolor="white", linewidth=0.5,
                transform=trans,
            ),
            Rectangle(
                (xdescent + half, ydescent), half, height,
                facecolor=orig_handle.right_color, edgecolor="white", linewidth=0.5,
                transform=trans,
            ),
        ]


def _md5(path: Path) -> str:
    digest = hashlib.md5()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _nonnegative_int(manifest: dict[str, str], key: str) -> int:
    try:
        value = int(manifest[key])
    except (KeyError, TypeError, ValueError) as exc:
        raise PipelineError(f"预处理结果中的 {key} 数量无效。") from exc
    if value < 0:
        raise PipelineError(f"预处理结果中的 {key} 数量无效。")
    return value


def _read_uncorrected_directions(workbook: Path, expected_rows: int) -> tuple[int, int]:
    if expected_rows == 0:
        return 0, 0
    from app.xlsx_reader import load_workbook

    book = load_workbook(workbook, read_only=True, data_only=True)
    try:
        if "未校正补充比较" not in book.sheetnames:
            raise PipelineError("乙酰化预处理结果缺少「未校正补充比较」工作表。")
        rows = book["未校正补充比较"].iter_rows(values_only=True)
        headers = tuple(next(rows, ()))
        if "原阈值判定" not in headers:
            raise PipelineError("「未校正补充比较」工作表缺少「原阈值判定」列。")
        index = headers.index("原阈值判定")
        total = up = down = 0
        for row in rows:
            if not any(value not in (None, "") for value in row):
                continue
            total += 1
            verdict = str(row[index] or "").strip() if index < len(row) else ""
            if verdict == "上调":
                up += 1
            elif verdict == "下调":
                down += 1
        if total != expected_rows:
            raise PipelineError("乙酰化未校正补充比较的行数与运行记录不一致。")
        return up, down
    finally:
        book.close()


def _source_counts(source: RunResult, dataset: str) -> tuple[_SummaryCounts, dict[str, str]]:
    if dataset not in _DATASETS:
        raise PipelineError("柱状图数据类型必须为 protein 或 acetyl。")
    module, stage, _, tracked = _DATASETS[dataset]
    manifest_path = source.run_dir / "run_info.tsv"
    if not manifest_path.is_file():
        raise PipelineError("预处理结果缺少 run_info.tsv。")
    manifest = _read_manifest(manifest_path)
    if (manifest.get("status"), manifest.get("module"), manifest.get("stage")) != (
        "complete", module, stage
    ):
        raise PipelineError("所选目录不是已完成的相应数据预处理结果。")
    try:
        up = int(manifest["up_rows"])
        down = int(manifest["down_rows"])
        kept = int(manifest["kept_rows"])
    except (KeyError, TypeError, ValueError) as exc:
        raise PipelineError("预处理结果中的上下调数量无效。") from exc
    if min(up, down, kept) < 0 or up + down > kept:
        raise PipelineError("预处理结果中的上下调数量不一致。")
    source_hashes: dict[str, str] = {"source_manifest_md5": _md5(manifest_path)}
    for filename, key in tracked.items():
        path = source.run_dir / filename
        expected = manifest.get(key, "").lower()
        if not path.is_file() or len(expected) != 32 or any(
            char not in "0123456789abcdef" for char in expected
        ):
            raise PipelineError(f"预处理结果缺少有效的 {filename} 校验记录。")
        actual = _md5(path)
        if actual != expected:
            raise PipelineError(f"预处理结果已改变：{path}")
        source_hashes[f"source_{key}"] = actual

    has_case = "case_specific_rows" in manifest
    has_control = "control_specific_rows" in manifest
    if has_case != has_control:
        raise PipelineError("预处理结果中的组特异检出计数不完整。")
    if not has_case:
        return _SummaryCounts(kept=kept, up=up, down=down), source_hashes

    case_specific = _nonnegative_int(manifest, "case_specific_rows")
    control_specific = _nonnegative_int(manifest, "control_specific_rows")
    uncorrected_rows: int | None = None
    uncorrected_up = 0
    uncorrected_down = 0
    if dataset == "acetyl":
        if "uncorrected_rows" in manifest:
            uncorrected_rows = _nonnegative_int(manifest, "uncorrected_rows")
        has_uncorrected_up = "uncorrected_up_rows" in manifest
        has_uncorrected_down = "uncorrected_down_rows" in manifest
        if has_uncorrected_up != has_uncorrected_down:
            raise PipelineError("乙酰化预处理结果中的未校正补充上下调计数不完整。")
        if has_uncorrected_up:
            uncorrected_up = _nonnegative_int(manifest, "uncorrected_up_rows")
            uncorrected_down = _nonnegative_int(manifest, "uncorrected_down_rows")
            if uncorrected_rows is not None and uncorrected_up + uncorrected_down > uncorrected_rows:
                raise PipelineError("乙酰化未校正补充上下调计数超过比较总数。")
        elif uncorrected_rows is not None:
            uncorrected_up, uncorrected_down = _read_uncorrected_directions(
                source.run_dir / "ace_pro_merged.xlsx", uncorrected_rows,
            )

    counts = _SummaryCounts(
        kept=kept, up=up, down=down, stacked=True,
        case_specific=case_specific, control_specific=control_specific,
        uncorrected_rows=uncorrected_rows,
        uncorrected_up=uncorrected_up, uncorrected_down=uncorrected_down,
    )
    if "final_up_rows" in manifest and _nonnegative_int(manifest, "final_up_rows") != counts.final_up:
        raise PipelineError("预处理结果中的最终上调合计与分项之和不一致。")
    if "final_down_rows" in manifest and _nonnegative_int(manifest, "final_down_rows") != counts.final_down:
        raise PipelineError("预处理结果中的最终下调合计与分项之和不一致。")
    return counts, source_hashes


def _new_run_dir(dataset):
    from app.output_paths import new_run_dir
    return new_run_dir('summary', dataset=dataset, root=RUNS_DIR)


from app.david_timing import timed_step

@timed_step('上下调柱图绘制及导出')
def _draw_chart(run_dir: Path, counts: _SummaryCounts, dataset: str, font_size: float) -> None:
    _, _, subject, _ = _DATASETS[dataset]
    segments = counts.segments(dataset)
    totals = (counts.final_up, counts.final_down)
    from app.paper_style import apply_mpl, apply_prism_bar_axes, style_scope

    with plt.rc_context({
        "font.family": "sans-serif",
        "font.sans-serif": ["Arial", "Microsoft YaHei", "DejaVu Sans"],
        "pdf.fonttype": 42,
        "svg.fonttype": "none",
    }):
        fig, ax = plt.subplots(figsize=(5.8, 4.4), facecolor="white")
        try:
            x = (0.0, 0.56)
            width = 8.1 / 25.4
            ylim = max(1.0, max(totals) * 1.12)
            ax.set_position((0.26, 0.16, 1.24 / 5.8, 0.71))
            ax.set_xlim(-0.34, 0.90)
            ax.set_ylim(0, ylim)
            ax.set_xticks(x, labels=("Up", "Down"))
            ax.set_ylabel("Count", fontsize=font_size)
            title = fig.suptitle(subject, y=0.95, fontsize=font_size * 1.15, fontweight="bold")
            title.set_gid("paper-title")
            ax.tick_params(labelsize=font_size)
            bottoms = [0, 0]
            inside_texts = []
            for segment in segments:
                values = (segment.up, segment.down)
                ax.bar(x, values, bottom=bottoms, width=width,
                       color=(segment.up_color, segment.down_color),
                       edgecolor="white", linewidth=0.5)
                for index, value in enumerate(values):
                    if counts.stacked and value > 0 and value >= 0.085 * ylim:
                        inside_texts.append(ax.text(
                            x[index], bottoms[index] + value / 2, str(value),
                            ha="center", va="center", fontweight="bold", color="black",
                        ))
                    bottoms[index] += value
            for index, total in enumerate(totals):
                ax.annotate(str(total), (x[index], total), xytext=(0, 3),
                            textcoords="offset points", ha="center", va="bottom",
                            fontsize=font_size, color="black")
            if counts.stacked:
                ax.legend(
                    [_SplitPatch(seg.up_color, seg.down_color) for seg in segments],
                    [seg.legend_label for seg in segments],
                    handler_map={_SplitPatch: _SplitPatchHandler()},
                    loc="center left", bbox_to_anchor=(1.10, 0.5),
                    frameon=False, ncols=1, fontsize=font_size * 0.9,
                )
            with style_scope({"font_size": str(font_size)}):
                apply_mpl(fig)
                apply_prism_bar_axes(ax)
            for item in inside_texts:
                item.set_fontsize(max(6.5, font_size * 0.80))
            for extension in ("png", "pdf", "svg"):
                output = run_dir / f"graph.{extension}"
                with output.open("xb") as handle:
                    fig.savefig(handle, dpi=300, format=extension, facecolor="white",
                                pad_inches=0.15)
        finally:
            plt.close(fig)


@observed("生成预处理汇总与样本质控图", "app.preprocess_summary.render_preprocess_summary")
@output_session
def render_preprocess_summary(
    source: RunResult, dataset: str, *, font_size: float = 9.0,
    sample_qc: tuple[str, ...] = (), cancel_event: Event | None = None,
) -> RunResult:
    """Render the differential counts and requested sample QC in a fresh run.

    The differential bar uses the validated manifest counts. When group-specific
    (and acetylation uncorrected supplemental) counts are present, each bar is
    stacked by source so the bar height matches the overview final total.
    """
    try:
        size = float(font_size)
    except (TypeError, ValueError) as exc:
        raise PipelineError("柱状图字体大小必须是 6–36 pt 之间的数字。") from exc
    if not math.isfinite(size) or not 6 <= size <= 36:
        raise PipelineError("柱状图字体大小必须在 6–36 pt 之间。")
    counts, source_hashes = _source_counts(source, dataset)
    before_hash = source_hashes["source_manifest_md5"]
    run_dir = _new_run_dir(dataset)
    data_path = run_dir / "plot_data.csv"
    segments = counts.segments(dataset)
    with data_path.open("x", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(("group", "source", "source_label", "count", "total", "color"))
        for segment in segments:
            writer.writerow(("Up", segment.key, segment.up_label, segment.up, counts.final_up, segment.up_color))
        for segment in segments:
            writer.writerow(("Down", segment.key, segment.down_label, segment.down, counts.final_down, segment.down_color))
    _draw_chart(run_dir, counts, dataset, size)
    if _md5(source.run_dir / "run_info.tsv") != before_hash:
        raise PipelineError("预处理结果在出图期间发生变化；该柱状图结果不可使用。")
    files = {label: run_dir / name for label, name in OUTPUT_FILES.items()}
    output_hashes = {f"{path.stem}_{path.suffix.lstrip('.')}_md5": _md5(path)
                     for path in files.values()}
    info = {
        "status": "complete",
        "module": "preprocess_summary_bar",
        "stage": "summary_bar",
        "dataset": dataset,
        "chart_style": "stacked" if counts.stacked else "simple",
        "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "renderer": "python",
        "source_run_dir": str(source.run_dir),
        **source_hashes,
        "kept_rows": str(counts.kept),
        "up_rows": str(counts.up),
        "down_rows": str(counts.down),
        "final_up_rows": str(counts.final_up),
        "final_down_rows": str(counts.final_down),
        "font_size_pt": str(size),
        "up_color": UP_COLOR,
        "down_color": DOWN_COLOR,
        "matplotlib_version": matplotlib.__version__,
        **output_hashes,
    }
    if counts.stacked:
        info["case_specific_rows"] = str(counts.case_specific)
        info["control_specific_rows"] = str(counts.control_specific)
        if dataset == "acetyl":
            if counts.uncorrected_rows is not None:
                info["uncorrected_rows"] = str(counts.uncorrected_rows)
            info["uncorrected_up_rows"] = str(counts.uncorrected_up)
            info["uncorrected_down_rows"] = str(counts.uncorrected_down)
    with (run_dir / "run_info.tsv").open("x", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t")
        writer.writerow(("key", "value"))
        writer.writerows(info.items())
    if sample_qc:
        files.update(_render_sample_qc(source, dataset, run_dir, sample_qc, cancel_event))
    return RunResult(run_dir=run_dir, metrics=info, files=files, log="")


def _render_sample_qc(source, dataset, summary_dir, kinds, cancel_event):
    from app.graph_matrix import run_matrix_graph
    from app.paper_style import style_scope
    from app.runtime_progress import emit

    files = {}
    for kind in kinds:
        label = MODULE_NAMES[kind]
        emit(f"生成{label}", "app.preprocess_summary._render_sample_qc")
        with child_output(summary_dir / label), style_scope({"font_size": "11"}):
            try:
                result = run_matrix_graph(kind, source.run_dir, dataset, {"font_size": "11"}, cancel_event)
            except PipelineError as exc:
                raise PipelineError(f"{label}未完成：{exc}", exc.log) from exc
        files.update({f"{label} · {key}": path for key, path in result.files.items()})
    return files
