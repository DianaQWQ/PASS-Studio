"""Exact ProMS PASS & V12 figure renderers (pure Python + Matplotlib + PIL, zero SciPy/R).

Every figure reproduces the original ProMS PASS / V12 geometry, colors, typography,
axes, legends, dendrograms, and vector PDF/SVG exports 1:1:
- Figure 1B Identification bar (V8/V12)
- Pearson correlation heatmap (exact ProMS PASS ``pearson_style.py``)
- PCA scatter with borderless 1.5 SD ellipses (exact ProMS PASS ``pca_style.py`` + ``pca_vector.py``)
- Per-sample intensity boxplot (exact ProMS PASS ``sample_qc.py``)
- Panelled RSD boxplot A/B with coverage counts (exact ProMS PASS ``rsd_style.py``)
- Per-sample detection stacked bar with Prism L-axes (exact ProMS PASS ``sample_qc.py``)
- DE direction stacked bar with paired swatches & Prism L-axes (exact ProMS PASS ``graph_joint.R``)
- Volcano plot with ggplot2 theme_bw black box & red/blue/gray (exact ProMS PASS ``volcano.R``)
- V12 all-comparable segmented Z-score heatmap (exact V12)
- Horizontal clustered pheatmap Top-N DE heatmap with Up/Down ribbon (exact ProMS PASS ``graph_matrix.R``)
- GO 3-facet (BP/CC/MF gray strips) & KEGG ggplot2 theme_bw bubble plots (exact ProMS PASS ``graph_enrichment.R``)
- STRING PPI network with anti-overlap Fruchterman-Reingold layout
"""

from __future__ import annotations

import csv
import io
import math
from dataclasses import dataclass
from html import escape
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np
from matplotlib import rc_context
from matplotlib.collections import LineCollection
from matplotlib.colors import LinearSegmentedColormap, Normalize, to_rgb
from matplotlib.figure import Figure
from matplotlib.legend_handler import HandlerTuple
from matplotlib.lines import Line2D
from matplotlib.patches import Circle, Patch, Polygon, Rectangle
from matplotlib.text import Text
from matplotlib.ticker import MultipleLocator
from PIL import Image, ImageDraw, ImageFont

from analysis_engine import AnalysisConfig, ComparisonResult, FilteredProteinTable


# ---------------------------------------------------------------------------
# Shared helpers & exact ProMS PASS palettes
# ---------------------------------------------------------------------------

BASE_RC = {
    "font.family": "sans-serif",
    "font.sans-serif": ["Arial", "Microsoft YaHei", "DejaVu Sans"],
    "axes.unicode_minus": False,
    "pdf.fonttype": 42,
    "ps.fonttype": 42,
    "svg.fonttype": "none",
    "figure.facecolor": "white",
    "axes.facecolor": "white",
    "savefig.facecolor": "white",
}

# Exact ProMS PASS palettes
PCA_BLUE = "#2a78d6"
PCA_RED = "#e34948"
PCA_TEXT = "#111111"
PCA_TICK = "#898781"
PCA_GRID = "#e1e0d9"
PCA_BG = "#fcfcfb"
PCA_PALETTE = (PCA_BLUE, PCA_RED, "#59A14F", "#B07AA1", "#F28E2B", "#76B7B2", "#EDC949", "#9C755F")

PEARSON_CASE = "#9BC7B7"
PEARSON_CTRL = "#E5AD8B"
PEARSON_LOW = "#FFF0F1"
PEARSON_MID = "#F29999"
PEARSON_HIGH = "#C92A2A"
PEARSON_BORDER = "#D0D0D0"
PEARSON_GROUP_PALETTE = (PEARSON_CASE, PEARSON_CTRL, "#59A14F", "#B07AA1", "#F28E2B", "#76B7B2")

RSD_CASE = "#2166AC"
RSD_CTRL = "#D6604D"
RSD_PALETTE = (RSD_CASE, RSD_CTRL, "#59A14F", "#B07AA1", "#F28E2B", "#76B7B2")

BAR_UP = "#F94040"
BAR_DOWN = "#90BFF9"
BAR_UP_SPEC = "#FF9393"
BAR_DOWN_SPEC = "#BDDAFC"


def _write_csv(path: Path, headers: list[str], rows: list[list[Any]] | list[dict[str, Any]]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(headers)
        for r in rows:
            if isinstance(r, dict):
                writer.writerow([r.get(h, "") for h in headers])
            else:
                writer.writerow(r)
    return path


def _has_cjk(text: str) -> bool:
    return any(ord(ch) >= 0x2E80 or ch in "（）：·—、" for ch in (text or ""))


def _fix_cjk_fonts(fig: plt.Figure) -> None:
    """Keep all Latin/numeric labels in pure Arial while routing CJK text to Microsoft YaHei."""
    for item in fig.findobj(Text):
        if _has_cjk(item.get_text()):
            item.set_fontfamily(["Microsoft YaHei", "DejaVu Sans"])


def _save_multi(fig: plt.Figure, folder: Path, stem: str, *, dpi: int = 300, bbox_inches: str | None = None) -> dict[str, Path]:
    folder.mkdir(parents=True, exist_ok=True)
    _fix_cjk_fonts(fig)
    outputs: dict[str, Path] = {}
    kw: dict[str, Any] = {"facecolor": fig.get_facecolor()}
    if bbox_inches:
        kw["bbox_inches"] = bbox_inches
        kw["pad_inches"] = 0.08
    for ext in ("png", "pdf", "svg"):
        p = folder / f"{stem}.{ext}"
        fig.savefig(p, format=ext, dpi=dpi, **kw)
        outputs[ext] = p
    plt.close(fig)
    return outputs


def _apply_prism_bar_axes(ax: plt.Axes, *, line_width: float = 1.44, rotate_x: float = 45.0) -> None:
    """Exact copy of ProMS PASS ``paper_style.apply_prism_bar_axes``."""
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_linewidth(line_width)
        ax.spines[side].set_color("black")
    ax.tick_params(axis="both", direction="out", length=5, width=line_width, colors="black")
    ax.grid(False)
    for lbl in ax.get_xticklabels():
        lbl.set(rotation=rotate_x, ha="right", rotation_mode="anchor", fontweight="bold", color="black")
    for lbl in ax.get_yticklabels():
        lbl.set_fontweight("bold")
        lbl.set_color("black")
    ax.yaxis.label.set_fontweight("bold")
    ax.yaxis.label.set_color("black")


# ---------------------------------------------------------------------------
# 1. Identification Bars (Figure 1B style: Total + every sample colored by group)
# ---------------------------------------------------------------------------

def draw_group_identification_bar(
    labels: list[str],
    values: list[int],
    title: str,
    folder: Path,
    *,
    stem: str,
    groups: list[str] | None = None,
    ylabel: str = "Count",
) -> dict[str, Path]:
    """Draw a Figure 1B-style identification bar chart: Total first, then each sample colored by group."""
    grp_list = list(groups) if (groups and len(groups) == len(labels)) else ["Total", *(["Group"] * max(0, len(labels) - 1))]
    csv_path = _write_csv(
        folder / f"{stem}_绘图数据.csv",
        ["label", "group", "count"],
        [[l, g, int(v)] for l, g, v in zip(labels, grp_list, values)],
    )
    if not labels or not values:
        return {"csv": csv_path}

    n = len(labels)
    non_total_groups = list(dict.fromkeys(g for g in grp_list if g and g != "Total"))
    group_palette = ("#90BFF9", "#F97B7B", "#7BC47F", "#C39BD3", "#F6B26B", "#76B7B2")
    grp_color_map = {"Total": "#D63E34"}
    for i, g in enumerate(non_total_groups):
        grp_color_map[g] = group_palette[i % len(group_palette)]
    colors = [grp_color_map.get(g, "#F4DADB") for g in grp_list]

    max_v = max(values) if values else 1
    raw_step = max_v / 4.0
    step_dec = 10 ** math.floor(math.log10(max(raw_step, 1.0)))
    step = min((f * step_dec for f in (1, 2, 2.5, 5, 10)), key=lambda s: abs(math.log(s / max(raw_step, 1e-6))))
    y_top = math.ceil((max_v * 1.24) / step) * step

    max_digits = max(len(str(int(v))) for v in values)
    fig_w = max(6.4, min(12.2, 2.2 + 0.56 * n))
    fig_h = 4.6
    with rc_context(BASE_RC):
        fig, ax = plt.subplots(figsize=(fig_w, fig_h), dpi=300)
        xs = np.arange(n, dtype=float)
        bar_w = 0.64 if n >= 8 else 0.56
        bars = ax.bar(xs, values, width=bar_w, color=colors, edgecolor="none", zorder=3)

        # Rotate top value labels cleanly when many bars or 6-digit peptide counts would touch
        tilt_vals = (n >= 7 and max_digits >= 6) or (n >= 11 and max_digits >= 5) or (n >= 14)
        val_fs = 8.4 if tilt_vals else (10.5 if n <= 6 else 8.8)
        for bar, v in zip(bars, values):
            ax.text(
                bar.get_x() + bar.get_width() / 2.0,
                v + y_top * 0.022,
                f"{int(v)}",
                ha="left" if tilt_vals else "center",
                va="bottom",
                rotation=42 if tilt_vals else 0,
                rotation_mode="anchor",
                fontsize=val_fs,
                fontweight="bold" if n <= 8 else "normal",
                color="black",
            )

        ax.set_title(title, fontsize=13.5, fontweight="bold", color="black", pad=26 if non_total_groups else 14)
        ax.set_xticks(xs)
        x_fs = 10.2 if n <= 10 else max(7.8, 96.0 / n)
        ax.set_xticklabels(labels, fontsize=x_fs, color="black", fontweight="bold")
        for lbl in ax.get_xticklabels():
            lbl.set(rotation=40, ha="right", rotation_mode="anchor")
        ax.set_xlim(-0.72, n - 1 + 0.72)
        ax.set_ylim(0, y_top)
        ax.yaxis.set_major_locator(MultipleLocator(step))
        ax.set_ylabel(ylabel, fontsize=12.0, fontweight="bold", color="black", labelpad=6)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
        ax.spines["left"].set_linewidth(1.8)
        ax.spines["bottom"].set_linewidth(1.8)
        ax.spines["left"].set_color("black")
        ax.spines["bottom"].set_color("black")
        ax.tick_params(axis="both", direction="out", length=5.0, width=1.8, colors="black", labelsize=10.5)
        for lbl in ax.get_yticklabels():
            lbl.set_fontweight("bold")
        ax.grid(False)

        if non_total_groups:
            leg_handles = [Patch(facecolor="#D63E34", label="Total")] + [
                Patch(facecolor=grp_color_map[g], label=g) for g in non_total_groups
            ]
            ax.legend(
                handles=leg_handles,
                loc="upper center",
                bbox_to_anchor=(0.5, 1.11),
                ncols=min(len(leg_handles), 5),
                frameon=False,
                fontsize=9.2,
                handlelength=1.2,
                columnspacing=1.2,
            )

        _fix_cjk_fonts(fig)
        fig.subplots_adjust(left=0.15, right=0.96, top=0.82, bottom=0.24)
        outs = _save_multi(fig, folder, stem, dpi=300)
    return {**outs, "csv": csv_path}


def draw_identification_bar(
    peptides_count: int | None,
    proteins_count: int,
    folder: Path,
    *,
    stem: str = "00_检出肽段与蛋白组数量",
) -> dict[str, Path]:
    labels: list[str] = []
    values: list[int] = []
    if peptides_count and peptides_count > 0:
        labels.append("Peptides")
        values.append(int(peptides_count))
    labels.append("Protein groups")
    values.append(int(proteins_count))
    return draw_group_identification_bar(
        labels, values,
        "Numbers of Identified\nPeptide Sequences\nand Protein Groups",
        folder, stem=stem,
    )


# ---------------------------------------------------------------------------
# 2. Pearson Correlation Heatmap (1:1 ProMS PASS ``pearson_style.py``)
# ---------------------------------------------------------------------------

def _pearson_palette_color(value: float, minimum: float, maximum: float) -> tuple[float, float, float]:
    """Exact 101-step RGB colourRampPalette matching R / ProMS PASS ``pearson_style.py``."""
    low, mid, high = (to_rgb(c) for c in (PEARSON_LOW, PEARSON_MID, PEARSON_HIGH))
    if not math.isfinite(value) or maximum == minimum:
        return mid
    step = max(0, min(100, round((value - minimum) / (maximum - minimum) * 100)))
    if step <= 50:
        pos = step / 50.0
        return tuple(s + (e - s) * pos for s, e in zip(low, mid))
    pos = (step - 50) / 50.0
    return tuple(s + (e - s) * pos for s, e in zip(mid, high))


def draw_pearson_heatmap(
    pearson: dict[str, Any],
    folder: Path,
    *,
    stem: str = "01_样本间相关性_PCC",
    title: str = "",
) -> dict[str, Path]:
    samples: list[str] = list(pearson["samples"])
    groups: list[str] = list(pearson["groups"])
    mat: np.ndarray = np.asarray(pearson["matrix"], dtype=np.float64)

    csv_path = _write_csv(
        folder / f"{stem}_绘图数据.csv",
        ["sample_y", "sample_x", "group_y", "group_x", "pearson_r", "complete_pairs"],
        pearson["rows"],
    )

    number = len(samples)
    display_groups = list(dict.fromkeys(groups))
    color_by_group = {g: PEARSON_GROUP_PALETTE[i % len(PEARSON_GROUP_PALETTE)] for i, g in enumerate(display_groups)}

    finite_vals = mat[np.isfinite(mat)]
    minimum = float(np.min(finite_vals)) if len(finite_vals) else 0.0
    maximum = float(np.max(finite_vals)) if len(finite_vals) else 1.0

    # Match ProMS PASS ``pearson_style.py`` dimensions & grid::npc coordinates
    # Scale figure gently upward only when sample count > 8 so cell numbers stay sharp
    scale = 1.0 if number <= 8 else min(1.85, number / 7.5)
    width_in = (8.0 / 2.54) * scale
    height_in = (7.0 / 2.54) * scale
    dpi = 600 if number <= 10 else 300

    mat_left, mat_bottom, mat_size = 0.35, 0.23, 0.49
    cell = mat_size / max(number, 1)
    fontsize = min(8.0, max(4.8, 8.0 * 6 / max(number, 6))) * (1.0 if scale <= 1.0 else min(1.25, scale * 0.85))
    number_fontsize = min(8.0, max(4.2, 8.0 * 6 / max(number, 6))) * (1.0 if scale <= 1.0 else min(1.2, scale * 0.8))
    max_g_len = max([6, *(len(g) for g in display_groups)])
    legend_fontsize = min(8.0, 8.0 * 8 / max_g_len) * (1.0 if scale <= 1.0 else min(1.15, scale * 0.8))
    text_color = "#222222"

    with rc_context({
        "font.family": ["Arial", "Microsoft YaHei", "DejaVu Sans"],
        "pdf.fonttype": 42,
        "svg.fonttype": "none",
        "axes.unicode_minus": False,
    }):
        figure = plt.figure(figsize=(width_in, height_in), dpi=dpi, facecolor="white")
        try:
            def rectangle(x: float, y: float, w: float, h: float, color: Any, *, border: str | None = None, lw: float = 0.0) -> None:
                figure.add_artist(Rectangle(
                    (x, y), w, h, transform=figure.transFigure,
                    facecolor=color, edgecolor=border or "none",
                    linewidth=lw, clip_on=False,
                ))

            for i, sample_y in enumerate(samples):
                y = mat_bottom + (number - i - 0.5) * cell
                for j in range(number):
                    x = mat_left + (j + 0.5) * cell
                    val = float(mat[i, j])
                    rgb = _pearson_palette_color(val, minimum, maximum)
                    rectangle(
                        x - cell / 2, y - cell / 2, cell, cell,
                        rgb,
                        border=PEARSON_BORDER, lw=0.25,
                    )
                    if math.isfinite(val):
                        lum = 0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2]
                        num_col = "#FFFFFF" if lum < 0.48 else "#222222"
                        figure.text(x, y, f"{val:.2f}", ha="center", va="center", fontsize=number_fontsize, color=num_col)
                figure.text(mat_left - 0.040, y, sample_y, ha="right", va="center", fontsize=fontsize, color=text_color)
                rectangle(mat_left - 0.033, y - cell / 2, 0.030, cell, color_by_group[groups[i]])

            for j, sample_x in enumerate(samples):
                x = mat_left + (j + 0.5) * cell
                rectangle(x - cell / 2, mat_bottom + mat_size + 0.003, cell, 0.030, color_by_group[groups[j]])
                figure.text(x, 0.145, sample_x, ha="center", va="center", rotation=90, fontsize=fontsize, color=text_color)

            # Vertical colorbar on right (exact ProMS PASS coordinates: 3 ticks, no title)
            bar_x, bar_bottom, bar_height, bar_width = 0.855, 0.39, 0.40, 0.023
            for k in range(60):
                colour_value = minimum + (k + 0.5) / 60.0 * (maximum - minimum)
                rectangle(
                    bar_x - bar_width / 2,
                    bar_bottom + k / 60.0 * bar_height,
                    bar_width,
                    bar_height / 60.0,
                    _pearson_palette_color(colour_value, minimum, maximum),
                )
            for tick in (maximum, (minimum + maximum) / 2.0, minimum):
                y = bar_bottom + bar_height / 2.0 if maximum == minimum else bar_bottom + (tick - minimum) / (maximum - minimum) * bar_height
                figure.text(bar_x + 0.025, y, f"{tick:.3f}", ha="left", va="center", fontsize=fontsize, color=text_color)

            # Top horizontal Group legend (exact ProMS PASS style, dynamic spacing for long group names)
            legend_y = 0.90 if not title else 0.86
            if len(display_groups) == 2 and max(len(g) for g in display_groups) <= 8:
                figure.text(0.56, legend_y, "Group", ha="left", va="center", fontsize=legend_fontsize, fontweight="bold", color=text_color)
                positions = (0.70, 0.86)
            else:
                figure.text(0.24, legend_y, "Group", ha="left", va="center", fontsize=legend_fontsize, fontweight="bold", color=text_color)
                positions = tuple(np.linspace(0.39, 0.72, len(display_groups)))
            for gx, grp in zip(positions, display_groups):
                rectangle(gx - 0.009, legend_y - 0.012, 0.018, 0.024, color_by_group[grp])
                figure.text(gx + 0.014, legend_y, grp, ha="left", va="center", fontsize=legend_fontsize, color=text_color)

            if title:
                figure.text(0.5, 0.975, title, ha="center", va="top", fontsize=9.0, fontweight="bold", color=text_color)

            outs = _save_multi(figure, folder, stem, dpi=dpi)
        except Exception:
            plt.close(figure)
            raise
    return {**outs, "csv": csv_path}


