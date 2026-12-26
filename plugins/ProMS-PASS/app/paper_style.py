"""Shared, thread-local figure style; scientific data never passes through here."""
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
import hashlib
import json
import math
from app.module_contracts import ParameterSpec

STYLE_FIELDS = (
    ParameterSpec('paper_style', '样式预设', '论文统一', ('论文统一', '原有样式')),
    ParameterSpec('paper_font', '论文字体', 'Arial', ('Arial', 'Times New Roman', 'DejaVu Sans', 'Microsoft YaHei')),
    *(ParameterSpec(key, label+'（0=跟随基准）', '0', kind='number', minimum=0, maximum=36)
      for key, label in (('title_size','标题字号'), ('axis_size','轴标签字号'), ('tick_size','刻度字号'),
                         ('legend_size','图例字号'), ('label_size','注释字号'))),
    ParameterSpec('paper_line_width', '轴线宽度（pt）', '0.6', kind='number', minimum=0.2, maximum=3),
)
KEYS = frozenset(field.key for field in STYLE_FIELDS)
ACTIVE = ContextVar('paper_figure_style', default=None)


def resolve(values):
    values = values or {}
    result = {field.key: field.validate(values.get(field.key, field.default)) for field in STYLE_FIELDS}
    base = float(values.get('font_size', 9))
    if not math.isfinite(base) or not 4 <= base <= 36: raise ValueError('基准字号须在4–36pt之间。')
    result['font_size'] = base
    for role, ratio in (('title',1.2), ('axis',1), ('tick',0.9), ('legend',0.9), ('label',0.9)):
        selected = float(result[role+'_size'])
        result[role+'_size'] = selected if selected else base * ratio
    result['paper_line_width'] = float(result['paper_line_width'])
    return result


@contextmanager
def style_scope(values):
    token = ACTIVE.set(resolve(values))
    try: yield
    finally: ACTIVE.reset(token)


def current():
    value = ACTIVE.get()
    return value if value and value['paper_style'] == '论文统一' else None


def size(role, default):
    style = current()
    return style[role+'_size'] if style else default


def strip_settings(settings):
    return {key: value for key,value in settings.items() if key not in KEYS}


def r_environment(environment):
    # Copy, never change process-wide environment: parallel tasks remain isolated.
    env = {key:value for key,value in environment.items() if not key.startswith('PROMS_FIG_')}
    style = current()
    if style:
        for key,value in style.items(): env['PROMS_FIG_'+key.upper()] = str(value)
    return env


def apply_mpl(figure):
    style = current()
    if not style: return
    from matplotlib.text import Text
    family = [style['paper_font'], 'Microsoft YaHei', 'DejaVu Sans']
    figure.set_facecolor('white')
    for item in figure.findobj(Text): item.set_fontfamily(family)
    for text in figure.texts:
        if text.get_gid() == 'paper-title': text.set_fontsize(style['title_size'])
    for ax in figure.axes:
        ax.set_facecolor('white')
        ax.title.set_fontsize(style['title_size'])
        for item in (ax.xaxis.label, ax.yaxis.label): item.set_fontsize(style['axis_size'])
        ax.tick_params(labelsize=style['tick_size'], width=style['paper_line_width'])
        for spine in ax.spines.values(): spine.set_linewidth(style['paper_line_width'])
        for text in ax.texts: text.set_fontsize(style['label_size'])
        legend = ax.get_legend()
        if legend:
            for item in legend.get_texts(): item.set_fontsize(style['legend_size'])
            legend.get_title().set_fontsize(style['legend_size'])


def apply_prism_bar_axes(ax):
    """Apply the common bar geometry after the optional paper settings."""
    style = current()
    width = style["paper_line_width"] if style else 0.6
    width = 1.44 if width == 0.6 else width
    ax.spines[["top", "right"]].set_visible(False)
    for direction in ("left", "bottom"):
        ax.spines[direction].set_linewidth(width)
        ax.spines[direction].set_color("black")
    ax.tick_params(axis="both", direction="out", length=5, width=width, colors="black")
    ax.grid(False)
    for label in ax.get_xticklabels():
        label.set(rotation=45, ha="right", rotation_mode="anchor", fontweight="bold")
    for label in ax.get_yticklabels():
        label.set_fontweight("bold")
    ax.yaxis.label.set_fontweight("bold")


def attach_export_record(result, settings):
    from PIL import Image
    from app.proteomics import RunResult
    if not isinstance(result,RunResult) or not (result.run_dir/'run_info.tsv').is_file(): return result
    target = result.run_dir/'figure-export.json'
    if target.exists(): return result
    files = dict(result.files)
    # R modules historically listed PNG/PDF only. Discover sibling SVG exports.
    for path in result.run_dir.glob('*.svg'):
        if path not in files.values(): files['图形 SVG · '+path.stem] = path
    exports = []
    for path in sorted({Path(path) for path in files.values()}):
        if not path.is_file() or path.suffix.lower() not in {'.png','.pdf','.svg'}: continue
        record = {'file':path.name, 'bytes':path.stat().st_size,
                  'sha256':hashlib.sha256(path.read_bytes()).hexdigest()}
        if path.suffix.lower()=='.png':
            with Image.open(path) as image:
                record.update(pixels=list(image.size), dpi=list(image.info.get('dpi',())))
                if record['dpi']:
                    record['size_mm']=[round(px/dpi*25.4,2) for px,dpi in zip(image.size,record['dpi'])]
        exports.append(record)
    with target.open('x',encoding='utf-8') as handle:
        json.dump({'schema_version':1, 'style':resolve(settings), 'exports':exports,
                   'notes':['PDF与SVG为矢量导出；R SVG的文字可能转为轮廓。',
                            'PNG分辨率不决定矢量清晰度；字体及尺寸以实际输出记录为准。']},handle,ensure_ascii=False,indent=2)
    return RunResult(result.run_dir,result.metrics,{**files,'图形样式与导出记录':target},result.log)


def styled_call(function, settings, *args, **kwargs):
    """For preset entry points which bypass the graph catalog."""
    with style_scope(settings): result = function(*args, strip_settings(settings), **kwargs)
    return attach_export_record(result, settings)
