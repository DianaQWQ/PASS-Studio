"""Render multi-panel chromatogram integration overview grids (MS1 and MS2)."""
from collections import defaultdict
import csv
import math
import os
from pathlib import Path, PureWindowsPath
from tempfile import NamedTemporaryFile

from inputs import canonical
import label_free
from ms1_boundaries import savitzky_golay
import oxt
from peak_rules import in_range
from ratio_plot import (
    _affix_note, _compact_area, meaningful_target_name,
    ordered_samples, short_sample_labels, strip_common_affixes,
)
from templates import read_json

PEAK_GRID_MS1 = "peak-grid-ms1.png"
PEAK_GRID_MS2 = "peak-grid-ms2.png"
PEAK_GRIDS = {"ms1": PEAK_GRID_MS1, "ms2": PEAK_GRID_MS2}
MAX_PLOT_PX = 14000

_short_sample_labels = short_sample_labels


def _fonts():
    from matplotlib.font_manager import FontProperties

    font_dir = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    regular = font_dir / "msyh.ttc"
    heavy = font_dir / "msyhbd.ttc"
    language = (FontProperties(fname=regular) if regular.is_file()
                else FontProperties(family=["Microsoft YaHei", "Noto Sans CJK SC", "DejaVu Sans"]))
    bold = FontProperties(fname=heavy) if heavy.is_file() else language.copy()
    bold.set_weight("bold")
    return language, bold


