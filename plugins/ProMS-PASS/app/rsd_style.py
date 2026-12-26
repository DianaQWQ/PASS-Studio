"""Render the paper's two-panel RSD boxplot from calculated CSV values.

The source CSV is read-only.  The figure uses the quartile and whisker
definition of the original ggplot figure: linear-interpolated quartiles,
1.5 IQR whiskers, and separate translucent outlier marks.
"""

from __future__ import annotations

import csv
import io
import math
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np
from matplotlib import rc_context
from matplotlib.ticker import MultipleLocator


CASE_COLOR = "#2166AC"
CONTROL_COLOR = "#D6604D"


def _read_values(
    source: Path, case_group: str, control_group: str, group_order=None
) -> dict[str, np.ndarray]:
    values: dict[str, list[float]] = {g:[] for g in (group_order or (case_group, control_group))}
    with source.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        required = {"feature_id", "gene", "group", "RSD_percent"}
        if not reader.fieldnames or not required.issubset(reader.fieldnames):
            raise ValueError("RSD 数据表必须包含 feature_id、gene、group、RSD_percent 列。")
        if len(set(reader.fieldnames)) != len(reader.fieldnames):
            raise ValueError("RSD 数据表有重复列名。")
        for row_number, row in enumerate(reader, start=2):
            group = (row["group"] or "").strip()
            if group not in values:
                raise ValueError(f"RSD 数据表第 {row_number} 行的组名无效：{group}")
            if not (row["feature_id"] or "").strip():
                raise ValueError(f"RSD 数据表第 {row_number} 行缺少特征编号。")
            try:
                value = float(row["RSD_percent"])
            except (TypeError, ValueError) as exc:
                raise ValueError(f"RSD 数据表第 {row_number} 行不是数值。") from exc
            if not math.isfinite(value) or value < 0:
                raise ValueError(f"RSD 数据表第 {row_number} 行需要有限非负数值。")
            values[group].append(value)
    if any(not group_values for group_values in values.values()):
        raise ValueError("RSD 两个分组都至少需要一个有效特征。")
    return {name: np.asarray(group_values, dtype=np.float64)
            for name, group_values in values.items()}


def _summary(values: np.ndarray) -> tuple[float, float, float, float, float, np.ndarray]:
    q1, median, q3 = np.quantile(values, [0.25, 0.5, 0.75])
    iqr = q3 - q1
    low, high = q1 - 1.5 * iqr, q3 + 1.5 * iqr
    inlier = values[(values >= low) & (values <= high)]
    outlier = values[(values < low) | (values > high)]
    return q1, median, q3, float(np.min(inlier)), float(np.max(inlier)), outlier


def _tick_step(ymax: float) -> float:
    """Pick four or five familiar intervals, matching the source panels."""
    target = ymax / 4
    decade = 10 ** math.floor(math.log10(target))
    candidates = [factor * decade for factor in (0.5, 1, 2, 2.5, 5, 10)]
    return min(candidates, key=lambda value: abs(math.log(value / target)))


from app.david_timing import timed_step

