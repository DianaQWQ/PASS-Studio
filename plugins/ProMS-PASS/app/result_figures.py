"""Describe saved figures and create readable exports without editing source assets."""
from __future__ import annotations

import csv
import hashlib
import json
import os
import shutil
from pathlib import Path
from urllib.parse import quote

FORMATS = ('.png', '.pdf', '.svg')
DATASETS = {'general':'通用绘图','custom':'自定义基因集','protein': '蛋白组', 'acetyl': '乙酰化组', 'joint': '联合分析',
            'site': '乙酰化位点', 'other': '其他', 'batch': '批处理'}
ALIASES = {value: key for key, value in DATASETS.items()}
ALIASES.update({'蛋白质组': 'protein', '联合': 'joint'})
INFO = {
    'pca': ('质量控制', 'PCA主成分图', '查看样本整体差异和同组样本的聚集情况。'),
    'pearson': ('质量控制', 'Pearson相关热图', '查看样本两两之间的丰度相关性。'),
    'rsd': ('质量控制', 'RSD重复性箱线图', '查看组内重复的相对波动和各档检出覆盖。'),
    'intensity_boxplot': ('质量控制', '样本强度箱线图', '查看各样本正强度的 log10 分布与检出数。'),
    'sample_detection': ('质量控制', '样本检出数柱状图', '查看各样本正值、零值和缺失的条目数。'),
    'volcano': ('差异分析', '火山图', '按本次FC和P值阈值展示上调、下调及其余条目。'),
    'heatmap_six': ('差异分析', '差异热图_六样本', '展示所选差异特征在六个样本中的逐行标准化丰度。'),
    'heatmap_mean': ('差异分析', '差异热图_组均值', '展示所选差异特征在两组中的平均丰度。'),
    'summary_bar': ('差异分析', '上下调数量柱图', '按来源堆叠展示预处理结果的上调与下调条目数（含组特异检出及乙酰化未校正补充）。'),
    'go_bubble': ('富集分析', 'GO富集气泡图', '展示所选GO条目；横轴为富集倍数，点大小为命中数。'),
    'kegg_bubble': ('富集分析', 'KEGG富集气泡图', '展示所选KEGG通路；颜色表示Benjamini校正值的负对数。'),
    'nine_quadrant': ('联合分析', '蛋白与乙酰化九象限图', '比较共同基因的蛋白和乙酰化变化方向。'),
    'gene_venn': ('联合分析', '鉴定基因Venn图', '查看蛋白组和乙酰化组鉴定基因的交集与差集。'),
    'composition': ('联合分析', '数据组成柱图', '比较鉴定条目、位点、蛋白及基因等不同层级的数量。'),
    'de_bar': ('联合分析', '差异基因数量柱图', '按来源堆叠比较两类组学去重差异基因的上调与下调数量（含组特异检出及乙酰化未校正补充）。'),
    'de_venn': ('联合分析', '差异基因Venn图', '查看两类组学差异基因集合（含组特异检出及乙酰化未校正补充）的交集与差集。'),
    'site_volcano': ('位点分析', '乙酰化位点数量火山图', '展示按蛋白统计的乙酰化位点数量变化。'),
    'external_venn': ('专项图', '外部鉴定表Venn图', '比较两份外部表格中所选编号的交集与差集。'),
    'enzyme_coverage': ('专项图', '酶家族覆盖柱图', '展示人工注释输入中的酶家族覆盖数量。'),
    'enzyme_scatter_protein': ('专项图', '酶蛋白表达散点图', '展示人工注释酶集合的蛋白表达变化。'),
    'enzyme_scatter_acetyl': ('专项图', '酶乙酰化散点图', '展示人工注释酶集合的乙酰化变化。'),
}


def _path(value):
    from app.results_library import native_path
    return native_path(value)


def _identity(value):
    return os.path.normcase(str(_path(value)))


