"""React custom analysis workspace; all execution stays in registered runners."""
from dataclasses import asdict
from collections import OrderedDict
import copy
import json
import math
from pathlib import Path
from sys import getsizeof
from threading import RLock

from app.desktop_workspace import workspace_key, write_json, save_project_draft
from app.proteomics import PipelineError
from app.custom_inputs import bindings
from app.input_import import digest

_preview_tables = OrderedDict()
_preview_lock = RLock()
_preview_cache_bytes = 64 * 1024**2
_preview_max_file_bytes = 32 * 1024**2
_FIXED_PREVIEW_SHEETS = {
    'pro_centered.xlsx': ('Normalized_FC_Pval',),
    'pro_DE.xlsx': ('All',),
    'ace_pro_merged.xlsx': ('Merged_Data', 'All_Filtered'),
}


def _fixed_preview(path: Path, header_row: int = 1):
    preferred = _FIXED_PREVIEW_SHEETS.get(path.name, ())
    info = table({'path': str(path), 'header_row': header_row})
    if info['needs_sheet']:
        from app.desktop_tables import _default_sheet
        chosen = next((name for name in preferred if name in info['sheets']), None)
        if chosen is None:
            chosen = _default_sheet(info['sheets'])
        info = table({'path': str(path), 'sheet': chosen, 'header_row': header_row})
    return info


def module_catalog(scope='omics'):
    from app.graphs import catalog
    from app.desktop_batch import parameter
    from app.presets import _graph_required_inputs, INPUT_LABELS
    from app.matrix_input import is_matrix
    modules = []
    for graph in catalog():
        matrix = is_matrix(graph.key)
        kind = 'matrix' if matrix else 'volcano' if graph.key in {'volcano','acetyl_volcano'} else graph.source_kind
        fields = (graph.key.split('_',1)[0] + '_matrix_file',) if matrix else _graph_required_inputs(graph.key, graph.source_kind)
        modules.append({'key':graph.key,'label':graph.label,'kind':kind,'group':graph.category,
                        'description':graph.description,'runner':{'matrix':'app.graph_matrix.run_matrix_graph','volcano':'app.graph_custom_volcano.run_custom_volcano','enrichment':'app.enrichment.run_enrichment_graph','protein+acetyl':'app.graph_joint.run_joint_graph','external_pair':'app.graph_external_venn.run_external_venn','site':'app.graph_site.run_site_volcano'}.get(kind,'app.graph_site.run_site_count' if graph.key=='site_count' else 'app.graph_enzyme.run_enzyme_graph'),
                        'inputs':[{'key':key,'label':INPUT_LABELS.get(key, '独立矩阵文件' if key.endswith('_matrix_file') else key),'kind':'folder' if key.endswith('_dir') else 'file'} for key in fields],
                        'parameters':[parameter(p) for p in graph.parameters]})
    modules.append({'key':'david_enrichment','label':'DAVID 富集分析','kind':'david','group':'富集分析','description':'自定义基因集或原分析结果；本地预览不联网。执行使用原 DAVID SOAP 接口。','runner':'app.david_analysis.run_david_analysis','inputs':[], 'parameters':[]})
    if scope == 'omics': return modules
    from app.generic_plots import catalog as generic_catalog
    general = [{'key':g.key,'label':g.label,'kind':'generic','group':g.category,
                'description':g.description,'runner':'app.generic_plots.run',
                'inputs':[{'key':k,'label':'输入文件' if k=='external_file' else '第二个集合文件','kind':'file'}
                          for k in _graph_required_inputs(g.key,g.source_kind)],
                'parameters':[parameter(p) for p in g.parameters]} for g in generic_catalog()]
    return general if scope == 'general' else modules+general


def module_value(key):
    from app.matrix_input import is_matrix
    from app.presets import DAVID_DEFAULTS
    settings = {'matrix_source':'自定义文件'} if is_matrix(key) else {'analysis_mode':'custom', **{k:v for k,v in DAVID_DEFAULTS.items() if k != 'analysis_mode'}} if key == 'david_enrichment' else {}
    return {'inputs':{},'settings':settings}


