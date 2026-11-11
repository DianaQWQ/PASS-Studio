"""Render the original compact Pearson correlation heatmap with Python.

The input is the calculated ``plot_data.csv`` table.  This module only reads
that table; its three figure outputs are created exclusively in a run folder.
The layout and colours follow ``figure/pearson hot/pearson_heatmap.R``.
"""

from __future__ import annotations

import csv
import io
import math
import numpy as np
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
from matplotlib import rc_context
from matplotlib.colors import to_rgb
from matplotlib.patches import Rectangle


CASE_COLOR = "#9BC7B7"
CONTROL_COLOR = "#E5AD8B"
LOW_COLOR = "#78B6C5"
MID_COLOR = "#F7F7F7"
HIGH_COLOR = "#D89494"
CELL_BORDER = "#D0D0D0"


def _read_matrix(
    source: Path, case_group: str, control_group: str, group_order=None
) -> tuple[list[str], list[str], list[list[float]]]:
    """Reconstruct the square table in source sample order, with no sorting."""
    required = {"sample_y", "sample_x", "group_y", "group_x", "pearson_r", "complete_pairs"}
    x_order: list[str] = []
    y_order: list[str] = []
    groups: dict[str, str] = {}
    cells: dict[tuple[str, str], float] = {}
    with source.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames or not required.issubset(reader.fieldnames):
            raise ValueError("Pearson 数据表缺少样本、分组、相关系数或配对数列。")
        if len(set(reader.fieldnames)) != len(reader.fieldnames):
            raise ValueError("Pearson 数据表含重复列名。")
        for row_number, row in enumerate(reader, start=2):
            sample_x = (row["sample_x"] or "").strip()
            sample_y = (row["sample_y"] or "").strip()
            group_x = (row["group_x"] or "").strip()
            group_y = (row["group_y"] or "").strip()
            if not sample_x or not sample_y:
                raise ValueError(f"Pearson 数据表第 {row_number} 行缺少样本名。")
            if group_x not in (group_order or (case_group, control_group)) or group_y not in (group_order or (case_group, control_group)):
                raise ValueError(f"Pearson 数据表第 {row_number} 行分组无效。")
            for sample, group in ((sample_x, group_x), (sample_y, group_y)):
                previous = groups.setdefault(sample, group)
                if previous != group:
                    raise ValueError(f"Pearson 样本 {sample} 的分组不一致。")
            if sample_x not in x_order:
                x_order.append(sample_x)
            if sample_y not in y_order:
                y_order.append(sample_y)
            pair = (sample_y, sample_x)
            if pair in cells:
                raise ValueError(f"Pearson 样本对 {sample_y}/{sample_x} 重复。")
            try:
                value = float(row["pearson_r"])
                complete_pairs = int(row["complete_pairs"])
            except (TypeError, ValueError) as exc:
                raise ValueError(f"Pearson 数据表第 {row_number} 行数值无效。") from exc
            if not math.isfinite(value) or value < -1.0000001 or value > 1.0000001:
                raise ValueError(f"Pearson 数据表第 {row_number} 行相关系数无效。")
            if complete_pairs < 2:
                raise ValueError(f"Pearson 数据表第 {row_number} 行有效配对少于 2。")
            cells[pair] = value
    if not x_order or set(x_order) != set(y_order):
        raise ValueError("Pearson 数据表的行列样本不一致或为空。")
    if len(cells) != len(x_order) ** 2:
        raise ValueError("Pearson 数据表缺少样本配对，无法组成完整矩阵。")
    if any(g not in groups.values() for g in (group_order or (case_group, control_group))):
        raise ValueError("Pearson 实验组和对照组都至少需要一个样本。")
    # The original script uses the same order for rows and columns.
    samples = x_order
    matrix = [[cells[(row, column)] for column in samples] for row in samples]
    return samples, [groups[sample] for sample in samples], matrix


