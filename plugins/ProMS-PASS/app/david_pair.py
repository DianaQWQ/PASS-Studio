"""One task for two independent DAVID foregrounds; never merge their statistics."""

from app.david_timing import timed_excel, timed_run, timing_target
from app.output_paths import output_session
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
from app.output_paths import child_output


def _new_folder(prefix, dataset='protein'):
    from app.output_paths import new_run_dir
    key='david' if prefix=='david-up-down' else prefix.removeprefix('david-paired-')
    return new_run_dir(key, dataset=dataset, root=RUNS_DIR)


def _csv_rows(path):
    with Path(path).open(encoding='utf-8-sig', newline='') as handle:
        return list(csv.DictReader(handle))


@timed_excel
def _workbook(path, headings, tables, directions=('up', 'down')):
    book = Workbook(write_only=True)
    numeric = {'Count', 'List Total', 'Pop Hits', 'Pop Total', 'P-Value', 'Benjamini',
               'Fold Enrichment', 'Bonferroni', 'FDR', 'Fisher Exact'}
    for direction in directions:
        name = direction.title() if direction in {'up','down'} else str(direction)
        import re
        name = re.sub(r'[\\/*?:\[\]]','_',name).strip("'")[:31] or '集合'
        sheet = book.create_sheet(name)
        sheet.freeze_panes = 'A2'
        if '成员基因名' in headings:
            from openpyxl.utils import get_column_letter
            sheet.column_dimensions[get_column_letter(headings.index('成员基因名') + 1)].width = 60
        for row in (dict(zip(headings, headings)), *tables.get(direction, tables.get(name.lower(), ()))):
            cells = []
            for key in headings:
                value = row.get(key, '')
                if key in numeric:
                    try:
                        number = float(value)
                        if math.isfinite(number): value = number
                    except (TypeError, ValueError): pass
                cell = WriteOnlyCell(sheet, value=value)
                if key == '成员基因名':
                    from openpyxl.styles import Alignment
                    cell.alignment = Alignment(wrap_text=True, vertical='top')
                if isinstance(value, str): cell.data_type = 's'
                cells.append(cell)
            sheet.append(cells)
    book.save(path)


@timed_run
@output_session
def run_david_pair(source_dir, dataset, species, email, *, ease_threshold=1.0, min_count=2,
                   cancel_event=None, prepare_only=False, id_type='OFFICIAL_GENE_SYMBOL',
                   background_mode='david', background_file='', foreground_file='', loc_policy='keep', resume_from=None,
                   connection_mode='system', background_import=None):
    from app import david_analysis as d
    d.validate_connection_mode(connection_mode)
    if foreground_file:
        raise PipelineError('自定义前景列表没有上下调分类；请选择单独上调/下调模式运行该列表。')
    d._cancelled(cancel_event)
    folder = _new_folder('david-up-down', dataset)
    timing_target(folder, cancel_event)
    common = dict(ease_threshold=ease_threshold, min_count=min_count, cancel_event=cancel_event,
                  id_type=id_type, background_mode=background_mode, background_file=background_file,
                  foreground_file='', loc_policy=loc_policy, connection_mode=connection_mode)
    from app.resume_store import Checkpoint, input_snapshot
    config = dict(source_dir=str(Path(source_dir).resolve()), dataset=dataset, species=species,
                  ease_threshold=ease_threshold, min_count=min_count, prepare_only=prepare_only,
                  id_type=id_type, background_mode=background_mode,
                  background_file=str(background_file), foreground_file='', loc_policy=loc_policy,
                  connection_mode=connection_mode)
    if background_import is not None:
        common['background_import'] = background_import
        config['background_import'] = background_import
    checkpoint = Checkpoint(folder, 'david-pair', config, input_snapshot(config), resume_from)
    results = {}; states = {}; errors = {}; probes = {}
    # Validate both lists/backgrounds locally before uploading either foreground.
    for direction in ('up', 'down'):
        try:
            with child_output(folder / ('上调' if direction=='up' else '下调') / '列表检查'):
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
                with child_output(folder / ('上调' if direction=='up' else '下调')):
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
               'connection_mode': connection_mode,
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
        from app.pathway_gene_names import write_chart_workbook
        write_chart_workbook(chart_file, chart_tables, source_dir, dataset, metrics['species'], id_type)
        files.update({'上下调富集结果 Excel': chart_file, 'GO Chart': chart_file, 'KEGG Chart': chart_file})
    d._manifest(folder / 'run_info.tsv', metrics)
    log = '\n'.join(('上调' if row['direction'] == 'up' else '下调') + '：' + row['status'] +
                    f"，编号 {row['submitted_ids']}，GO {row['go_terms']}，KEGG {row['kegg_terms']}" +
                    ('；' + row['error'] if row['error'] else '') for row in summary)
    log += '\n上下调分别富集，结果以Up/Down两张工作表保存。'
    metrics['summary']=log
    d._manifest(folder / 'run_info.tsv', metrics)
    (folder / 'analysis.log').write_text(log, encoding='utf-8')
    return RunResult(folder, metrics, files, log)