def shape(value, scope='all'):
    if not isinstance(value,dict) or value.get('schema_version',1)!=1 or set(value)-{'schema_version','module','modules','source_variant'}: raise PipelineError('自定义草稿版本或结构无效。')
    available = {m['key'] for m in module_catalog(scope)}
    if value.get('module') not in available: raise PipelineError('自定义模块无效。')
    modules = value.get('modules',{})
    if set(modules)-available: raise PipelineError('此工作区包含其他类型的模块，原配置保留，请在对应入口打开。')
    bindings({'graph_inputs':modules})
    from app.desktop_batch import private_check
    private_check(value)
    result={'schema_version':1,'module':value['module'],'modules':copy.deepcopy(modules)}
    if 'source_variant' in value:
        variant=value['source_variant']
        if variant not in {value['module']+suffix for suffix in ('',':file',':library',':result')}:raise PipelineError('未知数据来源配置，原值保留。')
        result['source_variant']=variant
    return result


def _read_preview(spec):
    from app.david_custom import inspect_source
    path=Path(spec.get('path',''))
    if path.suffix.lower()=='.xlsx' and path.is_file() and spec.get('sheet'):
        from app.xlsx_reader import load_workbook
        book=load_workbook(path,read_only=True,data_only=True)
        try: sheets=list(book.sheetnames)
        finally: book.close()
        if spec['sheet'] not in sheets:
            return {'source':str(path),'sheets':sheets,'sheet':spec['sheet'],'needs_sheet':True,'columns':[],'rows':[]}
    return inspect_source(spec)


def _preview(spec):
    # Only the display API uses this cache. Checks and runs read the input afresh.
    if not spec.get('path') or spec.get('text'):
        return _read_preview(spec)
    path = Path(spec['path']).expanduser().resolve()
    if not path.is_file() or path.stat().st_size > _preview_max_file_bytes:
        return _read_preview(spec)
    # A content digest also detects changes made with the same size and timestamp.
    fingerprint = digest(path)
    key = (str(path), fingerprint, spec.get('sheet'), spec.get('header_row', 1), spec.get('has_header', True))
    with _preview_lock:
        if key in _preview_tables:
            _preview_tables.move_to_end(key)
            return _preview_tables[key][0]
        data = _read_preview({**spec, 'path': str(path)})
        if data.get('needs_sheet') or fingerprint != digest(path):
            return data
        # Include both sets of rows and count shared values conservatively.
        size = sum(getsizeof(records) + sum(
            getsizeof((number, row)) + getsizeof(row) + sum(map(getsizeof, row))
            for number, row in records
        ) for records in (data.get('original_rows', ()), data['rows']))
        if size <= _preview_cache_bytes:
            while _preview_tables and (len(_preview_tables) >= 3 or
                    size + sum(entry[1] for entry in _preview_tables.values()) > _preview_cache_bytes):
                _preview_tables.popitem(last=False)
            _preview_tables[key] = data, size
        return data


def table(values):
    spec = {k:values[k] for k in ('path','text','sheet','header_row','has_header') if k in values}
    data = _preview(spec)
    offset=max(0,int(values.get('offset',0)))
    def clean(v):
        if isinstance(v,float) and not math.isfinite(v): return None
        return v if v is None or isinstance(v,(str,int,float,bool)) else str(v)
    return {**{k:v for k,v in data.items() if k not in {'rows','original_rows'}},'row_count':len(data['rows']),
            'original_row_count':len(data.get('original_rows',[])),
            'original_rows':[[n,[clean(v) for v in row]] for n,row in data.get('original_rows',[])[offset:offset+50]],
            'rows':[[n, [clean(v) for v in row]] for n,row in data['rows'][offset:offset+50]],'limited':len(data['rows'])>50}