def describe_metrics(metrics):
    """Use declared module/type information; never infer biology from an image."""
    token=str(metrics.get('module_key',''))
    if token.startswith('generic_'):
        from app.generic_plots import LABELS
        if token in LABELS:
            return {'kind':token,'category':'通用绘图','title':LABELS[token],
                    'description':str(metrics.get('summary','')),'dataset':'general','direction':'','comparison':''}
    dataset = ALIASES.get(str(metrics.get('dataset', '')), str(metrics.get('dataset', '')))
    kind = str(metrics.get('kind') or metrics.get('graph') or '')
    tokens = [str(metrics.get(key) or '') for key in ('module_key', 'module', 'stage')]
    for token in tokens:
        for prefix in ('protein_', 'acetyl_'):
            if token.startswith(prefix) and token[len(prefix):] in INFO:
                dataset = prefix[:-1]
                kind = token[len(prefix):]
        if token in INFO:
            kind = token
        elif token == 'custom_volcano':
            kind = 'volcano'
        elif token in ('david-go-import-and-plot', 'david-kegg-import-and-plot'):
            kind = 'go_bubble' if token == 'david-go-import-and-plot' else 'kegg_bubble'
        elif token == 'acetyl_volcano':
            dataset, kind = 'acetyl', 'volcano'
        elif token in ('summary_bar', 'preprocess_summary_bar'):
            kind = 'summary_bar'
        elif token == 'graph_external_venn':
            kind = 'external_venn'
    if kind in ('go', 'kegg'):
        kind += '_bubble'
    if 'graph_enzyme' in tokens and 'enzyme_' + kind in INFO:
        kind = 'enzyme_' + kind
    if 'graph_site' in tokens and kind == 'volcano':
        kind = 'site_volcano'
    if kind not in INFO:
        return None
    if 'volcano' in tokens:
        dataset = 'protein'
    category, name, description = INFO[kind]
    direction = {'up': '上调', 'down': '下调', 'all': '全部', 'both': '上下调'}.get(
        str(metrics.get('direction', '')).lower(), '')
    if dataset=='custom':direction=str(metrics.get('set_name') or metrics.get('direction',''))
    elif kind in {'go_bubble','kegg_bubble'} and not direction:direction=str(metrics.get('direction',''))
    parts = [DATASETS.get(dataset, dataset), direction, name]
    if kind == 'rsd' and metrics.get('rsd_rule') == '公司报告对照':
        parts.append(metrics['rsd_rule'])
    if kind in {'rsd', 'intensity_boxplot', 'sample_detection'} and metrics.get('intensity_label'):
        description += ' 使用' + str(metrics['intensity_label']) + '。'
    title = ' · '.join(part for part in parts if part)
    if metrics.get('source_mode')=='自定义文件':
        title += ' · 自定义文件'
        description += ' 来源：自定义文件；'+str(metrics.get('input_scale',''))+'。'
    comparison = ''
    if metrics.get('case_group') and metrics.get('control_group'):
        comparison = str(metrics['case_group']) + ' / ' + str(metrics['control_group'])
    return {'kind': kind, 'category': category, 'title': title, 'description': description,
            'dataset': dataset, 'direction': direction, 'comparison': comparison}


def _local_metadata(image, record, task):
    metrics = {'dataset': task.get('dataset', '')}
    metrics.update(record.get('metrics', {}))
    root = _path(record.get('source_dir') or image.parent)
    if image.is_relative_to(root):
        parents = list(reversed(image.parent.relative_to(root).parts))
        folder = image.parent
        # A paired GO/KEGG result keeps each direction in its own nested module.
        for _ in range(min(len(parents) + 1, 8)):
            manifest = folder / 'run_info.tsv'
            if manifest.is_file() and manifest.stat().st_size <= 1024 * 1024:
                try:
                    with manifest.open(encoding='utf-8-sig', newline='') as stream:
                        rows = csv.DictReader(stream, delimiter='\t')
                        found = {row['key']: row['value'] for row in rows}
                    metrics.update(found)
                    break
                except (OSError, KeyError, ValueError, csv.Error):
                    pass
            if folder == root:
                break
            folder = folder.parent
    return metrics