# ---------------------------------------------------------------------------
# 3. PCA Scatter Plot (1:1 ProMS PASS ``pca_style.py`` + ``pca_vector.py``)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class _PCAScore:
    sample: str
    group: str
    x: float
    y: float


@dataclass(frozen=True)
class _PCALabel:
    score: _PCAScore
    px: float
    py: float
    tx: float
    ty: float
    anchor: str
    font: ImageFont.FreeTypeFont


def _pca_ellipse(group: list[_PCAScore], scale: float = 1.5) -> list[tuple[float, float]]:
    if len(group) < 2:
        return []
    n = len(group)
    mx = sum(item.x for item in group) / n
    my = sum(item.y for item in group) / n
    xx = sum((item.x - mx) ** 2 for item in group) / (n - 1)
    xy = sum((item.x - mx) * (item.y - my) for item in group) / (n - 1)
    yy = sum((item.y - my) ** 2 for item in group) / (n - 1)
    delta = math.hypot(xx - yy, 2 * xy)
    major = max((xx + yy + delta) / 2, 0.0)
    minor = max((xx + yy - delta) / 2, 0.0)
    angle = 0.5 * math.atan2(2 * xy, xx - yy)
    ca, sa = math.cos(angle), math.sin(angle)
    a, b = scale * math.sqrt(major), scale * math.sqrt(minor)
    return [
        (mx + ca * a * math.cos(2 * math.pi * k / 240) - sa * b * math.sin(2 * math.pi * k / 240),
         my + sa * a * math.cos(2 * math.pi * k / 240) + ca * b * math.sin(2 * math.pi * k / 240))
        for k in range(240)
    ]


def _pca_ticks(lo: float, hi: float) -> list[float]:
    raw_step = (hi - lo) / 7.0
    base = 10 ** math.floor(math.log10(max(raw_step, 1e-12)))
    steps = [unit * base for unit in (1, 2, 2.5, 5, 10)]
    step = min(steps, key=lambda v: abs(math.log(v / max(raw_step, 1e-12))))
    first = math.ceil((lo - 1e-10 * step) / step)
    last = math.floor((hi + 1e-10 * step) / step)
    return [round(idx * step, 10) for idx in range(first, last + 1)]


def _pca_limits(values: list[float]) -> tuple[float, float, list[float]]:
    lo, hi = min(values), max(values)
    span = hi - lo
    if span < 1e-10:
        span = max(abs(lo) * 0.25, 1.0)
    margin = span * 0.11
    low, high = lo - margin, hi + margin
    return low, high, _pca_ticks(low, high)


def _pca_font(size_px: int, text: str = "", *, bold: bool = False) -> ImageFont.FreeTypeFont:
    cjk = any(ord(ch) >= 0x2E80 for ch in text)
    names = ["msyhbd.ttc" if bold else "msyh.ttc"] if cjk else []
    names.extend(["arialbd.ttf" if bold else "arial.ttf", "DejaVuSans.ttf"])
    for name in names:
        for cand in (Path("C:/Windows/Fonts") / name, Path(name)):
            try:
                return ImageFont.truetype(str(cand), size_px)
            except OSError:
                pass
    return ImageFont.load_default()


def _rgb(hex_color: str) -> tuple[int, int, int]:
    return tuple(int(hex_color[i : i + 2], 16) for i in (1, 3, 5))


