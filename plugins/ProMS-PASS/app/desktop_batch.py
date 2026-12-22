"""Web batch workspace backed by the original preset, checkpoint and batch engine."""
from __future__ import annotations

import copy
import csv
from dataclasses import asdict, fields
from datetime import datetime
import hashlib
import io
import json
from pathlib import Path
import re
import threading
import time

from app import presets, preset_management as manager
from app.desktop_workspace import workspace_key, write_json, save_project_draft
from app.proteomics import PipelineError
from app.workflow_config import FIELD_LABELS, compile_workflow

CSV_FIELDS = tuple(f.name for f in fields(presets.BatchItem) if f.name != 'maxquant_dir')
PRESET_FIELDS = {f.name for f in fields(presets.WorkflowPreset)}
LABELS = {**FIELD_LABELS, 'protein_centered_file':'对应蛋白组中心化结果', 'sample_map_file':'样本对应表 CSV',
          'preparation_overrides':'整理样本与参考覆盖（JSON）', 'maxquant_dir':'旧版 MaxQuant 来源'}


def private_check(value):
    """Contact information is a local preference, never a batch configuration."""
    if isinstance(value, dict):
        for key, item in value.items():
            if any(token in str(key).lower() for token in ('email','password','credential','token')):
                raise PipelineError('邮箱或认证信息只能保存在本机偏好，不能写入批次配置。')
            private_check(item)
    elif isinstance(value, (list, tuple)):
        for item in value: private_check(item)
    elif isinstance(value, str):
        if re.search(r'[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}', value):
            raise PipelineError('邮箱不能写入预设或批次配置，请使用单独的 DAVID 邮箱输入框。')
        if value.lstrip().startswith(('{','[')):
            try: parsed = json.loads(value)
            except ValueError: return
            private_check(parsed)


def config_shape(value):
    if not isinstance(value, dict) or value.get('schema_version', 1) != 1:
        raise PipelineError('批处理配置格式或版本不受支持。')
    raw = value.get('preset')
    if not isinstance(raw, dict) or set(raw) - PRESET_FIELDS - {'schema_version','resolved_design_file'}:
        raise PipelineError('批处理预设含未知字段。')
    if len(json.dumps(value, ensure_ascii=False)) > 8_000_000: raise PipelineError('批次配置超过大小上限。')
    private_check(value)
    stages = raw.get('stages', [])
    if not isinstance(stages, (list,tuple)) or any(not isinstance(s, str) or s not in presets.STAGES for s in stages):
        raise PipelineError('批处理模块选择无效。')
    if len(stages) != len(set(stages)): raise PipelineError('批处理模块不能重复。')
    items = value.get('items', [])
    if not isinstance(items, list) or len(items) > 5000: raise PipelineError('批次列表最多 5000 行。')
    output = []
    for row in items:
        if not isinstance(row, dict) or set(row) - set(CSV_FIELDS) - {'maxquant_dir'}: raise PipelineError('批次行含未知字段。')
        if any(not isinstance(v, str) or len(v) > 200000 for v in row.values()): raise PipelineError('批次字段格式无效或过长。')
        output.append({k: row.get(k, row.get('maxquant_dir','') if k == 'preparation_source' else '') for k in CSV_FIELDS})
    return {'schema_version':1, 'preset':{**copy.deepcopy(raw),'stages':list(stages)}, 'items':output,
            'resume_id':str(value.get('resume_id','')), 'replot_id':str(value.get('replot_id',''))}


def normalized(raw):
    raw = copy.deepcopy(raw)
    raw.setdefault('schema_version', presets.PRESET_SCHEMA_VERSION)
    raw['stages'] = [s for s in presets.STAGES if s in raw.get('stages', [])]
    return presets.decode_preset(raw)


def parameter(p):
    value = asdict(p)
    value.setdefault('kind','text'); value.setdefault('description',''); value.setdefault('editable',True)
    value['choices'] = list(value.get('choices', ()))
    return value


def all_presets():
    hidden = manager.hidden_templates()
    builtins = [p for p in presets.built_in_presets() if p.name not in hidden]
    return [(p, True) for p in builtins] + [(p, False) for p in presets.load_presets()]


