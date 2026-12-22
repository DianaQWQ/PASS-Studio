"""Render computed PCA scores in the paper's original Python redraw style.

This module reads ``plot_data.csv`` and writes publication-style figures
without changing the score table.
"""

from __future__ import annotations

import csv
import io
import math
from dataclasses import dataclass
from html import escape
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


BLUE = "#2a78d6"
RED = "#e34948"
TEXT = "#111111"
TICK = "#898781"
GRID = "#e1e0d9"
BACKGROUND = "#fcfcfb"


@dataclass(frozen=True)
class _Score:
    sample: str
    group: str
    x: float
    y: float


@dataclass(frozen=True)
class _Label:
    score: _Score
    px: float
    py: float
    tx: float
    ty: float
    anchor: str
    font: ImageFont.FreeTypeFont


def _read_scores(path: Path) -> tuple[list[_Score], float | None, float | None]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        required = {"sample", "group", "PC1", "PC2"}
        if not reader.fieldnames or not required.issubset(reader.fieldnames):
            raise ValueError("PCA 得分表必须包含 sample、group、PC1、PC2 列。")
        scores: list[_Score] = []
        pc1_pct = pc2_pct = None
        for row_number, row in enumerate(reader, start=2):
            sample = (row["sample"] or "").strip()
            group = (row["group"] or "").strip()
            if not sample or not group:
                raise ValueError(f"PCA 得分表第 {row_number} 行缺少样本或分组。")
            try:
                x, y = float(row["PC1"]), float(row["PC2"])
            except (TypeError, ValueError) as exc:
                raise ValueError(f"PCA 得分表第 {row_number} 行坐标无效。") from exc
            if not math.isfinite(x) or not math.isfinite(y):
                raise ValueError(f"PCA 得分表第 {row_number} 行坐标不是有限数值。")
            scores.append(_Score(sample, group, x, y))
            if row_number == 2:
                for key, slot in (("variance_pc1_percent", "pc1"),
                                  ("variance_pc2_percent", "pc2")):
                    raw = row.get(key)
                    if raw not in (None, ""):
                        try:
                            value = float(raw)
                        except ValueError:
                            continue
                        if math.isfinite(value):
                            if slot == "pc1":
                                pc1_pct = value
                            else:
                                pc2_pct = value
    if len(scores) < 2:
        raise ValueError("PCA 得分表至少需要两个样本。")
    return scores, pc1_pct, pc2_pct


def _resolve_groups(
    scores: list[_Score], case_group: str | None,
    control_group: str | None,
) -> tuple[str, str]:
    groups = list(dict.fromkeys(score.group for score in scores))
    if len(groups) != 2:
        raise ValueError("当前 PCA 风格需要且仅支持两个分组。")
    if case_group is None and control_group is None:
        case_group, control_group = groups
    elif case_group is None:
        case_group = next((name for name in groups if name != control_group), None)
    elif control_group is None:
        control_group = next((name for name in groups if name != case_group), None)
    if (case_group not in groups or control_group not in groups or
            case_group == control_group):
        raise ValueError("指定的 PCA 实验组和对照组必须与得分表一致。")
    return case_group, control_group


def _case_needs_pc1_flip(scores: list[_Score], case_group: str,
                         control_group: str) -> bool:
    """Orient only the *drawing*: blue case centroid to the right of red."""
    case = [score.x for score in scores if score.group == case_group]
    control = [score.x for score in scores if score.group == control_group]
    return sum(case) / len(case) < sum(control) / len(control)


def pca_display_pc1_flipped(
    scores_csv: str | Path,
    case_group: str | None = None,
    control_group: str | None = None,
) -> bool:
    """Return whether PC1 must reverse to put the case centroid on the right.

    This is a helper for choosing ``flip_pc1`` when matching a specific prior
    layout.  The renderer's default is *not* to flip either dataset.  The score
    CSV and its calculated coordinates are never changed.
    """
    scores, _, _ = _read_scores(Path(scores_csv).expanduser().resolve())
    case_group, control_group = _resolve_groups(
        scores, case_group, control_group)
    return _case_needs_pc1_flip(scores, case_group, control_group)