def check_module(key, value):
    """Read-only previews share the exact importers used when executing."""
    if key=='david_enrichment' and value.get('settings',{}).get('analysis_mode')=='preprocessed':
        from app.desktop_separated import david_result_preview
        return david_result_preview(value)
    if key.startswith('generic_'):
        from app.generic_plots import preview
        return preview(key,value)
    from app.graphs import catalog
    from app.matrix_input import is_matrix
    from app.custom_inputs import effective
    from app.presets import WorkflowPreset, DEFAULT_DESIGN
    bindings({'graph_inputs':{key:value}})
    settings, inputs = value.get('settings',{}), value.get('inputs',{})
    graph = next((g for g in catalog() if g.key == key),None)
    settings = {**{p.key:p.default for p in graph.parameters}, **settings} if graph else settings
    if graph:
        for p in graph.parameters: p.validate(settings[p.key])
    if is_matrix(key) and settings.get('matrix_source')=='自定义文件':
        from app.matrix_input import RSD_COMPLETE, preview, options
        from app.custom_inputs import effective
        source = inputs.get(key.split('_',1)[0]+'_matrix_file','')
        result = preview(source,options(settings.get('matrix_import','{}')),key.split('_',1)[1],
                         rsd_rule=settings.get('rsd_rule',RSD_COMPLETE))
        return {'valid':True,'summary':result['processing_rule'],'details':{k:v for k,v in result.items() if k!='preview'},'columns':['原始行','编号','标签',*result['columns'],'FC','P'],'rows':[[None if isinstance(x,float) and not math.isfinite(x) else x for x in row] for row in result['preview']]}
    if key in {'volcano','acetyl_volcano'} and Path(inputs.get('preprocess_dir' if key=='volcano' else 'acetyl_dir','')).is_file():
        from app.graph_custom_volcano import read_custom_volcano, custom_thresholds
        custom_thresholds(settings)
        result = read_custom_volcano(inputs.get('preprocess_dir' if key=='volcano' else 'acetyl_dir',''),'protein' if key=='volcano' else 'acetyl',settings)
        return {'valid':True,'summary':f"有效绘图 {len(result['data'])} 行；未绘制 {len(result['audit'])-len(result['data'])} 行。输入方向：{result['fc_comparison']}，绘图统一为实验组/对照组；P 值不变。",'columns':['原始行','编号','标签','FC','P'],'rows':[[r['input_excel_row'],r['protein_accession'],r['gene'],r['fc'],r['p_value']] for r in result['data'][:50]],'details':{'工作表':result['sheet'],'尺度':result['fc_scale'],'阈值':custom_thresholds(settings)}}
    if key=='david_enrichment':
        from app.david_custom import batch_inputs, preview_inputs
        prepared=batch_inputs(settings,inputs)
        prepared.pop('expected_selection_signature',None)
        result = preview_inputs(prepared,settings.get('id_type','REFSEQ_PROTEIN'),settings.get('species',''))
        return {'valid':result['valid'],'summary':f"实际前景 {result['foreground']['unique_count']} 个；问题 {result['issue_count']}；背景缺项 {len(result['background_missing'])}。尚未联网。",'david':result}
    if key in {'go_bubble','kegg_bubble'}:
        from app.enrichment import read_david, _select
        records,_ = read_david(inputs.get('enrichment_path',''),key.split('_')[0],dataset=settings.get('dataset',''),direction=settings.get('direction','Up'),species=settings.get('species',''),background=settings.get('background',''),id_type=settings.get('id_type',''),input_sheet=settings.get('input_sheet',''))
        needs_terms=settings.get('selection_mode')=='指定通路 ID' and not settings.get('term_ids','').strip()
        selected = [] if needs_terms else _select(records,settings)
        return {'valid':not needs_terms,'summary':f'导入 {len(records)} 条；按原规则选择 {len(selected)} 条。'+('请先在通路表勾选 ID，再重新检查。' if needs_terms else ''),'terms':records,'columns':['分类','通路 ID','名称','Count','Benjamini','Fold Enrichment'],'rows':[[r['category'],r['term_id'],r['term_name'],r['count'],r['benjamini'],r['fold_enrichment']] for r in records[:50]]}
    if key=='external_venn':
        previews=[]
        for role,field in (('a','external_file'),('b','external_file_2')):
            info=table({'path':inputs.get(field,''),'sheet':settings.get('sheet_'+role,''),'header_row':settings.get('header_row_'+role,1)})
            if info['needs_sheet'] or settings.get('column_'+role) not in [c.split(': ',1)[1] for c in info['columns']]: raise PipelineError('请明确选择两份鉴定表的工作表、表头行和编号列。')
            previews.append(info)
        return {'valid':True,'summary':'两份鉴定表已按所选编号列预览；集合清理与计算由原 R 运行器执行。','tables':previews}
    if graph and graph.source_kind=='protein+acetyl':
        from app.graph_joint import _verify_inputs, composition_site_file
        pro,ace=_verify_inputs(inputs.get('preprocess_dir',''),inputs.get('acetyl_dir',''),key)
        paths=[pro.run_dir/('pro_centered.xlsx' if key in {'gene_venn','composition'} else 'pro_DE.xlsx'),ace.run_dir/'ace_pro_merged.xlsx']
        previews=[_fixed_preview(path, 1) for path in paths]
        if key=='composition': previews.append(_fixed_preview(composition_site_file(ace.run_dir), 2))
        return {'valid':True,'summary':'原联合图输入定位器检查通过。按原固定工作表和列读取，不要求来源绑定。','tables':previews}
    if key=='site_volcano':
        from app.graph_site import load_site_count_result
        result=load_site_count_result(inputs.get('site_dir',''))
        return {'valid':True,'summary':'位点统计完成状态和数据校验值通过。','tables':[table({'path':str(result.files['位点数量统计 CSV'])})]}
    if graph and graph.source_kind in {'protein','acetyl'}:
        from app.preflight import check_dataset_graphs
        kind='volcano' if key in {'volcano','acetyl_volcano'} else key.split('_',1)[1]
        report=check_dataset_graphs(graph.source_kind,(kind,),inputs.get('preprocess_dir' if graph.source_kind=='protein' else 'acetyl_dir',''),{kind:settings})
        report.require()
        return {'valid':True,'summary':'本软件结果输入检查通过。','details':report.to_dict()}
    # Fixed-format specialist inputs keep their original contracts. Preview is
    # explicitly distinct from the R runtime's full validation.
    previews=[]
    for field,path in inputs.items():
        p=Path(path)
        if p.is_dir():
            if key in {'nine_quadrant','gene_venn','composition','de_bar','de_venn'}:
                required = ['pro_centered.xlsx'] if key=='gene_venn' and field=='preprocess_dir' else ['pro_DE.xlsx'] if field=='preprocess_dir' else ['ace_pro_merged.xlsx'] + (['ace.xlsx'] if key=='composition' else [])
            else: required=['site_counts.csv'] if key=='site_volcano' else []
            for name in required:
                if not (p/name).is_file(): raise PipelineError('缺少必要输入：'+str(p/name))
            candidates=[p/name for name in required] or sorted(p.glob('*.xlsx'))[:1]
            if not candidates: raise PipelineError('目录中没有可预览表格：'+str(p))
            p=candidates[0]
        if not p.is_file(): raise PipelineError('输入不存在：'+str(p))
        previews.append(_fixed_preview(p, 2 if key=='site_count' else 1))
    if not previews: raise PipelineError('请选择模块输入。')
    return {'valid':True,'summary':'固定格式输入已读取。完整字段及数值校验由原运行器执行；不新增或改变列含义。','tables':previews}