def _rect_intersect(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
    return max(0.0, min(a[2], b[2]) - max(a[0], b[0])) * max(0.0, min(a[3], b[3]) - max(a[1], b[1]))


def _pca_place_labels(
    scores: list[_PCAScore],
    pixels: dict[_PCAScore, tuple[float, float]],
    draw: ImageDraw.ImageDraw,
    font_px: int,
    plot: tuple[float, float, float, float],
    legend: tuple[float, float, float, float],
    canvas_width: int,
) -> list[_PCALabel]:
    left, top, right, bottom = plot
    placed: list[tuple[float, float, float, float]] = []
    positions: dict[_PCAScore, _PCALabel] = {}

    def crowding(item: _PCAScore) -> float:
        px, py = pixels[item]
        return min((math.hypot(px - pixels[o][0], py - pixels[o][1]) for o in scores if o is not item), default=1e9)

    directions = (
        (1, -0.65), (1, 0.85), (-1, -0.65), (-1, 0.85),
        (1, 0.0), (-1, 0.0), (0.45, -1.0), (-0.45, -1.0),
        (0.45, 1.0), (-0.45, 1.0),
    )
    for score in sorted(scores, key=crowding):
        px, py = pixels[score]
        font = _pca_font(font_px, score.sample)
        box = draw.textbbox((0, 0), score.sample, font=font)
        tw, th = box[2] - box[0], box[3] - box[1]
        best = None
        for radius in (35, 52, 75, 105, 145, 195):
            for dx, dy in directions:
                anchor = "start" if dx > 0 else "end"
                tx, ty = px + dx * radius, py + dy * radius
                x0 = tx if anchor == "start" else tx - tw
                y0 = ty - 20 * font_px / 33
                rect = (x0 - 5, y0 - 5, x0 + tw + 5, y0 + th + 5)
                overflow = (
                    max(left + 6 - rect[0], 0)
                    + max(rect[2] - canvas_width + 15, 0)
                    + max(top + 6 - rect[1], 0)
                    + max(rect[3] - bottom + 6, 0)
                )
                penalty = overflow * 1e5 + _rect_intersect(rect, legend) * 1e4
                penalty += sum(_rect_intersect(rect, prior) * 1e4 for prior in placed)
                for other in scores:
                    ox, oy = pixels[other]
                    penalty += _rect_intersect(rect, (ox - 22, oy - 22, ox + 22, oy + 22)) * 1e3
                penalty += radius / 10.0
                if best is None or penalty < best[0]:
                    best = (penalty, rect, _PCALabel(score, px, py, tx, ty, anchor, font))
                if penalty < radius / 10.0 + 1e-8:
                    break
            if best is not None and best[0] < radius / 10.0 + 1e-8:
                break
        assert best is not None
        placed.append(best[1])
        positions[score] = best[2]
    return [positions[s] for s in scores]


def _pca_pdf_from_svg(svg_text: str, width_in: float, height_in: float, dpi: int) -> bytes:
    """Exact port of ProMS PASS ``pca_vector.pdf_from_svg``."""
    root = ET.fromstring(svg_text)
    width = width_in * dpi
    height = height_in * dpi
    figure = Figure(figsize=(width_in, height_in), facecolor="white")
    ax = figure.add_axes((0, 0, 1, 1))
    ax.set_xlim(0, width)
    ax.set_ylim(height, 0)
    ax.set_axis_off()
    scale = 72.0 / dpi
    classes = {
        "grid": {"stroke": PCA_GRID, "stroke-width": "1.2"},
        "axis": {"stroke": PCA_TICK, "stroke-width": "3"},
        "tick": {"fill": PCA_TICK},
    }
    for order, node in enumerate(root):
        tag = node.tag.rsplit("}", 1)[-1]
        attrs = {**classes.get(node.get("class") or "", {}), **node.attrib}
        for pair in attrs.get("style", "").split(";"):
            if ":" in pair:
                k, v = pair.split(":", 1)
                attrs[k.strip()] = v.strip()

        def num(key: str, default: float = 0.0) -> float:
            return float(str(attrs.get(key, default)).removesuffix("px"))

        color = attrs.get("fill", "none")
        stroke = attrs.get("stroke", "none")
        lw = num("stroke-width", 1.0) * scale
        if tag == "line":
            ax.add_line(Line2D([num("x1"), num("x2")], [num("y1"), num("y2")], color=stroke, linewidth=lw, zorder=order))
        elif tag in ("rect", "circle", "polygon"):
            opts = {"facecolor": color, "edgecolor": stroke, "linewidth": lw, "zorder": order, "alpha": num("fill-opacity", 1.0)}
            if tag == "rect":
                shape = Rectangle((num("x"), num("y")), num("width"), num("height"), **opts)
            elif tag == "circle":
                shape = Circle((num("cx"), num("cy")), num("r"), **opts)
            else:
                shape = Polygon([tuple(map(float, pair.split(","))) for pair in attrs["points"].split()], **opts)
            ax.add_patch(shape)
        elif tag == "text":
            family = attrs.get("font-family", "Arial").split(",")[0]
            rotation = 90 if attrs.get("transform", "").startswith("rotate(-90") else 0
            ax.text(
                num("x"), num("y"), node.text or "",
                fontsize=num("font-size", 8.0 * dpi / 72.0) * scale,
                fontfamily=[family, "Microsoft YaHei", "DejaVu Sans"],
                fontweight=attrs.get("font-weight", "normal"),
                color=attrs.get("fill", PCA_TEXT),
                ha={"middle": "center", "end": "right"}.get(attrs.get("text-anchor") or "", "left"),
                va="baseline",
                rotation=rotation,
                rotation_mode="anchor",
                clip_on=False,
                zorder=order,
            )
    stream = io.BytesIO()
    with rc_context({"pdf.fonttype": 42, "ps.fonttype": 42, "axes.unicode_minus": False}):
        figure.savefig(stream, format="pdf", facecolor="white")
    figure.clear()
    return stream.getvalue()


def draw_pca_plot(
    pca: dict[str, Any],
    folder: Path,
    *,
    stem: str = "02_样本分布_PCA",
    title: str = "",
) -> dict[str, Path]:
    scores_rows = pca.get("rows") or pca.get("scores") or []
    csv_path = _write_csv(
        folder / f"{stem}_绘图数据.csv",
        ["sample", "group", "PC1", "PC2", "variance_pc1_percent", "variance_pc2_percent"],
        scores_rows,
    )
    if len(scores_rows) < 2:
        return {"csv": csv_path}

    scores = [_PCAScore(str(r["sample"]), str(r["group"]), float(r["PC1"]), float(r["PC2"])) for r in scores_rows]
    display_groups = tuple(dict.fromkeys(s.group for s in scores))
    pc1_pct = pca.get("pc1_percent", pca.get("var_pc1"))
    pc2_pct = pca.get("pc2_percent", pca.get("var_pc2"))
    if not title:
        if len(display_groups) == 2:
            title = f"PCA of Proteomics — {display_groups[0]} vs {display_groups[1]}"
        else:
            title = "PCA of Proteomics"

    dpi = 300
    width_in, height_in = 5.0, 4.3
    font_size = 8.0
    width, height = round(width_in * dpi), round(height_in * dpi)
    sx, sy = width / 1500.0, height / 1290.0
    left, top, right, bottom = 155 * sx, 100 * sy, 1365 * sx, 1135 * sy
    font_px = max(1, round(font_size * dpi / 72.0))
    tick_width = max(1, round(3 * sx))
    dot_radius = 18 * min(sx, sy)

    colors = {g: PCA_PALETTE[i % len(PCA_PALETTE)] for i, g in enumerate(display_groups)}
    ellipses = {g: _pca_ellipse([s for s in scores if s.group == g], 1.5) for g in display_groups}
    all_xy = [(s.x, s.y) for s in scores]
    for poly in ellipses.values():
        all_xy.extend(poly)
    xlo, xhi, xticks = _pca_limits([x for x, _ in all_xy])
    ylo, yhi, yticks = _pca_limits([y for _, y in all_xy])

    def to_px(x: float, y: float) -> tuple[float, float]:
        return (
            left + (x - xlo) / (xhi - xlo) * (right - left),
            bottom - (y - ylo) / (yhi - ylo) * (bottom - top),
        )

    pixels = {s: to_px(s.x, s.y) for s in scores}
    image = Image.new("RGB", (width, height), PCA_BG)
    draw = ImageDraw.Draw(image)
    regular = _pca_font(font_px)
    axis_font = _pca_font(font_px)
    title_font = _pca_font(max(1, round(9.6 * dpi / 72.0)), title, bold=True)
    x_label = "PC1" if pc1_pct is None else f"PC1 ({float(pc1_pct):.1f}%)"
    y_label = "PC2" if pc2_pct is None else f"PC2 ({float(pc2_pct):.1f}%)"

    legend_rows = [(g, colors[g]) for g in display_groups]
    legend_fonts = {g: _pca_font(font_px, g) for g, _ in legend_rows}
    legend_text_w = max(draw.textbbox((0, 0), g, font=legend_fonts[g])[2] for g, _ in legend_rows)
    legend_w = max(245 * sx, legend_text_w + 105 * sx)
    legend_h = max(100, 26 + 38 * len(display_groups)) * sy
    legend = (right - legend_w - 5 * sx, 115 * sy, right - 5 * sx, 115 * sy + legend_h)
    labels = _pca_place_labels(scores, pixels, draw, font_px, (left, top, right, bottom), legend, width)

    svg = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width_in:g}in" height="{height_in:g}in" viewBox="0 0 {width} {height}">',
        f'<style>text{{font-family:Arial,"Microsoft YaHei",sans-serif;font-size:{font_px}px;fill:{PCA_TEXT}}}.tick{{fill:{PCA_TICK}}}.grid{{stroke:{PCA_GRID};stroke-width:1.2}}.axis{{stroke:{PCA_TICK};stroke-width:3}}</style>',
        f'<rect width="{width}" height="{height}" fill="{PCA_BG}"/>',
    ]

    for tick in xticks:
        xx, _ = to_px(tick, ylo)
        draw.line((xx, top, xx, bottom), fill=PCA_GRID, width=max(1, round(2 * sx)))
        svg.append(f'<line class="grid" x1="{xx:.2f}" y1="{top:.2f}" x2="{xx:.2f}" y2="{bottom:.2f}"/>')
    for tick in yticks:
        _, yy = to_px(xlo, tick)
        draw.line((left, yy, right, yy), fill=PCA_GRID, width=max(1, round(2 * sy)))
        svg.append(f'<line class="grid" x1="{left:.2f}" y1="{yy:.2f}" x2="{right:.2f}" y2="{yy:.2f}"/>')

    # Borderless translucent 1.5 SD covariance ellipses (exact ProMS PASS style)
    for g, col in legend_rows:
        poly = [to_px(x, y) for x, y in ellipses[g]]
        if len(poly) < 3:
            continue
        layer = Image.new("RGBA", image.size, (0, 0, 0, 0))
        ImageDraw.Draw(layer).polygon(poly, fill=_rgb(col) + (32,))
        image = Image.alpha_composite(image.convert("RGBA"), layer).convert("RGB")
        draw = ImageDraw.Draw(image)
        pts = " ".join(f"{x:.2f},{y:.2f}" for x, y in poly)
        svg.append(f'<polygon points="{pts}" fill="{col}" fill-opacity="0.12"/>')

    draw.line((left, bottom, right, bottom), fill=PCA_TICK, width=tick_width)
    draw.line((left, top, left, bottom), fill=PCA_TICK, width=tick_width)
    svg.extend((
        f'<line class="axis" x1="{left:.2f}" y1="{bottom:.2f}" x2="{right:.2f}" y2="{bottom:.2f}"/>',
        f'<line class="axis" x1="{left:.2f}" y1="{top:.2f}" x2="{left:.2f}" y2="{bottom:.2f}"/>',
    ))

    for tick in xticks:
        xx, _ = to_px(tick, ylo)
        draw.line((xx, bottom, xx, bottom + 13 * sy), fill=PCA_TICK, width=tick_width)
        val = f"{tick:g}"
        box = draw.textbbox((0, 0), val, font=regular)
        draw.text((xx - (box[2] - box[0]) / 2, bottom + 21 * sy), val, fill=PCA_TICK, font=regular)
        svg.extend((
            f'<line class="axis" x1="{xx:.2f}" y1="{bottom:.2f}" x2="{xx:.2f}" y2="{bottom + 13 * sy:.2f}"/>',
            f'<text class="tick" x="{xx:.2f}" y="{bottom + 46 * sy:.2f}" text-anchor="middle">{escape(val)}</text>',
        ))

    for tick in yticks:
        _, yy = to_px(xlo, tick)
        draw.line((left - 13 * sx, yy, left, yy), fill=PCA_TICK, width=tick_width)
        val = f"{tick:g}"
        box = draw.textbbox((0, 0), val, font=regular)
        draw.text((left - 22 * sx - (box[2] - box[0]), yy - (box[3] - box[1]) / 2 - 2 * sy), val, fill=PCA_TICK, font=regular)
        svg.extend((
            f'<line class="axis" x1="{left - 13 * sx:.2f}" y1="{yy:.2f}" x2="{left:.2f}" y2="{yy:.2f}"/>',
            f'<text class="tick" x="{left - 22 * sx:.2f}" y="{yy + 7 * sy:.2f}" text-anchor="end">{escape(val)}</text>',
        ))

    def centered(text: str, cx: float, ty: float, fnt: ImageFont.FreeTypeFont) -> None:
        box = draw.textbbox((0, 0), text, font=fnt)
        draw.text((cx - (box[2] - box[0]) / 2, ty), text, fill=PCA_TEXT, font=fnt)

    centered(title, width / 2, 24 * sy, title_font)
    centered(x_label, (left + right) / 2, 1194 * sy, axis_font)

    y_img = Image.new("RGBA", (height, max(90 * max(1, round(sx)), 2 * font_px)), (0, 0, 0, 0))
    ImageDraw.Draw(y_img).text((height / 2, y_img.height / 2), y_label, fill=PCA_TEXT, font=axis_font, anchor="mm")
    y_img = y_img.rotate(90, expand=True)
    image.paste(y_img, (round(7 * sx), round((height - y_img.height) / 2)), y_img)
    draw = ImageDraw.Draw(image)
    title_px = max(1, round(9.6 * dpi / 72.0))
    svg.extend((
        f'<text x="{width / 2:.2f}" y="{58 * sy:.2f}" text-anchor="middle" font-weight="bold" style="font-size:{title_px}px">{escape(title)}</text>',
        f'<text x="{(left + right) / 2:.2f}" y="{1245 * sy:.2f}" text-anchor="middle">{escape(x_label)}</text>',
        f'<text x="{52 * sx:.2f}" y="{(top + bottom) / 2:.2f}" text-anchor="middle" transform="rotate(-90 {52 * sx:.2f} {(top + bottom) / 2:.2f})">{escape(y_label)}</text>',
    ))

    # Top-right rounded white legend box
    draw.rounded_rectangle(legend, radius=7 * min(sx, sy), fill="#ffffff", outline=PCA_GRID, width=max(1, round(2 * sx)))
    svg.append(
        f'<rect x="{legend[0]:.2f}" y="{legend[1]:.2f}" width="{legend_w:.2f}" height="{legend_h:.2f}" '
        f'rx="7" fill="#ffffff" fill-opacity="0.88" stroke="{PCA_GRID}" stroke-width="2"/>'
    )
    for row, (grp, col) in enumerate(legend_rows):
        cy = legend[1] + (32 + row * 38) * sy
        cx = legend[0] + 35 * sx
        rad = 17 * min(sx, sy)
        draw.ellipse((cx - rad, cy - rad, cx + rad, cy + rad), fill=_rgb(col))
        draw.text((legend[0] + 70 * sx, cy - 17 * sy), grp, fill=PCA_TEXT, font=legend_fonts[grp])
        svg.extend((
            f'<circle cx="{cx:.2f}" cy="{cy:.2f}" r="{rad:.2f}" fill="{col}"/>',
            f'<text x="{legend[0] + 70 * sx:.2f}" y="{cy + 7 * sy:.2f}">{escape(grp)}</text>',
        ))

    for s in scores:
        xx, yy = pixels[s]
        draw.ellipse((xx - dot_radius, yy - dot_radius, xx + dot_radius, yy + dot_radius), fill=_rgb(colors[s.group]), outline="#ffffff", width=max(1, round(3 * sx)))
        svg.append(f'<circle cx="{xx:.2f}" cy="{yy:.2f}" r="{dot_radius:.2f}" fill="{colors[s.group]}" stroke="#ffffff" stroke-width="3"/>')

    for lbl in labels:
        sign = 1 if lbl.anchor == "start" else -1
        ls = lbl.px + sign * dot_radius
        le = lbl.tx - sign * 8 * sx
        draw.line((ls, lbl.py, le, lbl.ty - 4 * sy), fill=PCA_TICK, width=max(1, round(2 * sx)))
        box = draw.textbbox((0, 0), lbl.score.sample, font=lbl.font)
        tx_draw = lbl.tx if lbl.anchor == "start" else lbl.tx - (box[2] - box[0])
        draw.text((tx_draw, lbl.ty - 20 * font_px / 33), lbl.score.sample, fill=PCA_TEXT, font=lbl.font)
        svg.extend((
            f'<line x1="{ls:.2f}" y1="{lbl.py:.2f}" x2="{le:.2f}" y2="{lbl.ty - 4 * sy:.2f}" stroke="{PCA_TICK}" stroke-width="1.5"/>',
            f'<text x="{lbl.tx:.2f}" y="{lbl.ty:.2f}" text-anchor="{lbl.anchor}">{escape(lbl.score.sample)}</text>',
        ))

    svg.append("</svg>")
    svg_text = "\n".join(svg)

    folder.mkdir(parents=True, exist_ok=True)
    png_path = folder / f"{stem}.png"
    svg_path = folder / f"{stem}.svg"
    pdf_path = folder / f"{stem}.pdf"
    image.save(png_path, format="PNG", dpi=(dpi, dpi), optimize=True)
    svg_path.write_text(svg_text, encoding="utf-8")
    pdf_path.write_bytes(_pca_pdf_from_svg(svg_text, width_in, height_in, dpi))
    return {"png": png_path, "pdf": pdf_path, "svg": svg_path, "csv": csv_path}


# ---------------------------------------------------------------------------
# 4. Per-Sample Intensity Boxplot (1:1 ProMS PASS ``sample_qc.py``)
# ---------------------------------------------------------------------------

def draw_intensity_boxplot(
    matrix: np.ndarray,
    feature_ids: list[str],
    genes: list[str],
    samples: list[str],
    groups: list[str],
    folder: Path,
    *,
    stem: str = "03_样本信号强度箱线图",
) -> dict[str, Path]:
    positive = np.isfinite(matrix) & (matrix > 0)
    detected = positive.sum(axis=0)
    unique_groups = list(dict.fromkeys(groups))
    grp_color = {g: RSD_PALETTE[i % len(RSD_PALETTE)] for i, g in enumerate(unique_groups)}
    colors = [grp_color[g] for g in groups]

    # Write concise per-sample quantile summary CSV
    q_rows = []
    plots: list[np.ndarray] = []
    available: list[int] = []
    for j, (s, g) in enumerate(zip(samples, groups)):
        vals = matrix[positive[:, j], j]
        if len(vals):
            lv = np.log10(vals)
            plots.append(lv)
            available.append(j)
            q25, med, q75 = np.percentile(lv, [25, 50, 75])
            q_rows.append([s, g, int(len(vals)), round(float(q25), 4), round(float(med), 4), round(float(q75), 4)])
        else:
            q_rows.append([s, g, 0, "", "", ""])
    csv_path = _write_csv(
        folder / f"{stem}_绘图数据.csv",
        ["sample", "group", "detected", "log10_q25", "log10_median", "log10_q75"],
        q_rows,
    )
    if not available:
        return {"csv": csv_path}

    n = len(samples)
    fig_w = max(7.0, min(12.0, 2.2 + 0.78 * n))
    with rc_context(BASE_RC):
        fig, ax = plt.subplots(figsize=(fig_w, 4.6), dpi=300)
        boxes = ax.boxplot(
            plots,
            positions=available,
            patch_artist=True,
            widths=0.56,
            manage_ticks=False,
            medianprops={"color": "#222222", "linewidth": 1.1},
            boxprops={"edgecolor": "#333333", "linewidth": 0.9},
            whiskerprops={"color": "#222222", "linewidth": 0.9},
            capprops={"color": "#222222", "linewidth": 0.9},
            flierprops={"marker": "o", "markersize": 2.2, "markerfacecolor": "none", "markeredgecolor": "#222222", "alpha": 0.25},
        )
        for box, idx in zip(boxes["boxes"], available):
            box.set_facecolor(colors[idx])
            box.set_alpha(0.66)

        labels = [f"{s}\nn={int(d):,}" for s, d in zip(samples, detected)]
        ax.set_title("样本强度箱线图", fontsize=11.5, color="#111111", pad=10)
        ax.set_ylabel("log10 · 蛋白组原始强度", fontsize=10.5, color="#111111")
        ax.set_xticks(np.arange(n), labels)
        for tick, col in zip(ax.get_xticklabels(), colors):
            tick.set_color(col)
            tick.set_fontsize(9.2 if n <= 10 else 8.0)
        if n > 10 or any(len(s) > 12 for s in samples):
            plt.setp(ax.get_xticklabels(), rotation=25, ha="right")
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
        ax.spines["left"].set_color("#222222")
        ax.spines["bottom"].set_color("#222222")
        ax.spines["left"].set_linewidth(0.75)
        ax.spines["bottom"].set_linewidth(0.75)
        ax.grid(axis="y", color="#E4E7EC", linewidth=0.6)
        ax.set_axisbelow(True)
        ax.tick_params(axis="y", labelsize=9.5, colors="#222222")
        _fix_cjk_fonts(fig)
        fig.tight_layout()
        outs = _save_multi(fig, folder, stem, dpi=300)
    return {**outs, "csv": csv_path}