def figure_catalog(task, *, prefer_saved=True):
    """Group PNG/PDF/SVG of one figure; reading old tasks never rewrites them."""
    images = [str(path) for path in task.get('images', []) if Path(path).suffix.lower() in FORMATS]
    saved = task.get('figures')
    if prefer_saved and isinstance(saved, list) and saved:
        try:
            if not all(isinstance(item, dict) and all(isinstance(item[key], str) for key in
                       ('title', 'category', 'description', 'source_key', 'source_dir'))
                       and isinstance(item['files'], dict) and item['files']
                       and all(ext in FORMATS and isinstance(path, str) for ext, path in item['files'].items())
                       for item in saved):
                raise ValueError('Invalid figure metadata')
            saved_paths = {_identity(path) for item in saved for path in item['files'].values()}
            if saved_paths == {_identity(path) for path in images}:
                return saved
        except (KeyError, TypeError, ValueError):
            pass
    grouped = {}
    records = task.get('records', [])
    for value in images:
        image = _path(value)
        record = next((record for record in records if any(
            _identity(item.get('path', '')) == _identity(image)
            for item in record.get('files', []) if item.get('path'))), {})
        if not record:
            matches = [record for record in records if record.get('source_dir')
                       and image.is_relative_to(_path(record['source_dir']))]
            record = max(matches, key=lambda item: len(str(item['source_dir'])), default={})
        declared = next((item for item in record.get('files', []) if item.get('path')
                         and _identity(item['path']) == _identity(image)), {})
        origin = _path(declared.get('source') or image)
        key = _identity(origin.with_suffix(''))
        if key in grouped:
            grouped[key]['files'][image.suffix.lower()] = str(image)
            continue
        metadata = _local_metadata(origin, record, task)
        for direction in ('Up', 'Down'):
            if str(declared.get('label', '')).startswith(direction + ' · '):
                metadata['direction'] = direction
        description = describe_metrics(metadata)
        if description is None:
            fallback = record.get('label') or task.get('title') or image.stem
            description = {'kind': '', 'category': '其他图形', 'title': str(fallback),
                           'description': '此结果缺少明确的图形类型记录，可查看原始文件位置和模块记录。',
                           'dataset': metadata.get('dataset', ''), 'direction': '', 'comparison': ''}
        try:
            source_key = image.with_suffix('').relative_to(_path(task['folder'])).as_posix()
        except (KeyError, ValueError):
            source_key = key
        grouped[key] = {**description, 'source_key': source_key,
                        'source_dir': str(image.parent), 'files': {image.suffix.lower(): str(image)}}
        if metadata.get('kind') == 'nine_quadrant':
            gene_list = origin.parent / '九象限基因列表.xlsx'
            archived = next((item.get('path') for item in record.get('files', [])
                             if item.get('path') and item.get('source')
                             and _identity(item['source']) == _identity(gene_list)), None)
            gene_list = _path(archived) if archived else gene_list
            if gene_list.is_file():
                grouped[key]['gene_list_source'] = str(gene_list)
    counts = {}
    for figure in grouped.values():
        count = counts[figure['title']] = counts.get(figure['title'], 0) + 1
        figure['display_title'] = figure['title'] + (f'（{count}）' if count > 1 else '')
    return list(grouped.values())


def preferred_path(figure):
    return _path(next(figure['files'][extension] for extension in FORMATS if extension in figure['files']))


def figure_caption(figure):
    context = '；'.join(value for value in (figure.get('comparison'), figure.get('direction')) if value)
    return figure.get('display_title', figure['title']) + ('　' + context if context else '') + '\n' + figure['description']


def _digest(path):
    with _path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


from app.david_timing import timed_step

@timed_step('图集文件导出')
def materialize_figures(figures, destination, *, previous=()):
    """Readable display exports in the same task. Technical assets remain authoritative."""
    from app.results_library import _component
    destination = _path(destination)
    previous = previous if isinstance(previous, (list, tuple)) else ()
    previous = {item['source_key']: item for item in previous if isinstance(item, dict) and 'source_key' in item}
    output = []
    for figure in figures:
        sources = figure['files']
        if not all(_path(path).is_file() for path in sources.values()):
            output.append(figure)
            continue
        hashes = {extension: _digest(path) for extension, path in sources.items()}
        gene_source = figure.get('gene_list_source')
        gene_hash = _digest(gene_source) if gene_source else None
        old = previous.get(figure['source_key'], {})
        if set(old.get('files', {})) == set(sources) and all(
                _path(old['files'][ext]).is_relative_to(destination) and _path(old['files'][ext]).is_file()
                and _digest(old['files'][ext]) == hashes[ext] for ext in sources) and (
                not gene_source or (old.get('gene_list') and _path(old['gene_list']).is_file()
                                    and _digest(old['gene_list']) == gene_hash)):
            output.append({**figure, 'files': old['files'], 'sources': sources, 'sha256': hashes,
                           **({'gene_list': old['gene_list']} if gene_source else {})})
            continue
        destination.mkdir(parents=True, exist_ok=True)
        stem = _component(figure.get('display_title', figure['title']).replace(' · ', '_'), '未分类图形', limit=90)
        folder = destination / stem
        counter = 2
        while folder.exists():
            folder = destination / f'{stem}_{counter}'
            counter += 1
        folder.mkdir()
        files = {}
        for extension, source in sources.items():
            target = folder / (stem + extension)
            # Exclusive creation prevents replacing user-edited exports, even during a race.
            with _path(source).open('rb') as reader, target.open('xb') as writer:
                shutil.copyfileobj(reader, writer)
            if _digest(target) != hashes[extension] or _digest(source) != hashes[extension]:
                raise OSError('图表导出校验失败：' + str(source))
            files[extension] = str(target)
        extra = {}
        if gene_source:
            target = folder / '九象限基因列表.xlsx'
            with _path(gene_source).open('rb') as reader, target.open('xb') as writer:
                shutil.copyfileobj(reader, writer)
            if _digest(target) != gene_hash or _digest(gene_source) != gene_hash:
                raise OSError('九象限基因列表导出校验失败：' + str(gene_source))
            extra['gene_list'] = str(target)
        output.append({**figure, 'files': files, 'sources': sources, 'sha256': hashes, **extra})
    return output


