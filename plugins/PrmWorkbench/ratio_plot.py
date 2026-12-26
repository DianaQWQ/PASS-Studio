"""Render a sample-level comparison of Skyline MS1 and MS2 light/heavy ratios."""
import math
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from textwrap import fill
from label_free import manually_deleted

RATIO_PLOT = "light-heavy-ratios.png"
AREA_PLOT = "peak-areas.png"
SERIES = (
    ("ms1_ratio", "MS1 自动", "#2C689D", -0.19),
    ("ms2_auto_ratio", "MS2 自动", "#B6542F", 0.19),
)
AREA_SERIES = (
    ("ms1_area", "MS1 (M) 面积", "#2C689D", -0.19),
    ("ms2_area", "MS2 碎片面积和", "#B6542F", 0.19),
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


PAIRED_AREAS = {"light-area": "light-areas.png", "heavy-area": "heavy-areas.png"}


def render_paired_areas(folder, rows, *, updated=False):
    rows = list(rows)
    for key, name in PAIRED_AREAS.items():
        render_ratio_plot(folder / name, rows, updated=updated, isotope=key.split("-")[0])


def render_ratio_plot(destination, rows, algorithm_name=None, *, updated=False, isotope=None):
    """Two acquisition levels per panel. Each injection keeps its own color and value."""
    import re
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure
    from matplotlib.font_manager import FontProperties
    from matplotlib.ticker import FuncFormatter, MaxNLocator
    rows = ordered_samples(rows)
    title = {None: "轻标 / 重标面积比", "light": "轻标净峰面积", "heavy": "重标净峰面积"}[isotope]
    suffix = f"{isotope}_area" if isotope else "ratio"
    fonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    font = FontProperties(fname=fonts / "msyh.ttc") if (fonts / "msyh.ttc").exists() else FontProperties()
    bold = font.copy()
    bold.set_weight("bold")
    ink, muted = "#18314B", "#52677C"
    colors = ["#2473A6", "#D16A34", "#148479", "#8056AD", "#BA485B", "#95702A",
              "#4460A3", "#5E8937", "#B55593", "#417D90", "#A7502B", "#686781"]
    names = []
    for row in rows:
        match = re.search(r"_CSF_OXT_(WT|mut)_(?:female|male)_(.+?)_PRM_", row["replicate"])
        names.append(" ".join(match.groups()) if match else row["sample"])
    names = [name if names.count(name) == 1 else f"{name} ({i+1})" for i,name in enumerate(names)]
    panels = math.ceil(len(rows)/12)
    per = math.ceil(len(rows)/panels)
    width = max(8.6, 3.2 + 1.15*per)
    height = 1.35 + 4.9*panels
    fig = Figure(figsize=(width, height), facecolor="white")
    FigureCanvasAgg(fig)
    fig.text(.11, 1-.46/height, "OXT   " + title, fontproperties=bold, size=19, color=ink)
    fig.text(.11, 1-.79/height, f"{len(rows)} 针样本  ·  按质谱级别分组" + ("  ·  积分更新后" if updated else ""),
             fontproperties=font, size=10, color=muted)
    def read(row, route):
        raw = row.get(f"{route}_{suffix}")
        val = float(raw) if raw not in (None,"") else None
        return val if val is not None and math.isfinite(val) and val > 0 else None
    routes = ("ms1","ms2_auto")
    ymax = max((read(row,route) or 0) for row in rows for route in routes) or 1
    for panel in range(panels):
        start = panel*per
        block = rows[start:start+per]
        ax = fig.add_axes([.11, 1-(5.36+4.9*panel)/height, .855, 3.42/height])
        pitch = min(.285, .78/len(block))
        for i,row in enumerate(block):
            color = colors[i]
            x = [k + (i-(len(block)-1)/2)*pitch for k in (0,1)]
            vals = [read(row,route) for route in routes]
            ax.bar(x,[v or 0 for v in vals],width=pitch*.83,color=color,zorder=3,
                   label=fill(names[start+i],width=26,max_lines=2,placeholder='…'))
            for pos,v,level in zip(x, vals, ('ms1','ms2')):
                flag = '†' if row.get(level+'_integration_status')=='待复核' else ''
                value = '—' if v is None else (f'{v:,.1f}{flag}' if isotope and v>=1 else _value_label(v,flag,True))
                ax.annotate(value,(pos,v or 0),xytext=(0,5),textcoords='offset points',
                            ha='center',va='bottom',fontsize=9 if per<=5 else 8,
                            rotation=90 if per>5 else 0,color=ink)
        ax.set(xlim=(-.5,1.5),ylim=(0,ymax*(1.42 if per>5 else 1.2)))
        ax.set_xticks([0,1],["MS1","MS2"],fontsize=12,color=ink,fontweight="bold")
        ax.set_ylabel("净峰面积" if isotope else "轻标 / 重标（L/H）",fontproperties=font,size=11,labelpad=10,color=ink)
        ax.yaxis.set_major_locator(MaxNLocator(nbins=6))
        if isotope:
            ax.yaxis.set_major_formatter(FuncFormatter(_compact_area))
        ax.set_axisbelow(True)
        ax.grid(axis="y",color="#E0E8F0",lw=.75)
        ax.tick_params(length=0,pad=8,axis='both')
        ax.tick_params(axis='y',labelsize=9,colors=muted)
        ax.spines[['left','right','top']].set_visible(False)
        ax.spines['bottom'].set_color('#AFC1D1')
        ax.legend(loc="lower center",bbox_to_anchor=(.5,1.01),ncols=min(6 if per>6 else 3,len(block)),
                  frameon=False,prop=font,handlelength=1.15,labelcolor=ink)
    fig.text(.11,.21/height,"† 待复核      — 无可报告值      每根柱代表一针样本",fontproperties=font,size=9,color=muted)
    _save_area_figure(fig,Path(destination),min(220,max(75,int(14000/height))))




def strip_common_affixes(sample_names, *, max_len=18):
    """Strip common delimiter-separated prefix/suffix across sample names."""
    names = list(dict.fromkeys(sample_names))
    if len(names) <= 1:
        return {n: (n if len(n) <= max_len else n[-max_len:]) for n in names}, "", ""
    for sep in ("_", "-"):
        tokens = [n.split(sep) for n in names]
        if not all(len(t) > 1 for t in tokens):
            continue
        min_len = min(len(t) for t in tokens)
        prefix = 0
        while prefix < min_len - 1 and len({t[prefix] for t in tokens}) == 1:
            prefix += 1
        suffix = 0
        while suffix < min_len - prefix - 1 and len({t[len(t) - 1 - suffix] for t in tokens}) == 1:
            suffix += 1
        if prefix or suffix:
            mapping = {}
            for name, tok in zip(names, tokens):
                core = sep.join(tok[prefix:len(tok) - suffix if suffix else len(tok)])
                mapping[name] = core or name
            if len(set(mapping.values())) == len(names):
                pre_text = sep.join(tokens[0][:prefix]) + sep if prefix else ""
                suf_text = sep + sep.join(tokens[0][len(tokens[0]) - suffix:]) if suffix else ""
                return mapping, pre_text, suf_text
    return {n: (n if len(n) <= max_len else n[:max_len - 1] + "…") for n in names}, "", ""


def short_sample_labels(sample_names, *, max_len=18):
    mapping, _, _ = strip_common_affixes(sample_names, max_len=max_len)
    return mapping


def meaningful_target_name(protein_name, target_id=""):
    """Return a clean display name from CSV External ID/protein_name unless it is blank or a bare row index."""
    name = (protein_name or "").strip()
    if not name or name == target_id or name.isdecimal():
        return ""
    return name


def _affix_note(prefix, suffix):
    if prefix and suffix:
        return f"{prefix}…{suffix}"
    if prefix:
        return f"{prefix}…"
    if suffix:
        return f"…{suffix}"
    return ""


def _compact_area(value, _pos=None):
    if value == 0:
        return "0"
    abs_v = abs(value)
    if abs_v >= 1e6:
        text = f"{value / 1e6:.2f}".rstrip("0").rstrip(".")
        return f"{text}M"
    if abs_v >= 1e3:
        text = f"{value / 1e3:.1f}".rstrip("0").rstrip(".")
        return f"{text}k"
    return f"{value:.0f}" if abs_v >= 10 else f"{value:.2g}"


def _area_bar_label(value, flag, show_numbers):
    if not show_numbers:
        return flag
    return f"{_compact_area(value)}{flag}"


def render_area_plot(destination, rows, algorithm_name=None, *, updated=False, target_id=None):
    """Render per-target grouped bar charts of MS1 (M) and MS2 (Top-N) integrated peak areas."""
    try:
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        from matplotlib.figure import Figure
        from matplotlib.font_manager import FontProperties
        from matplotlib.patches import Patch
        from matplotlib.ticker import FuncFormatter, MaxNLocator
    except ImportError as error:
        raise RuntimeError("生成面积图需要 Matplotlib，请安装 requirements.txt 中的依赖。") from error

    rows = list(rows)
    if not rows:
        raise ValueError("没有可绘图的定量结果")
    rows = [row for row in rows if not all(manually_deleted(row, level) for level in ("ms1", "ms2"))
            and (not target_id or target_id == (row.get("target_id") or f"{row.get('sequence', '')}_z{row.get('charge', '')}"))]
    if not rows:
        figure = Figure(figsize=(8.5, 3.2), facecolor="white")
        FigureCanvasAgg(figure)
        font_path = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / "msyh.ttc"
        font = FontProperties(fname=font_path) if font_path.is_file() else FontProperties(family="Microsoft YaHei")
        figure.text(0.5, 0.5, "无可展示的定量前体", fontproperties=font, ha="center", va="center", size=13)
        _save_area_figure(figure, Path(destination), 175)
        return

    targets_order = []
    by_target = {}
    sample_order = []
    seen_samples = set()
    for row in rows:
        tid = row.get("target_id") or f"{row.get('sequence', '')}_z{row.get('charge', '')}"
        if target_id and tid != target_id:
            continue
        if tid not in by_target:
            targets_order.append(tid)
            by_target[tid] = []
        by_target[tid].append(row)
        rep = row["replicate"]
        if rep not in seen_samples:
            seen_samples.add(rep)
            sample_order.append((rep, row["sample"]))
    if not targets_order:
        raise ValueError(f"找不到靶标：{target_id}")

    custom = (algorithm_name if isinstance(algorithm_name, dict)
              else dict.fromkeys(("ms1", "ms2"), algorithm_name) if algorithm_name else {})
    series = []
    for key, label, color, shift in AREA_SERIES:
        level = key[:3]
        if all(manually_deleted(row, level) for row in rows):
            continue
        name = custom.get(level)
        if name:
            clean = name.removesuffix(f"（{level.upper()}）")
            label = f"{label} · {clean}"
        series.append((key, label, color, shift))

    font_dir = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    regular = font_dir / "msyh.ttc"
    heavy = font_dir / "msyhbd.ttc"
    language = (FontProperties(fname=regular) if regular.is_file()
                else FontProperties(family=["Microsoft YaHei", "Noto Sans CJK SC", "DejaVu Sans"]))
    bold = FontProperties(fname=heavy) if heavy.is_file() else language.copy()
    bold.set_weight("bold")
    legend_font = language.copy()
    legend_font.set_size(9.5)
    ink, muted, grid = "#202D3D", "#4D5D70", "#E5EAF0"

    n_targets = len(targets_order)
    n_samples = len(sample_order)
    if n_targets == 1:
        ncols = 1
    elif n_samples >= 22:
        ncols = 1
    elif n_samples >= 8:
        ncols = 2
    else:
        ncols = 2 if n_targets <= 4 else 3 if n_targets <= 9 else 4
    nrows = math.ceil(n_targets / ncols)

    raw_names = [name for _, name in sample_order]
    short_map, common_pre, common_suf = strip_common_affixes(raw_names, max_len=24)
    affix_text = _affix_note(common_pre, common_suf)
    base_labels = [short_map[name] for name in raw_names]
    max_short_len = max((len(lbl) for lbl in base_labels), default=0)
    rotate_x = (n_samples > 8) or (n_samples > 4 and max_short_len > 8) or (ncols >= 3 and n_samples > 4)

    def _wrap_sample(name, limit):
        if len(name) <= limit:
            return name
        parts = name.split("_")
        if len(parts) == 1:
            return fill(name, width=limit, break_on_hyphens=False)
        lines, cur = [], ""
        for idx, part in enumerate(parts):
            token = part + ("_" if idx < len(parts) - 1 else "")
            if cur and len(cur) + len(token) > limit:
                lines.append(cur)
                cur = token
            else:
                cur += token
        if cur:
            lines.append(cur)
        return "\n".join(lines)

    if rotate_x:
        tick_labels = [lbl if len(lbl) <= 18 else lbl[:17] + "…" for lbl in base_labels]
    else:
        tick_labels = [_wrap_sample(lbl, 16 if ncols >= 3 else 22) for lbl in base_labels]
    max_label_lines = max(label.count("\n") + 1 for label in tick_labels)

    show_numbers = (n_samples <= 6) or (nrows == 1 and n_samples <= 24)
    vertical_numbers = nrows == 1 and n_samples > 10

    if ncols == 1:
        panel_w = max(8.5, min(22.0, 2.8 + (0.72 if nrows == 1 else 0.52) * n_samples))
        fig_w = panel_w + 1.5
        panel_h = (4.6 if not rotate_x else 5.0) if nrows == 1 else (3.35 if not rotate_x else 3.65)
        header_in = 1.50 if nrows == 1 else 1.62
        footer_in = 1.05 if rotate_x else 0.78
        fig_h = max(5.6, nrows * panel_h + header_in + footer_in)
    else:
        per_sample_w = 0.44 if n_samples >= 12 else 0.56 if n_samples >= 7 else 0.72
        panel_w = max(3.9, min(11.5, 1.55 + per_sample_w * n_samples))
        fig_w = max(8.5, ncols * panel_w + 1.2)
        panel_h = (3.15 if not rotate_x else 3.45) + 0.25 * max(0, max_label_lines - 1)
        header_in = 1.62
        footer_in = 0.95 if rotate_x else 0.72
        fig_h = max(5.6, nrows * panel_h + header_in + footer_in)

    max_dim = max(fig_w, fig_h)
    base_dpi = 220 if ncols == 1 or nrows <= 4 else 185
    dpi = max(90, min(base_dpi, int(12000 / max_dim)))

    figure = Figure(figsize=(fig_w, fig_h), facecolor="white")
    FigureCanvasAgg(figure)
    axes = figure.subplots(nrows, ncols, squeeze=False)

    top_margin = 1.0 - header_in / fig_h
    bottom_margin = footer_in / fig_h
    left_margin = (0.95 / fig_w) if ncols == 1 else max(0.048, min(0.095, 0.85 / fig_w))
    right_margin = 1.0 - 0.35 / fig_w
    figure.subplots_adjust(
        left=left_margin,
        right=right_margin,
        top=top_margin,
        bottom=bottom_margin,
        wspace=0.16 if (ncols == 2 and n_samples >= 10) else 0.24,
        hspace=(0.50 if rotate_x else 0.42) + 0.10 * max(0, max_label_lines - 1),
    )

    title_y = 1.0 - 0.36 / fig_h
    subtitle_y = 1.0 - 0.72 / fig_h
    legend_y = 1.0 - 1.04 / fig_h

    if target_id:
        first0 = by_target[targets_order[0]][0]
        seq0 = first0.get("sequence", "")
        z0 = first0.get("charge", "")
        pname0 = meaningful_target_name(first0.get("protein_name"), targets_order[0])
        mod0 = " [氧化]" if "氧化" in (first0.get("mod_note") or "") else ""
        name_part = f" · {pname0}" if pname0 else ""
        main_title = f"{targets_order[0]}{name_part} · {seq0} ({z0}+){mod0} — 峰面积对比"
        subtitle = f"{n_samples} 针样本 · MS1 (M) 与 MS2 碎片净峰面积"
    else:
        main_title = "无重标 prm-PASEF 峰面积对比（MS1 M / MS2 碎片和）"
        subtitle = f"{n_targets} 个目标前体 · {n_samples} 针样本 · 直接输出扣背景后净峰面积"
    if affix_text:
        subtitle += f" · 样本名简写（省略 {affix_text}）"
    if updated:
        subtitle += " · 积分更新后"

    title_x = left_margin if ncols == 1 else 0.032
    figure.text(title_x, title_y, main_title,
                fontproperties=bold, size=14.5 if ncols > 1 else 15.5, color=ink)
    figure.text(title_x, subtitle_y, subtitle, fontproperties=language, size=9.8, color=muted)

    handles = [Patch(facecolor=color, label=label) for _, label, color, _ in series]
    figure.legend(handles=handles, loc="upper left", bbox_to_anchor=(title_x - 0.005, legend_y + 0.01),
                  frameon=False, ncols=2, prop=legend_font, handlelength=1.25, columnspacing=2.0,
                  labelcolor=ink)

    for idx in range(nrows * ncols):
        ax = axes[idx // ncols][idx % ncols]
        if idx >= n_targets:
            ax.set_visible(False)
            continue
        tid = targets_order[idx]
        t_rows = {r["replicate"]: r for r in by_target[tid]}
        first = by_target[tid][0]
        if target_id:
            ions_text = next((r.get("ms2_selected_ions") for r in by_target[tid] if r.get("ms2_selected_ions")), "")
            panel_title = f"MS2 入选碎片：{ions_text}" if ions_text else ""
            if panel_title:
                ax.set_title(panel_title, fontproperties=language, fontsize=9.5, color=muted, pad=6, loc="left")
        else:
            seq = first.get("sequence", "")
            pname = meaningful_target_name(first.get("protein_name"), tid)
            seq_limit = 18 if pname else 22
            short_seq = seq if len(seq) <= seq_limit else seq[:seq_limit - 1] + "…"
            mod_tag = " [氧化]" if "氧化" in (first.get("mod_note") or "") else ""
            name_part = f" · {pname}" if pname else ""
            panel_title = f"{tid}{name_part} · {short_seq}{mod_tag}"
            ax.set_title(panel_title, fontproperties=bold, fontsize=9.5 if ncols >= 3 else 10.5,
                         color=ink, pad=6, loc="left")

        maximum = 0.0
        panel_series = [entry for entry in series if any(not manually_deleted(row, entry[0][:3]) for row in t_rows.values())]
        for key, _, color, shift in panel_series:
            level = key[:3]
            if len(panel_series) == 1:
                shift = 0
            bars = []
            for s_idx, (rep, _) in enumerate(sample_order):
                row = t_rows.get(rep, {})
                if not row or manually_deleted(row, level):
                    continue
                raw = row.get(key)
                value = float(raw) if raw not in (None, "") else None
                x = s_idx + shift
                if value is None or not math.isfinite(value) or value <= 0:
                    ax.annotate("—", (x, 0), xytext=(0, 3), textcoords="offset points",
                                ha="center", va="bottom", color=muted, fontproperties=language, fontsize=8.0)
                    continue
                bars.append((x, value))
                maximum = max(maximum, value)
                status = row.get(f"{level}_integration_status") or ""
                flag = "†" if status == "待复核" else ""
                label_text = _area_bar_label(value, flag, show_numbers)
                if label_text:
                    ax.annotate(
                        label_text, (x, value),
                        xytext=(0, 4 if vertical_numbers else 3),
                        textcoords="offset points",
                        ha="center", va="bottom", color=ink,
                        rotation=90 if vertical_numbers else 0,
                        fontsize=7.5 if (ncols >= 3 or vertical_numbers) else 8.5,
                    )
            if bars:
                ax.bar([x for x, _ in bars], [v for _, v in bars], width=0.35, color=color, zorder=3)

        ax.set_xticks(range(n_samples), tick_labels,
                      fontsize=8.2 if (rotate_x or ncols >= 3) else 9.5,
                      color=ink,
                      rotation=38 if rotate_x else 0,
                      ha="right" if rotate_x else "center",
                      rotation_mode="anchor" if rotate_x else "default",
                      fontproperties=language)
        ax.set_xlim(-0.58, n_samples - 0.42)
        ax.set_ylim(0, max(10.0, maximum * (1.28 if vertical_numbers else 1.18)))
        ax.yaxis.set_major_locator(MaxNLocator(nbins=5, steps=[1, 2, 2.5, 5, 10]))
        ax.yaxis.set_major_formatter(FuncFormatter(_compact_area))
        ax.grid(axis="y", color=grid, linewidth=0.7)
        ax.set_axisbelow(True)
        ax.tick_params(axis="x", pad=4, length=0)
        ax.tick_params(axis="y", pad=4, length=0, labelsize=8.2, labelcolor=muted)
        for side in ("top", "right", "left"):
            ax.spines[side].set_visible(False)
        ax.spines["bottom"].set_color("#BCC6D1")
        if idx % ncols == 0:
            ax.set_ylabel("净峰面积", fontproperties=language, size=9.0 if ncols == 1 else 8.5, color=muted)

    figure.text(title_x, 0.16 / fig_h, "† 触发复核规则      — 无正峰或无候选窗口",
                fontproperties=language, size=8.5, color=muted)

    _save_area_figure(figure, Path(destination), dpi)


def _save_area_figure(figure, destination, dpi):
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(dir=destination.parent, prefix=".area-", suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            figure.savefig(stream, format="png", dpi=dpi)
        temporary.replace(destination)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
