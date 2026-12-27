"""Exact ProMS PASS & V12 figure renderers (pure Python + Matplotlib + PIL, zero SciPy/R).

Every figure reproduces the original ProMS PASS / V12 geometry, colors, typography,
axes, legends, dendrograms, and vector PDF/SVG exports 1:1:
- Figure 1B Identification bar (V8/V12)
- Pearson correlation heatmap (exact ProMS PASS ``pearson_style.py``)
- PCA scatter with borderless 1.5 SD ellipses (exact ProMS PASS ``pca_style.py`` + ``pca_vector.py``)
- Per-sample intensity boxplot (exact ProMS PASS ``sample_qc.py``)
- Volcano plot with ggplot2 theme_bw black box & red/blue/gray (exact ProMS PASS ``volcano.R``)
- V12 all-comparable segmented Z-score heatmap (exact V12)
- GO 3-facet (BP/CC/MF gray strips) & KEGG ggplot2 theme_bw bubble plots (exact ProMS PASS ``graph_enrichment.R``)
- STRING PPI network with anti-overlap Fruchterman-Reingold layout
"""

from __future__ import annotations

import csv
import io
import math
import textwrap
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
from matplotlib.font_manager import FontProperties
from matplotlib.lines import Line2D
from matplotlib.patches import Circle, Patch, Polygon, Rectangle
from matplotlib.text import Text
from matplotlib.ticker import MaxNLocator, MultipleLocator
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

