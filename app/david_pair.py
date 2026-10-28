"""One task for two independent DAVID foregrounds; never merge their statistics."""
from pathlib import Path
import csv
import hashlib
import json
import math
from datetime import datetime
from uuid import uuid4
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from app.proteomics import RUNS_DIR, RunResult, PipelineError
from app.output_paths import scoped_run_root


def _new_folder(prefix):
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    folder = RUNS_DIR / f'{prefix}-{datetime.now():%Y%m%d-%H%M%S}-{uuid4().hex[:8]}'
    folder.mkdir()
    return folder


def _csv_rows(path):
    with Path(path).open(encoding='utf-8-sig', newline='') as handle:
        return list(csv.DictReader(handle))


def _workbook(path, headings, tables):
    book = Workbook(write_only=True)
    numeric = {'Count', 'List Total', 'Pop Hits', 'Pop Total', 'P-Value', 'Benjamini',
               'Fold Enrichment', 'Bonferroni', 'FDR', 'Fisher Exact'}
    for name in ('Up', 'Down'):
        sheet = book.create_sheet(name)
        sheet.freeze_panes = 'A2'
        for row in (dict(zip(headings, headings)), *tables.get(name.lower(), ())):
            cells = []
            for key in headings:
                value = row.get(key, '')
                if key in numeric:
                    try:
                        number = float(value)
                        if math.isfinite(number): value = number
                    except (TypeError, ValueError): pass
                cell = WriteOnlyCell(sheet, value=value)
                if isinstance(value, str): cell.data_type = 's'
                cells.append(cell)
            sheet.append(cells)
    book.save(path)


def run_david_pair(source_dir, dataset, species, email, *, ease_threshold=1.0, min_count=2,
                   cancel_event=None, prepare_only=False, id_type='OFFICIAL_GENE_SYMBOL',
                   background_mode='david', background_file='', foreground_file='', loc_policy='keep', resume_from=None):
    from app import david_analysis as d
    if foreground_file:
        raise PipelineError('自定义前景列表没有上下调分类；请选择单独上调/下调模式运行该列表。')
    d._cancelled(cancel_event)
    folder = _new_folder('david-up-down')
    common = dict(ease_threshold=ease_threshold, min_count=min_count, cancel_event=cancel_event,
                  id_type=id_type, background_mode=background_mode, background_file=background_file,
                  foreground_file='', loc_policy=loc_policy)
    from app.resume_store import Checkpoint, input_snapshot
    config = dict(source_dir=str(Path(source_dir).resolve()), dataset=dataset, species=species,
                  ease_threshold=ease_threshold, min_count=min_count, prepare_only=prepare_only,
                  id_type=id_type, background_mode=background_mode,
                  background_file=str(background_file), foreground_file='', loc_policy=loc_policy)
    checkpoint = Checkpoint(folder, 'david-pair', config, input_snapshot(config), resume_from)
    results = {}; states = {}; errors = {}; probes = {}
    # Validate both lists/backgrounds locally before uploading either foreground.
    for direction in ('up', 'down'):
        try:
            with scoped_run_root(folder / '分析记录' / direction / '列表检查'):
                probes[direction] = d.run_david_analysis(source_dir, dataset, direction, species, email,
                                                       prepare_only=True, **common)
            states[direction] = 'prepared'
        except Exception as exc:
            message = d._redact(str(exc))
            states[direction] = 'empty' if '没有可提交的有效编号' in message else 'cancelled' if cancel_event is not None and cancel_event.is_set() else 'failed'
            errors[direction] = message
        if cancel_event is not None and cancel_event.is_set(): break
    blocked = any(value in {'failed', 'cancelled'} for value in states.values())
    for direction in ('up', 'down'):
        if direction not in probes:
            states.setdefault(direction, 'cancelled' if cancel_event is not None and cancel_event.is_set() else 'skipped')
            continue
        if prepare_only:
            results[direction] = probes[direction]
            states[direction] = 'complete'
            continue
        if blocked:
            states[direction] = 'blocked'
            continue
        if cancel_event is not None and cancel_event.is_set():
            states[direction] = 'cancelled'
            continue
        try:
            # The verified workbook must still be the same as the local precheck.
            expected = probes[direction].metrics['source_sha256']
            if d._digest(Path(probes[direction].metrics['source_file'])) != expected:
                raise PipelineError('来源结果在上下调检查后发生变化，已停止提交。')
            result = checkpoint.get(direction)
            if result is None:
                with scoped_run_root(folder / '分析记录' / direction / '富集分析'):
                    result = d.run_david_analysis(source_dir, dataset, direction, species, email,
                                                 prepare_only=False, **common)
            if result.metrics.get('source_sha256') != expected:
                raise PipelineError('DAVID来源与已检查工作簿不一致。')
            checkpoint.put(direction, result)
            results[direction] = result
            states[direction] = 'complete'
        except Exception as exc:
            states[direction] = 'cancelled' if cancel_event is not None and cancel_event.is_set() else 'failed'
            errors[direction] = d._redact(str(exc))
    successful = sum(value == 'complete' for value in states.values())
    bad = any(value not in {'complete', 'empty'} for value in states.values())
    status = ('cancelled' if cancel_event is not None and cancel_event.is_set() else
              'partial' if bad and successful else 'failed' if bad else 'complete')
    exemplar = next(iter(probes.values()), None)
    metrics = {'status': status, 'stage': 'david-list-prepared' if prepare_only else 'david-enrichment',
               'direction': 'both', 'dataset': dataset, 'species': d._species_choice(species)[0],
               'id_type': id_type, 'background_mode': background_mode, 'loc_policy': loc_policy,
               'background': 'DAVID default' if background_mode == 'david' else 'custom',
               'background_label': 'DAVID 默认背景' if background_mode == 'david' else '自定义背景',
               'ease_threshold': str(ease_threshold), 'min_count': str(min_count),
               'created_at': datetime.now().isoformat(timespec='seconds'),
               'go_terms': '0', 'kegg_terms': '0', 'submitted_genes': '0'}
    if exemplar:
        metrics.update({key: exemplar.metrics[key] for key in ('taxonomy_id', 'source_dir', 'source_file', 'source_sha256') if key in exemplar.metrics})
    gene_tables = {}; chart_tables = {}; summary = []
    column = 'refseq_protein' if id_type == 'REFSEQ_PROTEIN' else 'gene_id' if id_type == 'ENTREZ_GENE_ID' else 'gene_symbol'
    for direction in ('up', 'down'):
        result = results.get(direction)
        probe = probes.get(direction)
        metrics[direction + '_status'] = states[direction]
        metrics[direction + '_error'] = errors.get(direction, '')
        metrics[direction + '_result_dir'] = str(result.run_dir) if result else ''
        for key in ('submitted_genes', 'go_terms', 'kegg_terms', 'background_ids'):
            value = (result or probe).metrics.get(key, '0') if result or probe else '0'
            metrics[direction + '_' + key] = value
            if key != 'background_ids': metrics[key] = str(int(metrics[key]) + int(value or '0'))
        gene_tables[direction] = _csv_rows((result or probe).files['基因列表 CSV']) if result or probe else []
        chart_tables[direction] = []
        if result and not prepare_only:
            for label in ('GO Chart', 'KEGG Chart'):
                chart_tables[direction].extend(_csv_rows(result.files[label]))
        summary.append({'direction': direction, 'status': states[direction],
                        'submitted_ids': metrics[direction + '_submitted_genes'],
                        'go_terms': metrics[direction + '_go_terms'], 'kegg_terms': metrics[direction + '_kegg_terms'],
                        'error': errors.get(direction, '')})
    gene_file = folder / 'gene_lists.xlsx'
    _workbook(gene_file, (column,), gene_tables)
    summary_file = folder / 'analysis_summary.csv'
    with summary_file.open('x', encoding='utf-8-sig', newline='') as handle:
        writer = csv.DictWriter(handle, fieldnames=tuple(summary[0])); writer.writeheader(); writer.writerows(summary)
    files = {'上下调基因列表 Excel': gene_file, '上下调运行状态': summary_file, '续跑记录': checkpoint.path}
    if not prepare_only:
        chart_file = folder / 'DAVID_results.xlsx'
        _workbook(chart_file, d.CHART_FIELDS, chart_tables)
        files.update({'上下调富集结果 Excel': chart_file, 'GO Chart': chart_file, 'KEGG Chart': chart_file})
    d._manifest(folder / 'run_info.tsv', metrics)
    log = '\n'.join(('上调' if row['direction'] == 'up' else '下调') + '：' + row['status'] +
                    f"，编号 {row['submitted_ids']}，GO {row['go_terms']}，KEGG {row['kegg_terms']}" +
                    ('；' + row['error'] if row['error'] else '') for row in summary)
    log += '\n上下调分别富集，结果以Up/Down两张工作表保存。'
    (folder / 'analysis.log').write_text(log, encoding='utf-8')
    return RunResult(folder, metrics, files, log)