def _ellipse(group: list[_Score], scale: float) -> list[tuple[float, float]]:
    """A 1.5 SD covariance ellipse, with the same definition as redraw_pca.py."""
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
    points = []
    for index in range(240):
        theta = 2 * math.pi * index / 240
        u, v = a * math.cos(theta), b * math.sin(theta)
        points.append((mx + ca * u - sa * v, my + sa * u + ca * v))
    return points


def _ticks(lo: float, hi: float) -> list[float]:
    raw_step = (hi - lo) / 7
    base = 10 ** math.floor(math.log10(raw_step))
    steps = [unit * base for unit in (1, 2, 2.5, 5, 10)]
    step = min(steps, key=lambda value: abs(math.log(value / raw_step)))
    first = math.ceil((lo - 1e-10 * step) / step)
    last = math.floor((hi + 1e-10 * step) / step)
    return [round(index * step, 10) for index in range(first, last + 1)]


def _limits(values: list[float]) -> tuple[float, float, list[float]]:
    lo, hi = min(values), max(values)
    span = hi - lo
    if span < 1e-10:
        span = max(abs(lo) * 0.25, 1.0)
    margin = span * 0.11
    low, high = lo - margin, hi + margin
    return low, high, _ticks(low, high)


def _font(size_px: int, text: str = "", *, bold: bool = False) -> ImageFont.FreeTypeFont:
    # Arial is the source figure's typeface.  YaHei covers Chinese UI titles.
    cjk = any(ord(char) >= 0x2E80 for char in text)
    names = (["msyhbd.ttc" if bold else "msyh.ttc"] if cjk else [])
    from app.paper_style import current
    style=current()
    if style and not cjk:
        from matplotlib import font_manager
        names.append(font_manager.findfont(font_manager.FontProperties(family=style["paper_font"],weight="bold" if bold else "normal")))
    names.extend(["arialbd.ttf" if bold else "arial.ttf", "DejaVuSans.ttf"])
    for name in names:
        candidates = (Path("C:/Windows/Fonts") / name, name)
        for candidate in candidates:
            try:
                return ImageFont.truetype(str(candidate), size_px)
            except OSError:
                pass
    raise RuntimeError("找不到 Arial 或兼容 TrueType 字体。")


def _rgb(hex_color: str) -> tuple[int, int, int]:
    return tuple(int(hex_color[index:index + 2], 16) for index in (1, 3, 5))


def _intersect(a: tuple[float, float, float, float],
               b: tuple[float, float, float, float]) -> float:
    return max(0.0, min(a[2], b[2]) - max(a[0], b[0])) * max(
        0.0, min(a[3], b[3]) - max(a[1], b[1]))


def _place_labels(
    scores: list[_Score], pixels: dict[_Score, tuple[float, float]],
    draw: ImageDraw.ImageDraw, font_px: int,
    plot: tuple[float, float, float, float],
    legend: tuple[float, float, float, float],
    canvas_width: int,
) -> list[_Label]:
    left, top, right, bottom = plot
    placed: list[tuple[float, float, float, float]] = []
    positions: dict[_Score, _Label] = {}

    # Crowded points receive first choice.  Every name is measured at 8 pt;
    # no sample-specific hard-coded offsets from the original experiment.
    def crowding(item: _Score) -> float:
        px, py = pixels[item]
        return min((math.hypot(px - pixels[other][0], py - pixels[other][1])
                    for other in scores if other is not item), default=1e9)

    directions = ((1, -0.65), (1, 0.85), (-1, -0.65), (-1, 0.85),
                  (1, 0.0), (-1, 0.0), (0.45, -1.0), (-0.45, -1.0),
                  (0.45, 1.0), (-0.45, 1.0))
    for score in sorted(scores, key=crowding):
        px, py = pixels[score]
        font = _font(font_px, score.sample)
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
                # The paper's rightmost names sit in the figure margin past
                # the plot frame.  Permit that while keeping text on canvas.
                overflow = (max(left + 6 - rect[0], 0) +
                            max(rect[2] - canvas_width + 15, 0) +
                            max(top + 6 - rect[1], 0) +
                            max(rect[3] - bottom + 6, 0))
                penalty = overflow * 1e5 + _intersect(rect, legend) * 1e4
                penalty += sum(_intersect(rect, prior) * 1e4 for prior in placed)
                for other in scores:
                    ox, oy = pixels[other]
                    penalty += _intersect(rect, (ox - 22, oy - 22,
                                                 ox + 22, oy + 22)) * 1e3
                penalty += radius / 10
                if best is None or penalty < best[0]:
                    best = (penalty, rect, _Label(score, px, py, tx, ty,
                                                 anchor, font))
                if penalty < radius / 10 + 1e-8:
                    break
            if best is not None and best[0] < radius / 10 + 1e-8:
                break
        assert best is not None
        placed.append(best[1])
        positions[score] = best[2]
    return [positions[score] for score in scores]


