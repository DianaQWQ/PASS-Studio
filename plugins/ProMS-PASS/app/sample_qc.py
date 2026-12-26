"""Per-sample quality plots from a verified matrix of linear intensities."""

import csv
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.legend_handler import HandlerTuple
from matplotlib.patches import Patch
from matplotlib.text import Text
import numpy as np

from app.paper_style import apply_mpl, apply_prism_bar_axes
from app.proteomics import PipelineError

GROUP_COLORS = ("#2166AC", "#D6604D")


def draw_sample_qc(qc, kind, folder: Path, settings):
    """Export the exact plotting values and the figure to a fresh directory."""
    matrix = qc.matrix
    positive = np.isfinite(matrix) & (matrix > 0)
    detected = positive.sum(axis=0)
    zeros = (matrix == 0).sum(axis=0)
    missing = (~np.isfinite(matrix)).sum(axis=0)
    total = len(matrix)
    colors = [GROUP_COLORS[group == qc.control] for group in qc.groups]
    positions = np.arange(len(qc.samples))
    data_file = folder / "plot_data.csv"
    with data_file.open("x", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        if kind == "sample_detection":
            writer.writerow(("sample", "group", "source_features", "detected",
                             "zero", "missing", "detected_percent"))
            writer.writerows((sample, group, total, int(d), int(z), int(m), 100 * d / total)
                             for sample, group, d, z, m in zip(qc.samples, qc.groups, detected, zeros, missing))
        else:
            writer.writerow(("feature_id", "gene", "sample", "group", "intensity", "log10_intensity"))
            for column, (sample, group) in enumerate(zip(qc.samples, qc.groups)):
                rows = np.flatnonzero(positive[:, column])
                values = matrix[rows, column]
                writer.writerows((qc.ids[row], qc.genes[row], sample, group, value, logged)
                                 for row, value, logged in zip(rows, values, np.log10(values)))

    dpi = int(float(settings["dpi"]))
    fig, ax = plt.subplots(figsize=(float(settings["width_in"]), float(settings["height_in"])), dpi=dpi)
    try:
        if kind == "intensity_boxplot":
            available = np.flatnonzero(detected)
            if not len(available):
                raise PipelineError("强度箱线图需要至少一个有限正值。")
            plots = [np.log10(matrix[positive[:, i], i]) for i in available]
            boxes = ax.boxplot(plots, positions=available, patch_artist=True,
                               widths=0.56, manage_ticks=False,
                               medianprops={"color": "#222222"},
                               flierprops={"markersize": 2, "alpha": 0.25})
            for box, i in zip(boxes["boxes"], available):
                box.set_facecolor(colors[i])
                box.set_alpha(0.66)
            labels = [f"{sample}\nn={n:,}" for sample, n in zip(qc.samples, detected)]
            ax.set_ylabel(f"log10 · {qc.metadata['intensity_label']}")
        else:
            # The same total per sample includes zero and missing values.
            study_colors = ("#F94040", "#90BFF9")
            fills = [study_colors[group == qc.control] for group in qc.groups]
            zero_fill, missing_fill = "#E3E6EA", "#9EA8B4"
            ax.bar(positions, detected, color=fills, width=0.67)
            ax.bar(positions, zeros, bottom=detected, color=zero_fill, width=0.67)
            ax.bar(positions, missing, bottom=detected + zeros, color=missing_fill, width=0.67)
            ax.bar_label(ax.containers[0], labels=[str(n) for n in detected],
                         label_type="edge", color="black", padding=-10, fontweight="bold")
            for annotation, count in zip(ax.texts, detected):
                if count < total * 0.07:
                    annotation.set_position((0, 2))
                    annotation.set_verticalalignment("bottom")
            labels = qc.samples
            ax.set_ylabel("Count")
            ax.set_ylim(0, total * 1.12)
            ax.legend(
                [tuple(Patch(facecolor=fill) for fill in study_colors),
                 Patch(facecolor=zero_fill), Patch(facecolor=missing_fill)],
                ["Detected", "Zero", "Missing"],
                handler_map={tuple: HandlerTuple(ndivide=None, pad=0)},
                loc="upper center", bbox_to_anchor=(0.5, -0.27), ncols=3, frameon=False,
            )
        ax.set_title(settings["title"] or ("样本强度箱线图" if kind == "intensity_boxplot" else "样本检出数柱状图"))
        ax.set_xticks(positions, labels)
        for tick, color in zip(ax.get_xticklabels(), colors):
            tick.set_color(color)
        if any(len(sample) > 12 for sample in qc.samples):
            plt.setp(ax.get_xticklabels(), rotation=25, ha="right")
        ax.spines[["top", "right"]].set_visible(False)
        ax.grid(axis="y", color="#E4E7EC", linewidth=0.6)
        ax.set_axisbelow(True)
        for item in fig.findobj(Text):
            item.set_fontfamily(["Arial", "Microsoft YaHei", "DejaVu Sans"])
            item.set_fontsize(float(settings["font_size"]))
        apply_mpl(fig)
        if kind == "sample_detection":
            apply_prism_bar_axes(ax)
        fig.tight_layout()
        if kind == "sample_detection":
            bounds = ax.get_position()
            max_step_mm = min(10.2, 6.8 / 0.67)
            max_width = max_step_mm * (ax.get_xlim()[1] - ax.get_xlim()[0]) / (25.4 * fig.get_figwidth())
            width = min(bounds.width, max_width)
            ax.set_position([bounds.x0 + (bounds.width - width) / 2, bounds.y0, width, bounds.height])
        outputs = {ext: folder / f"graph.{ext}" for ext in ("png", "pdf", "svg")}
        for ext, path in outputs.items():
            with path.open("xb") as handle:
                fig.savefig(handle, format=ext, dpi=dpi)
    finally:
        plt.close(fig)
    qc.verify()
    return data_file, outputs, {
        **qc.metadata, "case_group": qc.case, "control_group": qc.control,
        "features_used": str(int(positive.any(axis=1).sum())) if kind == "intensity_boxplot" else str(total),
        "plotted_rows": str(int(positive.sum())) if kind == "intensity_boxplot" else str(len(qc.samples)),
        "plot_denominator": str(total),
    }