class BatchWorkspace:
    def __init__(self, state):
        self.state = state
        self.draft_path = state.settings_path.with_name(state.settings_path.stem + '-batch.json')
        self.started = None

    def _drafts(self):
        if not self.draft_path.is_file(): return {}
        if self.draft_path.stat().st_size > 16 * 1024**2: raise PipelineError('批处理草稿文件过大。')
        saved = json.loads(self.draft_path.read_text(encoding='utf-8'))
        if saved.get('schema_version') != 1 or not isinstance(saved.get('projects'), dict): raise PipelineError('批处理草稿结构无效。')
        return saved['projects']

    def catalog(self):
        from app.graphs import catalog
        from app.module_contracts import get_module
        from app.preparation import default_registry
        from app.preparation_builtins import legacy_plan
        from app.david_analysis import SPECIES_TAXIDS, CONNECTION_MODES
        from app.david_email_settings import load_email
        from app.generic_plots import catalog as generic_catalog
        graphs = {g.key:g for g in (*catalog(),*generic_catalog())}
        modules = []
        for key, spec in presets.STAGES.items():
            graph = graphs.get(key)
            group = '数据处理' if key in {'maxquant_import','preprocess','acetyl'} else 'DAVID' if key == 'david_enrichment' else '蛋白组图形' if key == 'volcano' or key.startswith('protein_') else '乙酰化组图形' if key.startswith('acetyl_') else '联合与专项图'
            if key.startswith('generic_'): group='通用绘图'
            modules.append({'key':key,'label':spec.label,'group':group,'parameters':[parameter(p) for p in graph.parameters] if graph else []})
        config = {'schema_version':1, 'preset':{'schema_version':presets.PRESET_SCHEMA_VERSION, **asdict(presets.built_in_presets()[0])},'items':[], 'resume_id':'','replot_id':''}
        error = ''
        try: config = config_shape(self._drafts().get(workspace_key(self.state.settings), config))
        except (ValueError, OSError, PipelineError, TypeError) as exc: error = '批处理草稿未读取，原文件保留：' + str(exc)
        registry = default_registry()
        return {'config':config,'draft_error':error,'modules':modules,
                'presets':[{'name':p.name,'builtin':b,'value':{'schema_version':presets.PRESET_SCHEMA_VERSION,**asdict(p)}} for p,b in all_presets()],
                'fields':[{'key':key,'label':LABELS.get(key,key),'kind':'json' if key in {'preparation_overrides','gene_set_inputs','matrix_inputs','matrix_files'} else 'folder' if key.endswith('_dir') or key in {'preparation_source','protein_result_dir','enrichment_path'} else 'text' if key in {'label','gene_set_name'} else 'file'} for key in CSV_FIELDS],
                'analysis_parameters':[parameter(p) for p in get_module('preprocess').parameters],
                'preparation_parameters':[parameter(p) for p in registry.source('maxquant').parameters],
                'dataset_parameters':{key:[parameter(p) for p in registry.dataset('maxquant',key).parameters] for key in ('protein','acetyl')},
                'preparation_default':legacy_plan().to_dict(), 'email':load_email(),
                'species':list(SPECIES_TAXIDS),'connection_modes':CONNECTION_MODES,
                'david_defaults':dict(presets.DAVID_DEFAULTS), 'history':self.history()}

    def save_draft(self, values):
        config = config_shape(values['config'])
        with self.state.lock:
            workspace = values.get('workspace',{})
            if workspace.get('project') != self.state.settings['project'] or workspace.get('results_root') != self.state.settings['results_root']:
                raise PipelineError('项目已切换，旧批处理草稿未写入当前项目。')
            save_project_draft(self.draft_path,workspace_key(self.state.settings),config,config_shape,bool(values.get('reset')))
        return {'saved':True}

    def plan(self, values):
        config = config_shape(values['config'])
        try:
            preset = normalized(config['preset']); plan = compile_workflow(preset)
            required = list(plan.required)
            optional = []
            if 'protein_result_dir' in required: optional += ['protein_centered_file','sample_map_file']
            if 'maxquant_import' in preset.stages: optional += ['preparation_overrides']
            if 'david_enrichment' in preset.stages and preset.david_settings.get('analysis_mode') == 'custom': optional += ['gene_set_inputs']
            if plan.matrix_stages: optional += ['matrix_inputs','matrix_files']
            return {'errors':[],'required':required,'optional':optional,'preview':plan.preview,
                    'rows':[{'index':i,'missing':list(plan.missing(row))} for i,row in enumerate(config['items'])]}
        except (ValueError, PipelineError, KeyError, TypeError) as exc:
            return {'errors':[str(exc)],'required':[],'optional':[],'preview':'','rows':[]}

    def manage(self, values):
        action = values.get('action')
        if self.state.job and self.state.job['status'] == 'running': raise PipelineError('运行中不能修改预设。')
        if action == 'restore_templates': manager.restore_templates()
        elif action == 'delete':
            name = str(values.get('name',''))
            if any(p.name == name for p in presets.built_in_presets()): manager.hide_template(name)
            else: manager.delete_preset(name)
        elif action == 'rename': manager.rename_preset(str(values.get('name','')),str(values.get('new_name','')))
        elif action in {'save','update','export','import'}:
            raw = values.get('preset',{})
            if action == 'import' and isinstance(raw,str): raw = json.loads(raw.lstrip('\ufeff'))
            if not isinstance(raw,dict) or set(raw) - PRESET_FIELDS - {'schema_version','resolved_design_file','annotation_settings'}:
                raise PipelineError('请选择原有分析预设 JSON，不能导入认证或其他配置。')
            private_check(raw)
            preset = normalized(raw); payload = manager._payload(preset)
            if action == 'export': return {'text':json.dumps(payload,ensure_ascii=False,indent=2),'filename':'analysis-preset.json'}
            if action == 'update': manager.update_preset(str(values.get('name','')),preset)
            else: presets.save_preset(preset)
        else: raise PipelineError('未知预设操作。')
        return {'presets':[{'name':p.name,'builtin':b,'value':{'schema_version':presets.PRESET_SCHEMA_VERSION,**asdict(p)}} for p,b in all_presets()]}

    def import_csv(self, values):
        text = values.get('text','')
        if not isinstance(text,str) or len(text)>8_000_000: raise PipelineError('CSV 超过大小上限。')
        reader = csv.DictReader(io.StringIO(text.lstrip('\ufeff')))
        names = set(reader.fieldnames or [])
        if 'label' not in names or not names.intersection((set(CSV_FIELDS)-{'label'})|{'maxquant_dir'}):
            raise PipelineError('CSV 须有 label 和至少一种已支持的输入列。')
        rows = []
        for row in reader:
            if len(rows)>=5000: raise PipelineError('CSV 最多 5000 行，本次没有导入。')
            rows.append({key:str(row.get(key) or (row.get('maxquant_dir') if key=='preparation_source' else '') or '').strip() for key in CSV_FIELDS})
        private_check(rows)
        return {'items':rows}

    def export_csv(self, values):
        config = config_shape(values['config']); output = io.StringIO(newline='')
        writer = csv.DictWriter(output,fieldnames=CSV_FIELDS); writer.writeheader(); writer.writerows(config['items'])
        return {'text':'\ufeff'+output.getvalue(),'filename':'batch_inputs.csv'}

    def inspect(self, values):
        from app.preparation import inspect_preparation
        return inspect_preparation('maxquant',str(values.get('source','')))

    def _checkpoints(self):
        from app.resume_store import checkpoint_file, read_checkpoint, unfinished_batches
        resumable = {str(item['path']) for item in unfinished_batches(self.state.library,self.state.settings['project'])}
        seen = set(); output = []
        for task in self.state.library.list_tasks(project=self.state.settings['project']):
            for record in task.get('records',[]):
                for entry in record.get('files',[]):
                    path = checkpoint_file(entry)
                    if path is None or str(path) in seen: continue
                    try: saved = read_checkpoint(path,'batch')
                    except (PipelineError,ValueError,OSError): continue
                    status = task.get('status')
                    try:
                        details = json.loads((path.parent/'batch-details.json').read_text(encoding='utf-8'))
                        status = details.get('status',status)
                    except (OSError,ValueError,TypeError): pass
                    seen.add(str(path)); identity = hashlib.sha256((task['id']+'|'+str(path)).encode()).hexdigest()[:24]
                    output.append(({'id':identity,'task':task['id'],'title':task.get('title','批处理'),'time':task.get('created_at',''),
                                    'status':status,'resumable':str(path) in resumable and status not in {'complete','completed'}},path,saved))
        return output

    def history(self): return [item[0] for item in self._checkpoints()]

    def _source(self, identity):
        for item in self._checkpoints():
            if item[0]['id'] == identity: return item
        raise PipelineError('当前项目中找不到此批次的检查点，请刷新批次历史。')

    def restore(self, values):
        action = values.get('action','copy')
        if values.get('task'):
            task = self.state._task(values['task']); path = Path(task['folder'])/'batch-config.json'
            if action == 'copy' and path.is_file():
                config = config_shape(json.loads(path.read_text(encoding='utf-8')))
                config.update(resume_id='',replot_id='')
                return config
            entry = next((x for x in self._checkpoints() if x[0]['task']==task['id']),None)
            if entry is None: raise PipelineError('此任务没有可恢复的批处理检查点。')
        else: entry = self._source(values.get('id',''))
        metadata,path,saved = entry
        if action == 'resume' and not metadata['resumable']: raise PipelineError('此批次已完成，可复制配置或修改绘图参数后补图。')
        raw = {'schema_version':presets.PRESET_SCHEMA_VERSION,**saved['config']['preset']}
        return config_shape({'preset':raw,'items':saved['config']['items'],
                             'resume_id':metadata['id'] if action=='resume' else '', 'replot_id':metadata['id'] if action=='replot' else ''})

    def start(self, values):
        state = self.state
        workspace = values.get('workspace',{})
        if workspace.get('project') != state.settings['project'] or workspace.get('results_root') != state.settings['results_root']:
            raise PipelineError('项目已切换，请重新载入批处理页面后运行。')
        config = config_shape(values['config']); resume_from = replot_from = None
        custom_config=None
        if values.get('custom_config'):
            from app.desktop_custom import shape
            custom_config=shape(values['custom_config'])
        if config['resume_id']:
            metadata,resume_from,saved = self._source(config['resume_id'])
            if not metadata['resumable']: raise PipelineError('此批次已经完成。')
            config = config_shape({'preset':{'schema_version':presets.PRESET_SCHEMA_VERSION,**saved['config']['preset']},'items':saved['config']['items'],'resume_id':config['resume_id']})
        if config['replot_id']:
            _,replot_from,_ = self._source(config['replot_id'])
        preset = normalized(config['preset']); manager._payload(preset)
        if not config['items']: raise PipelineError('请至少添加一组批次数据。')
        if 'david_enrichment' in preset.stages and not resume_from and not replot_from:
            from app.custom_inputs import effective
            from app.david_custom import batch_inputs, preview_inputs, require_valid
            for row in config['items']:
                own,inputs=effective(preset,row,'david_enrichment')
                if own.david_settings.get('analysis_mode')!='custom': continue
                prepared=batch_inputs(own.david_settings,inputs)
                if not prepared.get('expected_selection_signature'):
                    raise PipelineError('请先在批次数据中检查本组 DAVID 实际提交列表：'+row['label'])
                require_valid(preview_inputs(prepared,own.david_settings.get('id_type','REFSEQ_PROTEIN'),own.david_settings.get('species','')))
        email = str(values.get('email','')).strip() if 'david_enrichment' in preset.stages else ''
        if 'david_enrichment' in preset.stages and not replot_from and not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+',email):
            raise PipelineError('请填写已注册的 DAVID Web Service 邮箱。邮箱不会写入批次配置。')
        items = tuple(presets.BatchItem(**row) for row in config['items'])
        with state.lock:
            if workspace.get('project') != state.settings['project'] or workspace.get('results_root') != state.settings['results_root']:
                raise PipelineError('项目已切换，请重新载入批处理页面后运行。')
            if state.job and state.job['status']=='running': raise PipelineError('已有任务正在运行，请等待结束或取消。')
            state.cancel_event = threading.Event()
            from app.runtime_progress import RuntimeMonitor, operation, redact
            state.monitor = RuntimeMonitor(); state.events.clear()
            library,project = state.library,state.settings['project']
            self.started = time.monotonic()
            started = self.started
            state._job_started = started
            state.job = {'id':hashlib.sha256(str(time.time_ns()).encode()).hexdigest()[:16], 'kind':'custom' if values.get('custom_config') else 'batch','title':preset.name,
                         'project':project,'results_root':state.settings['results_root'],'status':'running','phase':'准备批处理',
                         'started':datetime.now().astimezone().isoformat(),'elapsed':0,'error':'','task_id':None,
                         'batch':{'total':len(items),'modules':len(preset.stages),'completed_steps':0,
                                  'rows':[{'index':i+1,'label':row.label or f'第 {i+1} 行','status':'queued','stage':'','error':'','steps':[]} for i,row in enumerate(items)],'run_dir':'','summary':''}}
            job = state.job
            if custom_config:
                job['custom_module']=custom_config['module']
                job['custom_variant']=custom_config.get('source_variant',custom_config['module'])
                job['custom_scope']='general' if custom_config['module'].startswith('generic_') else 'omics'
            def progress(event):
                with state.lock:
                    row = job['batch']['rows'][event.item_index-1]
                    row.update(stage=event.stage,status='running' if event.state in {'started','completed'} else event.state)
                    row['steps'].append({'stage':event.stage,'state':event.state,'message':presets._safe_message(redact(event.message),email)})
                    if event.state == 'failed': row['error'] = presets._safe_message(redact(event.message),email)
                    if event.stage == preset.stages[-1] and event.state in {'completed','failed','skipped'}:
                        failed = any(step['state']=='failed' for step in row['steps'])
                        row['status'] = 'partial' if failed and event.state=='completed' else 'failed' if failed else 'complete' if event.state=='completed' else event.state
                    if event.state in {'completed','failed','cancelled','skipped'}: job['batch']['completed_steps'] += 1
                    spec = presets.STAGES.get(event.stage)
                    message = f'[{event.item_index}/{event.item_total}] {event.label} · {spec.label if spec else event.stage} · {event.state}'
                    job['phase']=message; state.events.append({'message':message,'time':datetime.now().strftime('%H:%M:%S')})
            def worker():
                execution = None
                try:
                    with operation(state.monitor,preset.name,state.cancel_event):
                        general=bool(custom_config and custom_config['module'].startswith('generic_'))
                        with library.execution_scope(project=project,dataset='general' if general else 'batch',title=preset.name if general else '批处理 · '+preset.name) as execution:
                            write_json(execution.folder/'batch-config.json',config)
                            if custom_config:
                                write_json(execution.folder/'custom-config.json',custom_config)
                                write_json(execution.folder/'custom-job.json',{'job_id':job['id'],'variant':job.get('custom_variant',custom_config['module'])})
                            result = presets.run_batch(preset,items,cancel_event=state.cancel_event,progress=progress,david_email=email,
                                                       **({'resume_from':resume_from} if resume_from else {}),**({'replot_from':replot_from} if replot_from else {}))
                    with state.lock:
                        for item in result.items:
                            job['batch']['rows'][item.index-1].update(status=item.status,error=presets._safe_message(item.error,email),steps=list(item.steps))
                        job['batch'].update(run_dir=str(result.run_dir),summary=str(result.summary_file))
                        job.update(status=result.status,phase={'complete':'批次全部完成','partial':'批次部分完成','failed':'批次未完成','cancelled':'批次已取消'}.get(result.status,result.status))
                        if job.get('custom_scope')=='general': job['phase']={'complete':'绘图完成','partial':'绘图部分完成','failed':'绘图未完成','cancelled':'绘图已取消'}.get(result.status,result.status)
                except Exception as exc:
                    with state.lock:
                        job.update(status='cancelled' if state.cancel_event.is_set() else 'failed',phase='批处理未完成',error=presets._safe_message(redact(exc),email))
                finally:
                    with state.lock:
                        job['elapsed']=round(time.monotonic()-started,1)
                        if execution and getattr(execution,'task',None): job['task_id']=execution.task['id']
            threading.Thread(target=worker,name='proms-batch',daemon=True).start()
            return copy.deepcopy(job)

    def artifacts(self, values):
        task = self.state._task(values['task']); result = []
        known = {'batch_results.csv':'批次汇总','batch-details.json':'逐组执行记录','batch.log':'运行日志','运行详情.html':'运行详情'}
        for record in task.get('records',[]):
            for file in record.get('files',[]):
                path = file.get('path','')
                if path and Path(path).name in known:
                    try: self.state._registered_artifact(task,path)
                    except ValueError: continue
                    result.append({'label':known[Path(path).name],'path':path})
        return {'files':result,'task':task['id'],'overview':(Path(task['folder'])/'结果说明.html').is_file()}

    def dispatch(self, action, values):
        handlers = {'catalog':self.catalog,'history':self.history}
        if action in handlers: return handlers[action]()
        handlers = {'draft':self.save_draft,'plan':self.plan,'presets':self.manage,'import-csv':self.import_csv,
                    'export-csv':self.export_csv,'inspect':self.inspect,'restore':self.restore,'run':self.start,'artifacts':self.artifacts}
        if action == 'email':
            from app.david_email_settings import save_email
            if not save_email(str(values.get('email',''))): raise PipelineError('邮箱格式无效。')
            return {'saved':True}
        if action not in handlers: raise PipelineError('未知批处理操作。')
        return handlers[action](values)