@timed_step('RSD绘图及图片导出')
def render_rsd_style(
    data_csv: str | Path,
    output_dir: str | Path,
    *,
    title: str = "",
    dpi: int = 300,
    width_in: float = 4.2,
    height_in: float = 3.8,
    case_group: str = "SCRaV",
    control_group: str = "Con",
    output_stem: str = "graph",
    font_size: float = 10.0,
    group_order: tuple[str, ...] | None = None,
    detection_counts: dict[str, tuple[int, ...]] | None = None,
    maximum_percent: float | None = None,
) -> dict[str, Path]:
    """Create PNG, PDF and SVG RSD boxplots without overwriting any file."""
    source = Path(data_csv).expanduser().resolve()
    if not source.is_file():
        raise FileNotFoundError(source)
    if not isinstance(title, str):
        raise ValueError("RSD 标题必须是文字。")
    if not case_group or not control_group or case_group == control_group:
        raise ValueError("RSD 实验组和对照组必须为不同且非空的名称。")
    if (not output_stem or Path(output_stem).name != output_stem
            or "." in output_stem):
        raise ValueError("RSD 输出文件名必须是不含路径或扩展名的名称。")
    if not isinstance(dpi, int) or not 72 <= dpi <= 600:
        raise ValueError("RSD 分辨率必须为 72–600 dpi 的整数。")
    if not all(isinstance(value, (int, float)) and math.isfinite(value)
               and 2 <= value <= 30 for value in (width_in, height_in)):
        raise ValueError("RSD 图幅宽高必须在 2–30 英寸之间。")
    if (isinstance(font_size, bool) or not isinstance(font_size, (int, float))
            or not math.isfinite(font_size) or not 4 <= font_size <= 24):
        raise ValueError("RSD 字体大小必须为 4–24 pt 的数字。")
    font_scale = font_size / 10.0

    if group_order is not None and (not group_order or len(set(group_order))!=len(group_order) or any(not g for g in group_order)):
        raise ValueError('RSD 显示分组无效。')
    groups = _read_values(source, case_group, control_group, group_order)
    display_groups = tuple(groups)
    all_values = np.concatenate(tuple(groups.values()))
    # The source plot clips the top 2% from the visible panel, while retaining
    # every observation in the sample count and summary statistics.
    ymax = maximum_percent if maximum_percent is not None else float(np.quantile(all_values, 0.98) * 1.05)
    if ymax <= 0:
        ymax = 1.0

    settings = {
        "font.family": ["Arial", "Microsoft YaHei", "DejaVu Sans"],
        "pdf.fonttype": 42,
        "svg.fonttype": "none",
        "axes.unicode_minus": False,
    }
    with rc_context(settings):
        figure = plt.figure(figsize=(width_in, height_in), dpi=dpi,
                            facecolor="white")
        try:
            top = 0.928 if not title else 0.86
            bottom = 0.17 if detection_counts else 0.076
            number=len(display_groups)
            axes = [figure.add_axes(((0.102*2+i)/number, bottom, 0.365*2/number, top-bottom)) for i in range(number)]
            if title:
                figure.text(0.5, 0.975, title, ha="center", va="top",
                            fontsize=10 * font_scale, weight="bold", gid="paper-title")
            for ax, group, panel, color in zip(
                axes, display_groups, (chr(65+i) if i<26 else str(i+1) for i in range(number)),
                ((CASE_COLOR, CONTROL_COLOR, '#59A14F', '#B07AA1', '#F28E2B')[i % 5] for i in range(number)),
            ):
                values = groups[group]
                q1, median, q3, whisker_low, whisker_high, outliers = _summary(values)
                # bxp accepts precomputed limits, which keeps displayed
                # quartiles and 1.5-IQR whiskers exactly aligned with labels.
                stats = [{"med": median, "q1": q1, "q3": q3,
                          "whislo": whisker_low, "whishi": whisker_high,
                          "fliers": []}]
                ax.bxp(
                    stats, positions=[1], widths=[0.54], capwidths=[0.27],
                    patch_artist=True, showfliers=False,
                    boxprops={"facecolor": color, "alpha": 0.75,
                              "edgecolor": "#444444", "linewidth": 0.3},
                    medianprops={"color": "#444444", "linewidth": 0.7},
                    whiskerprops={"color": "#444444", "linewidth": 0.3},
                    capprops={"color": "#444444", "linewidth": 0.3},
                )
                if len(outliers):
                    ax.scatter(np.ones(len(outliers)), outliers, marker="D",
                               s=1.5, c=color, alpha=0.18,
                               edgecolors="none", zorder=3, clip_on=True)

                for value, opacity, line_color in (
                    (q1, 0.35, "#777777"),
                    (q3, 0.35, "#777777"),
                    (median, 0.25, "#000000"),
                ):
                    ax.axhline(value, color=line_color, linewidth=0.2,
                               linestyle=(0, (3, 3)), alpha=opacity,
                               zorder=0)
                if detection_counts:
                    ax.text(0.06, 0.94, f"n = {len(values):,}", transform=ax.transAxes,
                            va="top", fontsize=8.5 * font_scale, color="#555555")
                    for y, name, value in ((0.82, "Q3", q3), (0.76, "Median", median), (0.70, "Q1", q1)):
                        ax.text(0.96, y, f"{name} = {value:.2f}%", transform=ax.transAxes,
                                ha="right", va="top", fontsize=6.5 * font_scale,
                                fontweight="bold" if name == "Median" else "normal",
                                color="#222222" if name == "Median" else "#666666")
                else:
                    ax.text(1, ymax * 0.83, f"n = {len(values):,}",
                            ha="center", va="center", fontsize=8.5 * font_scale,
                            fontstyle="italic", color="#666666", zorder=5)
                    ax.text(1.38, median + ymax * 0.015, f"{median:.2f}%",
                            ha="left", va="bottom", fontsize=7.1 * font_scale,
                            fontweight="bold", color="#222222", zorder=5)
                    ax.text(1.28, q1 + ymax * 0.015, f"Q1 = {q1:.2f}%",
                            ha="left", va="bottom", fontsize=5.4 * font_scale,
                            color="#666666", zorder=5)
                    ax.text(1.28, q3 + ymax * 0.015, f"Q3 = {q3:.2f}%",
                            ha="left", va="bottom", fontsize=5.4 * font_scale,
                            color="#666666", zorder=5)

                ax.set_xlim(0.4, 1.6)
                ax.set_ylim(-0.5, ymax)
                ax.set_xticks([1], [group])
                ax.tick_params(axis="x", length=0, labelsize=10 * font_scale, pad=3)
                if detection_counts:
                    counts = detection_counts[group]
                    labels = [f"{i}/{len(counts)-1}: {n:,}" for i, n in enumerate(counts)]
                    coverage = "     ".join(labels[:2]) + "\n" + "     ".join(labels[2:])
                    ax.text(0.5, -0.095, coverage, transform=ax.transAxes, ha="center",
                            va="top", fontsize=7 * font_scale, color="#555555")
                ax.tick_params(axis="y", direction="out", length=2.5,
                               width=0.22, labelsize=8 * font_scale, pad=2)
                for label in ax.get_xticklabels():
                    label.set_color(color)
                    label.set_fontweight("bold")
                ax.yaxis.set_major_locator(MultipleLocator(_tick_step(ymax)))
                ax.set_ylabel("RSD (%)", fontsize=10 * font_scale, labelpad=2)
                ax.spines["top"].set_visible(False)
                ax.spines["right"].set_visible(False)
                for side in ("left", "bottom"):
                    ax.spines[side].set_color("black")
                    ax.spines[side].set_linewidth(0.35)
                ax.text(-0.08, 1.055, panel, transform=ax.transAxes,
                        ha="left", va="top", fontsize=14 * font_scale,
                        weight="bold")

            from app.paper_style import apply_mpl
            apply_mpl(figure)
            payloads: dict[str, bytes] = {}
            for extension in ("png", "pdf", "svg"):
                stream = io.BytesIO()
                figure.savefig(stream, format=extension, dpi=dpi,
                               facecolor="white")
                payloads[extension] = stream.getvalue()
        finally:
            plt.close(figure)

    destination = Path(output_dir).expanduser().resolve()
    destination.mkdir(parents=True, exist_ok=True)
    outputs = {extension: destination / f"{output_stem}.{extension}"
               for extension in payloads}
    if any(path.exists() for path in outputs.values()):
        raise FileExistsError("RSD 图形输出已存在，拒绝覆盖。")
    created: list[Path] = []
    try:
        for extension, path in outputs.items():
            with path.open("xb") as handle:
                created.append(path)
                handle.write(payloads[extension])
    except Exception:
        for path in created:
            path.unlink(missing_ok=True)
        raise
    return outputs