# ---------------------------------------------------------------------------
# 5. Within-Group RSD Boxplot (1:1 ProMS PASS ``rsd_style.py``)
# ---------------------------------------------------------------------------

def _rsd_summary(values: np.ndarray) -> tuple[float, float, float, float, float, np.ndarray]:
    q1, med, q3 = np.quantile(values, [0.25, 0.5, 0.75])
    iqr = q3 - q1
    low, high = q1 - 1.5 * iqr, q3 + 1.5 * iqr
    inlier = values[(values >= low) & (values <= high)]
    outlier = values[(values < low) | (values > high)]
    return float(q1), float(med), float(q3), float(np.min(inlier)), float(np.max(inlier)), outlier


def _rsd_tick_step(ymax: float) -> float:
    target = ymax / 4.0
    decade = 10 ** math.floor(math.log10(max(target, 1e-6)))
    return min((f * decade for f in (0.5, 1, 2, 2.5, 5, 10)), key=lambda v: abs(math.log(v / max(target, 1e-6))))


def draw_rsd_boxplot(
    rsd: dict[str, Any],
    folder: Path,
    *,
    stem: str = "04_组内波动_RSD",
) -> dict[str, Path]:
    csv_path = _write_csv(
        folder / f"{stem}_绘图数据.csv",
        ["feature_id", "gene", "group", "n_replicates", "RSD_percent"],
        rsd["rows"],
    )
    cov_csv = _write_csv(
        folder / f"{stem}_覆盖统计.csv",
        ["group", "n_samples", "total_features", "complete_positive", "median_rsd_percent", "q25_rsd_percent", "q75_rsd_percent"],
        rsd["coverage"],
    )

    by_group = rsd.get("by_group") or {}
    det_counts = rsd.get("detection_counts") or {}
    valid_groups = [g for g in rsd["groups"] if by_group.get(g)]
    if not valid_groups:
        return {"csv": csv_path, "coverage_csv": cov_csv}

    arrays = {g: np.asarray(by_group[g], dtype=np.float64) for g in valid_groups}
    all_vals = np.concatenate(list(arrays.values()))
    ymax = float(np.quantile(all_vals, 0.98) * 1.05)
    if ymax <= 0:
        ymax = 1.0

    number = len(valid_groups)
    width_in = 4.2 * (number / 2.0) if number > 2 else 4.2
    height_in = 3.8
    has_det = all(g in det_counts and len(det_counts[g]) >= 2 for g in valid_groups)

    with rc_context({
        "font.family": ["Arial", "Microsoft YaHei", "DejaVu Sans"],
        "pdf.fonttype": 42,
        "svg.fonttype": "none",
        "axes.unicode_minus": False,
    }):
        figure = plt.figure(figsize=(width_in, height_in), dpi=300, facecolor="white")
        try:
            top = 0.928
            bottom = 0.175 if has_det else 0.085
            axes = [figure.add_axes(((0.102 * 2 + i) / number, bottom, 0.365 * 2 / number, top - bottom)) for i in range(number)]
            for idx, (ax, grp) in enumerate(zip(axes, valid_groups)):
                panel = chr(65 + idx) if idx < 26 else str(idx + 1)
                color = RSD_PALETTE[idx % len(RSD_PALETTE)]
                values = arrays[grp]
                q1, med, q3, wlo, whi, outliers = _rsd_summary(values)
                stats = [{"med": med, "q1": q1, "q3": q3, "whislo": wlo, "whishi": whi, "fliers": []}]
                ax.bxp(
                    stats, positions=[1], widths=[0.54], capwidths=[0.27],
                    patch_artist=True, showfliers=False,
                    boxprops={"facecolor": color, "alpha": 0.75, "edgecolor": "#444444", "linewidth": 0.35},
                    medianprops={"color": "#444444", "linewidth": 0.75},
                    whiskerprops={"color": "#444444", "linewidth": 0.35},
                    capprops={"color": "#444444", "linewidth": 0.35},
                )
                if len(outliers):
                    ax.scatter(np.ones(len(outliers)), outliers, marker="D", s=1.5, c=color, alpha=0.18, edgecolors="none", zorder=3, clip_on=True)

                for val, alpha, lc in ((q1, 0.35, "#777777"), (q3, 0.35, "#777777"), (med, 0.25, "#000000")):
                    ax.axhline(val, color=lc, linewidth=0.25, linestyle=(0, (3, 3)), alpha=alpha, zorder=0)

                ax.text(0.06, 0.94, f"n = {len(values):,}", transform=ax.transAxes, va="top", fontsize=8.5, color="#555555")
                for y_pos, name, val in ((0.82, "Q3", q3), (0.76, "Median", med), (0.70, "Q1", q1)):
                    ax.text(
                        0.96, y_pos, f"{name} = {val:.2f}%", transform=ax.transAxes,
                        ha="right", va="top", fontsize=6.5,
                        fontweight="bold" if name == "Median" else "normal",
                        color="#222222" if name == "Median" else "#666666",
                    )

                ax.set_xlim(0.4, 1.6)
                ax.set_ylim(-0.5, ymax)
                ax.set_xticks([1], [grp])
                ax.tick_params(axis="x", length=0, labelsize=9.5 if len(grp) <= 10 else 8.0, pad=3)
                for lbl in ax.get_xticklabels():
                    lbl.set_color(color)
                    lbl.set_fontweight("bold")

                if has_det:
                    counts = det_counts[grp]
                    denom = len(counts) - 1
                    lbls = [f"{k}/{denom}: {n:,}" for k, n in enumerate(counts)]
                    half = (len(lbls) + 1) // 2
                    cov_txt = "   ".join(lbls[:half]) + "\n" + "   ".join(lbls[half:])
                    ax.text(0.5, -0.095, cov_txt, transform=ax.transAxes, ha="center", va="top", fontsize=6.4 if len(lbls) > 4 else 7.0, color="#555555")

                ax.tick_params(axis="y", direction="out", length=2.5, width=0.25, labelsize=8.0, pad=2)
                ax.yaxis.set_major_locator(MultipleLocator(_rsd_tick_step(ymax)))
                ax.set_ylabel("RSD (%)", fontsize=10.0, labelpad=2)
                ax.spines["top"].set_visible(False)
                ax.spines["right"].set_visible(False)
                for side in ("left", "bottom"):
                    ax.spines[side].set_color("black")
                    ax.spines[side].set_linewidth(0.4)
                ax.text(-0.08, 1.055, panel, transform=ax.transAxes, ha="left", va="top", fontsize=14.0, weight="bold", color="black")

            outs = _save_multi(figure, folder, stem, dpi=300)
        except Exception:
            plt.close(figure)
            raise
    return {**outs, "csv": csv_path, "coverage_csv": cov_csv}


# ---------------------------------------------------------------------------
# 6. Per-Sample Detection Bar (1:1 ProMS PASS ``sample_qc.py``)
# ---------------------------------------------------------------------------

def draw_sample_detection_bar(
    sample_qc: dict[str, Any],
    folder: Path,
    *,
    stem: str = "05_每份样本的检出量",
) -> dict[str, Path]:
    rows = sample_qc["detection_rows"]
    csv_path = _write_csv(
        folder / f"{stem}_绘图数据.csv",
        ["sample", "group", "source_features", "detected", "zero", "missing", "detected_percent", "median_log10"],
        rows,
    )
    if not rows:
        return {"csv": csv_path}

    samples = [r["sample"] for r in rows]
    groups = [r["group"] for r in rows]
    detected = np.array([int(r["detected"]) for r in rows], dtype=int)
    zeros = np.array([int(r["zero"]) for r in rows], dtype=int)
    missing = np.array([int(r["missing"]) for r in rows], dtype=int)
    total = int(rows[0]["source_features"]) if rows else int(np.max(detected + zeros + missing))

    unique_groups = list(dict.fromkeys(groups))
    study_palette = (BAR_UP, BAR_DOWN, "#59A14F", "#B07AA1", "#F28E2B")
    grp_fill = {g: study_palette[i % len(study_palette)] for i, g in enumerate(unique_groups)}
    fills = [grp_fill[g] for g in groups]
    zero_fill, missing_fill = "#E3E6EA", "#9EA8B4"

    n = len(samples)
    positions = np.arange(n)
    fig_w = max(5.6, min(11.0, 2.6 + 0.55 * n))
    with rc_context(BASE_RC):
        fig, ax = plt.subplots(figsize=(fig_w, 4.4), dpi=300)
        ax.bar(positions, detected, color=fills, width=0.67)
        ax.bar(positions, zeros, bottom=detected, color=zero_fill, width=0.67)
        ax.bar(positions, missing, bottom=detected + zeros, color=missing_fill, width=0.67)

        lbl_fs = 8.5 if n <= 8 else max(6.2, 74.0 / n)
        ax.bar_label(
            ax.containers[0],
            labels=[str(int(v)) for v in detected],
            label_type="edge",
            color="black",
            padding=-11,
            fontweight="bold",
            fontsize=lbl_fs,
        )
        for annotation, count in zip(ax.texts, detected):
            if count < total * 0.08:
                annotation.set_position((0, 2))
                annotation.set_verticalalignment("bottom")

        ax.set_title("样本检出数柱状图", fontsize=11.0, color="#111111", pad=10)
        ax.set_ylabel("Count", fontsize=10.5)
        ax.set_ylim(0, total * 1.12)
        ax.set_xticks(positions, samples)
        _apply_prism_bar_axes(ax, line_width=1.44, rotate_x=45.0)
        for lbl in ax.get_xticklabels():
            lbl.set_fontsize(9.0 if n <= 10 else 7.8)
        for lbl in ax.get_yticklabels():
            lbl.set_fontsize(9.0)

        pair_patches = tuple(Patch(facecolor=grp_fill[g]) for g in unique_groups[:2])
        ax.legend(
            [pair_patches if len(pair_patches) > 1 else pair_patches[0], Patch(facecolor=zero_fill), Patch(facecolor=missing_fill)],
            ["Detected", "Zero", "Missing"],
            handler_map={tuple: HandlerTuple(ndivide=None, pad=0)},
            loc="upper center",
            bbox_to_anchor=(0.5, -0.26),
            ncols=3,
            frameon=False,
            fontsize=9.5,
        )
        _fix_cjk_fonts(fig)
        fig.tight_layout()
        # Match ProMS PASS compact bar centering
        bounds = ax.get_position()
        max_step_mm = min(10.2, 6.8 / 0.67)
        max_width = max_step_mm * (ax.get_xlim()[1] - ax.get_xlim()[0]) / (25.4 * fig.get_figwidth())
        new_w = min(bounds.width, max_width)
        ax.set_position([bounds.x0 + (bounds.width - new_w) / 2, bounds.y0, new_w, bounds.height])
        outs = _save_multi(fig, folder, stem, dpi=300)
    return {**outs, "csv": csv_path}


# ---------------------------------------------------------------------------
# 7. DE Summary Stacked Bar (1:1 ProMS PASS ``graph_joint.R`` ``de_bar``)
# ---------------------------------------------------------------------------

def draw_de_summary_bar(
    comp: ComparisonResult,
    folder: Path,
    *,
    stem: str = "06_差异蛋白上下调数量",
) -> dict[str, Path]:
    s = comp.summary
    up_conv = int(s["up_rows"])
    up_spec = int(s["case_specific_rows"])
    dn_conv = int(s["down_rows"])
    dn_spec = int(s["control_specific_rows"])
    has_spec = (up_spec > 0) or (dn_spec > 0)

    csv_rows = [
        ["Up", "Conventional DE", up_conv],
        ["Up", "Group-specific", up_spec],
        ["Down", "Conventional DE", dn_conv],
        ["Down", "Group-specific", dn_spec],
    ]
    csv_path = _write_csv(folder / f"{stem}_绘图数据.csv", ["direction", "source", "count"], csv_rows)

    up_tot = up_conv + up_spec
    dn_tot = dn_conv + dn_spec
    max_tot = max(up_tot, dn_tot, 1)
    ylim_top = max_tot * 1.16

    with rc_context(BASE_RC):
        fig, ax = plt.subplots(figsize=(5.6, 4.35), dpi=300)
        xs = np.array([0.0, 1.0])
        bar_w = 0.52

        ax.bar(xs, [up_conv, dn_conv], width=bar_w, color=[BAR_UP, BAR_DOWN], edgecolor="white", linewidth=0.65)
        if has_spec:
            ax.bar(xs, [up_spec, dn_spec], bottom=[up_conv, dn_conv], width=bar_w, color=[BAR_UP_SPEC, BAR_DOWN_SPEC], edgecolor="white", linewidth=0.65)

        # Segment interior bold counts when segment height >= 6.2% of ylim_top
        for x, conv, spec in ((0.0, up_conv, up_spec), (1.0, dn_conv, dn_spec)):
            if conv > 0 and has_spec and conv >= 0.062 * ylim_top:
                ax.text(x, conv / 2.0, f"{conv}", ha="center", va="center", fontsize=8.8, fontweight="bold", color="black")
            if spec > 0 and spec >= 0.062 * ylim_top:
                ax.text(x, conv + spec / 2.0, f"{spec}", ha="center", va="center", fontsize=8.8, fontweight="bold", color="black")
            tot = conv + spec
            ax.text(x, tot + ylim_top * 0.022, f"{tot}", ha="center", va="bottom", fontsize=10.5, color="black")

        ax.set_xticks(xs, ["Up", "Down"])
        ax.set_xlim(-0.62, 1.62)
        ax.set_ylim(0, ylim_top)
        ax.set_ylabel("Count", fontsize=10.5)
        _apply_prism_bar_axes(ax, line_width=1.44, rotate_x=45.0)
        for lbl in ax.get_xticklabels():
            lbl.set_fontsize(10.0)
        for lbl in ax.get_yticklabels():
            lbl.set_fontsize(9.5)

        fig.suptitle("Proteomics", fontsize=13.0, fontweight="bold", color="black", y=0.955)

        if has_spec:
            handles = [
                (Patch(facecolor=BAR_UP, edgecolor="none"), Patch(facecolor=BAR_DOWN, edgecolor="none")),
                (Patch(facecolor=BAR_UP_SPEC, edgecolor="none"), Patch(facecolor=BAR_DOWN_SPEC, edgecolor="none")),
            ]
            leg_labels = ["Conventional DE", "Group-specific"]
            ax.legend(
                handles, leg_labels,
                handler_map={tuple: HandlerTuple(ndivide=None, pad=0)},
                loc="center left",
                bbox_to_anchor=(1.12, 0.5),
                frameon=False,
                fontsize=9.8,
                handlelength=1.8,
                handleheight=0.9,
            )

        # Compact Prism column geometry centered left-of-legend (matching 01_三类证据的方向分布.png)
        ax.set_position([0.26, 0.16, 0.22, 0.71] if has_spec else [0.37, 0.16, 0.26, 0.71])
        outs = _save_multi(fig, folder, stem, dpi=300)
    return {**outs, "csv": csv_path}