def run_paired_graph(module_key, result, settings, cancel_event=None):
    from app.graphs import run_graph, GraphSource
    from app.david_analysis import _manifest, _cancelled
    folder = _new_folder('david-paired-' + module_key)
    files = {}; selected = 0
    for direction in ('up', 'down'):
        _cancelled(cancel_event)
        kind = 'go' if module_key == 'go_bubble' else 'kegg'
        if result.metrics.get(direction + '_status') != 'complete' or int(result.metrics.get(direction + '_' + kind + '_terms', '0')) == 0:
            continue
        values = {**settings, 'species': result.metrics['species'],
                  'dataset': '蛋白组' if result.metrics['dataset'] == 'protein' else '乙酰化组',
                  'direction': direction.title(), 'background': result.metrics['background_label'],
                  'id_type': result.metrics['id_type']}
        with scoped_run_root(folder / direction):
            plotted = run_graph(module_key, GraphSource(enrichment_path=str(result.files['GO Chart' if kind == 'go' else 'KEGG Chart'])), values, cancel_event)
        files.update({direction.title() + ' · ' + label: path for label, path in plotted.files.items()})
        selected += 1
    if not selected: raise PipelineError('上下调均没有该分类的可绘制条目。')
    metrics = {'status': 'complete', 'stage': 'david-paired-plot', 'direction': 'both',
               'dataset': result.metrics['dataset'], 'module': module_key, 'plots': str(selected),
               'source_run_dir': str(result.run_dir)}
    _manifest(folder / 'run_info.tsv', metrics)
    return RunResult(folder, metrics, files, f'上下调分别生成{selected}组图形。')