INTENSITY_PALETTE = ("#2166AC", "#D6604D", "#59A14F", "#B07AA1", "#F28E2B")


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

    max_v = max(1, max(values))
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
            leg_handles = ([Patch(facecolor="#D63E34", label="Total")] if "Total" in grp_list else []) + [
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

    n = len(samples)
    groups_order = list(dict.fromkeys(groups))
    colors = {g: PEARSON_GROUP_PALETTE[i % len(PEARSON_GROUP_PALETTE)] for i, g in enumerate(groups_order)}
    finite = mat[np.isfinite(mat)]
    lo = float(finite.min()) if finite.size else 0.
    hi = float(finite.max()) if finite.size else 1.
    if hi <= lo:
        lo, hi = max(-1., lo - .01), min(1., hi + .01)
    cell = min(82, max(44, 330 / max(1, n)))
    size = cell * n
    longest = max(map(len, samples), default=1)
    left = max(55, 26 + 10 * longest)
    rotate = longest > 4
    bar_width = 86 if lo < 0 else 79
    legend_widths = [max(50, 32 + len(g) * 10) for g in groups_order]
    legend_width = sum(legend_widths) + 72
    width = max(left + size + bar_width, legend_width + 16)
    left += (width - left - size - bar_width) / 2
    top = 44 + (22 if title else 0)
    height = top + size + (longest * 10 + 20 if rotate else 36)
    with rc_context(BASE_RC):
        fig = plt.figure(figsize=(width / 72, height / 72))
        ax = fig.add_axes([0, 0, 1, 1], xlim=(0, width), ylim=(height, 0))
        ax.set_axis_off()

        def rect(x, y, w, h, color):
            ax.add_patch(Rectangle((x, y), w, h, facecolor=color, edgecolor="none"))

        def label(x, y, value, fontsize=14, bold=False, color="#243344", align="center", angle=0):
            ax.text(x, y, value, ha=align, va="center", fontsize=fontsize, color=color,
                    weight="bold" if bold else "normal", rotation=angle, parse_math=False)

        if title:
            label(width / 2, 12, title, 16, True)
        x = left + (size - legend_width) / 2
        if x < 6:
            x = (width - legend_width) / 2
        label(x, top-28, "Group", 14, True, align="left")
        x += 72
        for g, gap in zip(groups_order, legend_widths):
            rect(x, top-34, 12, 12, colors[g])
            label(x+19, top-28, g, 14, True, align="left")
            x += gap
        for i, sample in enumerate(samples):
            y = top + i * cell
            x = left + i * cell
            gap = 1 if i + 1 == n or groups[i] != groups[i+1] else 0
            rect(x, top-10, cell-gap, 7, colors[groups[i]])
            rect(left-10, y, 7, cell-gap, colors[groups[i]])
            label(left-16, y+cell/2, sample, 15, True, align="right")
            label(x+cell/2, top+size+(10 if rotate else 17), sample, 15, True,
                  align="right" if rotate else "center", angle=90 if rotate else 0)
            for j in range(n):
                val = float(mat[i, j])
                x = left + j * cell
                shade = _pearson_palette_color(val, lo, hi) if math.isfinite(val) else "#eee"
                rect(x+.6, y+.6, cell-1.2, cell-1.2, shade)
                label(x+cell/2, y+cell/2, f"{val:.3f}" if math.isfinite(val) else "—",
                      min(14, cell / (4 if val < 0 else 3.6)), i == j,
                      "white" if (val-lo)/(hi-lo) > .79 else "#421c20")
        x = left + size + 15
        label(x+6, top-20, "r", 15, True)
        cmap = LinearSegmentedColormap.from_list("PCC", [PEARSON_LOW, PEARSON_MID, PEARSON_HIGH], 101)
        ax.imshow(np.linspace(1, 0, 256)[:, None], extent=(x, x+11, top+size, top),
                  origin="upper", aspect="auto", cmap=cmap, interpolation="nearest")
        digits = min(7, max(3, math.ceil(-math.log10(hi-lo)) + 1))
        for value in np.linspace(hi, lo, 5):
            y = top + size * (hi-value)/(hi-lo)
            rect(x+11, y-.45, 4, .9, "#81909e")
            label(x+18, y, f"{value:.{digits}f}", 13 if digits <= 4 else 10, align="left")
        outs = _save_multi(fig, folder, stem, dpi=max(72, min(288, int(540000 / max(width, height)))))
    return {**outs, "csv": csv_path}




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
    grp_color = {g: INTENSITY_PALETTE[i % len(INTENSITY_PALETTE)] for i, g in enumerate(unique_groups)}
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
# 8. Volcano Plot (1:1 ProMS PASS ``volcano.R`` + ``plot-starter.csv``)
# ---------------------------------------------------------------------------

_DIFF_AXES = (0.05, 0.21, 0.90, 0.70)
_VOLCANO_SIDE_PAD = 0.25


def _differential_size(n_samples: int) -> tuple[float, float]:
    width = max(6.8, min(9.2, 4.4 + 0.34 * n_samples))
    return width, round(width / 1.12, 2)


def draw_volcano_plot(
    table: FilteredProteinTable,
    comp: ComparisonResult,
    cfg: AnalysisConfig,
    folder: Path,
    *,
    stem: str = "07_差异蛋白火山图",
) -> dict[str, Any]:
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

    heat_width, height = _differential_size(len(comp.sample_names))
    width = heat_width + 2 * _VOLCANO_SIDE_PAD
    heat_left, bottom, heat_plot_width, plot_height = _DIFF_AXES
    left = (heat_width * heat_left + _VOLCANO_SIDE_PAD) / width
    right = left + heat_width * heat_plot_width / width
    label_font = FontProperties(family=BASE_RC["font.sans-serif"], size=10.8)

    with rc_context(BASE_RC):
        fig, ax = plt.subplots(figsize=(width, height), dpi=300)
        fig.subplots_adjust(left=left, right=right, top=bottom + plot_height, bottom=bottom)
        label_renderer = fig.canvas.get_renderer()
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
                    w_px, h_px, d_px = label_renderer.get_text_width_height_descent(gene_lbl, label_font, ismath=False)
                    lbl_w = (w_px + 8) / ax.bbox.width * x_span
                    lbl_h = (h_px + d_px + 8) / ax.bbox.height * y_span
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
                    ax.annotate(
                        gene_lbl,
                        xy=(px, py),
                        xytext=(tx, ty),
                        fontproperties=label_font,
                        color="black",
                        ha=ha,
                        va="center",
                        arrowprops={"arrowstyle": "-", "color": "#656970", "lw": 0.65, "shrinkA": 2, "shrinkB": 1.4},
                        zorder=5,
                    )

        ax.set_xlabel("log2(Fold Change)", fontsize=14, color="#111111")
        ax.set_ylabel(y_label, fontsize=14, color="#111111", labelpad=1)
        for sp in ax.spines.values():
            sp.set_visible(True)
            sp.set_color("#222222")
            sp.set_linewidth(0.85)
        ax.grid(True, color="#EBEBEB", linewidth=0.55)
        ax.set_axisbelow(True)
        ax.tick_params(axis="both", direction="out", length=3.5, width=0.75, colors="#4D4D4D", labelsize=12.5)

        leg_handles = [
            Line2D([0], [0], marker="o", color="none", markerfacecolor="#FF0000", markeredgecolor="none", markersize=5.2, alpha=0.78, label="Up"),
            Line2D([0], [0], marker="o", color="none", markerfacecolor="#0000FF", markeredgecolor="none", markersize=5.2, alpha=0.78, label="Down"),
            Line2D([0], [0], marker="o", color="none", markerfacecolor="#BEBEBE", markeredgecolor="none", markersize=5.2, alpha=0.78, label="Unchanged"),
        ]
        leg = ax.legend(
            handles=leg_handles,
            title="Group",
            title_fontsize=13,
            fontsize=12,
            frameon=False,
            loc="upper center",
            bbox_to_anchor=(0.5, -0.145),
            ncols=3,
            handletextpad=0.4,
            labelspacing=0.65,
        )
        leg._legend_box.align = "left"
        outs = _save_multi(fig, folder, stem, dpi=300)
    return {**outs, "csv": csv_path, "paired_heatmap_width": 100 * heat_width / width}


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

    fig_w, fig_h = _differential_size(n_cols)
    with rc_context(BASE_RC):
        fig = plt.figure(figsize=(fig_w, fig_h), dpi=300)
        ax = fig.add_axes(_DIFF_AXES)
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
# 11. GO / KEGG Enrichment Bubble Plots (1:1 ProMS PASS ``graph_enrichment.R``)
# ---------------------------------------------------------------------------

def _compact_go(rows, title, folder, stem, probability, metric):
    """Lay out GO facets in points so marker clearances survive vector export."""
    from matplotlib.font_manager import findfont
    from matplotlib.ticker import MaxNLocator

    font = ImageFont.truetype(findfont(FontProperties(family=BASE_RC["font.sans-serif"])), 68)
    small = len(rows) <= 4
    left = 275 if small else 333
    right, strip = left + 258, left + 285
    width, top = strip + 110, 36
    panels = []
    y = top
    for cat in ("BP", "CC", "MF"):
        subset = sorted((r for r in rows if r["category"] == cat),
                        key=lambda r: -float(r["fold_enrichment"]))
        if not subset:
            continue
        start = y
        items = []
        for row in subset:
            words = str(row["term_name"]).split()
            lines = [""]
            for word in words:
                candidate = (lines[-1] + " " + word).strip()
                if font.getlength(candidate) <= (left - 14) * 4:
                    lines[-1] = candidate
                    continue
                if lines[-1]:
                    lines.append("")
                for char in word:
                    if font.getlength(lines[-1] + char) > (left - 14) * 4:
                        lines.append("")
                    lines[-1] += char
            h = (39 if small or len(subset) == 1 else 22) + 17 * (len(lines) - 1)
            items.append((row, lines, y + h / 2))
            y += h
        panels.append((cat, start, y, items))
        y += 5
    bottom = y - 5
    counts = [int(r["count"]) for r in rows]
    low, high = min(counts), max(counts)
    keys = sorted(set(round(v) for v in np.linspace(low, high, 4)), reverse=True)
    if high - low >= 20:
        keys = [high, 5 * round((low + .625 * (high-low))/5),
                5 * round((low + .25 * (high-low))/5), low]
    scores = [-math.log10(probability(r)) for r in rows]
    lo, hi = min(scores), max(scores)
    if hi - lo < 1e-8:
        lo, hi = max(0, lo - .5), hi + .5
    cmap = LinearSegmentedColormap.from_list("go", ["#0000ff", "#800080", "#ff0000"])
    norm = Normalize(lo, hi)
    max_fc = max(float(r["fold_enrichment"]) for r in rows)
    ticks = MaxNLocator(nbins=5, steps=[1, 2, 4, 5, 10]).tick_values(0, max(max_fc, .01))
    length = 66 if small else 113
    bar = top + 21
    base = bar + length + 19
    height = max(bottom + 49, base + 21 + (len(keys) - 1) * 23 + 14)
    fig = plt.figure(figsize=(width / 72, height / 72))
    ax = fig.add_axes([0, 0, 1, 1], xlim=(0, width), ylim=(height, 0))
    ax.set_axis_off()

    def px(v):
        return left + 11 + 236 * float(v) / ticks[-1]

    def label(x, y, text, size=16, bold=False, align="center", rotation=0):
        ax.text(x, y, str(text), fontsize=size, ha=align, va="center", rotation=rotation,
                weight="bold" if bold else "normal", color="#111111", parse_math=False)

    def line(x, y, x2, y2, color="#333333", lw=1.4):
        ax.plot([x, x2], [y, y2], color=color, lw=lw, solid_capstyle="butt", zorder=1)

    def dot(x, y, count, color):
        fraction = (count - low) / (high - low) if high > low else .5
        area = 36 if small else 20
        radius = math.sqrt(area + (81 - area) * fraction)
        ax.add_patch(Circle((x, y), radius, color=color, lw=0, zorder=2))

    label((left + right) / 2, 17, title, 19, True)
    for cat, start, end, items in panels:
        ax.add_patch(Rectangle((right, start), 27, end - start, fc="#d9d9d9", lw=0))
        for v in np.linspace(0, ticks[-1], 2 * len(ticks) - 1):
            line(px(v), start, px(v), end, "#ebebeb", 1.6)
        for row, lines, mid in items:
            line(left, mid, right, mid, "#ebebeb", 1.6)
            line(left - 4, mid, left, mid)
            for i, name in enumerate(lines):
                label(left - 6, mid + (i - (len(lines) - 1) / 2) * 17, name, 17, False, "right")
            dot(px(row["fold_enrichment"]), mid, int(row["count"]), cmap(norm(-math.log10(probability(row)))))
        for x in (left, right, strip):
            line(x, start, x, end)
        for v in (start, end):
            line(left, v, strip, v)
        label(right + 13.5, (start + end) / 2, cat, 15, True, rotation=-90)
    for v in ticks:
        line(px(v), bottom, px(v), bottom + 4)
        label(px(v), bottom + 14, f"{v:g}", 15)
    label((left + right) / 2, bottom + 34, "Fold Enrichment", 17, True)
    x = strip + 54
    label(x, top + 8, "−log10(" + metric + ")", 14 if metric == "P-value" else 12)
    ax.imshow(np.linspace(1, 0, 256)[:, None], extent=(x-3, x+15, bar+length, bar),
              cmap=cmap, aspect="auto", origin="upper", interpolation="nearest")
    color_ticks = MaxNLocator(nbins=3 if small else 6).tick_values(lo, hi)
    if small and hi - lo > .01:
        step = color_ticks[1] - color_ticks[0]
        center = round((hi + lo) / 2, 1 if step >= .1 else 3)
        color_ticks = [round(center + i * step, 6) for i in (-1, 0, 1)]
    for v in color_ticks:
        if lo <= v <= hi:
            pos = bar + length * (hi - v) / (hi - lo)
            label(x - 7, pos, f"{v:.5g}", 13, False, "right")
            line(x - 3, pos, x, pos, "white", .8)
            line(x + 12, pos, x + 15, pos, "white", .8)
    label(x, base, "Count")
    for i, count in enumerate(keys):
        pos = base + 21 + 23 * i
        dot(x + 6, pos, count, "black")
        label(x - 8, pos, count, 14, False, "right")
    return _save_multi(fig, folder, stem, dpi=288)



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

    if kind == "go":
        adjusted = any(any(r.get(key) not in (None, "") for key in ("p_adjust", "benjamini", "fdr"))
                       for r in selected_rows)
        with rc_context(BASE_RC):
            outputs = _compact_go(selected_rows, title, folder, stem, _row_padj,
                                  "P_adjust" if adjusted else "P-value")
        return {**outputs, "csv": csv_sel, "all_csv": csv_all}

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

    label_font = FontProperties(family=BASE_RC["font.sans-serif"], size=16.5)
    labels = {
        cat: [textwrap.fill(str(row["term_name"]), width=35, break_long_words=False, break_on_hyphens=False)
              for row in rows]
        for cat, rows in grouped.items()
    }
    facet_lines = [sum(label.count("\n") + 1 for label in labels[cat]) for cat in cats]
    with rc_context(BASE_RC):
        measure_fig = plt.figure(dpi=72)
        font_renderer = measure_fig.canvas.get_renderer()
        label_width = max(
            font_renderer.get_text_width_height_descent(line, label_font, ismath=False)[0]
            for cat in cats for label in labels[cat] for line in label.splitlines()
        ) / 72
        plt.close(measure_fig)
    left_inches = max(3.61, label_width + 0.22)
    legend_inches = 1.48 if kind == "kegg" else 1.70
    fig_w = max(7.6, left_inches + 2.51 + legend_inches)
    left_margin = left_inches / fig_w
    right_plot = 1 - legend_inches / fig_w
    legend_rows = min(4, int(max_c - min_c) + 1)
    fig_h = max(2.42 + 0.23 * (legend_rows - 1), 1.60 + 0.37 * sum(facet_lines) + 0.12 * (len(cats) - 1))

    all_fe = [float(r["fold_enrichment"]) for r in selected_rows]
    fe_min, fe_max = min(all_fe), max(all_fe)
    fe_span = max(fe_max - fe_min, 0.5)
    x_lo = max(0.0, fe_min - 0.07 * fe_span) if fe_min >= 0 else fe_min - 0.07 * fe_span
    x_hi = fe_max + 0.08 * fe_span

    with rc_context(BASE_RC):
        fig = plt.figure(figsize=(fig_w, fig_h), dpi=300, facecolor="white")
        gs = fig.add_gridspec(
            len(cats), 1,
            height_ratios=facet_lines,
            hspace=0.12,
            left=left_margin,
            right=right_plot,
            top=1 - 0.41 / fig_h,
            bottom=0.726 / fig_h,
        )
        axes: list[plt.Axes] = []
        last_sc = None

        for idx, cat in enumerate(cats):
            ax = fig.add_subplot(gs[idx, 0], sharex=axes[0] if axes else None)
            axes.append(ax)
            sub = grouped[cat]
            line_counts = np.array([label.count("\n") + 1 for label in labels[cat]])
            ys = np.cumsum(line_counts) - line_counts / 2
            xs = [float(r["fold_enrichment"]) for r in sub]
            sz = [map_size(float(r["count"])) for r in sub]
            cl = [-math.log10(_row_padj(r)) for r in sub]

            last_sc = ax.scatter(xs, ys, s=sz, c=cl, cmap=cmap, norm=norm_p, edgecolors="none", zorder=3)
            ax.set_yticks(ys)
            ax.set_yticklabels(labels[cat], fontproperties=label_font, color="#1A1A1A")
            ax.set_ylim(0, facet_lines[idx])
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
        fig.text((left_margin + right_plot) / 2.0, 1 - 0.194 / fig_h, title or short_title, ha="center", va="center", fontsize=14.5, fontweight="bold", color="#111111")

        # Right-side legends: pure black Count circles (top) + frameless -log10(P_adjust) colorbar (bottom)
        leg_x = right_plot + (0.35 if kind == "go" else 0.19) / fig_w
        size_ax = fig.add_axes([leg_x, 1 - (0.44 + 0.19 * legend_rows) / fig_h, 0.17, 0.19 * legend_rows / fig_h])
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

        cb_ax = fig.add_axes([leg_x + 0.105 / fig_w, 1 - (1.90 + 0.23 * (legend_rows - 1)) / fig_h, 0.21 / fig_w, 0.678 / fig_h])
        if last_sc is not None:
            ticks = MaxNLocator(nbins=4).tick_values(norm_p.vmin, norm_p.vmax)
            ticks = ticks[(ticks >= norm_p.vmin) & (ticks <= norm_p.vmax)]
            cb = fig.colorbar(last_sc, cax=cb_ax, ticks=ticks)
            cb.outline.set_visible(False)
            cb.ax.set_title("-log10(P_adjust)" if any(r.get("p_adjust") is not None for r in selected_rows) else "-log10(P-value)", fontsize=10.8, color="#111111", loc="left", pad=8)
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