from app.david_timing import timed_step

@timed_step('PCA绘图及图片导出')
def render_pca_style(
    scores_csv: str | Path,
    output_dir: str | Path,
    *,
    title: str,
    output_stem: str = "graph",
    case_group: str | None = None,
    control_group: str | None = None,
    dpi: int = 300,
    width_in: float = 5.0,
    height_in: float = 4.3,
    ellipse_scale: float = 1.5,
    flip_pc1: bool = False,
    font_size: float = 8.0,
    group_order: tuple[str, ...] | None = None,
) -> dict[str, Path]:
    """Read computed PCA scores and create PNG, PDF and SVG without overwriting.

    Axes, labels and ellipses come from the supplied score table.  ``case_group``
    receives the original blue and ``control_group`` the original red.  The
    PDF and SVG contain vector geometry and text, with matching physical sizes.
    """
    source = Path(scores_csv).expanduser().resolve()
    if not source.is_file():
        raise FileNotFoundError(source)
    if not title or not isinstance(title, str):
        raise ValueError("PCA 图标题不能为空。")
    if not output_stem or Path(output_stem).name != output_stem or "." in output_stem:
        raise ValueError("PCA 输出文件名必须是不含路径或扩展名的名称。")
    if not isinstance(dpi, int) or not 72 <= dpi <= 600:
        raise ValueError("PCA 分辨率必须为 72–600 dpi 的整数。")
    if not all(math.isfinite(value) and 2 <= value <= 30
               for value in (width_in, height_in)):
        raise ValueError("PCA 图幅宽高必须在 2–30 英寸之间。")
    if not math.isfinite(ellipse_scale) or not 0.5 <= ellipse_scale <= 3:
        raise ValueError("PCA 椭圆大小须在 0.5–3 标准差之间。")
    if not isinstance(flip_pc1, bool):
        raise ValueError("PCA PC1 翻转参数必须为布尔值。")
    if (isinstance(font_size, bool) or not isinstance(font_size, (int, float))
            or not math.isfinite(font_size) or not 4 <= font_size <= 24):
        raise ValueError("PCA 字体大小必须为 4–24 pt 的数字。")

    scores, pc1_pct, pc2_pct = _read_scores(source)
    if group_order is None:
        case_group, control_group = _resolve_groups(scores, case_group, control_group)
        display_groups = (case_group, control_group)
    else:
        display_groups = tuple(group_order)
        if not display_groups or len(set(display_groups)) != len(display_groups) or set(display_groups) != {s.group for s in scores}:
            raise ValueError('PCA 显示分组与得分表不一致。')
    display_pc1_flipped = flip_pc1
    if display_pc1_flipped:
        scores = [_Score(score.sample, score.group, -score.x, score.y)
                  for score in scores]
    palette = (BLUE, RED, '#59A14F', '#B07AA1', '#F28E2B', '#76B7B2', '#EDC949', '#9C755F')
    colors = {g:palette[i % len(palette)] for i,g in enumerate(display_groups)}
    ellipses = {group: _ellipse([s for s in scores if s.group == group],
                                ellipse_scale) for group in display_groups}
    all_xy = [(score.x, score.y) for score in scores]
    for polygon in ellipses.values():
        all_xy.extend(polygon)
    xlo, xhi, xticks = _limits([x for x, _ in all_xy])
    ylo, yhi, yticks = _limits([y for _, y in all_xy])

    width, height = round(width_in * dpi), round(height_in * dpi)
    sx, sy = width / 1500, height / 1290
    left, top, right, bottom = 155 * sx, 100 * sy, 1365 * sx, 1135 * sy
    from app.paper_style import current, size
    font_px = max(1, round(size("label",font_size) * dpi / 72))
    tick_width = max(1, round(current()["paper_line_width"]*dpi/72 if current() else 3*sx))
    dot_radius = 18 * min(sx, sy)

    def px(x: float, y: float) -> tuple[float, float]:
        return (left + (x - xlo) / (xhi - xlo) * (right - left),
                bottom - (y - ylo) / (yhi - ylo) * (bottom - top))

    pixels = {score: px(score.x, score.y) for score in scores}
    image = Image.new("RGB", (width, height), "#ffffff" if current() else BACKGROUND)
    draw = ImageDraw.Draw(image)
    regular = _font(max(1,round(size("tick",font_size)*dpi/72)))
    axis_font = _font(max(1,round(size("axis",font_size)*dpi/72)))
    title_font = _font(max(1,round(size("title",font_size)*dpi/72)), title, bold=True)
    x_label = "PC1" if pc1_pct is None else f"PC1 ({pc1_pct:.1f}%)"
    y_label = "PC2" if pc2_pct is None else f"PC2 ({pc2_pct:.1f}%)"

    legend_rows = [(g, colors[g]) for g in display_groups]
    legend_font = {name: _font(max(1,round(size("legend",font_size)*dpi/72)), name) for name, _ in legend_rows}
    legend_text_width = max(draw.textbbox((0, 0), name, font=legend_font[name])[2]
                            for name, _ in legend_rows)
    legend_w = max(245 * sx, legend_text_width + 105 * sx)
    legend_h = max(100, 50 * len(display_groups)) * sy
    legend = (right - legend_w - 5 * sx, 115 * sy,
              right - 5 * sx, 115 * sy + legend_h)
    labels = _place_labels(scores, pixels, draw, font_px,
                           (left, top, right, bottom), legend, width)

    svg = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width_in:g}in" '
         f'height="{height_in:g}in" viewBox="0 0 {width} {height}">'),
        ('<style>text{font-family:Arial,"Microsoft YaHei",sans-serif;'
         f'font-size:{font_size:g}pt;fill:#111111}}.tick{{fill:#898781}}'
         '.grid{stroke:#e1e0d9;stroke-width:1.2}'
         '.axis{stroke:#898781;stroke-width:3}</style>'),
        ('<metadata id="proms-pass-pca-orientation">'
         f'display_pc1_flipped={str(display_pc1_flipped).lower()}</metadata>'),
        f'<rect width="{width}" height="{height}" fill="{BACKGROUND}"/>',
    ]
    for tick in xticks:
        xx, _ = px(tick, ylo)
        draw.line((xx, top, xx, bottom), fill=GRID, width=max(1, round(2 * sx)))
        svg.append(f'<line class="grid" x1="{xx:.2f}" y1="{top:.2f}" '
                   f'x2="{xx:.2f}" y2="{bottom:.2f}"/>')
    for tick in yticks:
        _, yy = px(xlo, tick)
        draw.line((left, yy, right, yy), fill=GRID, width=max(1, round(2 * sy)))
        svg.append(f'<line class="grid" x1="{left:.2f}" y1="{yy:.2f}" '
                   f'x2="{right:.2f}" y2="{yy:.2f}"/>')

    for group, color in legend_rows:
        polygon = [px(x, y) for x, y in ellipses[group]]
        if len(polygon) < 3:
            continue
        layer = Image.new("RGBA", image.size, (0, 0, 0, 0))
        ImageDraw.Draw(layer).polygon(polygon, fill=_rgb(color) + (32,))
        image = Image.alpha_composite(image.convert("RGBA"), layer).convert("RGB")
        draw = ImageDraw.Draw(image)
        svg_points = " ".join(f"{x:.2f},{y:.2f}" for x, y in polygon)
        svg.append(f'<polygon points="{svg_points}" fill="{color}" '
                   'fill-opacity="0.12"/>')

    draw.line((left, bottom, right, bottom), fill=TICK, width=tick_width)
    draw.line((left, top, left, bottom), fill=TICK, width=tick_width)
    svg.extend((
        f'<line class="axis" x1="{left:.2f}" y1="{bottom:.2f}" '
        f'x2="{right:.2f}" y2="{bottom:.2f}"/>',
        f'<line class="axis" x1="{left:.2f}" y1="{top:.2f}" '
        f'x2="{left:.2f}" y2="{bottom:.2f}"/>',
    ))
    for tick in xticks:
        xx, _ = px(tick, ylo)
        draw.line((xx, bottom, xx, bottom + 13 * sy), fill=TICK, width=tick_width)
        value = f"{tick:g}"
        box = draw.textbbox((0, 0), value, font=regular)
        draw.text((xx - (box[2] - box[0]) / 2, bottom + 21 * sy), value,
                  fill=TICK, font=regular)
        svg.extend((
            f'<line class="axis" x1="{xx:.2f}" y1="{bottom:.2f}" '
            f'x2="{xx:.2f}" y2="{bottom + 13 * sy:.2f}"/>',
            f'<text class="tick" x="{xx:.2f}" y="{bottom + 40 * sy:.2f}" '
            f'text-anchor="middle">{escape(value)}</text>',
        ))
    for tick in yticks:
        _, yy = px(xlo, tick)
        draw.line((left - 13 * sx, yy, left, yy), fill=TICK, width=tick_width)
        value = f"{tick:g}"
        box = draw.textbbox((0, 0), value, font=regular)
        draw.text((left - 22 * sx - (box[2] - box[0]),
                   yy - (box[3] - box[1]) / 2 - 2 * sy), value,
                  fill=TICK, font=regular)
        svg.extend((
            f'<line class="axis" x1="{left - 13 * sx:.2f}" y1="{yy:.2f}" '
            f'x2="{left:.2f}" y2="{yy:.2f}"/>',
            f'<text class="tick" x="{left - 22 * sx:.2f}" y="{yy + 7 * sy:.2f}" '
            f'text-anchor="end">{escape(value)}</text>',
        ))

    def centered(value: str, center_x: float, top_y: float,
                 font: ImageFont.FreeTypeFont) -> None:
        box = draw.textbbox((0, 0), value, font=font)
        draw.text((center_x - (box[2] - box[0]) / 2, top_y), value,
                  fill=TEXT, font=font)

    centered(title, width / 2, 24 * sy, title_font)
    centered(x_label, (left + right) / 2, 1194 * sy, axis_font)
    y_label_img = Image.new("RGBA", (height, max(90 * max(1, round(sx)),
                                                2 * font_px)),
                            (0, 0, 0, 0))
    y_draw = ImageDraw.Draw(y_label_img)
    y_draw.text((height / 2, y_label_img.height / 2), y_label,
                fill=TEXT, font=axis_font, anchor="mm")
    y_label_img = y_label_img.rotate(90, expand=True)
    image.paste(y_label_img, (round(7 * sx),
                              round((height - y_label_img.height) / 2)),
                y_label_img)
    draw = ImageDraw.Draw(image)
    svg.extend((
        f'<text x="{width / 2:.2f}" y="{58 * sy:.2f}" text-anchor="middle" '
        f'font-weight="bold">{escape(title)}</text>',
        f'<text x="{(left + right) / 2:.2f}" y="{1245 * sy:.2f}" '
        f'text-anchor="middle">{escape(x_label)}</text>',
        f'<text x="{52 * sx:.2f}" y="{(top + bottom) / 2:.2f}" '
        f'text-anchor="middle" transform="rotate(-90 {52 * sx:.2f} '
        f'{(top + bottom) / 2:.2f})">{escape(y_label)}</text>',
    ))

    draw.rounded_rectangle(legend, radius=7 * min(sx, sy),
                           fill="#ffffff", outline=GRID, width=max(1, round(2 * sx)))
    svg.append(f'<rect x="{legend[0]:.2f}" y="{legend[1]:.2f}" '
               f'width="{legend_w:.2f}" height="{legend_h:.2f}" rx="7" '
               f'fill="#ffffff" fill-opacity="0.88" stroke="{GRID}" '
               'stroke-width="2"/>')
    for row, (group, color) in enumerate(legend_rows):
        cy = legend[1] + (32 + row * 38) * sy
        cx = legend[0] + 35 * sx
        radius = 17 * min(sx, sy)
        draw.ellipse((cx - radius, cy - radius, cx + radius, cy + radius),
                     fill=_rgb(color))
        draw.text((legend[0] + 70 * sx, cy - 17 * sy), group,
                  fill=TEXT, font=legend_font[group])
        svg.extend((
            f'<circle cx="{cx:.2f}" cy="{cy:.2f}" r="{radius:.2f}" '
            f'fill="{color}"/>',
            f'<text x="{legend[0] + 70 * sx:.2f}" y="{cy + 7 * sy:.2f}">'
            f'{escape(group)}</text>',
        ))

    for score in scores:
        xx, yy = pixels[score]
        draw.ellipse((xx - dot_radius, yy - dot_radius,
                      xx + dot_radius, yy + dot_radius),
                     fill=_rgb(colors[score.group]), outline="#ffffff",
                     width=max(1, round(3 * sx)))
        svg.append(f'<circle cx="{xx:.2f}" cy="{yy:.2f}" '
                   f'r="{dot_radius:.2f}" fill="{colors[score.group]}" '
                   'stroke="#ffffff" stroke-width="3"/>')
    for label in labels:
        sign = 1 if label.anchor == "start" else -1
        line_start = label.px + sign * dot_radius
        line_end = label.tx - sign * 8 * sx
        draw.line((line_start, label.py, line_end, label.ty - 4 * sy),
                  fill=TICK, width=max(1, round(2 * sx)))
        box = draw.textbbox((0, 0), label.score.sample, font=label.font)
        text_x = (label.tx if label.anchor == "start"
                  else label.tx - (box[2] - box[0]))
        draw.text((text_x, label.ty - 20 * font_px / 33), label.score.sample,
                  fill=TEXT, font=label.font)
        svg.extend((
            f'<line x1="{line_start:.2f}" y1="{label.py:.2f}" '
            f'x2="{line_end:.2f}" y2="{label.ty - 4 * sy:.2f}" '
            f'stroke="{TICK}" stroke-width="1.5"/>',
            f'<text x="{label.tx:.2f}" y="{label.ty:.2f}" '
            f'text-anchor="{label.anchor}">{escape(label.score.sample)}</text>',
        ))
    svg.append("</svg>")

    png_data = io.BytesIO()
    image.save(png_data, format="PNG", dpi=(dpi, dpi), optimize=True)
    from app.pca_vector import finish_svg, pdf_from_svg
    svg_text=finish_svg("\n".join(svg),dpi,font_size,title,display_groups)
    if current(): svg_text=svg_text.replace(f'fill="{BACKGROUND}"','fill="#ffffff"')
    payloads = {"png": png_data.getvalue(), "pdf": pdf_from_svg(svg_text,width_in,height_in,dpi),
                "svg": svg_text.encode("utf-8")}
    destination = Path(output_dir).expanduser().resolve()
    destination.mkdir(parents=True, exist_ok=True)
    outputs = {kind: destination / f"{output_stem}.{kind}" for kind in payloads}
    if any(path.exists() for path in outputs.values()):
        raise FileExistsError("PCA 样式输出已存在，拒绝覆盖。")
    created: list[Path] = []
    try:
        for kind, path in outputs.items():
            with path.open("xb") as handle:
                created.append(path)
                handle.write(payloads[kind])
    except Exception:
        for path in created:
            path.unlink(missing_ok=True)
        raise
    return outputs
