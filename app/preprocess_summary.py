"""Python Up/Down summary chart for completed preprocessing results.

The source manifest supplies the already calculated differential counts. This
module renders those counts in a fresh run directory and never edits the
preprocessing result or the reference figure folder.
"""

from __future__ import annotations

from app.output_paths import output_session

import csv
import hashlib
import math
from datetime import datetime
from pathlib import Path
from uuid import uuid4

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from app.proteomics import RUNS_DIR, PipelineError, RunResult, _read_manifest
from app.runtime_progress import observed


# Match the red/blue palette and compact white layout used by the original
# figure/VENN BARPLOT/bar_composition-Diana.py reference script.
UP_COLOR = (0.839, 0.373, 0.373)
DOWN_COLOR = (0.282, 0.471, 0.816)
FONT_FAMILY = "DejaVu Sans"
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


def _md5(path: Path) -> str:
    digest = hashlib.md5()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _source_counts(source: RunResult, dataset: str) -> tuple[int, int, int, dict[str, str]]:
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
    return up, down, kept, source_hashes


def _new_run_dir(dataset):
    from app.output_paths import new_run_dir
    return new_run_dir('summary', dataset=dataset, root=RUNS_DIR)


from app.david_timing import timed_step

@timed_step('上下调柱图绘制及导出')
def _draw_chart(run_dir: Path, up: int, down: int, dataset: str, font_size: float) -> None:
    _, _, subject, _ = _DATASETS[dataset]
    counts = (up, down)
    colors = (UP_COLOR, DOWN_COLOR)
    with plt.rc_context({
        "font.family": "sans-serif",
        "font.sans-serif": [FONT_FAMILY, "Arial", "Helvetica"],
        "pdf.fonttype": 42,
        "ps.fonttype": 42,
        "svg.fonttype": "none",
        "axes.unicode_minus": False,
    }):
        fig, ax = plt.subplots(figsize=(5.8, 4.4), facecolor="white")
        try:
            ax.set_facecolor("white")
            bars = ax.bar(
                (0, 1), counts, width=0.60, color=colors, alpha=0.82,
                edgecolor="white", linewidth=0.6,
            )
            top = max(counts)
            ylim = max(1.0, top * 1.2)
            offset = max(0.03 * ylim, 0.05)
            for bar, count, color in zip(bars, counts, colors):
                ax.text(
                    bar.get_x() + bar.get_width() / 2, count + offset,
                    f"{count:,}", ha="center", va="bottom",
                    fontsize=font_size * 0.94, fontweight="bold", color=color,
                )
            ax.set_xticks((0, 1), labels=("Up", "Down"))
            ax.tick_params(axis="both", labelsize=font_size)
            ax.set_ylabel("Count", fontsize=font_size, color="#333333")
            ax.set_ylim(0, ylim)
            ax.spines["top"].set_visible(False)
            ax.spines["right"].set_visible(False)
            ax.set_title(
                subject,
                fontsize=font_size * 1.22, fontweight="bold", color="#000000",
                pad=14, loc="center",
            )
            fig.tight_layout(pad=0.5)
            from app.paper_style import apply_mpl, style_scope
            with style_scope({"font_size":str(font_size)}): apply_mpl(fig)
            for extension in ("png", "pdf", "svg"):
                output = run_dir / f"graph.{extension}"
                if output.exists():
                    raise FileExistsError(f"Refusing to overwrite {output}")
                fig.savefig(
                    output, dpi=300, format=extension, facecolor="white",
                    edgecolor="none", pad_inches=0.15,
                )
        finally:
            plt.close(fig)


@observed("生成数据预处理上下调柱状图", "app.preprocess_summary.render_preprocess_summary")
@output_session
def render_preprocess_summary(
    source: RunResult, dataset: str, *, font_size: float = 9.0
) -> RunResult:
    """Render one red-Up/blue-Down chart into a new ``runs/`` directory.

    ``source`` is the completed RunResult returned by the protein or acetyl
    preprocessing bridge. The plot uses the manifest's validated row counts;
    it does not rerun statistics or read/modify the original Excel input.
    """
    try:
        size = float(font_size)
    except (TypeError, ValueError) as exc:
        raise PipelineError("柱状图字体大小必须是 6–36 pt 之间的数字。") from exc
    if not math.isfinite(size) or not 6 <= size <= 36:
        raise PipelineError("柱状图字体大小必须在 6–36 pt 之间。")
    up, down, kept, source_hashes = _source_counts(source, dataset)
    before_hash = source_hashes["source_manifest_md5"]
    run_dir = _new_run_dir(dataset)
    data_path = run_dir / "plot_data.csv"
    with data_path.open("x", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(("group", "count", "color"))
        writer.writerow(("Up", up, "#D65F5F"))
        writer.writerow(("Down", down, "#4878D0"))
    _draw_chart(run_dir, up, down, dataset, size)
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
        "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "renderer": "python",
        "source_run_dir": str(source.run_dir),
        **source_hashes,
        "kept_rows": str(kept),
        "up_rows": str(up),
        "down_rows": str(down),
        "font_size_pt": str(size),
        "up_color": "#D65F5F",
        "down_color": "#4878D0",
        "matplotlib_version": matplotlib.__version__,
        **output_hashes,
    }
    with (run_dir / "run_info.tsv").open("x", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t")
        writer.writerow(("key", "value"))
        writer.writerows(info.items())
    return RunResult(run_dir=run_dir, metrics=info, files=files, log="")