# ---------------------------------------------------------------------------
# 8. Volcano Plot (1:1 ProMS PASS ``volcano.R`` + ``plot-starter.csv``)
# ---------------------------------------------------------------------------

def draw_volcano_plot(
    table: FilteredProteinTable,
    comp: ComparisonResult,
    cfg: AnalysisConfig,
    folder: Path,
    *,
    stem: str = "07_差异蛋白火山图",
) -> dict[str, Path]:
    sig_arr = comp.bh_q if cfg.significance_metric == "bh_fdr" else comp.p_value
    y_label = "-log10(BH-FDR)" if cfg.significance_metric == "bh_fdr" else "-log10(P-value)"

    valid_idx = np.flatnonzero(
        comp.keep_mask & np.isfinite(comp.fc) & (comp.fc > 0) & np.isfinite(sig_arr) & (sig_arr >= 0)
    )
    if not len(valid_idx):
        csv_path = _write_csv(folder / f"{stem}_绘图数据.csv", ["protein_accession", "gene", "fc", "log2_fc", "p_value", "bh_fdr", "group"], [])
        return {"csv": csv_path}

    pv = sig_arr[valid_idx]
    pos_p = pv[pv > 0]
    floor_p = max(float(np.min(pos_p)) / 10.0, 1e-300) if len(pos_p) else 1e-300
    disp_p = np.where(pv > 0, pv, floor_p)
    neg_log10 = -np.log10(disp_p)
    log2_fc = comp.log2_fc[valid_idx]

    plot_rows = []
    groups_arr = []
    for k, i in enumerate(valid_idx):
        grp = comp.classification[i]
        groups_arr.append(grp)
        plot_rows.append({
            "protein_accession": table.primary_accessions[i],
            "gene": table.primary_genes[i],
            "fc": round(float(comp.fc[i]), 6),
            "log2_fc": round(float(log2_fc[k]), 6),
            "p_value": float(comp.p_value[i]),
            "bh_fdr": float(comp.bh_q[i]) if np.isfinite(comp.bh_q[i]) else "",
            "neg_log10_sig": round(float(neg_log10[k]), 6),
            "group": grp,
        })

    csv_path = _write_csv(
        folder / f"{stem}_绘图数据.csv",
        ["protein_accession", "gene", "fc", "log2_fc", "p_value", "bh_fdr", "neg_log10_sig", "group"],
        plot_rows,
    )

    grp_np = np.array(groups_arr)
    up_m = grp_np == "Up"
    dn_m = grp_np == "Down"
    un_m = ~(up_m | dn_m)

    # Exact ProMS PASS volcano.R + plot-starter.csv style:
    # theme_bw full 4-sided black box, red / blue / gray, black dashed lines, right outside Group legend
    with rc_context(BASE_RC):
        fig, ax = plt.subplots(figsize=(5.8, 5.0), dpi=300)
        ax.scatter(log2_fc[un_m], neg_log10[un_m], s=14, color="#BEBEBE", alpha=0.70, edgecolors="none", label="Unchanged", zorder=2)
        ax.scatter(log2_fc[dn_m], neg_log10[dn_m], s=15, color="#0000FF", alpha=0.70, edgecolors="none", label="Down", zorder=3)
        ax.scatter(log2_fc[up_m], neg_log10[up_m], s=15, color="#FF0000", alpha=0.70, edgecolors="none", label="Up", zorder=3)

        ax.axvline(math.log2(cfg.up_fc), color="black", linestyle=(0, (5, 5)), linewidth=0.95, zorder=4)
        ax.axvline(math.log2(cfg.down_fc), color="black", linestyle=(0, (5, 5)), linewidth=0.95, zorder=4)
        ax.axhline(-math.log10(cfg.p_threshold), color="black", linestyle=(0, (5, 5)), linewidth=0.95, zorder=4)

        max_abs_x = max(2.0, float(np.max(np.abs(log2_fc))) * 1.15)
        max_y = max(2.0, float(np.max(neg_log10)) * 1.09)
        ax.set_xlim(-max_abs_x, max_abs_x)
        ax.set_ylim(-0.04 * max_y, max_y)

        # Label top N Up & Down genes ordered by |log2_fc| (exact volcano.R lines 81-83, default 5 each)
        top_n = max(0, min(int(cfg.volcano_label_top), 10))
        if top_n > 0:
            x_lim = ax.get_xlim()
            y_lim = ax.get_ylim()
            x_span = max(x_lim[1] - x_lim[0], 1.0)
            y_span = max(y_lim[1] - y_lim[0], 1.0)
            placed_boxes: list[tuple[float, float, float, float]] = []
            for mask_dir, sign in ((up_m, 1.0), (dn_m, -1.0)):
                cand = np.flatnonzero(mask_dir)
                if not len(cand):
                    continue
                order_idx = cand[np.argsort(-log2_fc[cand])] if sign > 0 else cand[np.argsort(log2_fc[cand])]
                top_local = order_idx[:top_n]
                for k in top_local:
                    px, py = float(log2_fc[k]), float(neg_log10[k])
                    gene_lbl = plot_rows[k]["gene"]
                    lbl_w = max(0.065, min(0.18, 0.0145 * len(gene_lbl) + 0.02)) * x_span
                    lbl_h = 0.046 * y_span
                    offsets = [
                        (0.0, 0.055), (sign * 0.045, 0.032), (-sign * 0.045, 0.032),
                        (0.0, -0.055), (sign * 0.045, -0.035), (-sign * 0.045, -0.035),
                        (sign * 0.095, 0.065), (-sign * 0.095, 0.065),
                        (sign * 0.095, -0.065), (-sign * 0.095, -0.065),
                        (0.0, 0.115), (0.0, -0.115),
                        (-sign * 0.08, 0.115), (sign * 0.08, 0.115),
                    ]
                    best_choice = None
                    best_pen = float("inf")
                    for dx_f, dy_f in offsets:
                        tx = px + dx_f * x_span
                        ty = py + dy_f * y_span
                        ha = "left" if dx_f > 0 else ("right" if dx_f < 0 else "center")
                        if ha == "left":
                            x0, x1 = tx, tx + lbl_w
                        elif ha == "right":
                            x0, x1 = tx - lbl_w, tx
                        else:
                            x0, x1 = tx - 0.5 * lbl_w, tx + 0.5 * lbl_w
                        y0, y1 = ty - 0.5 * lbl_h, ty + 0.5 * lbl_h
                        oob = 0.0
                        if x0 < x_lim[0] + 0.02 * x_span:
                            oob += 80.0 + (x_lim[0] + 0.02 * x_span - x0)
                        if x1 > x_lim[1] - 0.02 * x_span:
                            oob += 80.0 + (x1 - (x_lim[1] - 0.02 * x_span))
                        if y0 < y_lim[0] + 0.03 * y_span or y1 > y_lim[1] - 0.03 * y_span:
                            oob += 80.0
                        ov = 0.0
                        for bx0, bx1, by0, by1 in placed_boxes:
                            if x0 < bx1 and x1 > bx0 and y0 < by1 and y1 > by0:
                                ov += 120.0
                        pen = oob + ov + abs(dx_f) * 2.0 + abs(dy_f) * 1.5
                        if pen < best_pen:
                            best_pen = pen
                            best_choice = (tx, ty, ha, (x0, x1, y0, y1))
                            if pen < 1.0:
                                break
                    tx, ty, ha, box = best_choice
                    placed_boxes.append(box)
                    far = math.hypot((tx - px) / x_span, (ty - py) / y_span) > 0.075
                    ax.annotate(
                        gene_lbl,
                        xy=(px, py),
                        xytext=(tx, ty),
                        fontsize=8.5,
                        color="black",
                        ha=ha,
                        va="center",
                        arrowprops={"arrowstyle": "-", "color": "#7F7F7F", "lw": 0.55} if far else None,
                        zorder=5,
                    )

        ax.set_xlabel("log2(Fold Change)", fontsize=11.5, color="#111111")
        ax.set_ylabel(y_label, fontsize=11.5, color="#111111")
        ax.set_title("Volcano", fontsize=13.5, fontweight="bold", color="#111111", pad=10)
        for sp in ax.spines.values():
            sp.set_visible(True)
            sp.set_color("#222222")
            sp.set_linewidth(0.85)
        ax.grid(True, color="#EBEBEB", linewidth=0.55)
        ax.set_axisbelow(True)
        ax.tick_params(axis="both", direction="out", length=3.5, width=0.75, colors="#4D4D4D", labelsize=10.0)

        # Outside-right frameless Group legend (Up / Down / Unchanged, exact volcano.R order)
        leg_handles = [
            Line2D([0], [0], marker="o", color="none", markerfacecolor="#FF0000", markeredgecolor="none", markersize=5.2, alpha=0.78, label="Up"),
            Line2D([0], [0], marker="o", color="none", markerfacecolor="#0000FF", markeredgecolor="none", markersize=5.2, alpha=0.78, label="Down"),
            Line2D([0], [0], marker="o", color="none", markerfacecolor="#BEBEBE", markeredgecolor="none", markersize=5.2, alpha=0.78, label="Unchanged"),
        ]
        leg = ax.legend(
            handles=leg_handles,
            title="Group",
            title_fontsize=10.5,
            fontsize=9.8,
            frameon=False,
            loc="center left",
            bbox_to_anchor=(1.03, 0.5),
            handletextpad=0.4,
            labelspacing=0.65,
        )
        leg._legend_box.align = "left"
        fig.subplots_adjust(left=0.13, right=0.75, top=0.91, bottom=0.12)
        outs = _save_multi(fig, folder, stem, dpi=300)
    return {**outs, "csv": csv_path}


# ---------------------------------------------------------------------------
# 9. Differential-Only Segmented Heatmap (Exact V12 style, Up & Down only)
# ---------------------------------------------------------------------------

def draw_all_comparable_heatmap(
    table: FilteredProteinTable,
    comp: ComparisonResult,
    folder: Path,
    *,
    stem: str = "08_差异蛋白热图",
) -> dict[str, Any]:
    diff_idx = np.flatnonzero(comp.up_mask | comp.down_mask)
    if not len(diff_idx):
        csv_path = _write_csv(folder / f"{stem}_绘图数据.csv", ["protein_accession", "gene", "classification"], [])
        return {"csv": csv_path, "n_rows": 0}

    n_case = len(comp.case_samples)
    n_ctrl = len(comp.control_samples)
    col_order = list(range(n_case, n_case + n_ctrl)) + list(range(0, n_case))
    ordered_samples = [comp.sample_names[j] for j in col_order]

    def sort_key(i: int) -> tuple[int, float]:
        cls = comp.classification[i]
        lfc = float(comp.log2_fc[i]) if np.isfinite(comp.log2_fc[i]) else 0.0
        if cls == "Up":
            return (0, -lfc)
        return (1, lfc)

    sorted_idx = sorted(diff_idx.tolist(), key=sort_key)
    sub_raw = comp.raw_matrix[np.ix_(sorted_idx, col_order)]
    with np.errstate(divide="ignore", invalid="ignore"):
        log_m = np.where(np.isfinite(sub_raw) & (sub_raw > 0), np.log2(sub_raw), np.nan)
        row_mean = np.nanmean(log_m, axis=1, keepdims=True)
        row_sd = np.nanstd(log_m, axis=1, ddof=1, keepdims=True)
        z_mat = np.where(np.isfinite(log_m) & (row_sd > 0), (log_m - row_mean) / np.where(row_sd > 0, row_sd, 1.0), np.nan)

    csv_headers = ["protein_accession", "gene", "classification", "log2_fc", "p_value", *[f"z_{s}" for s in ordered_samples]]
    csv_rows = [
        [
            table.primary_accessions[i],
            table.primary_genes[i],
            comp.classification[i],
            "" if not np.isfinite(comp.log2_fc[i]) else round(float(comp.log2_fc[i]), 6),
            "" if not np.isfinite(comp.p_value[i]) else float(comp.p_value[i]),
            *["" if not np.isfinite(z_mat[r_pos, j]) else round(float(z_mat[r_pos, j]), 4) for j in range(len(ordered_samples))],
        ]
        for r_pos, i in enumerate(sorted_idx)
    ]
    csv_path = _write_csv(folder / f"{stem}_绘图数据.csv", csv_headers, csv_rows)

    n_rows, n_cols = z_mat.shape
    z_disp = np.clip(z_mat, -2.0, 2.0)
    cmap = LinearSegmentedColormap.from_list("v12_bwr", ["#2A5FA8", "#79A2D4", "#F7F8FA", "#DA8489", "#B43143"], N=256).with_extremes(bad="#A9B3BE")

    n_up = sum(1 for i in sorted_idx if comp.classification[i] == "Up")

    # Match Volcano plot aspect ratio (~1.12:1) so Volcano and Heatmap display strictly equal-sized side-by-side
    fig_w = max(6.8, min(9.2, 4.4 + 0.34 * n_cols))
    fig_h = round(fig_w / 1.12, 2)
    with rc_context(BASE_RC):
        fig = plt.figure(figsize=(fig_w, fig_h), dpi=300)
        ax = fig.add_axes([0.05, 0.21, 0.90, 0.70])
        im = ax.imshow(z_disp, cmap=cmap, vmin=-2.0, vmax=2.0, aspect="auto", interpolation="nearest")

        ax.axvline(n_ctrl - 0.5, color="white", linewidth=2.4, zorder=4)
        if 0 < n_up < n_rows:
            ax.axhline(n_up - 0.5, color="#FFFFFF", linewidth=1.6, alpha=0.95, zorder=4)

        ax.text((n_ctrl - 1) / 2.0, -n_rows * 0.025, comp.control_group, ha="center", va="bottom", fontsize=12.5, fontweight="bold", color="#1E3A54", clip_on=False)
        ax.text(n_ctrl + (n_case - 1) / 2.0, -n_rows * 0.025, comp.case_group, ha="center", va="bottom", fontsize=12.5, fontweight="bold", color="#1E3A54", clip_on=False)

        ax.set_xticks(np.arange(n_cols))
        rot = 30 if n_cols > 8 or any(len(s) > 10 for s in ordered_samples) else 0
        ax.set_xticklabels(
            ordered_samples,
            fontsize=max(7.8, min(10.5, 86.0 / max(n_cols, 6))),
            rotation=rot,
            ha="right" if rot else "center",
            color="#1E3A54",
        )
        ax.set_yticks([])
        ax.tick_params(axis="x", length=0, pad=6)
        for sp in ax.spines.values():
            sp.set_visible(False)

        leg_ax = fig.add_axes([0.38, 0.105, 0.24, 0.028])
        leg_ax.axis("off")
        leg_ax.legend(handles=[Patch(facecolor="#A9B3BE", edgecolor="none", label="缺失值")], loc="center", frameon=False, fontsize=9.5)

        cb_ax = fig.add_axes([0.23, 0.058, 0.54, 0.022])
        cb = fig.colorbar(im, cax=cb_ax, orientation="horizontal", ticks=[-2, -1, 0, 1, 2])
        cb.set_label("Z-score", fontsize=10.0, color="#1E3A54", labelpad=3)
        cb.ax.tick_params(labelsize=9.0, colors="#1E3A54", length=0)
        cb.outline.set_visible(False)

        outs = _save_multi(fig, folder, stem, dpi=300)
    return {**outs, "csv": csv_path, "n_rows": n_rows}