def _save_figure(figure, destination, dpi):
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(dir=destination.parent, prefix=".grid-", suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            figure.savefig(stream, format="png", dpi=dpi)
        temporary.replace(destination)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _status_color(status):
    if status == "通过筛查":
        return "#1E293B"
    if status == "手动更新":
        return "#0F766E"
    if status == "无候选窗口":
        return "#B91C1C"
    return "#B45309"


def _float_or_none(value):
    if value in (None, "", "#N/A", "NA"):
        return None
    parsed = float(value)
    return parsed if math.isfinite(parsed) else None


def _plan_label_free_grid(rows, *, single_target):
    """Return (ncols, nrows, slots) with None placeholders for empty cells."""
    if single_target:
        n_panels = len(rows)
        if n_panels <= 3:
            ncols = max(1, n_panels)
        elif n_panels == 4:
            ncols = 2
        elif n_panels <= 6:
            ncols = 3
        elif n_panels <= 12:
            ncols = 4
        elif n_panels <= 25:
            ncols = 5
        else:
            ncols = 6
        nrows = math.ceil(n_panels / ncols)
        slots = list(rows) + [None] * (nrows * ncols - n_panels)
        return ncols, nrows, slots

    by_target = []
    seen = {}
    for row in rows:
        tid = row["target_id"]
        if tid not in seen:
            seen[tid] = []
            by_target.append((tid, seen[tid]))
        seen[tid].append(row)
    n_samples = max(len(group) for _, group in by_target)

    if n_samples == 1:
        ncols = min(4, len(rows))
        nrows = math.ceil(len(rows) / ncols)
        return ncols, nrows, list(rows) + [None] * (nrows * ncols - len(rows))
    if n_samples == 2:
        ncols = 4 if len(rows) >= 4 else 2
        nrows = math.ceil(len(rows) / ncols)
        return ncols, nrows, list(rows) + [None] * (nrows * ncols - len(rows))
    if n_samples in (3, 4):
        ncols = n_samples
    else:
        max_cols = 9 if n_samples > 12 else 8
        rows_per_target = math.ceil(n_samples / max_cols)
        ncols = math.ceil(n_samples / rows_per_target)

    slots = []
    for _, group in by_target:
        slots.extend(group)
        rem = len(group) % ncols
        if rem:
            slots.extend([None] * (ncols - rem))
    nrows = len(slots) // ncols
    return ncols, nrows, slots


def render_label_free_peak_grid(destination, level, xic_path, quant_rows, *,
                                review_picks=None, algorithm_name=None, updated=False, target_id=None):
    """Render a grid of (target, sample) chromatograms with SG curve and saved integration bounds."""
    try:
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        from matplotlib.figure import Figure
        from matplotlib.ticker import FuncFormatter, MaxNLocator
    except ImportError as error:
        raise RuntimeError("生成积分峰形图需要 Matplotlib，请安装 requirements.txt 中的依赖。") from error

    rows = list(quant_rows)
    if target_id:
        rows = [row for row in rows if row.get("target_id") == target_id]
        if not rows:
            raise ValueError(f"找不到靶标：{target_id}")
    if not rows:
        raise ValueError("没有可绘图的定量记录")
    xic_path = Path(xic_path)
    if not xic_path.is_file():
        raise ValueError(f"缺少色谱文件：{xic_path.name}")

    only_precursors = (
        {(canonical(row["sequence"]), int(row["charge"])) for row in rows}
        if target_id else None
    )
    traces, _ = label_free.read_chromatograms(xic_path, only_precursors=only_precursors)
    language, bold = _fonts()
    is_ms1 = level == "ms1"
    prefix = "ms1" if is_ms1 else "ms2"

    target_ids = list(dict.fromkeys(row["target_id"] for row in rows))
    single_target = bool(target_id) or len(target_ids) == 1
    sample_names = list(dict.fromkeys(row["sample"] for row in rows))
    short_map, common_pre, common_suf = strip_common_affixes(sample_names, max_len=18)
    affix_text = _affix_note(common_pre, common_suf)
    n_samples = len(sample_names)
    n_targets = len(target_ids)

    ncols, nrows, slots = _plan_label_free_grid(rows, single_target=single_target)

    panel_w = 4.15 if single_target else (3.85 if ncols >= 7 else 4.15)
    panel_h = 2.75 if single_target else 2.60
    header_in = 1.25
    footer_in = 0.42
    fig_w = max(8.5, ncols * panel_w + 0.65)
    fig_h = max(4.4, nrows * panel_h + header_in + footer_in)
    base_dpi = 175 if single_target else (165 if nrows <= 10 else 150)
    dpi = max(72, min(base_dpi, int(MAX_PLOT_PX / max(fig_w, fig_h))))

    figure = Figure(figsize=(fig_w, fig_h), facecolor="white")
    FigureCanvasAgg(figure)
    axes = figure.subplots(nrows, ncols, squeeze=False)

    top_margin = 1.0 - header_in / fig_h
    bottom_margin = footer_in / fig_h
    left_margin = max(0.025, min(0.055, 0.55 / fig_w))
    right_margin = 1.0 - max(0.012, min(0.025, 0.25 / fig_w))
    figure.subplots_adjust(
        left=left_margin, right=right_margin, top=top_margin, bottom=bottom_margin,
        wspace=0.20 if single_target else 0.22,
        hspace=0.46 if single_target else 0.48,
    )

    route_label = "MS1 (M)" if is_ms1 else "MS2 (Top-N 碎片合成)"
    algo_text = f" · {algorithm_name}" if algorithm_name else ""
    upd_text = " · 积分更新后" if updated else ""
    if single_target:
        first = rows[0]
        pname0 = meaningful_target_name(first.get("protein_name"), first["target_id"])
        name_part = f" · {pname0}" if pname0 else ""
        mod_tag = " [氧化]" if "氧化" in (first.get("mod_note") or "") else ""
        main_title = f"{first['target_id']}{name_part} · {first.get('sequence', '')} ({first.get('charge', '')}+){mod_tag} · {route_label} 积分峰形（{len(rows)} 针）{algo_text}{upd_text}"
    else:
        main_title = f"{route_label} 积分峰形总览（{n_targets} 前体 × {n_samples} 针）{algo_text}{upd_text}"
    subtitle = "蓝线：Savitzky–Golay 平滑色谱    灰虚线：原始色谱    浅蓝填充与黑虚线：实际积分区间    标题色：深灰=通过 / 橙=待复核 / 红=无窗口 / 青=手调更新"
    if affix_text:
        subtitle += f"    样本名省略：{affix_text}"

    figure.text(
        0.5, 1.0 - 0.34 / fig_h, main_title,
        fontproperties=bold, size=13.5 if single_target else 14.5, color="#1E293B", ha="center", va="center",
    )
    figure.text(
        0.5, 1.0 - 0.72 / fig_h, subtitle,
        fontproperties=language, size=8.5, color="#4D5D70", ha="center", va="center",
    )

    legend_shown = False
    for idx, row in enumerate(slots):
        ax = axes[idx // ncols][idx % ncols]
        if row is None:
            ax.set_visible(False)
            continue
        tid = row["target_id"]
        rep = row["replicate"]
        short_s = short_map.get(row["sample"], row["sample"])
        cseq = canonical(row["sequence"])
        z = int(row["charge"])
        fname = PureWindowsPath(row["path"]).name if row.get("path") else f"{rep}.d"

        items = traces.get((fname, cseq, z), ())
        items = [tr for tr in items if (tr["fragment"] == "precursor") == is_ms1]
        aligned = label_free._align_composite(items) if items else None

        start_rt = _float_or_none(row.get(f"{prefix}_start"))
        end_rt = _float_or_none(row.get(f"{prefix}_end"))
        area = _float_or_none(row.get(f"{prefix}_area"))
        exp_rt = _float_or_none(row.get("expected_rt"))
        status = row.get(f"{prefix}_integration_status") or ""
        pick = (review_picks or {}).get(f"{tid}|{rep}") or {}
        sg_pts = pick.get("smoothing_points") or 9

        if start_rt is not None and end_rt is not None and end_rt > start_rt:
            win_text = f"[{start_rt:.2f}–{end_rt:.2f}]"
            area_text = f"  A={_compact_area(area)}" if area is not None and area > 0 else "  A=0"
        else:
            win_text = "[无窗口]"
            area_text = ""

        title_color = _status_color(status)
        if single_target:
            panel_title = f"{short_s}  {win_text}{area_text}"
        else:
            pname = meaningful_target_name(row.get("protein_name"), tid)
            if pname:
                short_p = pname if len(pname) <= 12 else pname[:11] + "…"
                target_tag = f"{short_p} ({tid})"
            else:
                target_tag = tid
            panel_title = f"{target_tag} · {short_s} {win_text}{area_text}"
        ax.set_title(
            panel_title,
            fontproperties=bold, fontsize=8.8 if single_target else 7.6, color=title_color, pad=5,
        )

        if aligned is None:
            ax.text(0.5, 0.5, "无色谱数据", transform=ax.transAxes, ha="center", va="center",
                    fontproperties=language, fontsize=9, color="#64748B")
            ax.set_xticks([])
            ax.set_yticks([])
            continue

        times_s, raw = aligned
        sm = savitzky_golay(raw, sg_pts) if len(raw) >= 9 else list(raw)

        if start_rt is not None and end_rt is not None and end_rt > start_rt:
            width_min = end_rt - start_rt
            pad_min = max(width_min * 0.65, 0.14)
            view_low = (start_rt - pad_min) * 60.0
            view_high = (end_rt + pad_min) * 60.0
        elif exp_rt is not None:
            view_low = (exp_rt - 0.35) * 60.0
            view_high = (exp_rt + 0.35) * 60.0
        else:
            view_low, view_high = times_s[0], times_s[-1]

        reg = in_range(times_s, view_low, view_high)
        if len(reg) < 2:
            reg = range(len(times_s))

        ts_min = [times_s[i] / 60.0 for i in reg]
        raw_vis = [raw[i] for i in reg]
        sm_vis = [sm[i] for i in reg]

        ax.plot(ts_min, raw_vis, color="#94A3B8", lw=0.75, ls=":", alpha=0.85,
                label="原始色谱" if not legend_shown else None, zorder=2)
        ax.plot(ts_min, sm_vis, color="#1D3F8A", lw=1.55,
                label="SG 平滑" if not legend_shown else None, zorder=3)

        if start_rt is not None and end_rt is not None and end_rt > start_rt:
            ax.axvspan(start_rt, end_rt, color="#92CADF", alpha=0.25, zorder=1)
            ax.axvline(start_rt, color="#1E293B", lw=1.05, ls="--", zorder=4)
            ax.axvline(end_rt, color="#1E293B", lw=1.05, ls="--", zorder=4)

        ymax = max(max(sm_vis, default=1.0), max(raw_vis, default=1.0), 1.0)
        ymin = min(0.0, min(sm_vis, default=0.0))
        ax.set_ylim(min(ymin * 1.08, -0.03 * ymax), ymax * 1.12)
        ax.set_xlim(ts_min[0], ts_min[-1])
        ax.xaxis.set_major_locator(MaxNLocator(nbins=4))
        ax.yaxis.set_major_locator(MaxNLocator(nbins=4))
        ax.yaxis.set_major_formatter(FuncFormatter(_compact_area))
        ax.axhline(0, color="#CBD5E1", lw=0.6, zorder=1)
        ax.grid(color="#E2E8F0", lw=0.55)
        ax.set_axisbelow(True)
        ax.tick_params(labelsize=7.5 if single_target else 7.0, colors="#475569", length=2, pad=2)
        for spine in ("top", "right"):
            ax.spines[spine].set_color("#CBD5E1")
            ax.spines[spine].set_linewidth(0.7)
        for spine in ("left", "bottom"):
            ax.spines[spine].set_color("#94A3B8")
            ax.spines[spine].set_linewidth(0.8)
        if not legend_shown:
            legend_font = language.copy()
            legend_font.set_size(7.0)
            ax.legend(loc="upper left", frameon=True, facecolor="white", framealpha=0.85,
                      edgecolor="#CBD5E1", prop=legend_font, handlelength=1.4)
            legend_shown = True

    _save_figure(figure, Path(destination), dpi)


def _read_oxt_xics_by_sample(xic_path, level):
    """Read OXT chromatograms.tsv grouped by (file_name, label) -> summed trace."""
    csv.field_size_limit(max(csv.field_size_limit(), 5_000_000))
    by_sample = defaultdict(lambda: defaultdict(list))
    with Path(xic_path).open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream, delimiter="\t"):
            if row.get("PrecursorCharge") != "1" or row.get("ProductCharge", "1") != "1":
                continue
            label = row.get("IsotopeLabelType")
            if label not in oxt.LABELS:
                continue
            frag = row.get("FragmentIon", "")
            if level == "ms1" and frag != "precursor":
                continue
            if level == "ms2" and frag == "precursor":
                continue
            fname = PureWindowsPath(row["FileName"]).name
            ts = [float(x) * 60.0 for x in row["Times"].split(",") if x]
            ys = [float(x) for x in row["Intensities"].split(",") if x]
            if len(ts) == len(ys) and len(ts) >= 2:
                by_sample[fname][label].append(dict(fragment=frag, times=ts, intensities=ys))
    return by_sample


def render_oxt_peak_grid(destination, level, xic_path, quant_rows, *,
                         algorithm_name=None, updated=False):
    """Render per-sample light & heavy chromatogram integration grid for OXT runs."""
    try:
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        from matplotlib.figure import Figure
        from matplotlib.ticker import FuncFormatter, MaxNLocator
    except ImportError as error:
        raise RuntimeError("生成积分峰形图需要 Matplotlib，请安装 requirements.txt 中的依赖。") from error

    rows = ordered_samples(quant_rows)
    xic_path = Path(xic_path)
    if not xic_path.is_file():
        raise ValueError(f"缺少色谱文件：{xic_path.name}")

    by_sample = _read_oxt_xics_by_sample(xic_path, level)
    language, bold = _fonts()
    route = "ms1" if level == "ms1" else "ms2_auto"

    sample_names = [row["sample"] for row in rows]
    short_map, common_pre, common_suf = strip_common_affixes(sample_names, max_len=20)
    affix_text = _affix_note(common_pre, common_suf)

    n_panels = len(rows)
    ncols = min(5 if n_panels > 12 else 4, max(1, n_panels))
    nrows = math.ceil(n_panels / ncols)
    header_in = 1.25
    footer_in = 0.42
    fig_w = max(8.5, ncols * 4.25 + 0.65)
    fig_h = max(4.4, nrows * 2.8 + header_in + footer_in)
    base_dpi = 165 if nrows <= 10 else 145
    dpi = max(72, min(base_dpi, int(MAX_PLOT_PX / max(fig_w, fig_h))))

    figure = Figure(figsize=(fig_w, fig_h), facecolor="white")
    FigureCanvasAgg(figure)
    axes = figure.subplots(nrows, ncols, squeeze=False)
    figure.subplots_adjust(
        left=max(0.028, min(0.055, 0.55 / fig_w)),
        right=1.0 - max(0.012, min(0.025, 0.25 / fig_w)),
        top=1.0 - header_in / fig_h,
        bottom=footer_in / fig_h,
        wspace=0.22, hspace=0.46,
    )

    algo_text = f" · {algorithm_name}" if algorithm_name else ""
    upd_text = " · 积分更新后" if updated else ""
    subtitle = "蓝线/蓝虚线：轻标 SG 平滑及边界    红橙线/红虚线：重标 SG 平滑及边界"
    if affix_text:
        subtitle += f"    样本名省略：{affix_text}"
    figure.text(
        0.5, 1.0 - 0.34 / fig_h,
        f"OXT {level.upper()} 轻/重标积分峰形总览（{n_panels} 针）{algo_text}{upd_text}",
        fontproperties=bold, size=14, color="#1E293B", ha="center", va="center",
    )
    figure.text(
        0.5, 1.0 - 0.72 / fig_h, subtitle,
        fontproperties=language, size=8.5, color="#4D5D70", ha="center", va="center",
    )

    legend_shown = False
    for idx in range(nrows * ncols):
        ax = axes[idx // ncols][idx % ncols]
        if idx >= n_panels:
            ax.set_visible(False)
            continue
        row = rows[idx]
        fname = PureWindowsPath(row["path"]).name if row.get("path") else f"{row['replicate']}.d"
        status = row.get(f"{level}_integration_status") or ""
        ratio_val = _float_or_none(row.get(f"{route}_ratio"))
        ratio_text = f"L/H={ratio_val:.3f}" if ratio_val is not None else "L/H=—"
        short_s = short_map.get(row["sample"], row["sample"])
        ax.set_title(f"{short_s} · {ratio_text}", fontproperties=bold, fontsize=8.5,
                     color=_status_color(status), pad=5)

        bounds_all = []
        for label in oxt.LABELS:
            s = _float_or_none(row.get(f"{route}_{label}_start"))
            e = _float_or_none(row.get(f"{route}_{label}_end"))
            if s is not None and e is not None and e > s:
                bounds_all.append((s, e))
        if bounds_all:
            lo = min(b[0] for b in bounds_all)
            hi = max(b[1] for b in bounds_all)
            pad = max((hi - lo) * 0.65, 0.14)
            view_low, view_high = (lo - pad) * 60.0, (hi + pad) * 60.0
        else:
            exp_rt = _float_or_none(row.get("expected_rt")) or 22.6
            view_low, view_high = (exp_rt - 0.35) * 60.0, (exp_rt + 0.35) * 60.0

        ymax = 1.0
        ymin = 0.0
        has_any = False
        for label, color, name_cn in (("light", "#2C689D", "轻标"), ("heavy", "#B6542F", "重标")):
            items = by_sample.get(fname, {}).get(label, [])
            if level == "ms1":
                items = items[:1]
            aligned = label_free._align_composite(items) if items else None
            if aligned is None:
                continue
            has_any = True
            ts_s, raw = aligned
            sm = savitzky_golay(raw) if len(raw) >= 9 else list(raw)
            reg = in_range(ts_s, view_low, view_high)
            if len(reg) < 2:
                reg = range(len(ts_s))
            ts_m = [ts_s[i] / 60.0 for i in reg]
            sm_v = [sm[i] for i in reg]
            ymax = max(ymax, max(sm_v, default=1.0))
            ymin = min(ymin, min(sm_v, default=0.0))
            ax.plot(ts_m, sm_v, color=color, lw=1.4, label=name_cn if not legend_shown else None, zorder=3)
            s = _float_or_none(row.get(f"{route}_{label}_start"))
            e = _float_or_none(row.get(f"{route}_{label}_end"))
            if s is not None and e is not None and e > s:
                ax.axvspan(s, e, color=color, alpha=0.10, zorder=1)
                ax.axvline(s, color=color, lw=0.95, ls="--", alpha=0.85, zorder=4)
                ax.axvline(e, color=color, lw=0.95, ls="--", alpha=0.85, zorder=4)

        if not has_any:
            ax.text(0.5, 0.5, "无色谱数据", transform=ax.transAxes, ha="center", va="center",
                    fontproperties=language, fontsize=9, color="#64748B")
            ax.set_xticks([])
            ax.set_yticks([])
            continue
        ax.set_ylim(min(ymin * 1.08, -0.03 * ymax), ymax * 1.12)
        ax.set_xlim(view_low / 60.0, view_high / 60.0)
        ax.xaxis.set_major_locator(MaxNLocator(nbins=4))
        ax.yaxis.set_major_locator(MaxNLocator(nbins=4))
        ax.yaxis.set_major_formatter(FuncFormatter(_compact_area))
        ax.grid(color="#E2E8F0", lw=0.55)
        ax.set_axisbelow(True)
        ax.tick_params(labelsize=7.2, colors="#475569", length=2, pad=2)
        if not legend_shown:
            legend_font = language.copy()
            legend_font.set_size(7.2)
            ax.legend(loc="upper left", frameon=True, facecolor="white", framealpha=0.85,
                      edgecolor="#CBD5E1", prop=legend_font, handlelength=1.4)
            legend_shown = True

    _save_figure(figure, Path(destination), dpi)


def render_peak_grid_for_run(run, run_folder, level, destination, *, quant_rows=None, updated=False, target_id=None):
    """Dispatch peak-grid rendering for either label_free or oxt runs."""
    if level not in PEAK_GRIDS:
        raise ValueError(f"不支持的级别：{level}")
    run_folder = Path(run_folder)
    xic_path = run_folder / level / "chromatograms.tsv"
    if quant_rows is None:
        with (run_folder / "quantification.csv").open(encoding="utf-8-sig", newline="") as stream:
            quant_rows = list(csv.DictReader(stream))
    algo_name = (run.get("integration_algorithms") or {}).get(level, {}).get("name")
    if run.get("workflow") == "label_free":
        review_path = run_folder / level / "integration-review.json"
        review_picks = read_json(review_path) if review_path.is_file() else {}
        render_label_free_peak_grid(
            destination, level, xic_path, quant_rows,
            review_picks=review_picks, algorithm_name=algo_name, updated=updated, target_id=target_id,
        )
    elif run.get("workflow") == "oxt":
        render_oxt_peak_grid(
            destination, level, xic_path, quant_rows,
            algorithm_name=algo_name, updated=updated,
        )
    else:
        raise ValueError("积分峰形图仅适用于双路定量任务")