def _report_table_copy(source, folder, filename):
    """Publish a browser-friendly copy, reusing a previous copy with matching bytes."""
    folder.mkdir(exist_ok=True)
    if _path(folder) != folder:
        raise OSError('报告表格目录指向其他位置：' + str(folder))
    expected = _digest(source)
    target = folder / filename
    counter = 1
    while True:
        try:
            writer = target.open('xb')
        except FileExistsError:
            if target.is_file() and not target.is_symlink() and _digest(target) == expected:
                return target
            counter += 1
            name = Path(filename)
            target = folder / f'{name.stem}（{counter}）{name.suffix}'
        else:
            try:
                with writer, source.open('rb') as reader:
                    shutil.copyfileobj(reader, writer)
                if _digest(target) != expected:
                    raise OSError('报告表格校验失败：' + str(source))
            except OSError:
                target.unlink(missing_ok=True)
                raise
            return target


@timed_step('图集网页导出')
def write_figure_report(task, destination, *, refresh_view=False):
    from app.batch_feedback import task_feedback
    from app.overview_report import render_overview

    destination = _path(destination)
    folder = _path(task['folder'])
    figures = figure_catalog(task)

    def href(value):
        path = _path(value)
        if task.get('legacy'):
            return path.as_uri()
        try:
            # Native archive reports are written before their temporary folder is published.
            return quote(path.relative_to(folder).as_posix(), safe='/')
        except ValueError:
            return path.as_uri()

    def export_table(value, filename):
        source = _path(value)
        if not task.get('legacy') and source.is_relative_to(folder):
            source = destination.parent / source.relative_to(folder)
        exported = _report_table_copy(source, destination.parent / '报告表格', filename)
        return quote(exported.relative_to(destination.parent).as_posix(), safe='/')

    def csv_text(value):
        text = str(value)
        return "'" + text if text.lstrip().startswith(('=', '+', '-', '@')) else text

    if not refresh_view:
        with (destination.parent / '图表清单.csv').open('w', encoding='utf-8-sig', newline='') as stream:
            writer = csv.writer(stream)
            writer.writerow(('图名', '分类', '用途说明', '比较方向', '格式', '文件位置', '原始模块位置'))
            for figure in figures:
                for extension in FORMATS:
                    if extension not in figure['files']:
                        continue
                    path = figure['files'][extension]
                    writer.writerow(tuple(csv_text(value) for value in (
                        figure.get('display_title', figure['title']), figure['category'], figure['description'],
                        figure.get('comparison', ''), extension[1:].upper(), href(path), figure['source_dir'])))

    page = render_overview(
        task,
        figures,
        destination,
        href=href,
        export_table=export_table,
        feedback=task_feedback(task),
        dataset_label=DATASETS.get(task.get('dataset'), task.get('dataset', '')),
    )
    with destination.open('x' if refresh_view else 'w', encoding='utf-8') as stream:
        stream.write(page)


def current_figure_report(task):
    """Use current report markup for saved runs while preserving the archived view."""
    from app.overview_report import TEMPLATE_META

    def is_current(path):
        if not path.is_file():
            return False
        with path.open('rb') as stream:
            if TEMPLATE_META.encode('ascii') not in stream.read(4096):
                return False
            stream.seek(-len(b'</html>'), os.SEEK_END)
            return stream.read() == b'</html>'

    folder = _path(task['folder'])
    report = folder / '结果说明.html'
    if not report.is_file() or is_current(report):
        return report

    for existing in sorted(folder.glob('结果说明（图表浏览*）.html')):
        suffix = existing.name.removeprefix('结果说明（图表浏览').removesuffix('）.html')
        if (not suffix or suffix.startswith(' ') and suffix[1:].isascii() and suffix[1:].isdecimal()) and is_current(existing):
            return existing

    revision = 1
    while True:
        suffix = f' {revision}' if revision > 1 else ''
        updated = folder / f'结果说明（图表浏览{suffix}）.html'
        if not updated.exists():
            try:
                write_figure_report(task, updated, refresh_view=True)
                return updated
            except FileExistsError:
                pass
        if is_current(updated):
            return updated
        revision += 1