class CustomWorkspace:
    def __init__(self,state):
        self.state=state
        self.draft_path=state.settings_path.with_name(state.settings_path.stem+'-custom.json')

    def path(self, scope):
        return self.state.settings_path.with_name(self.state.settings_path.stem+('-plotting.json' if scope=='general' else '-custom.json'))

    def scope(self, values):
        scope=values.get('scope','omics')
        if scope not in {'general','omics','all'}: raise PipelineError('未知分析工作区。')
        return scope

    def catalog(self, values=None):
        from app.david_analysis import SPECIES_TAXIDS, CONNECTION_MODES
        from app.david_email_settings import load_email
        scope=self.scope(values or {}); path=self.path(scope)
        draft={'schema_version':1,'module':'generic_pca' if scope=='general' else 'protein_pca','modules':{}}
        error=''
        try:
            if path.is_file():
                data=json.loads(path.read_text(encoding='utf-8'))
                if data.get('schema_version')!=1: raise PipelineError('未知草稿版本')
                draft=shape(data['projects'].get(workspace_key(self.state.settings),draft),scope)
        except (ValueError,OSError,KeyError,TypeError,PipelineError) as exc: error='自定义草稿未读取，原文件保留：'+str(exc)
        return {'modules':module_catalog(scope),'draft':draft,'draft_error':error,'species':list(SPECIES_TAXIDS) if scope!='general' else [],'connection_modes':CONNECTION_MODES if scope!='general' else {},'email':load_email() if scope!='general' else ''}

    def save(self,values):
        scope=self.scope(values);config=shape(values['config'],scope)
        with self.state.lock:
            if any(values.get('workspace',{}).get(k)!=self.state.settings[k] for k in ('project','results_root')): raise PipelineError('项目已切换，旧自定义草稿未保存。')
            save_project_draft(self.path(scope),workspace_key(self.state.settings),config,lambda v:shape(v,scope),bool(values.get('reset')))
        return {'saved':True}

    def run(self,values):
        from app.presets import WorkflowPreset, PRESET_SCHEMA_VERSION, DEFAULT_DESIGN
        from app.desktop_batch import CSV_FIELDS
        from app.proteomics import CONFIG_DIR,read_settings
        scope=self.scope(values);config=shape(values['config'],scope); key=config['module']; value=config['modules'].get(key,module_value(key))
        preview=check_module(key,value)
        if not preview.get('valid'): raise PipelineError('请修正输入问题并重新检查实际提交列表。')
        row={k:'' for k in CSV_FIELDS}; row['label']=next(m['label'] for m in module_catalog('all') if m['key']==key)
        row.update(value['inputs'])
        settings=value['settings'].copy()
        if key=='david_enrichment':
            if not values.get('confirm_online'): raise PipelineError('请确认将本次预览的编号提交至 DAVID 在线服务。')
            if settings.get('analysis_mode')=='preprocessed':
                if values.get('selection_signature')!=preview['selection_signature']:raise PipelineError('提交列表已变化，请重新检查。')
            else:
                if values.get('selection_signature')!=preview['david']['selection_signature']: raise PipelineError('输入文件或实际编号已变化，请重新检查并确认实际提交列表。')
                from app.david_custom import batch_inputs
                own=batch_inputs(settings,row);own['expected_selection_signature']=preview['david']['selection_signature']
                row['gene_set_inputs']=json.dumps(own,ensure_ascii=False)
        preset=WorkflowPreset(row['label'],(key,),DEFAULT_DESIGN,read_settings(CONFIG_DIR/'analysis-defaults.csv'),read_settings(CONFIG_DIR/'plot-starter.csv'),graph_settings={key:settings} if key!='david_enrichment' else {},david_settings=settings if key=='david_enrichment' else {})
        batch={'schema_version':1,'preset':{'schema_version':PRESET_SCHEMA_VERSION,**asdict(preset)},'items':[row]}
        task_config={'schema_version':1,'module':key,'source_variant':str(values.get('variant',key)),'modules':{key:copy.deepcopy(value)}}
        return self.state.batch.start({**values,'config':batch,'custom_config':task_config,'custom_scope':scope})

    def dispatch(self,action,values):
        if action.startswith('separated-'):
            from app.desktop_separated import dispatch
            return dispatch(self.state,action.removeprefix('separated-'),values)
        if action=='catalog': return self.catalog(values)
        if action=='draft': return self.save(values)
        if action=='table': return table(values)
        if action=='source-tables':
            result=[]
            for value in values.get('paths',[]):
                path=Path(value)
                candidates=[path] if path.is_file() else sorted(path.iterdir()) if path.is_dir() else []
                result.extend(str(p) for p in candidates if p.is_file() and p.suffix.lower() in {'.xlsx','.csv','.tsv','.txt'})
            return list(dict.fromkeys(result))[:100]
        if action=='check': return check_module(values['module'],values['value'])
        if action=='run': return self.run(values)
        if action=='task-config':
            task=self.state._task(values['task']);path=Path(task['folder'])/'custom-config.json'
            if not path.is_file(): raise PipelineError('此任务没有自定义分析配置。')
            config=shape(json.loads(path.read_text(encoding='utf-8')))
            key=config['module']
            if key not in {m['key'] for m in module_catalog(self.scope(values))}: raise PipelineError('该任务属于其他工作区，请在对应入口复制参数。')
            return {'schema_version':1,'module':key,'source_variant':config.get('source_variant',''),'modules':{key:config['modules'].get(key,module_value(key))}}
        raise PipelineError('未知自定义分析操作。')