def _palette_color(value: float, minimum: float, maximum: float) -> tuple[float, float, float]:
    """Match R's 101-step RGB colourRampPalette and round-to-nearest bin."""
    low, mid, high = (to_rgb(color) for color in (LOW_COLOR, MID_COLOR, HIGH_COLOR))
    if maximum == minimum:
        return mid
    step = max(0, min(100, round((value - minimum) / (maximum - minimum) * 100)))
    if step <= 50:
        position = step / 50
        return tuple(start + (end - start) * position for start, end in zip(low, mid))
    position = (step - 50) / 50
    return tuple(start + (end - start) * position for start, end in zip(mid, high))


from app.david_timing import timed_step

@timed_step('Pearson绘图及图片导出')
def render_pearson_style(
    data_csv: str | Path,
    output_dir: str | Path,
    *,
    title: str = "",
    dpi: int = 600,
    width_in: float = 8 / 2.54,
    height_in: float = 7 / 2.54,
    case_group: str = "SCRaV",
    control_group: str = "Con",
    output_stem: str = "graph",
    font_size: float = 8.0,
    group_order: tuple[str, ...] | None = None,
) -> dict[str, Path]:
    """Save PNG, PDF and SVG versions of the reference Pearson heatmap.

    Existing figure files are never replaced.  The CSV is never modified.
    ``title`` is empty by default because the reference figure has no title.
    """
    source = Path(data_csv).expanduser().resolve()
    if not source.is_file():
        raise FileNotFoundError(source)
    if not isinstance(title, str):
        raise ValueError("Pearson 标题必须是文字。")
    if not case_group or not control_group or case_group == control_group:
        raise ValueError("Pearson 实验组和对照组必须是不同且非空的名称。")
    if (not output_stem or Path(output_stem).name != output_stem
            or "." in output_stem):
        raise ValueError("Pearson 输出文件名不能含路径或扩展名。")
    if not isinstance(dpi, int) or not 72 <= dpi <= 600:
        raise ValueError("Pearson 分辨率必须为 72–600 dpi 的整数。")
    if not all(isinstance(value, (int, float)) and math.isfinite(value)
               and 2 <= value <= 30 for value in (width_in, height_in)):
        raise ValueError("Pearson 图幅宽高必须在 2–30 英寸之间。")
    if (isinstance(font_size, bool) or not isinstance(font_size, (int, float))
            or not math.isfinite(font_size) or not 4 <= font_size <= 24):
        raise ValueError("Pearson 字体大小必须为 4–24 pt 的数字。")

    if group_order is not None and (not group_order or len(set(group_order))!=len(group_order)):
        raise ValueError('Pearson 显示分组无效。')
    display_groups=group_order or (case_group, control_group)
    samples, groups, matrix = _read_matrix(source, case_group, control_group, group_order)
    number = len(samples)
    values = [value for row in matrix for value in row]
    minimum, maximum = min(values), max(values)
    palette=(CASE_COLOR, CONTROL_COLOR, '#59A14F', '#B07AA1', '#F28E2B')
    color_by_group = {g:palette[i % len(palette)] for i,g in enumerate(display_groups)}

    # All positions mirror the grid::npc coordinates of the source R figure.
    mat_left, mat_bottom, mat_size = 0.35, 0.23, 0.49
    cell = mat_size / number
    font_scale = font_size / 8.0
    from app.paper_style import size
    fontsize = size("tick", min(8.0, max(4.0, 8.0 * 6 / number)) * font_scale)
    number_fontsize = size("label", min(8.0, max(3.0, 8.0 * 6 / number)) * font_scale)
    legend_fontsize = (min(8.0, 8.0 * 6 /
                           max(6, *map(len,display_groups))) * font_scale)
    legend_fontsize = size("legend", legend_fontsize)
    text_color = "#222222"
    with rc_context({
        "font.family": ["Arial", "DejaVu Sans"],
        "pdf.fonttype": 42,
        "svg.fonttype": "none",
        "axes.unicode_minus": False,
    }):
        figure = plt.figure(figsize=(width_in, height_in), dpi=dpi, facecolor="white")
        try:
            def rectangle(x: float, y: float, width: float, height: float,
                          color: str | tuple[float, float, float],
                          *, border: str | None = None, linewidth: float = 0) -> None:
                figure.add_artist(Rectangle(
                    (x, y), width, height, transform=figure.transFigure,
                    facecolor=color, edgecolor=border or "none",
                    linewidth=linewidth, clip_on=False,
                ))

            for i, sample_y in enumerate(samples):
                y = mat_bottom + (number - i - 0.5) * cell
                for j in range(number):
                    x = mat_left + (j + 0.5) * cell
                    rectangle(x - cell / 2, y - cell / 2, cell, cell,
                              _palette_color(matrix[i][j], minimum, maximum),
                              border=CELL_BORDER, linewidth=0.25)
                    figure.text(x, y, f"{matrix[i][j]:.2f}", ha="center", va="center",
                                fontsize=number_fontsize, color="#333333")
                figure.text(mat_left - 0.040, y, sample_y, ha="right", va="center",
                            fontsize=fontsize, color=text_color)
                rectangle(mat_left - 0.033, y - cell / 2, 0.030, cell,
                          color_by_group[groups[i]])

            for j, sample_x in enumerate(samples):
                x = mat_left + (j + 0.5) * cell
                rectangle(x - cell / 2, mat_bottom + mat_size + 0.003,
                          cell, 0.030, color_by_group[groups[j]])
                figure.text(x, 0.145, sample_x, ha="center", va="center",
                            rotation=90, fontsize=fontsize, color=text_color)

            bar_x, bar_bottom, bar_height, bar_width = 0.855, 0.39, 0.40, 0.023
            for k in range(60):
                colour_value = minimum + (k + 0.5) / 60 * (maximum - minimum)
                rectangle(bar_x - bar_width / 2,
                          bar_bottom + k / 60 * bar_height,
                          bar_width, bar_height / 60,
                          _palette_color(colour_value, minimum, maximum))
            ticks = (maximum, (minimum + maximum) / 2, minimum)
            for tick in ticks:
                y = (bar_bottom + bar_height / 2 if maximum == minimum else
                     bar_bottom + (tick - minimum) / (maximum - minimum) * bar_height)
                figure.text(bar_x + 0.025, y, f"{tick:.3f}",
                            ha="left", va="center", fontsize=fontsize, color=text_color)

            legend_y = 0.90 if not title else 0.86
            figure.text(0.56 if len(display_groups)==2 else 0.35, legend_y, "Group", ha="left", va="center",
                        fontsize=legend_fontsize, fontweight="bold", color=text_color)
            positions=(0.70,0.86) if len(display_groups)==2 else np.linspace(.53,.90,len(display_groups))
            for x, group in zip(positions,display_groups):
                rectangle(x - 0.009, legend_y - 0.012, 0.018, 0.024,
                          color_by_group[group])
                figure.text(x + 0.014, legend_y, group, ha="left", va="center",
                            fontsize=legend_fontsize, color=text_color)
            if title:
                figure.text(0.5, 0.975, title, ha="center", va="top",
                            fontsize=size("title",9 * font_scale), fontweight="bold", color=text_color, gid="paper-title")

            from app.paper_style import apply_mpl
            apply_mpl(figure)
            payloads: dict[str, bytes] = {}
            for extension in ("png", "pdf", "svg"):
                stream = io.BytesIO()
                figure.savefig(stream, format=extension, dpi=dpi, facecolor="white")
                payloads[extension] = stream.getvalue()
        finally:
            plt.close(figure)

    destination = Path(output_dir).expanduser().resolve()
    destination.mkdir(parents=True, exist_ok=True)
    outputs = {extension: destination / f"{output_stem}.{extension}"
               for extension in payloads}
    if any(path.exists() for path in outputs.values()):
        raise FileExistsError("Pearson 图形输出已存在，拒绝覆盖。")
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