# ---------------------------------------------------------------------------
# 10. Top-N Differential Heatmap (1:1 ProMS PASS ``graph_matrix.R`` pheatmap)
#     Horizontal wide layout: samples on rows, genes on cols, pure-NumPy
#     complete-linkage top & left dendrograms, blue-white-red + bottom Up/Down bar
# ---------------------------------------------------------------------------

def _hclust_complete(mat: np.ndarray) -> tuple[list[int], list[tuple[float, float, float, float, float]]]:
    """Pure-NumPy complete-linkage hierarchical clustering returning leaf order & dendrogram segments.

    Returns (leaf_order, segments) where each segment is (x_left, x_right, y_left, y_right, y_merge)
    in leaf-index coordinates ``[0 .. n-1]``.
    """
    n = mat.shape[0]
    if n <= 1:
        return list(range(n)), []

    # Pairwise Euclidean distance handling NaN cleanly (scaled by valid dimensions like R stats::dist)
    dist = np.zeros((n, n), dtype=np.float64)
    for i in range(n):
        for j in range(i + 1, n):
            valid = np.isfinite(mat[i]) & np.isfinite(mat[j])
            k = int(valid.sum())
            if k > 0:
                diff = mat[i, valid] - mat[j, valid]
                d = math.sqrt(float(np.dot(diff, diff)) * (mat.shape[1] / k))
            else:
                d = 0.0
            dist[i, j] = dist[j, i] = d

    # Track clusters: cid -> {"leaves": [...], "height": float, "children": (left, right) | None}
    clusters: dict[int, dict[str, Any]] = {i: {"leaves": [i], "height": 0.0, "children": None} for i in range(n)}
    active = list(range(n))
    c_dist: dict[tuple[int, int], float] = {
        (min(i, j), max(i, j)): float(dist[i, j]) for i in range(n) for j in range(i + 1, n)
    }
    next_id = n

    while len(active) > 1:
        best_pair = None
        best_d = float("inf")
        for ai in range(len(active)):
            u = active[ai]
            for aj in range(ai + 1, len(active)):
                v = active[aj]
                d = c_dist[(min(u, v), max(u, v))]
                if d < best_d:
                    best_d = d
                    best_pair = (u, v)
        assert best_pair is not None
        u, v = best_pair
        new_id = next_id
        next_id += 1
        clusters[new_id] = {
            "leaves": clusters[u]["leaves"] + clusters[v]["leaves"],
            "height": best_d,
            "children": (u, v),
        }
        active.remove(u)
        active.remove(v)
        for w in active:
            du = c_dist[(min(u, w), max(u, w))]
            dv = c_dist[(min(v, w), max(v, w))]
            c_dist[(min(new_id, w), max(new_id, w))] = max(du, dv)
        active.append(new_id)

    root = active[0]
    order = clusters[root]["leaves"]
    leaf_pos = {leaf: float(pos) for pos, leaf in enumerate(order)}
    segments: list[tuple[float, float, float, float, float]] = []

    def walk(cid: int) -> tuple[float, float]:
        node = clusters[cid]
        if node["children"] is None:
            return leaf_pos[node["leaves"][0]], 0.0
        lc, rc = node["children"]
        xl, yl = walk(lc)
        xr, yr = walk(rc)
        ym = float(node["height"])
        segments.append((xl, xr, yl, yr, ym))
        return 0.5 * (xl + xr), ym

    walk(root)
    return order, segments


def draw_top_de_heatmap(
    table: FilteredProteinTable,
    comp: ComparisonResult,
    top_n: int,
    folder: Path,
    *,
    stem: str = "09_Top差异蛋白热图",
) -> dict[str, Any]:
    up_idx = np.flatnonzero(comp.up_mask)
    dn_idx = np.flatnonzero(comp.down_mask)
    # Match graph_matrix.R gm_select_de: top_n Up by -FC, top_n Down by +FC
    up_sorted = up_idx[np.argsort(-comp.fc[up_idx])][:top_n] if len(up_idx) else np.array([], dtype=int)
    dn_sorted = dn_idx[np.argsort(comp.fc[dn_idx])][:top_n] if len(dn_idx) else np.array([], dtype=int)
    chosen = np.concatenate([up_sorted, dn_sorted]).astype(int)
    if len(chosen) < 2:
        csv_path = _write_csv(folder / f"{stem}_绘图数据.csv", ["protein_accession", "gene", "direction", "log2_fc"], [])
        return {"csv": csv_path}

    n_case = len(comp.case_samples)
    n_ctrl = len(comp.control_samples)
    # Control then Case (matching graph_matrix.R line 191)
    sample_order_init = list(range(n_case, n_case + n_ctrl)) + list(range(0, n_case))
    sample_names = [comp.sample_names[j] for j in sample_order_init]

    # Raw centered values: (n_samples, n_genes) -> column Z-score per gene (matching R `scale(t(raw))`)
    sub_centered = comp.centered_matrix[np.ix_(chosen, sample_order_init)].T  # (n_samples, n_genes)
    sub_centered = np.where(sub_centered > 0, sub_centered, np.nan)
    with np.errstate(divide="ignore", invalid="ignore"):
        c_mean = np.nanmean(sub_centered, axis=0, keepdims=True)
        c_sd = np.nanstd(sub_centered, axis=0, ddof=1, keepdims=True)
        z_mat = np.where(np.isfinite(sub_centered) & (c_sd > 0), (sub_centered - c_mean) / np.where(c_sd > 0, c_sd, 1.0), np.nan)

    good = np.sum(np.isfinite(z_mat), axis=0) >= 2
    if not np.any(good):
        csv_path = _write_csv(folder / f"{stem}_绘图数据.csv", ["protein_accession", "gene", "direction", "log2_fc"], [])
        return {"csv": csv_path}

    chosen = chosen[good]
    z_mat = z_mat[:, good]
    gene_labels = [table.primary_genes[i] for i in chosen]
    gene_dirs = [comp.classification[i] for i in chosen]

    # Cluster rows (samples) and columns (genes) with complete linkage (matching pheatmap default)
    row_ord, row_segs = _hclust_complete(z_mat)
    col_ord, col_segs = _hclust_complete(z_mat.T)

    z_ord = z_mat[np.ix_(row_ord, col_ord)]
    ordered_samples = [sample_names[r] for r in row_ord]
    ordered_genes = [gene_labels[c] for c in col_ord]
    ordered_dirs = [gene_dirs[c] for c in col_ord]
    ordered_chosen = [chosen[c] for c in col_ord]

    csv_headers = ["protein_accession", "gene", "direction", "log2_fc", *[f"z_{s}" for s in ordered_samples]]
    csv_rows = [
        [
            table.primary_accessions[i],
            table.primary_genes[i],
            ordered_dirs[c],
            round(float(comp.log2_fc[i]), 6) if np.isfinite(comp.log2_fc[i]) else "",
            *["" if not np.isfinite(z_ord[r, c]) else round(float(z_ord[r, c]), 4) for r in range(len(ordered_samples))],
        ]
        for c, i in enumerate(ordered_chosen)
    ]
    csv_path = _write_csv(folder / f"{stem}_绘图数据.csv", csv_headers, csv_rows)

    n_s, n_g = z_ord.shape
    cmap = LinearSegmentedColormap.from_list("pheatmap_bwr", ["#0000FF", "#FFFFFF", "#FF0000"], N=100).with_extremes(bad="#D9D9D9")
    finite_z = z_ord[np.isfinite(z_ord)]
    vmin = float(np.min(finite_z)) if len(finite_z) else -2.0
    vmax = float(np.max(finite_z)) if len(finite_z) else 2.0
    if vmin == vmax:
        vmin, vmax = -1.0, 1.0

    # Wide horizontal pheatmap canvas (exact proportions of 08_六份样本的变化模式.png)
    fig_w = max(11.5, min(22.0, 3.2 + 0.34 * n_g))
    fig_h = max(4.6, min(7.6, 2.5 + 0.32 * n_s))

    with rc_context(BASE_RC):
        fig = plt.figure(figsize=(fig_w, fig_h), dpi=300, facecolor="white")

        # Exact panel coordinates: left row dendro | heatmap | right sample names + colorbar
        # top col dendro | heatmap | bottom gene names | bottom Up/Down ribbon
        hm_left = 0.055
        hm_width = 0.855
        hm_bottom = 0.30
        hm_height = 0.44
        dendro_top_h = 0.145
        dendro_left_w = 0.042

        ax_top = fig.add_axes([hm_left, hm_bottom + hm_height + 0.008, hm_width, dendro_top_h])
        ax_left = fig.add_axes([hm_left - dendro_left_w - 0.004, hm_bottom, dendro_left_w, hm_height])
        ax_hm = fig.add_axes([hm_left, hm_bottom, hm_width, hm_height])
        ax_rib = fig.add_axes([hm_left, 0.075, hm_width, 0.032])
        ax_cb = fig.add_axes([hm_left + hm_width + 0.058, hm_bottom, 0.011, hm_height])

        # 1. Column dendrogram (top)
        max_ch = max((s[4] for s in col_segs), default=1.0) or 1.0
        for xl, xr, yl, yr, ym in col_segs:
            ax_top.plot([xl, xl, xr, xr], [yl, ym, ym, yr], color="#222222", linewidth=0.75)
        ax_top.set_xlim(-0.5, n_g - 0.5)
        ax_top.set_ylim(0.0, max_ch * 1.06)
        ax_top.axis("off")

        # 2. Row dendrogram (left, flipped horizontally so leaves touch heatmap left edge)
        max_rh = max((s[4] for s in row_segs), default=1.0) or 1.0
        for xl, xr, yl, yr, ym in row_segs:
            ax_left.plot([yl, ym, ym, yr], [xl, xl, xr, xr], color="#222222", linewidth=0.75)
        ax_left.set_xlim(max_rh * 1.08, 0.0)
        ax_left.set_ylim(n_s - 0.5, -0.5)
        ax_left.axis("off")

        # 3. Main heatmap matrix
        im = ax_hm.imshow(z_ord, cmap=cmap, vmin=vmin, vmax=vmax, aspect="auto", interpolation="nearest")
        ax_hm.set_xticks(np.arange(n_g))
        gene_fs = max(6.8, min(9.5, 360.0 / max(n_g, 20)))
        ax_hm.set_xticklabels(ordered_genes, rotation=90, ha="center", va="top", fontsize=gene_fs, color="#111111")
        ax_hm.set_yticks(np.arange(n_s))
        ax_hm.set_yticklabels(ordered_samples, fontsize=max(8.0, min(10.5, 95.0 / max(n_s, 6))), color="#111111")
        ax_hm.yaxis.tick_right()
        ax_hm.tick_params(axis="both", length=0, pad=5)
        for sp in ax_hm.spines.values():
            sp.set_visible(False)

        # 4. Bottom Up / Down regulation ribbon (exact graph_matrix.R colors: #D65F5F Up / #4878D1 Down)
        rib_colors = [to_rgb("#D65F5F") if d == "Up" else to_rgb("#4878D1") for d in ordered_dirs]
        ax_rib.imshow(np.array(rib_colors)[None, :, :], aspect="auto", interpolation="nearest")
        ax_rib.set_xlim(-0.5, n_g - 0.5)
        ax_rib.set_yticks([])
        ax_rib.set_xticks([])
        for sp in ax_rib.spines.values():
            sp.set_visible(False)

        # Label each contiguous Up / Down run centered underneath the ribbon
        run_start = 0
        while run_start < n_g:
            val = ordered_dirs[run_start]
            run_end = run_start
            while run_end + 1 < n_g and ordered_dirs[run_end + 1] == val:
                run_end += 1
            if (run_end - run_start + 1) >= max(1, int(n_g * 0.05)):
                mid_x = 0.5 * (run_start + run_end)
                ax_rib.text(mid_x, 1.35, val, ha="center", va="top", fontsize=9.0, fontweight="bold", color="#1F2937", clip_on=False)
            run_start = run_end + 1

        # 5. Frameless pheatmap colorbar on right
        cb = fig.colorbar(im, cax=ax_cb)
        cb.outline.set_visible(False)
        cb.ax.tick_params(length=0, labelsize=8.5, colors="#222222", pad=4)

        fig.suptitle(f"Proteome — Differential sample heatmap ({comp.label})", fontsize=11.5, fontweight="bold", color="#111111", y=0.965)
        outs = _save_multi(fig, folder, stem, dpi=300)
    return {**outs, "csv": csv_path}


# ---------------------------------------------------------------------------
# 11. GO / KEGG Enrichment Bubble Plots (1:1 ProMS PASS ``graph_enrichment.R``)
# ---------------------------------------------------------------------------

def _truncate_term(text: str, max_len: int = 50) -> str:
    s = str(text or "").strip()
    return s if len(s) <= max_len else s[: max_len - 1].rstrip() + "…"


