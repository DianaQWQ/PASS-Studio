"""Desktop drafts and adapters to the existing, versioned workflow presets."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import secrets

from app.proteomics import CONFIG_DIR, PipelineError, read_settings


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name('.write-' + secrets.token_hex(8))
    try:
        with temporary.open('x', encoding='utf-8') as handle:
            json.dump(value, handle, ensure_ascii=False, indent=2, allow_nan=False)
            handle.flush(); os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def workspace_key(settings):
    identity = [settings['project'], os.path.normcase(str(Path(settings['results_root']).resolve()))]
    return hashlib.sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest()[:24]


def attempt_records(value):
    if not isinstance(value,dict):raise PipelineError('任务结果身份无法转换，原文保留。')
    for key,item in value.items():
        if not isinstance(key,str) or not isinstance(item,dict) or set(item)!={'job_id','task_id','status'} or any(not isinstance(v,str) or len(v)>512 for v in item.values()):
            raise PipelineError('任务结果身份字段无法转换，原文保留。')
    return {key:dict(item) for key,item in value.items()}


def save_project_draft(path, key, config, validator, reset=False):
    """Never overwrite an unreadable or unconvertible draft by autosaving defaults."""
    path=Path(path)
    data={'schema_version':1,'projects':{}}
    if path.is_file():
        raw=path.read_bytes()
        try:
            data=json.loads(raw.decode('utf-8'))
            if data.get('schema_version')!=1 or not isinstance(data.get('projects'),dict): raise ValueError('草稿结构无效')
            if key in data['projects']: validator(data['projects'][key])
        except (ValueError,TypeError,KeyError,PipelineError) as exc:
            if not reset: raise PipelineError('旧草稿未能转换，原文件已保留；请明确备份旧草稿并新建。') from exc
            if not isinstance(data,dict) or data.get('schema_version')!=1 or not isinstance(data.get('projects'),dict): data={'schema_version':1,'projects':{}}
        if reset:
            backup=path.parent/'draft-backups'/(path.name+'.'+secrets.token_hex(8)+'.bak')
            backup.parent.mkdir(parents=True,exist_ok=True)
            with backup.open('xb') as handle: handle.write(raw)
    data['projects'][key]=config
    write_json(path,data)


def recipe(values):
    if not isinstance(values, dict): raise PipelineError('分析配置须为对象。')
    if values.get('schema_version', 1) != 1: raise PipelineError('分析配置版本不受支持。')
    from app.data_workflow import chart_catalog
    from app.preparation import default_registry
    mode, dataset = values.get('mode', 'preprocess'), values.get('dataset', 'protein')
    if mode not in {'prepare', 'preprocess', 'graph'} or dataset not in {'protein', 'acetyl'}:
        raise PipelineError('配置的数据类型或步骤不受支持。')
    def text(value, limit=4096):
        if not isinstance(value, str) or len(value) > limit or '\x00' in value:
            raise PipelineError('配置字段格式无效或超过长度限制。')
        return value
    def fields(data, allowed):
        if not isinstance(data, dict) or set(data) - set(allowed): raise PipelineError('配置包含未知参数。')
        return {k: text(v, 16000) for k, v in data.items()}
    analysis = fields(values.get('analysis', {}), read_settings(CONFIG_DIR / 'analysis-defaults.csv'))
    charts = {c.key: c for c in chart_catalog(dataset)}
    chosen = values.get('charts', ['pca'])
    if not isinstance(chosen, list) or not all(isinstance(c, str) for c in chosen) or len(chosen) > len(charts) or len(set(chosen)) != len(chosen) or set(chosen) - set(charts):
        raise PipelineError('配置中的图形选择无效。')
    graph = values.get('graph_settings', {})
    if not isinstance(graph, dict) or set(graph) - set(charts): raise PipelineError('配置中的图形参数无效。')
    editing_chart = values.get('editing_chart', chosen[0] if chosen else 'pca')
    if editing_chart not in charts: raise PipelineError('当前编辑图形无效。')
    graph = {key: fields(params, [p.key for p in charts[key].parameters]) for key, params in graph.items()}
    mapping = values.get('sample_mapping', [])
    design_rows = values.get('design_rows', [])
    if not isinstance(mapping, list) or not isinstance(design_rows, list) or max(len(mapping), len(design_rows)) > 1000:
        raise PipelineError('样本设计过大或格式无效。')
    if any(not isinstance(x, dict) or set(x) != {'experiment','group'} for x in mapping): raise PipelineError('MaxQuant 分组结构无效。')
    if any(not isinstance(x, dict) or set(x) != {'column','group'} for x in design_rows): raise PipelineError('样本设计结构无效。')
    mapping = [{'experiment': text(x['experiment']), 'group': text(x['group'])} for x in mapping]
    if any(x['group'] not in {'case', 'control', 'exclude'} for x in mapping): raise PipelineError('MaxQuant 分组无效。')
    design_rows = [{'column': text(x['column']), 'group': text(x['group'])} for x in design_rows]
    source_options = fields(values.get('source_options', {}), [p.key for p in default_registry().source('maxquant').parameters])
    return {'schema_version': 1, 'mode': mode, 'dataset': dataset,
            **{k: text(values.get(k, '')) for k in ('source', 'design', 'protein')},
            'analysis': analysis, 'charts': chosen, 'graph_settings': graph, 'editing_chart':editing_chart,
            'sample_mapping': mapping, 'source_options': source_options,
            'design_rows': design_rows, 'design_dirty': bool(values.get('design_dirty', False))}


def _all_presets():
    from app.presets import built_in_presets, load_presets
    return (*built_in_presets(), *load_presets())


def from_preset(preset):
    from app.data_workflow import chart_catalog, resolve_graph_key
    stages = set(preset.stages)
    if stages == {'maxquant_import'}:
        from app.presets import preparation_plan
        plan = preparation_plan(preset)
        if len(plan.datasets) != 1: raise PipelineError('此预设包含多组学整理，请在独立批处理窗口中使用。')
        dataset, mode, chosen = plan.datasets[0], 'prepare', ['pca']
        extra = {'sample_mapping': list(plan.sample_mapping), 'source_options': plan.source_options}
    elif stages in ({'preprocess'}, {'acetyl'}):
        dataset, mode, chosen = ('protein' if 'preprocess' in stages else 'acetyl'), 'preprocess', ['pca']
        extra = {}
    else:
        matches = []
        for dataset in ('protein', 'acetyl'):
            keys = {resolve_graph_key(dataset, c.key): c.key for c in chart_catalog(dataset)}
            if stages and stages <= set(keys): matches.append((dataset, [keys[s] for s in preset.stages]))
        if len(matches) != 1: raise PipelineError('此预设包含多阶段或专项分析，请在独立批处理窗口中使用。')
        dataset, chosen = matches[0]; mode = 'graph'; extra = {}
    settings = {}
    for chart in chart_catalog(dataset):
        key = resolve_graph_key(dataset, chart.key)
        params = dict(preset.graph_settings.get(key, {}))
        if chart.key == 'volcano': params = {**(preset.plot if dataset == 'protein' else preset.acetyl_plot), **params}
        allowed = {p.key for p in chart.parameters}
        settings[chart.key] = {k: v for k, v in params.items() if k in allowed}
    design = preset.design_file
    if design.startswith('bundled:'): design = str(CONFIG_DIR / Path(design.removeprefix('bundled:')).name)
    return recipe({'mode': mode, 'dataset': dataset, 'analysis': preset.analysis, 'charts': chosen,
                   'graph_settings': settings, 'design': design, 'design_rows': list(preset.design_rows), **extra})


def preset_catalog():
    result = []
    for preset in _all_presets():
        try:
            config = from_preset(preset)
            result.append({'name': preset.name, 'compatible': True, 'dataset': config['dataset'], 'mode': config['mode'], 'reason': ''})
        except PipelineError as exc:
            result.append({'name': preset.name, 'compatible': False, 'reason': str(exc)})
    return result


def load_preset(name):
    for preset in _all_presets():
        if preset.name == name: return from_preset(preset)
    raise PipelineError('预设不存在，请刷新列表。')


def save_preset(name, values):
    from app.data_workflow import resolve_graph_key, chart_catalog
    from app.presets import WorkflowPreset, STAGES, save_preset as save
    from app.preparation import PreparationPlan
    config = recipe(values)
    dataset, mode = config['dataset'], config['mode']
    effective = {}
    for chart in chart_catalog(dataset):
        if mode != 'graph' or chart.key not in config['charts']: continue
        try:
            effective[chart.key] = {p.key: p.validate(config['graph_settings'].get(chart.key, {}).get(p.key, p.default)) for p in chart.parameters}
        except ValueError as exc: raise PipelineError(str(exc)) from exc
    graph = {resolve_graph_key(dataset, k): v for k, v in effective.items()}
    preparation = {}
    if mode == 'prepare':
        selected = {'maxquant_import'}
        preparation = PreparationPlan('maxquant', '', (dataset,), tuple(config['sample_mapping']), config['source_options'], {}).to_dict()
    elif mode == 'preprocess': selected = {'preprocess' if dataset == 'protein' else 'acetyl'}
    else: selected = {resolve_graph_key(dataset, key) for key in config['charts']}
    analysis = {**read_settings(CONFIG_DIR / 'analysis-defaults.csv'), **config['analysis']}
    from app.module_contracts import get_module
    if mode == 'preprocess' and dataset == 'protein': get_module('preprocess').validate_settings(analysis)
    plot = {**read_settings(CONFIG_DIR / 'plot-starter.csv'), **effective.get('volcano', {})}
    preset = WorkflowPreset(name, tuple(s for s in STAGES if s in selected),
                            config['design'] or 'bundled:sample-design.csv', analysis, plot,
                            acetyl_plot=plot, graph_settings=graph, preparation_settings=preparation,
                            workflow_mode=dataset, design_rows=tuple(config['design_rows']))
    save(preset)
    return {'name': name, 'presets': preset_catalog()}
