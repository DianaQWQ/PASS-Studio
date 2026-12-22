"""Per-graph batch input bindings. Only adapts the existing stage contracts."""
from dataclasses import replace
import json

from app.proteomics import PipelineError


def bindings(row):
    value = row.get('graph_inputs', '')
    try:
        value = json.loads(value or '{}') if isinstance(value, str) else value
        if not isinstance(value, dict): raise ValueError('需要按模块保存的配置')
        from app.graphs import catalog
        from app.generic_plots import catalog as generic_catalog
        graphs = {g.key: g for g in (*catalog(),*generic_catalog())}
        from app.presets import DAVID_DEFAULTS, _graph_required_inputs
        for key, entry in value.items():
            if key not in graphs and key != 'david_enrichment': raise ValueError('未知模块：' + key)
            if not isinstance(entry, dict) or set(entry) - {'inputs', 'settings'}: raise ValueError('模块配置结构无效：' + key)
            inputs, settings = entry.get('inputs', {}), entry.get('settings', {})
            if not isinstance(inputs, dict) or not isinstance(settings, dict): raise ValueError('模块输入及参数须为字段表')
            allowed_inputs = {'gene_set_name','foreground_file','background_file','gene_set_inputs'} if key == 'david_enrichment' else set(_graph_required_inputs(key, graphs[key].source_kind))
            if key=='david_enrichment' and settings.get('analysis_mode')=='preprocessed':allowed_inputs.update({'preprocess_dir','acetyl_dir'})
            if key in graphs and key.split('_',1)[0] in {'protein','acetyl'}:
                allowed_inputs.add(key.split('_',1)[0] + '_matrix_file')
            allowed_settings = set(DAVID_DEFAULTS) if key == 'david_enrichment' else {p.key for p in graphs[key].parameters}
            if set(inputs)-allowed_inputs or set(settings)-allowed_settings: raise ValueError('存在无法转换的输入或参数：' + key)
            if any(not isinstance(v,str) or '\x00' in v or len(v)>200000 for v in (*inputs.values(), *settings.values())): raise ValueError('输入字段格式无效：' + key)
        return value
    except (ValueError, TypeError) as exc:
        raise PipelineError('逐图配置未转换，原设置须修正：' + str(exc)) from exc


def effective(preset, row, stage):
    entry = bindings(row).get(stage, {})
    inputs = {**row, **entry.get('inputs', {})}
    settings = entry.get('settings', {})
    from app.matrix_input import is_matrix
    if is_matrix(stage):
        # Explicit form bindings take precedence over legacy per-chart fields.
        field=stage.split('_',1)[0]+'_matrix_file'
        try:
            if field in entry.get('inputs',{}):
                files=json.loads(inputs.get('matrix_files','') or '{}');files[stage]=entry['inputs'][field]
                inputs['matrix_files']=json.dumps(files,ensure_ascii=False)
            if 'matrix_import' in settings:
                rules=json.loads(inputs.get('matrix_inputs','') or '{}');rules[stage]=json.loads(settings['matrix_import'])
                inputs['matrix_inputs']=json.dumps(rules,ensure_ascii=False)
        except (ValueError,TypeError) as exc: raise PipelineError('旧矩阵规则未转换，请明确重新配置本图。') from exc
    if stage == 'david_enrichment':
        preset = replace(preset, david_settings={**preset.david_settings, **settings})
    elif settings:
        preset = replace(preset, graph_settings={**preset.graph_settings, stage:{**preset.graph_settings.get(stage,{}), **settings}})
    return preset, inputs


def row_missing(preset, row):
    """Use the same dependency contract, resolving each graph's own bindings."""
    from app.presets import STAGES, stage_required_inputs, stage_produced_inputs
    from app.workflow_config import CompiledWorkflow
    from app.matrix_input import is_matrix, CUSTOM
    produced, missing = set(), []
    for stage in preset.stages:
        own, inputs = effective(preset, row, stage)
        spec = STAGES[stage]
        required = tuple(k for k in stage_required_inputs(spec, own) if k not in produced)
        matrix = (stage,) if is_matrix(stage) and own.graph_settings.get(stage,{}).get('matrix_source') == CUSTOM else ()
        background = own.david_settings.get('background_mode','david') if stage == 'david_enrichment' and own.david_settings.get('analysis_mode') == 'custom' else None
        plan = CompiledWorkflow((stage,), required, (), '', matrix, background)
        missing.extend(plan.missing(inputs))
        produced.update(stage_produced_inputs(spec, own))
    return list(dict.fromkeys(missing))


def row_calculation(row):
    """Replot may change graph settings, never file bindings or DAVID inputs."""
    result = dict(row)
    value = bindings(row)
    for stage, entry in value.items():
        if stage not in {'david_enrichment', 'site_count'}:
            entry.pop('settings', None)
    result['graph_inputs'] = json.dumps(value, ensure_ascii=False, sort_keys=True) if value else ''
    return result