@output_session
def run_paired_graph(module_key, result, settings, cancel_event=None, resume_from=None):
    from app.graphs import run_graph, GraphSource
    from app.david_analysis import _manifest, _cancelled
    from app.runtime_progress import emit
    folder = _new_folder('david-paired-' + module_key, result.metrics['dataset'])
    from app.resume_store import Checkpoint, input_snapshot, read_checkpoint
    config=dict(module=module_key,settings=settings,dataset=result.metrics['dataset'],species=result.metrics['species'])
    index=Checkpoint(folder,'paired-plot',config,{},resume_from)
    previous=index.data.get('partial',{}).copy()
    files, outcomes = {}, []
    selected = 0
    kind = 'go' if module_key == 'go_bubble' else 'kegg'
    for direction in ('up', 'down'):
        if cancel_event is not None and cancel_event.is_set():
            outcomes.append(dict(direction=direction,module=module_key,status='cancelled',reason='绘图已取消',benjamini_threshold=settings.get('benjamini_threshold','1')))
            continue
        values = {**settings, 'species': result.metrics['species'],
                  'dataset': '蛋白组' if result.metrics['dataset'] == 'protein' else '乙酰化组',
                  'direction': direction.title(), 'background': result.metrics.get('background_label','未知（旧表）'),
                  'id_type': result.metrics.get('id_type','REFSEQ_PROTEIN')}
        emit(direction.title()+' '+kind.upper()+' 绘图', 'app/david_pair.py')
        state, message = 'complete', ''
        try:
            if result.metrics.get(direction + '_status') != 'complete':
                state, message = 'blocked', '该方向 DAVID 未完成，无法绘图。'
            else:
                checkpoint_folder=folder/'运行记录'/('上调' if direction=='up' else '下调')
                checkpoint_folder.mkdir(parents=True,exist_ok=True)
                original=(Path(result.metrics[direction+'_result_dir'])/'DAVID_results.xlsx' if result.metrics.get(direction+'_result_dir') else Path(result.files['GO Chart' if kind=='go' else 'KEGG Chart']))
                checkpoint=Checkpoint(checkpoint_folder,'paired-plot-direction',values,input_snapshot({'enrichment_path':str(original)}),previous.get(direction))
                index.data.setdefault('partial',{})[direction]=str(checkpoint.path);index.save()
                plotted=checkpoint.get('plot')
                if plotted is None:
                    with child_output(folder / ('上调' if direction=='up' else '下调')):
                        plotted = run_graph(module_key, GraphSource(enrichment_path=str(result.files['GO Chart' if kind == 'go' else 'KEGG Chart'])), values, cancel_event)
                    checkpoint.put('plot',plotted)
                files.update({direction.title() + ' · ' + label: path for label, path in plotted.files.items()})
                state = 'empty' if plotted.metrics.get('outcome')=='empty' else 'complete'
                message = plotted.metrics.get('reason') or ('导入 '+plotted.metrics.get('total_terms','?')+' 条，筛选 '+plotted.metrics.get('selected_terms','?')+' 条；本地绘图 Benjamini≤'+values.get('benjamini_threshold','1'))
                if state=='complete': selected += 1
        except Exception as exc:
            state, message = ('cancelled' if cancel_event is not None and cancel_event.is_set() else 'failed'), str(exc)
            (folder/(direction+'-error.log')).write_text(str(exc)+'\n'+getattr(exc,'log',''),encoding='utf-8')
        outcomes.append({'direction':direction, 'module':module_key, 'status':state,
                         'reason':message, 'benjamini_threshold':values.get('benjamini_threshold','1')})
        emit(direction.title()+' '+kind.upper()+'：'+state+' '+message, 'app/david_pair.py')
    import json
    details = folder/'direction-outcomes.json'
    details.write_text(json.dumps(outcomes,ensure_ascii=False,indent=2),encoding='utf-8')
    files['上下调状态与筛选条件']=details
    files['续跑记录']=index.path
    failed = any(x['status'] in ('failed','blocked') for x in outcomes)
    succeeded = any(x['status'] in ('complete','empty') for x in outcomes)
    metrics = {'status': 'cancelled' if cancel_event is not None and cancel_event.is_set() else 'partial' if failed and succeeded else 'failed' if failed else 'complete',
               'stage': 'david-paired-plot', 'direction': 'both',
               'outcome': 'cancelled' if cancel_event is not None and cancel_event.is_set() else 'empty' if not selected and not failed else 'plots',
               'dataset': result.metrics['dataset'], 'module': module_key, 'plots': str(selected),
               'benjamini_threshold':settings.get('benjamini_threshold','1'),
               'source_run_dir': str(result.run_dir),
               'summary':'\n'.join(x['direction']+' '+x['status']+'：'+x['reason'] for x in outcomes)}
    _manifest(folder / 'run_info.tsv', metrics)
    return RunResult(folder, metrics, files, metrics['summary'])