def draw_enrichment_bubble(
    selected_rows: list[dict[str, Any]],
    all_rows: list[dict[str, Any]],
    kind: str,  # "go" | "kegg"
    title: str,
    folder: Path,
    stem: str,
) -> dict[str, Path]:
    headers = ["category", "term_id", "term_name", "count", "p_value", "p_adjust", "fold_enrichment", "genes"]
    csv_sel = _write_csv(folder / f"{stem}_绘图数据.csv", headers, selected_rows)
    csv_all = _write_csv(folder / f"{stem}_筛选前条目.csv", headers, all_rows)
    if not selected_rows:
        return {"csv": csv_sel, "all_csv": csv_all}

    def _row_padj(row: dict[str, Any]) -> float:
        for k in ("p_adjust", "benjamini", "fdr", "p_value"):
            v = row.get(k)
            if v not in (None, ""):
                try:
                    fv = float(v)
                    if math.isfinite(fv) and fv >= 0:
                        return max(fv, 1e-300)
                except (TypeError, ValueError):
                    pass
        return 1.0

    # ProMS PASS ggplot2::theme_bw style with compact dot panel & generous large left labels
    cmap = LinearSegmentedColormap.from_list("ggplot_blue_red", ["#0000FF", "#800080", "#FF0000"], N=256)
    counts = np.array([max(1, int(r["count"])) for r in selected_rows], dtype=float)
    fdrs = np.array([_row_padj(r) for r in selected_rows], dtype=float)
    neg_log = -np.log10(fdrs)
    min_c, max_c = float(np.min(counts)), float(np.max(counts))
    min_p, max_p = float(np.min(neg_log)), float(np.max(neg_log))
    if max_p <= min_p:
        norm_p = Normalize(vmin=max(0.0, min_p - 0.5), vmax=min_p + 0.5)
    else:
        norm_p = Normalize(vmin=min_p, vmax=max_p)

    def map_size(c: float) -> float:
        if max_c <= min_c:
            return 140.0
        t = (c - min_c) / (max_c - min_c)
        return 62.0 + 230.0 * t

    if kind == "go":
        cats = [cat for cat in ("BP", "CC", "MF") if any(r["category"] == cat for r in selected_rows)]
        grouped = {
            cat: sorted([r for r in selected_rows if r["category"] == cat], key=lambda x: (float(x["fold_enrichment"]), int(x["count"])))
            for cat in cats
        }
    else:
        cats = ["KEGG"]
        grouped = {"KEGG": sorted(selected_rows, key=lambda x: (float(x["fold_enrichment"]), int(x["count"])))}

    total_terms = sum(len(v) for v in grouped.values())
    max_label_len = max(len(_truncate_term(r["term_name"])) for r in selected_rows)
    # Tight canvas with zero wasted left whitespace so left term labels render large & crisp inside cards
    fig_w = max(7.6, min(9.4, 4.2 + 0.095 * max_label_len))
    left_margin = min(0.58, max(0.45, 0.24 + 0.0068 * max_label_len))
    right_plot = 0.775 if kind == "go" else 0.805
    fig_h = max(4.6, min(8.8, 1.30 + 0.245 * total_terms + 0.16 * len(cats)))

    all_fe = [float(r["fold_enrichment"]) for r in selected_rows]
    fe_min, fe_max = min(all_fe), max(all_fe)
    fe_span = max(fe_max - fe_min, 0.5)
    x_lo = max(0.0, fe_min - 0.07 * fe_span) if fe_min >= 0 else fe_min - 0.07 * fe_span
    x_hi = fe_max + 0.08 * fe_span

    with rc_context(BASE_RC):
        fig = plt.figure(figsize=(fig_w, fig_h), dpi=300, facecolor="white")
        ratios = [max(len(grouped[c]), 1) for c in cats]
        gs = fig.add_gridspec(
            len(cats), 1,
            height_ratios=ratios,
            hspace=0.04,
            left=left_margin,
            right=right_plot,
            top=0.92,
            bottom=0.10,
        )
        axes: list[plt.Axes] = []
        last_sc = None

        for idx, cat in enumerate(cats):
            ax = fig.add_subplot(gs[idx, 0], sharex=axes[0] if axes else None)
            axes.append(ax)
            sub = grouped[cat]
            ys = np.arange(len(sub))
            xs = [float(r["fold_enrichment"]) for r in sub]
            sz = [map_size(float(r["count"])) for r in sub]
            cl = [-math.log10(_row_padj(r)) for r in sub]

            last_sc = ax.scatter(xs, ys, s=sz, c=cl, cmap=cmap, norm=norm_p, edgecolors="none", zorder=3)
            ax.set_yticks(ys)
            ax.set_yticklabels([_truncate_term(r["term_name"]) for r in sub], fontsize=12.0, color="#1A1A1A")
            ax.set_ylim(-0.55, len(sub) - 0.45)
            ax.set_xlim(x_lo, x_hi)
            ax.grid(True, color="#EBEBEB", linewidth=0.55)
            ax.set_axisbelow(True)
            for sp in ax.spines.values():
                sp.set_visible(True)
                sp.set_color("#333333")
                sp.set_linewidth(0.85)
            ax.tick_params(axis="y", direction="out", length=3.5, width=0.8, colors="#222222", pad=4)
            ax.tick_params(axis="x", direction="out", length=3.5 if idx == len(cats) - 1 else 0.0, width=0.8, colors="#222222", labelsize=11.0)
            if idx < len(cats) - 1:
                plt.setp(ax.get_xticklabels(), visible=False)

            if kind == "go":
                strip_w = 0.085
                ax.add_patch(Rectangle(
                    (1.0, 0.0), strip_w, 1.0,
                    transform=ax.transAxes,
                    facecolor="#D9D9D9",
                    edgecolor="#333333",
                    linewidth=0.85,
                    clip_on=False,
                ))
                ax.text(
                    1.0 + strip_w / 2.0, 0.5, cat,
                    transform=ax.transAxes,
                    ha="center", va="center",
                    rotation=-90,
                    fontsize=11.5,
                    fontweight="bold",
                    color="#111111",
                    clip_on=False,
                )

        axes[-1].set_xlabel("Fold Enrichment", fontsize=12.5, fontweight="bold", color="#111111", labelpad=6)
        short_title = "GO Enrichment" if kind == "go" else "KEGG Enrichment"
        fig.text((left_margin + right_plot) / 2.0, 0.96, title or short_title, ha="center", va="center", fontsize=14.5, fontweight="bold", color="#111111")

        # Right-side legends: pure black Count circles (top) + frameless -log10(P_adjust) colorbar (bottom)
        leg_x = right_plot + (0.046 if kind == "go" else 0.025)
        size_ax = fig.add_axes([leg_x, 0.58, 0.17, 0.30])
        size_ax.axis("off")
        sample_c = sorted({int(round(v)) for v in np.linspace(min_c, max_c, 4)})
        handles = [
            Line2D([0], [0], marker="o", color="none", markerfacecolor="black", markeredgecolor="none",
                   markersize=math.sqrt(map_size(float(v)) / math.pi) * 1.55, label=str(v))
            for v in sample_c
        ]
        leg = size_ax.legend(
            handles=handles, title="Count", frameon=False, loc="upper left",
            fontsize=10.5, title_fontsize=11.8, labelspacing=0.85, handletextpad=0.60,
        )
        leg._legend_box.align = "left"

        cb_ax = fig.add_axes([leg_x + 0.014, 0.14, 0.028, 0.26])
        if last_sc is not None:
            cb = fig.colorbar(last_sc, cax=cb_ax)
            cb.outline.set_visible(False)
            cb.ax.set_title("-log10(P_adjust)", fontsize=10.8, color="#111111", loc="left", pad=8)
            cb.ax.tick_params(labelsize=10.0, colors="#222222", length=3, width=0.85, direction="in", color="white")

        outs = _save_multi(fig, folder, stem, dpi=300)
    return {**outs, "csv": csv_sel, "all_csv": csv_all}


# ---------------------------------------------------------------------------
# 12. STRING PPI Network (Harmonized with ProMS PASS Up/Down palette + anti-overlap)
# ---------------------------------------------------------------------------

def _connected_components(n: int, edges_idx: list[tuple[int, int, float]]) -> list[list[int]]:
    """Split graph vertices into connected components, sorted descending by size."""
    adj: list[list[int]] = [[] for _ in range(n)]
    for u, v, _ in edges_idx:
        adj[u].append(v)
        adj[v].append(u)
    visited = [False] * n
    comps: list[list[int]] = []
    for i in range(n):
        if visited[i]:
            continue
        stack = [i]
        visited[i] = True
        comp: list[int] = []
        while stack:
            cur = stack.pop()
            comp.append(cur)
            for nb in adj[cur]:
                if not visited[nb]:
                    visited[nb] = True
                    stack.append(nb)
        comps.append(comp)
    comps.sort(key=len, reverse=True)
    return comps


def _layout_single_component(
    n: int,
    edges_idx: list[tuple[int, int, float]],
    iterations: int = 120,
    seed: int = 42,
) -> np.ndarray:
    """Vectorized ForceAtlas2/LinLog-style layout for one connected component (5 to 2,000 nodes)."""
    if n <= 1:
        return np.zeros((n, 2), dtype=np.float64)
    if n == 2:
        return np.array([[-0.5, 0.0], [0.5, 0.0]], dtype=np.float64)
    if n <= 5 and len(edges_idx) <= n:
        ang = np.linspace(0.0, 2.0 * math.pi, n, endpoint=False)
        return np.column_stack([np.cos(ang), np.sin(ang)])

    rng = np.random.default_rng(seed)
    deg = np.zeros(n, dtype=np.float64)
    if edges_idx:
        u_arr = np.array([e[0] for e in edges_idx], dtype=np.int64)
        v_arr = np.array([e[1] for e in edges_idx], dtype=np.int64)
        w_arr = np.array([e[2] for e in edges_idx], dtype=np.float64)
        np.add.at(deg, u_arr, 1.0)
        np.add.at(deg, v_arr, 1.0)
    else:
        u_arr = np.empty(0, dtype=np.int64)
        v_arr = np.empty(0, dtype=np.int64)
        w_arr = np.empty(0, dtype=np.float64)

    # Golden-angle spiral initialization (higher-degree hubs near interior, leaves outward)
    order = np.argsort(-deg)
    radii = np.sqrt(np.linspace(0.04, 1.0, n))
    angles = np.arange(n) * 2.399963229728653
    pos = np.zeros((n, 2), dtype=np.float64)
    pos[order, 0] = radii * np.cos(angles)
    pos[order, 1] = radii * np.sin(angles)
    pos += rng.normal(0.0, 0.025, size=(n, 2))

    area = 4.0
    dense_mode = n > 200
    k = math.sqrt(area / max(n, 1)) * (1.25 if n <= 120 else 1.65)
    k2 = k * k
    # Degree-weighted mass prevents high-degree hub cores from collapsing into a dense pinhead
    mass = (1.0 + 0.55 * np.power(np.maximum(deg, 1.0), 0.55)) if dense_mode else np.ones(n, dtype=np.float64)
    if len(u_arr):
        deg_damp = 1.0 / np.power(0.5 * (deg[u_arr] + deg[v_arr]) + 1.0, 0.58 if dense_mode else 0.15)
        edge_w = (0.45 + 0.65 * w_arr) * deg_damp
    else:
        edge_w = np.empty(0, dtype=np.float64)

    iters = iterations if n <= 120 else (85 if n <= 500 else 58)
    t = 0.48
    dt = t / (iters + 1)
    chunk = 160 if n > 250 else n

    for _ in range(iters):
        disp = np.zeros((n, 2), dtype=np.float64)
        for start in range(0, n, chunk):
            end = min(n, start + chunk)
            diff = pos[start:end, None, :] - pos[None, :, :]
            dist2 = np.maximum(np.sum(diff * diff, axis=2), 1e-4)
            inv_d2 = (k2 * mass[start:end, None] * mass[None, :]) / dist2
            inv_d2[np.arange(end - start), np.arange(start, end)] = 0.0
            disp[start:end] = np.einsum("ij,ijk->ik", inv_d2, diff)

        if len(u_arr):
            d_edge = pos[u_arr] - pos[v_arr]
            l_edge = np.maximum(np.linalg.norm(d_edge, axis=1), 0.02)
            if dense_mode:
                # LinLog attraction preserves biological modules cleanly without core collapse
                fa = (np.log1p(l_edge / k) / l_edge) * edge_w * 3.8
            else:
                fa = (l_edge / k) * edge_w
            vec = d_edge * fa[:, None]
            np.add.at(disp, u_arr, -vec)
            np.add.at(disp, v_arr, vec)

        disp -= (0.14 if not dense_mode else 0.22) * pos

        step_len = np.linalg.norm(disp, axis=1)
        scale = np.minimum(step_len, t) / np.maximum(step_len, 1e-9)
        pos += disp * scale[:, None]
        t -= dt

    pos -= np.median(pos, axis=0) if dense_mode else pos.mean(axis=0)
    rad = np.linalg.norm(pos, axis=1)
    if dense_mode:
        # Robust radial normalization + gentle core decompression so modules & hubs breathe cleanly
        r_ref = float(np.percentile(rad, 97.5)) or 1.0
        r_norm = rad / r_ref
        # Soft-compress extreme 1-degree outliers beyond r_ref so the main network fills ~88% of canvas
        r_soft = np.where(r_norm <= 1.0, np.power(np.maximum(r_norm, 1e-9), 0.72), 1.0 + 0.10 * np.tanh(r_norm - 1.0))
        r_soft = r_soft / max(float(np.max(r_soft)), 1e-9)
        pos = pos * (r_soft / np.maximum(rad, 1e-9))[:, None]
    else:
        mx = float(np.max(np.abs(pos))) or 1.0
        pos = pos / mx

    if n <= 160:
        min_sep = max(0.14, min(0.26, 1.65 / math.sqrt(max(n, 4))))
        for _ in range(45):
            diff = pos[:, None, :] - pos[None, :, :]
            dist = np.linalg.norm(diff, axis=2)
            np.fill_diagonal(dist, min_sep + 1.0)
            close = dist < min_sep
            if not np.any(close):
                break
            safe_d = np.where(dist > 1e-6, dist, 1.0)
            push_mag = np.where(close, 0.28 * (min_sep - dist) / safe_d, 0.0)
            pos += np.einsum("ij,ijk->ik", push_mag, diff)
        pos -= pos.mean(axis=0)
        mx = float(np.max(np.abs(pos))) or 1.0
        pos = pos / mx

    return pos


