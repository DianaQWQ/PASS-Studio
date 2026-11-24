"""Render a sample-level comparison of Skyline MS1 and MS2 light/heavy ratios."""
import math
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from textwrap import fill

RATIO_PLOT = "light-heavy-ratios.png"
SERIES = (
    ("ms1_ratio", "MS1 自动", "#2C689D", -0.19),
    ("ms2_auto_ratio", "MS2 自动", "#B6542F", 0.19),
)


def ordered_samples(rows):
    rows = list(rows)
    if not rows:
        raise ValueError("没有可绘图的样品")
    indices = [row["replicate"].rsplit("_", 1)[-1] for row in rows]
    if all(index.isdecimal() for index in indices):
        numbers = list(map(int, indices))
        if len(set(numbers)) == len(rows):
            return [row for _, row in sorted(zip(numbers, rows))]
    return rows


def _value_label(value, flag, show_numbers):
    if not show_numbers:
        return flag
    if value < 0.001:
        return f"{value:.3g}{flag}"
    return f"{value:.{5 if value < 0.01 else 3}f}{flag}"


def render_ratio_plot(destination, rows, algorithm_name=None, *, updated=False):
    try:
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        from matplotlib.figure import Figure
        from matplotlib.font_manager import FontProperties
        from matplotlib.patches import Patch
        from matplotlib.ticker import FormatStrFormatter, MaxNLocator
    except ImportError as error:
        raise RuntimeError("生成比值图需要 Matplotlib，请安装 requirements.txt 中的依赖。") from error

    rows = ordered_samples(rows)
    custom = (algorithm_name if isinstance(algorithm_name, dict)
              else dict.fromkeys(("ms1", "ms2"), algorithm_name) if algorithm_name else {})
    series = []
    for key, label, color, shift in SERIES:
        level = key[:3]
        name = custom.get(level)
        if name:
            label = f"{level.upper()} {name.removesuffix(f'（{level.upper()}）')}"
        series.append((key, label, color, shift))
    font_dir = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    regular = font_dir / "msyh.ttc"
    heavy = font_dir / "msyhbd.ttc"
    language = (FontProperties(fname=regular) if regular.is_file()
                else FontProperties(family=["Microsoft YaHei", "Noto Sans CJK SC", "DejaVu Sans"]))
    bold = FontProperties(fname=heavy) if heavy.is_file() else language.copy()
    bold.set_weight("bold")
    legend_font = language.copy()
    legend_font.set_size(10)
    ink, muted, grid = "#202D3D", "#4D5D70", "#E5EAF0"
    crowded = len(rows) > 12
    labels = [fill(row["sample"], width=22, break_on_hyphens=False) for row in rows]
    label_lines = max(label.count("\n") for label in labels)
    bottom = (0.30 if crowded else 0.213) + min(label_lines * 0.024, 0.09)

    figure = Figure(figsize=(max(8, min(20, 5.4 + 0.9 * len(rows))), 6.4 if crowded else 5.75),
                    facecolor="white")
    FigureCanvasAgg(figure)
    ax = figure.subplots()
    figure.subplots_adjust(left=0.118, right=0.973, top=0.745, bottom=bottom)
    figure.text(0.118, 0.925, "OXT 轻标／重标面积比", fontproperties=bold, size=21, color=ink)
    subtitle = f"{len(rows)} 针 CSF OXT"
    if not custom or isinstance(algorithm_name, str):
        subtitle += f" · {algorithm_name or 'Skyline 自动积分'}"
    if updated:
        subtitle += " · 积分更新后"
    figure.text(0.118, 0.865, subtitle,
                fontproperties=language, size=11, color=muted)

    maximum = 0
    for key, _, color, shift in series:
        samples = []
        for i, row in enumerate(rows):
            raw = row.get(key)
            value = float(raw) if raw not in (None, "") else None
            x = i + shift
            if value is None or not math.isfinite(value) or value <= 0:
                ax.annotate("—", (x, 0), xytext=(0, 5), textcoords="offset points",
                            ha="center", va="bottom", color=muted, fontproperties=language, fontsize=10)
                continue
            samples.append((x, value))
            maximum = max(maximum, value)
            qc = row.get("qc") or ""
            flag = ""
            if key == "ms1_ratio" and "MS1 RT 超窗" in qc:
                flag = "*"
            if key[:3] in custom and row.get(f"{key[:3]}_integration_status") == "待复核":
                flag += "†"
            elif key == "ms2_auto_ratio" and ("MS2 自动 定量离子缺峰" in qc or "MS2 自动 有定量离子缺峰" in qc):
                flag = "†"
            if value < 0.01:
                ax.scatter(x, value, marker="D", s=20, color=color, zorder=4, clip_on=False)
            ax.annotate(_value_label(value, flag, not crowded), (x, value), xytext=(0, 6),
                        textcoords="offset points", ha="center", va="bottom", color=ink, fontsize=9)
        ax.bar([x for x, _ in samples], [v for _, v in samples], width=0.30, color=color, zorder=3)

    ax.set_xticks(range(len(rows)), labels, fontsize=9 if crowded else 10.5, color=ink,
                  rotation=35 if crowded else 0, ha="right" if crowded else "center",
                  fontproperties=language)
    ax.set_xlim(-0.53, len(rows) - 0.47)
    ax.set_ylim(0, max(1.15, maximum * 1.13))
    ax.set_ylabel("轻标／重标峰面积比（L/H）", fontproperties=language, size=11, color=ink, labelpad=9)
    ax.set_xlabel("样本", fontproperties=language, size=11, color=ink, labelpad=11)
    ax.yaxis.set_major_locator(MaxNLocator(nbins=7, steps=[1, 2, 2.5, 5, 10]))
    ax.yaxis.set_major_formatter(FormatStrFormatter("%.2f"))
    ax.grid(axis="y", color=grid, linewidth=0.75)
    ax.axhline(1, color="#94A2B3", linewidth=0.95, linestyle=(0, (4, 4)), zorder=1)
    ax.set_axisbelow(True)
    ax.tick_params(axis="x", pad=8, length=0)
    ax.tick_params(axis="y", pad=7, length=0, labelsize=9.5, labelcolor=muted)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color("#BCC6D1")
    handles = [Patch(facecolor=color, label=label) for _, label, color, _ in series]
    ax.legend(handles=handles, loc="lower left", bbox_to_anchor=(0.0, 1.03), borderaxespad=0, frameon=False,
              ncols=2, prop=legend_font, handlelength=1.25, columnspacing=2.0, labelcolor=ink)
    legend_note = "† 待复核的试算值或定量离子缺峰" if custom else "† MS2 定量离子缺峰"
    figure.text(0.118, 0.063, f"* MS1 峰 RT 超窗      {legend_note}      — 无可报告的比值",
                fontproperties=language, size=9, color=muted)

    temporary = None
    try:
        with NamedTemporaryFile(dir=destination.parent, prefix=".ratio-", suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            figure.savefig(stream, format="png", dpi=300)
        temporary.replace(destination)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