def _fruchterman_reingold(n: int, edges_idx: list[tuple[int, int, float]], iterations: int = 120) -> np.ndarray:
    """Component-aware layout: main connected component fills the core; small islands orbit cleanly."""
    if n <= 1:
        return np.zeros((n, 2), dtype=np.float64)

    comps = _connected_components(n, edges_idx)
    if len(comps) == 1 or n <= 140:
        # For compact networks (<=140 nodes) or single-component networks, direct layout works great;
        # still decompose if tiny islands would otherwise blow up the aspect scale on large graphs.
        if len(comps) == 1:
            return _layout_single_component(n, edges_idx, iterations=iterations)

    pos = np.zeros((n, 2), dtype=np.float64)
    # Build local edge lists per component
    node_to_comp = {}
    node_to_local = {}
    for cid, comp in enumerate(comps):
        for local_i, global_i in enumerate(comp):
            node_to_comp[global_i] = cid
            node_to_local[global_i] = local_i
    comp_edges: list[list[tuple[int, int, float]]] = [[] for _ in comps]
    for u, v, w in edges_idx:
        cu = node_to_comp[u]
        if cu == node_to_comp[v]:
            comp_edges[cu].append((node_to_local[u], node_to_local[v], w))

    # Lay out main component inside central disc (radius 0.88 if satellites exist, else 1.0)
    has_satellites = len(comps) > 1
    main_scale = 0.86 if has_satellites else 1.0
    main_comp = comps[0]
    main_pos = _layout_single_component(len(main_comp), comp_edges[0], iterations=iterations, seed=42)
    main_rad = float(np.max(np.linalg.norm(main_pos, axis=1))) or 1.0
    main_pos = (main_pos / main_rad) * main_scale
    for local_i, global_i in enumerate(main_comp):
        pos[global_i] = main_pos[local_i]

    # Pack all satellite disconnected components neatly along an outer halo arc (skip lower-right legend zone)
    satellites = comps[1:]
    if satellites:
        # Arc from -0.05 rad counter-clockwise to 2*pi - 0.58 rad (leaves bottom-right corner clear for legend)
        theta_start = 0.12
        theta_end = 2.0 * math.pi - 0.62
        n_sat = len(satellites)
        thetas = np.linspace(theta_start, theta_end, n_sat, endpoint=(n_sat > 1))
        for s_idx, (comp, theta) in enumerate(zip(satellites, thetas), start=1):
            c_sz = len(comp)
            sub_pos = _layout_single_component(c_sz, comp_edges[s_idx], iterations=60, seed=42 + s_idx)
            sub_rad = float(np.max(np.linalg.norm(sub_pos, axis=1))) or 1.0
            local_r = min(0.11, 0.024 + 0.016 * math.sqrt(c_sz))
            sub_pos = (sub_pos / sub_rad) * local_r
            ring_r = 0.99 + (0.04 if (s_idx % 2 == 0 and n_sat > 14) else 0.0)
            cx = ring_r * math.cos(float(theta))
            cy = ring_r * math.sin(float(theta))
            for local_i, global_i in enumerate(comp):
                pos[global_i] = sub_pos[local_i] + np.array([cx, cy])

    return pos


def draw_ppi_network(
    ppi: dict[str, Any],
    folder: Path,
    *,
    stem: str = "14_蛋白互作网络_PPI",
    max_display_nodes: int = 0,  # 0 = render COMPLETE network (all nodes & all edges)
    direction_mode: str = "both",  # "up" | "down" | "both"
) -> dict[str, Any]:
    nodes = ppi.get("nodes") or []
    edges = ppi.get("edges") or []
    nodes_csv = _write_csv(
        folder / f"{stem}_Hub节点表.csv",
        ["gene", "string_id", "degree", "direction", "log2_fc", "fc", "p_value", "accession", "description"],
        nodes,
    )
    edges_csv = _write_csv(
        folder / f"{stem}_互作边表.csv",
        ["source", "target", "combined_score", "experimental_score", "database_score", "textmining_score", "string_id_a", "string_id_b"],
        edges,
    )
    if ppi.get("status") != "complete" or not nodes or not edges:
        return {"nodes_csv": nodes_csv, "edges_csv": edges_csv}

    disp_nodes = nodes if (not max_display_nodes or max_display_nodes <= 0) else nodes[:max_display_nodes]
    name_to_idx = {n["gene"]: idx for idx, n in enumerate(disp_nodes)}
    disp_edges = [
        (name_to_idx[e["source"]], name_to_idx[e["target"]], float(e["combined_score"]))
        for e in edges
        if e["source"] in name_to_idx and e["target"] in name_to_idx
    ]
    if not disp_edges:
        return {"nodes_csv": nodes_csv, "edges_csv": edges_csv}

    n_nodes = len(disp_nodes)
    n_edges = len(disp_edges)
    pos = _fruchterman_reingold(n_nodes, disp_edges, iterations=120)
    degs = np.array([n["degree"] for n in disp_nodes], dtype=np.float64)
    max_d = float(np.max(degs)) if len(degs) else 1.0
    deg_norm = degs / max(max_d, 1.0)

    if n_nodes <= 60:
        sizes = 90.0 + 380.0 * deg_norm
        edge_lw_lo, edge_lw_hi = 0.55, 2.2
        edge_a_lo, edge_a_hi = 0.35, 0.78
        node_edge_lw = 1.0
    elif n_nodes <= 250:
        sizes = 28.0 + 240.0 * (deg_norm ** 1.15)
        edge_lw_lo, edge_lw_hi = 0.35, 1.35
        edge_a_lo, edge_a_hi = 0.16, 0.45
        node_edge_lw = 0.65
    elif n_edges <= 5000:
        sizes = 10.0 + 190.0 * (deg_norm ** 1.30)
        edge_lw_lo, edge_lw_hi = 0.20, 0.62
        edge_a_lo, edge_a_hi = 0.06, 0.22
        node_edge_lw = 0.32
    else:
        sizes = 7.0 + 175.0 * (deg_norm ** 1.35)
        edge_lw_lo, edge_lw_hi = 0.14, 0.44
        edge_a_lo, edge_a_hi = 0.032, 0.14
        node_edge_lw = 0.25

    if direction_mode == "up":
        colors = ["#D65F5F" for _ in disp_nodes]
    elif direction_mode == "down":
        colors = ["#4878D1" for _ in disp_nodes]
    else:
        colors = [
            "#D65F5F" if n["direction"] == "Up" else ("#4878D1" if n["direction"] == "Down" else "#7F7F7F")
            for n in disp_nodes
        ]

    fig_size = (8.4, 7.2) if n_nodes > 200 else (7.4, 6.2)
    with rc_context(BASE_RC):
        fig, ax = plt.subplots(figsize=fig_size, dpi=300)
        # Sort edges by confidence ascending so high-confidence links render cleanly on top
        edge_order = np.argsort([e[2] for e in disp_edges])
        segs = np.array([[pos[disp_edges[i][0]], pos[disp_edges[i][1]]] for i in edge_order], dtype=np.float64)
        ws = np.array([max(0.0, (disp_edges[i][2] - 0.4) / 0.6) for i in edge_order], dtype=np.float64)
        lws = edge_lw_lo + (edge_lw_hi - edge_lw_lo) * ws
        alphas = edge_a_lo + (edge_a_hi - edge_a_lo) * ws
        edge_rgba = np.column_stack([
            np.full(len(ws), 148.0 / 255.0),
            np.full(len(ws), 163.0 / 255.0),
            np.full(len(ws), 184.0 / 255.0),
            alphas,
        ])
        lc = LineCollection(segs, colors=edge_rgba, linewidths=lws, zorder=1)
        ax.add_collection(lc)

        # Draw lower-degree nodes first so high-degree Hubs sit crisp on top
        z_ord = np.argsort(degs)
        ax.scatter(
            pos[z_ord, 0], pos[z_ord, 1],
            s=sizes[z_ord],
            c=[colors[i] for i in z_ord],
            edgecolors="white",
            linewidths=node_edge_lw,
            alpha=0.90 if n_nodes > 250 else 0.93,
            zorder=3,
        )
        # Highlight Top-20 hubs with crisp white halo on large graphs so they pop clearly
        if n_nodes > 250:
            top_k = np.arange(min(20, n_nodes))
            ax.scatter(
                pos[top_k, 0], pos[top_k, 1],
                s=sizes[top_k] * 1.08,
                c=[colors[i] for i in top_k],
                edgecolors="white",
                linewidths=0.95,
                alpha=0.98,
                zorder=4,
            )

        # Label Top Hubs with STRICT non-overlapping 2D bounding-box placement (zero garbled text!)
        label_target = n_nodes if n_nodes <= 30 else 22
        if n_nodes > 250:
            # First include Top 8 global hubs, then pick highest-degree spatially distinct module hubs
            # so every major biological cluster across the full network receives clean representative labels.
            ordered_candidates: list[int] = list(range(min(8, n_nodes)))
            chosen_set = set(ordered_candidates)
            pool_cap = min(n_nodes, 260)
            for min_d in (0.30, 0.18, 0.0):
                for j in range(pool_cap):
                    if j in chosen_set:
                        continue
                    if min_d > 0.0 and any(
                        math.hypot(float(pos[j, 0] - pos[c, 0]), float(pos[j, 1] - pos[c, 1])) < min_d
                        for c in ordered_candidates
                    ):
                        continue
                    ordered_candidates.append(j)
                    chosen_set.add(j)
                    if len(ordered_candidates) >= label_target * 2:
                        break
                if len(ordered_candidates) >= label_target * 2:
                    break
        else:
            ordered_candidates = list(range(min(n_nodes, label_target * 2)))

        placed_boxes: list[tuple[float, float, float, float]] = []
        node_radii = 0.022 + 0.038 * deg_norm
        # 3 concentric rings of candidate offsets (36 slots)
        cand_offsets: list[tuple[float, float]] = []
        for ring_r in (1.0, 1.65, 2.35):
            for k_ang in range(12):
                ang = (math.pi / 2.0) + k_ang * (2.0 * math.pi / 12.0)
                cand_offsets.append((ring_r * math.cos(ang), ring_r * math.sin(ang)))

        placed_count = 0
        for idx in ordered_candidates:
            if placed_count >= label_target:
                break
            node = disp_nodes[idx]
            gene = str(node["gene"])
            nx, ny = float(pos[idx, 0]), float(pos[idx, 1])
            is_top = placed_count < 10
            lbl_w = max(0.145, 0.032 * len(gene) + 0.052)
            lbl_h = 0.084 if is_top else 0.076
            r_self = float(node_radii[idx]) + 0.036

            best = None
            best_pen = float("inf")
            for ox_f, oy_f in cand_offsets:
                tx = nx + ox_f * (r_self + 0.052)
                ty = ny + oy_f * (r_self + 0.036)
                x0, x1 = tx - 0.5 * lbl_w, tx + 0.5 * lbl_w
                y0, y1 = ty - 0.5 * lbl_h, ty + 0.5 * lbl_h
                # Hard canvas & bottom-right legend exclusion
                if x0 < -1.16 or x1 > 1.16 or y0 < -1.10 or y1 > 1.12:
                    continue
                if x1 > 0.42 and y0 < -0.86:
                    continue
                # STRICT zero-overlap check against every already-placed label box
                if any(x0 < bx1 and x1 > bx0 and y0 < by1 and y1 > by0 for bx0, bx1, by0, by1 in placed_boxes):
                    continue
                # Soft penalty for covering other top hub circles
                pen = 0.0
                for j in range(min(n_nodes, 30)):
                    if j == idx:
                        continue
                    jx, jy = float(pos[j, 0]), float(pos[j, 1])
                    rj = float(node_radii[j]) + 0.012
                    if (x0 - rj) < jx < (x1 + rj) and (y0 - rj) < jy < (y1 + rj):
                        pen += 22.0
                dist_cost = math.hypot(tx - nx, ty - ny) * 2.4
                total = pen + dist_cost
                if total < best_pen:
                    best_pen = total
                    best = (tx, ty, (x0, x1, y0, y1))
                    if pen == 0.0 and dist_cost < 0.35:
                        break
            if best is None:
                continue  # Never print overlapping text; move to next highest-degree hub
            tx, ty, box = best
            placed_boxes.append(box)
            placed_count += 1
            far = math.hypot(tx - nx, ty - ny) > (r_self + 0.065)
            ax.annotate(
                gene,
                xy=(nx, ny),
                xytext=(tx, ty),
                ha="center",
                va="center",
                fontsize=8.2 if is_top else 7.2,
                fontweight="bold" if is_top else "normal",
                color="#111111",
                bbox={"facecolor": "white", "edgecolor": "#E2E8F0", "linewidth": 0.4, "alpha": 0.88, "pad": 0.9},
                arrowprops={"arrowstyle": "-", "color": "#475569", "lw": 0.65, "shrinkA": 2, "shrinkB": 2} if far else None,
                zorder=6,
            )

        ax.set_xlim(-1.20, 1.20)
        ax.set_ylim(-1.16, 1.18)
        ax.axis("off")
        prefix = "上调蛋白" if direction_mode == "up" else ("下调蛋白" if direction_mode == "down" else "STRING 蛋白")
        ax.set_title(
            f"{prefix}完整互作网络（{n_nodes:,} 节点 · {n_edges:,} 条互作边 · 置信度 ≥ {ppi.get('score_threshold', 0.4):.2f}）",
            fontsize=11.0, fontweight="bold", color="#111111", pad=8,
        )
        if direction_mode == "up":
            handles = [Line2D([0], [0], marker="o", color="none", markerfacecolor="#D65F5F", markeredgecolor="none", markersize=8.5, label=f"上调蛋白 (Up, n={n_nodes})")]
        elif direction_mode == "down":
            handles = [Line2D([0], [0], marker="o", color="none", markerfacecolor="#4878D1", markeredgecolor="none", markersize=8.5, label=f"下调蛋白 (Down, n={n_nodes})")]
        else:
            handles = [
                Line2D([0], [0], marker="o", color="none", markerfacecolor="#D65F5F", markeredgecolor="none", markersize=8.5, label="上调蛋白 (Up)"),
                Line2D([0], [0], marker="o", color="none", markerfacecolor="#4878D1", markeredgecolor="none", markersize=8.5, label="下调蛋白 (Down)"),
            ]
        ax.legend(handles=handles, frameon=True, facecolor="white", edgecolor="#D0D0D0", loc="lower right", fontsize=8.8)
        _fix_cjk_fonts(fig)
        fig.tight_layout()
        outs = _save_multi(fig, folder, stem, dpi=300)
    return {**outs, "nodes_csv": nodes_csv, "edges_csv": edges_csv}
