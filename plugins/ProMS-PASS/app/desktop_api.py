"""Local HeroUI adapter. Dispatches existing runners without changing analysis."""
from __future__ import annotations

import copy
import hashlib
import json
import mimetypes
import os
import queue
import secrets
import threading
import time
from collections import deque
from dataclasses import asdict
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from app.proteomics import CONFIG_DIR, PROJECT_DIR, PipelineError, find_rscript, read_settings
from app.results_library import ResultsLibrary, native_path
from app.runtime_progress import RuntimeMonitor, operation, redact
from app.desktop_tables import TableStore, sample_preview
from app.desktop_workspace import recipe, workspace_key, write_json, preset_catalog, load_preset, save_preset, save_project_draft
from app.desktop_runtime import probe_runtime, rscript_path
from app.desktop_batch import BatchWorkspace
from app.version import APP_VERSION


class DesktopState:
    def __init__(self, settings_path=None):
        import sys
        from app.portable_runtime import data_dir
        frozen = bool(getattr(sys,'frozen',False))
        self.portable = frozen
        base = data_dir() if frozen else PROJECT_DIR
        self.settings_path = Path(settings_path or base / 'web-workspace-settings.json')
        self.settings = {'project': '默认项目', 'results_root': str(base / '项目结果'), 'rscript': ''}
        self.original_rscript = os.environ.get('PROMS_PASS_RSCRIPT')
        self.settings_backup = self.settings_path.with_suffix('.last-good.json')
        self.settings_recovery = ''
        self._unreadable_settings = None
        self._load_settings(base / 'workspace-settings.json')
        if self.portable:
            # Old optional R-path preferences must not redirect a relocated portable build.
            self.settings['rscript'] = ''
        if not self._unreadable_settings and self.settings_path.is_file() and not self.settings_backup.exists():
            try:
                write_json(self.settings_backup, self.settings)
            except OSError:
                # A read-only profile can still start with valid saved settings.
                pass
        self.lock = threading.RLock()
        self.monitor = RuntimeMonitor()
        from app.desktop_resources import ResourceSampler
        self.resources = ResourceSampler()
        self.phase_started = None
        self.active_request = None
        self.job = None
        self.cancel_event = threading.Event()
        self.window = None
        self.events = deque(maxlen=120)
        self.tables = TableStore()
        self.runtime_report = None
        self.drafts_path = self.settings_path.with_name(self.settings_path.stem + '-analysis.json')
        self.batch = BatchWorkspace(self)
        from app.desktop_custom import CustomWorkspace
        self.custom = CustomWorkspace(self)
        self.start_page = None
        self._job_started = None
        if self.settings.get('rscript', ''):
            os.environ['PROMS_PASS_RSCRIPT'] = self.settings.get('rscript', '')

    def _load_settings(self, legacy):
        def read(path, legacy_project=False):
            raw = json.loads(path.read_text(encoding='utf-8-sig'))
            if not isinstance(raw, dict):
                raise ValueError('配置必须是对象')
            if legacy_project:
                raw = {
                    'project': raw.get('project_name') or self.settings['project'],
                    'results_root': raw.get('results_root') or self.settings['results_root'],
                }
            values = {k: raw[k] for k in self.settings if k in raw}
            if not all(isinstance(value, str) for value in values.values()):
                raise ValueError('配置字段类型无效')
            if ('project' in values and not 1 <= len(values['project'].strip()) <= 100 or
                    'results_root' in values and not Path(values['results_root']).is_absolute()):
                raise ValueError('项目或结果位置无效')
            return values

        errors = (OSError, ValueError)
        if legacy.is_file():
            try:
                self.settings.update(read(legacy, legacy_project=True))
            except errors:
                self._unreadable_settings = legacy
        if self.settings_path.is_file():
            try:
                self.settings.update(read(self.settings_path))
                self._unreadable_settings = None
            except errors:
                self._unreadable_settings = self.settings_path
        if self._unreadable_settings:
            self.settings_recovery = '工作区设置无法读取，已保留原文件。请核对项目名称和结果位置后确认恢复。'
            if self.settings_backup.is_file():
                try:
                    backup = read(self.settings_backup)
                    if not {'project', 'results_root'} <= backup.keys():
                        raise ValueError('恢复备份缺少项目或结果位置')
                    self.settings.update(backup)
                    self.settings_recovery = '工作区设置无法读取，已临时载入上次有效设置。请核对后确认恢复。'
                except errors:
                    pass

    def _write_settings(self, candidate, *, recover=False):
        if self._unreadable_settings:
            if not recover:
                raise ValueError('工作区设置需要恢复，请先在设置页确认。')
            original = self._unreadable_settings.read_bytes()
            checksum = hashlib.sha256(original).hexdigest()
            backup = self.settings_path.parent / 'draft-backups' / f'{self._unreadable_settings.name}.{checksum}.bak'
            backup.parent.mkdir(parents=True, exist_ok=True)
            try:
                with backup.open('xb') as handle:
                    handle.write(original)
                    handle.flush()
                    os.fsync(handle.fileno())
            except FileExistsError:
                if backup.read_bytes() != original:
                    raise
        write_json(self.settings_backup, candidate)
        write_json(self.settings_path, candidate)
        self._unreadable_settings = None
        self.settings_recovery = ''

    @property
    def library(self):
        return ResultsLibrary(Path(self.settings['results_root']))

    def bootstrap(self):
        from app.data_workflow import dataset_catalog, chart_catalog
        from app.preparation import default_registry
        registry = default_registry()
        runtime = self.runtime_report
        if runtime is None:
            try:
                runtime = {'ready': False, 'available': True, 'path': str(rscript_path(self.settings.get('rscript', '')))}
            except PipelineError as exc:
                runtime = {'ready': False, 'available': False, 'path': '', 'error': str(exc)}
            runtime.update(configured_path=self.settings.get('rscript', ''), checked_at=None)
        try:
            draft, draft_error = self._drafts().get(workspace_key(self.settings)), ''
            if draft is not None: draft = recipe(draft)
        except (ValueError, OSError, PipelineError, KeyError, TypeError) as exc:
            draft, draft_error = None, '分析草稿未能读取，原文件已保留：' + str(exc)
        workflow_drafts, workflow_error = self.workflow_modules()
        return {'version':APP_VERSION, 'portable':self.portable, 'settings': dict(self.settings), 'runtime': runtime,
                'settings_recovery': self.settings_recovery,
                'workflow_drafts':workflow_drafts,'workflow_draft_error':workflow_error,
                'draft': draft, 'draft_error': draft_error, 'presets': preset_catalog(),
                'analysis_defaults': read_settings(CONFIG_DIR / 'analysis-defaults.csv'),
                'datasets': [asdict(x) for x in dataset_catalog()],
                'charts': {x.key: [asdict(c) for c in chart_catalog(x.key)] for x in dataset_catalog()},
                'preparation': [asdict(p) for p in registry.source('maxquant').parameters],
                'native': self.window is not None}

    def save_settings(self, values):
        with self.lock:
            if self.job and self.job['status'] == 'running':
                raise ValueError('任务运行中，请等待完成后再切换项目或保存位置。')
            project = str(values.get('project', '')).strip()
            root = str(values.get('results_root', '')).strip()
            if not project or len(project) > 100 or not root or not Path(root).is_absolute():
                raise ValueError('请填写项目名称和绝对路径的结果保存位置。')
            candidate = {**self.settings, 'project': project, 'results_root': str(Path(root).resolve())}
            self._write_settings(candidate, recover=values.get('recover') is True)
            self.settings = candidate
            return dict(self.settings)

    def check_runtime(self, values):
        if self.portable and (values.get('path') or values.get('save')):
            raise ValueError('便携版自动使用随包 R，无需配置路径。')
        with self.lock:
            if self.job and self.job['status'] == 'running':
                raise ValueError('任务运行中，请等待完成后再检查或切换 R 环境。')
            path = values.get('path', self.settings.get('rscript', ''))
            if not isinstance(path, str): raise ValueError('R 路径格式无效。')
            path = path.strip()
            previous = os.environ.get('PROMS_PASS_RSCRIPT')
            try:
                if not path:
                    if self.original_rscript is not None: os.environ['PROMS_PASS_RSCRIPT'] = self.original_rscript
                    else: os.environ.pop('PROMS_PASS_RSCRIPT', None)
                report = probe_runtime(path)
            finally:
                if previous is not None: os.environ['PROMS_PASS_RSCRIPT'] = previous
                else: os.environ.pop('PROMS_PASS_RSCRIPT', None)
            report['saved'] = False
            if values.get('save'):
                if path and not report['available']: return report
                candidate = {**self.settings, 'rscript': path}
                self._write_settings(candidate)
                self.settings = candidate
                if path: os.environ['PROMS_PASS_RSCRIPT'] = path
                elif self.original_rscript is not None: os.environ['PROMS_PASS_RSCRIPT'] = self.original_rscript
                else: os.environ.pop('PROMS_PASS_RSCRIPT', None)
                report['saved'] = True
            # Checking a candidate must not change the active environment status.
            if path == self.settings.get('rscript', ''): self.runtime_report = report
        return report

    def _drafts(self):
        if not self.drafts_path.is_file(): return {}
        if self.drafts_path.stat().st_size > 16 * 1024**2: raise ValueError('草稿文件过大。')
        data = json.loads(self.drafts_path.read_text(encoding='utf-8'))
        if not isinstance(data, dict) or data.get('schema_version') != 1 or not isinstance(data.get('projects'), dict): raise ValueError('草稿结构无效。')
        return data['projects']

    def save_draft(self, values):
        config = recipe(values['config'])
        with self.lock:
            expected = values.get('workspace', {})
            if expected.get('project') != self.settings['project'] or expected.get('results_root') != self.settings['results_root']:
                raise ValueError('项目或保存位置已变化，旧草稿未写入当前项目。')
            save_project_draft(self.drafts_path,workspace_key(self.settings),config,recipe,bool(values.get('reset')))
        return {'saved': True}

    def workflow_modules(self):
        path=self.settings_path.with_name(self.settings_path.stem+'-workflow-modules.json')
        default={'selected':'protein','modules':{}}
        try:
            if path.is_file():
                raw=path.read_bytes();saved=json.loads(raw.decode('utf-8'))['projects'].get(workspace_key(self.settings),default)
                migrated=self.validate_workflows(saved)
                if migrated!=saved:
                    import hashlib
                    backup=path.parent/'draft-backups'/(path.name+'.migration-'+hashlib.sha256(raw).hexdigest()[:16]+'.bak')
                    backup.parent.mkdir(parents=True,exist_ok=True)
                    if not backup.exists():backup.write_bytes(raw)
                return migrated,''
            old=self._drafts().get(workspace_key(self.settings))
            if old:
                old=recipe(old)
                if old['mode']!='graph':
                    key='maxquant' if old['mode']=='prepare' else old['dataset']
                    return {'selected':key,'modules':{key:old}},''
            return default,''
        except (OSError,ValueError,KeyError,TypeError,PipelineError) as exc:
            return default,'分析模块草稿无法转换，原文保留：'+str(exc)

    @staticmethod
    def validate_workflows(value):
        if not isinstance(value,dict) or set(value)-{'selected','modules','results'} or value.get('selected') not in {'maxquant','protein','acetyl','david_enrichment','site_count'}:
            raise PipelineError('未知分析模块草稿，原文保留。')
        if set(value.get('modules',{}))-{'maxquant','protein','acetyl'}:raise PipelineError('未知分析模块设置。')
        modules={};selected=value['selected']
        for key,raw in value.get('modules',{}).items():
            config=recipe(raw)
            if config['mode']=='graph':raise PipelineError('旧绘图配置须在绘图页迁移；原文保留。')
            actual='maxquant' if config['mode']=='prepare' else config['dataset']
            if actual in modules and modules[actual]!=config:raise PipelineError('分析模块草稿存在不同的有效配置，不能自动合并；原文保留。')
            modules[actual]=config
            if selected==key and actual!=key:selected=actual
        result={'selected':selected,'modules':modules}
        if 'results' in value:
            from app.desktop_workspace import attempt_records
            result['results']=attempt_records(value['results'])
        return result

    def save_workflow_modules(self,values):
        with self.lock:
            if any(values.get('workspace',{}).get(k)!=self.settings[k] for k in ('project','results_root')):raise PipelineError('项目已切换，未保存旧草稿。')
            path=self.settings_path.with_name(self.settings_path.stem+'-workflow-modules.json')
            save_project_draft(path,workspace_key(self.settings),self.validate_workflows(values['config']),self.validate_workflows,bool(values.get('reset')))
        return {'saved':True}

    def preset(self, values):
        if values.get('action') == 'save': return save_preset(values.get('name', ''), values['config'])
        if values.get('action') == 'load': return load_preset(values.get('name', ''))
        return preset_catalog()

    def task_config(self, values):
        task = self._task(values['task'])
        path = native_path(task['folder']) / 'analysis-config.json'
        if not path.is_file(): raise ValueError('此任务没有新版分析配置，可通过原预设恢复参数。')
        if path.stat().st_size > 1_000_000: raise ValueError('任务配置过大。')
        return recipe(json.loads(path.read_text(encoding='utf-8')))

    def input_preview(self, values):
        source = Path(values.get('source', '')).expanduser().resolve()
        if source.is_dir():
            if values.get('mode') == 'prepare':
                from app.maxquant_import import inspect_maxquant
                info = inspect_maxquant(str(source))
                keys = sorted(info['tables'], key=lambda key: key != values.get('dataset'))
                files = [Path(info['tables'][key]['path']) for key in keys]
            else:
                from app.result_sources import resolve_result_dir
                root = resolve_result_dir(source, ('preprocess' if values.get('dataset') == 'protein' else 'acetyl',))
                files = sorted(p for p in root.iterdir() if p.is_file() and p.suffix.lower() in {'.xlsx', '.csv', '.tsv'})[:40]
                preferred = ('pro_DE.xlsx', 'pro_centered.xlsx') if values.get('dataset') == 'protein' else ('ace_pro_merged.xlsx', 'ace_DE.xlsx')
                files.sort(key=lambda p: (preferred.index(p.name) if p.name in preferred else len(preferred), p.name))
        elif source.is_file(): files = [source]
        else: raise ValueError('请选择存在的输入文件或结果目录。')
        if not files: raise ValueError('此目录没有可预览的数据表。')
        chosen = str(values.get('file', ''))
        actual = next((p for p in files if str(p) == chosen), None) if chosen else files[0]
        if actual is None: raise ValueError('数据表不属于当前输入，请重新预览。')
        options = dict(values)
        options.setdefault('header_row', 2 if values.get('dataset') == 'acetyl' and values.get('mode') == 'preprocess' else 1)
        table = self.tables.view(actual, options, preview=True)
        table['files'] = [{'path': str(p), 'label': p.name} for p in files]
        table['samples'] = sample_preview(table, values.get('dataset'), values.get('analysis', {}))
        if values.get('design') and Path(values['design']).is_file():
            import csv
            with Path(values['design']).open(encoding='utf-8-sig', newline='') as handle:
                reader = csv.DictReader(handle)
                if reader.fieldnames == ['column', 'group']:
                    groups = {row['column']: row['group'] for row in reader}
                    for sample in table['samples']: sample['group'] = groups.get(sample['column'], sample['group'])
        return table

    def apply_design(self, values):
        from app.input_import import ImportPlan, SampleColumn, PROTEIN_META, ACETYL_META, materialize_plan
        if self.job and self.job['status'] == 'running': raise ValueError('运行中不能应用样本设计。')
        if values.get('dataset') not in {'protein', 'acetyl'}: raise ValueError('数据类型无效。')
        dataset = values['dataset']
        preview = self.input_preview({**values, 'mode': 'preprocess'})
        if len({x for x in preview['columns']}) != len(preview['columns']): raise ValueError('标准预处理输入不接受重复样本列名，请修正输入表后重新导入；原文件未修改。')
        allowed = {x['column'] for x in preview['samples']}
        rows = values.get('design_rows', [])
        if not isinstance(rows, list) or len(rows) > 1000: raise ValueError('样本分组格式无效。')
        if any(x['column'] not in allowed for x in rows): raise ValueError('设计包含非样本列或过期列，请重新预览。')
        prefix = 'LFQ intensity ' if dataset == 'protein' else 'Intensity '
        samples = tuple(SampleColumn(x['column'], x['column'].removeprefix(prefix), x['group']) for x in rows if x['group'])
        analysis = values.get('analysis', {})
        case, control = (analysis.get('case_group', 'SCRaV'), analysis.get('control_group', 'Con')) if dataset == 'protein' else ('SCRaV', 'Con')
        meta = PROTEIN_META if dataset == 'protein' else ACETYL_META
        plan = ImportPlan(dataset, preview['path'], preview['sheet'], preview['header_row'],
                          {key: key for key in meta if key in preview['columns']}, samples, case, control)
        root = Path(self.settings['results_root']) / '.inputs' / workspace_key(self.settings)
        result = materialize_plan(plan, root, int(analysis.get('min_nonzero_per_group', '2')) if dataset == 'protein' else 2)
        return {'source': str(result['input']), 'design': str(result['design']), 'quality': result['quality']}

    def result_tables(self, values):
        from app.result_figures import describe_metrics
        task = self._task(values['task'])
        files = {}
        for record in task.get('records', []):
            info = describe_metrics(record.get('metrics', {}))
            context = info['title'] if info else record.get('label') or task.get('title', '')
            source_dir = str(native_path(record['source_dir'])) if record.get('source_dir') else ''
            figure_files = [str(native_path(item['path'])) for item in record.get('files', []) if item.get('path') and Path(item['path']).suffix.lower() in {'.png','.pdf','.svg'}]
            for entry in record.get('files', []):
                path = entry.get('path')
                if path and Path(path).suffix.lower() in {'.xlsx', '.csv', '.tsv'}:
                    try: file = self._registered_artifact(task, path)
                    except ValueError: continue
                    label = entry.get('label') or file.name
                    files[str(file)] = {'path': str(file), 'label': f'{context} · {label}' if context else label, 'source_dir': source_dir, 'figure_files': figure_files}
        records = {'run_info.tsv','settings.csv','analysis.csv','sample-design.csv','plot-settings.csv','plot_settings.csv'}
        def priority(item):
            path = Path(item['path'])
            return (0 if path.name in {'pro_DE.xlsx','ace_DE.xlsx','ace_pro_merged.xlsx'} else 1 if path.name == 'plot_data.csv' else 4 if path.name in records else 2, item['label'])
        return sorted(files.values(), key=priority)

    def result_table(self, values):
        file = self.artifact(values['task'], values['path'])
        if file.suffix.lower() not in {'.xlsx', '.csv', '.tsv'}: raise ValueError('此文件不是可浏览的数据表。')
        return self.tables.view(file, values)

    def tasks(self):
        from app.result_figures import figure_catalog
        tasks = self.library.list_tasks(project=self.settings['project'])
        for task in tasks:
            task['figures'] = figure_catalog(task)
            task['has_overview'] = (native_path(task['folder']) / '结果说明.html').is_file()
            task['has_config'] = (native_path(task['folder']) / 'analysis-config.json').is_file()
            if task['has_config']:
                try:
                    config=json.loads((native_path(task['folder'])/'analysis-config.json').read_text(encoding='utf-8'))
                    task['workflow_module']='maxquant' if config.get('mode')=='prepare' else config.get('dataset','protein') if config.get('mode')=='preprocess' else 'historical-graph'
                    identity=native_path(task['folder'])/'analysis-job.json'
                    if identity.is_file():task['workflow_job_id']=json.loads(identity.read_text(encoding='utf-8')).get('job_id','')
                except (ValueError,OSError,TypeError):pass
            task['has_batch_config'] = (native_path(task['folder']) / 'batch-config.json').is_file()
            task['has_custom_config'] = (native_path(task['folder']) / 'custom-config.json').is_file()
            if task['has_custom_config']:
                try:
                    custom=json.loads((native_path(task['folder'])/'custom-config.json').read_text(encoding='utf-8'))
                    task['custom_module']=custom.get('module','')
                    task['custom_variant']=custom.get('source_variant',custom.get('module',''))
                    identity=native_path(task['folder'])/'custom-job.json'
                    if identity.is_file():task['custom_job_id']=json.loads(identity.read_text(encoding='utf-8')).get('job_id','')
                    task['custom_scope']='general' if custom.get('module','').startswith('generic_') else 'omics'
                except (OSError,ValueError,TypeError): task['custom_scope']='omics'
        return tasks

    def _task(self, identifier):
        for task in self.tasks():
            if task['id'] == identifier:
                return task
        raise ValueError('未找到当前项目中的任务。')

    def artifact(self, identifier, path):
        task = self._task(identifier)
        return self._registered_artifact(task, path)

    @staticmethod
    def _registered_artifact(task, path):
        allowed = {str(native_path(p)) for p in task.get('images', [])}
        for record in task.get('records', []):
            allowed.update(str(native_path(f['path'])) for f in record.get('files', []) if f.get('path'))
        for figure in task.get('figures', []):
            allowed.update(str(native_path(p)) for p in figure.get('files', {}).values() if p)
        requested = native_path(path)
        if str(requested) not in allowed or not requested.is_file():
            raise ValueError('只能打开当前任务已登记且存在的结果文件。')
        return requested

    def open_result(self, values):
        task = self._task(values['task'])
        if values.get('kind') == 'overview':
            from app.result_figures import current_figure_report
            with self.lock:
                path = current_figure_report(task)
        else:
            path = self.artifact(task['id'], values['path']) if values.get('path') else native_path(task['folder'])
        if not path.exists():
            raise ValueError('结果位置已不存在。')
        os.startfile(path)
        return {'opened': True}

    def recycle_result(self, values):
        task_id, folder = values.get('task'), values.get('folder')
        if not isinstance(task_id, str) or not isinstance(folder, str) or not folder:
            raise ValueError('请选择任务并确认结果目录。')
        with self.lock:
            if self.job and self.job['status'] == 'running':
                raise ValueError('请等待当前任务结束后再删除结果。')
            self.library.recycle_task(self.settings['project'], task_id, folder)
            if self.job and self.job.get('task_id') == task_id:
                self.job = None
                self.events.clear()
        return {'recycled': True}

    def choose(self, kind):
        if kind not in {'folder', 'file'}:
            raise ValueError('不支持的选择类型。')
        if self.window is None:
            raise ValueError('浏览器预览中请粘贴本地路径；桌面窗口支持原生文件选择。')
        import webview
        dialog = webview.FileDialog.FOLDER if kind == 'folder' else webview.FileDialog.OPEN
        paths = self.window.create_file_dialog(dialog, allow_multiple=False)
        return {'path': str(paths[0]) if paths else ''}

    def inspect(self, values):
        from app.preparation import inspect_preparation,default_registry
        info=inspect_preparation('maxquant', values.get('source', ''))
        allowed={p.key for p in default_registry().source('maxquant').parameters}
        suggestions=info.get('suggested_options',{})
        return {**info,'suggested_options':{k:v for k,v in suggestions.items() if k in allowed},
                'source_metadata':{k:v for k,v in suggestions.items() if k not in allowed}}

    def check(self, values):
        from app.preflight import check_protein, check_acetyl, check_dataset_graphs
        dataset = values.get('dataset', 'protein')
        if values.get('mode') == 'graph':
            report = check_dataset_graphs(dataset, tuple(values.get('charts', [])), values.get('source', ''), values.get('graph_settings', {}))
        elif dataset == 'protein':
            report = check_protein(values.get('source', ''), values.get('design', ''), values.get('analysis', {}))
        elif dataset == 'acetyl':
            report = check_acetyl(values.get('source', ''), values.get('protein', ''))
        else:
            raise ValueError('不支持的数据类型。')
        return report.to_dict()

    def _execute(self, payload):
        from app.data_workflow import run_dataset_graph
        from app.matrix_input import SAMPLE_QC_KINDS
        from app.preparation import PreparationPlan, run_preparation
        from app.proteomics import run_preprocess
        from app.acetylation import run_acetyl_preprocess
        from app.preprocess_summary import render_preprocess_summary
        dataset = payload['dataset']
        mode = payload['mode']
        if mode == 'prepare':
            plan = PreparationPlan('maxquant', payload['source'], (dataset,),
                                   tuple(payload.get('sample_mapping', [])), payload.get('source_options', {}), {})
            return run_preparation(plan, self.cancel_event)
        if mode == 'graph':
            results = []
            for chart in payload['charts']:
                if self.cancel_event.is_set():
                    raise PipelineError('本次绘图已取消。')
                results.append(run_dataset_graph(dataset, chart, payload['source'],
                               payload.get('graph_settings', {}).get(chart, {}), self.cancel_event))
            return results[-1]
        if dataset == 'protein':
            result = run_preprocess(payload['source'], payload['design'], payload['analysis'], cancel_event=self.cancel_event)
        else:
            result = run_acetyl_preprocess(payload['source'], payload['protein'], cancel_event=self.cancel_event)
        if not self.cancel_event.is_set():
            render_preprocess_summary(
                result, dataset, sample_qc=SAMPLE_QC_KINDS, cancel_event=self.cancel_event,
            )
        return result

    def start(self, payload):
        payload = copy.deepcopy(payload)
        if payload.get('design_dirty'): raise ValueError('样本分组已修改，请先应用样本设计。')
        if payload.get('mode') not in {'prepare', 'preprocess', 'graph'} or payload.get('dataset') not in {'protein', 'acetyl'}:
            raise ValueError('不支持的分析任务。')
        if not str(payload.get('source', '')).strip():
            raise ValueError('请先选择输入数据。')
        payload = recipe(payload)
        from app.matrix_input import SAMPLE_QC_KINDS
        needs_r = payload['mode'] == 'preprocess' or (payload['mode'] == 'graph' and bool(set(payload['charts']) - {'pca','pearson','rsd',*SAMPLE_QC_KINDS}))
        if needs_r: rscript_path(self.settings.get('rscript', ''))
        if payload['mode'] == 'graph' and not payload.get('charts'):
            raise ValueError('请至少选择一种图形。')
        if payload['mode']=='graph' and (Path(payload['source']).is_file() or any(payload['graph_settings'].get(key,{}).get('matrix_source')=='自定义文件' for key in payload['charts'])):
            raise ValueError('独立文件配置已保留，请在“绘图”中核对字段后执行。')
        if payload['mode'] == 'preprocess' or payload['mode'] == 'graph':
            report = self.check(payload)
            if report['errors']:
                raise ValueError('\n'.join(report['errors']))
        with self.lock:
            if self.job and self.job['status'] == 'running':
                raise ValueError('已有任务正在运行。')
            self.cancel_event = threading.Event()
            self.monitor = RuntimeMonitor()
            self.events.clear()
            label = {'prepare': '原始结果整理', 'preprocess': '数据预处理', 'graph': '绘图'}[payload['mode']]
            self.job = {'id': secrets.token_hex(8), 'kind':'single', 'project':self.settings['project'], 'results_root':self.settings['results_root'], 'title': label, 'status': 'running',
                        'workflow_module':'maxquant' if payload['mode']=='prepare' else payload['dataset'],
                        'started': datetime.now().astimezone().isoformat(), 'elapsed': 0,
                        'phase': '正在检查输入', 'task_id': None, 'error': ''}
            library = self.library
            project = self.settings['project']
            started = time.monotonic()
            self._job_started = started

            def worker():
                execution = None
                try:
                    with operation(self.monitor, label, self.cancel_event):
                        with library.execution_scope(project=project, dataset=payload['dataset'], title=label) as execution:
                            write_json(execution.folder / 'analysis-config.json', recipe(payload))
                            write_json(execution.folder/'analysis-job.json',{'job_id':self.job['id']})
                            result = self._execute(payload)
                    result_status = result.metrics.get('status', 'complete')
                    state = 'cancelled' if self.cancel_event.is_set() else result_status if result_status in {'partial', 'failed', 'cancelled'} else 'complete'
                    self.job.update(status=state, phase='已取消' if state == 'cancelled' else '部分完成' if state == 'partial' else '任务已完成')
                except Exception as error:
                    state = 'cancelled' if self.cancel_event.is_set() else 'failed'
                    self.job.update(status=state, phase='已取消' if state == 'cancelled' else '任务未完成', error=redact(error))
                finally:
                    self.job['elapsed'] = round(time.monotonic() - started, 1)
                    if execution and getattr(execution, 'task', None):
                        self.job['task_id'] = execution.task['id']

            threading.Thread(target=worker, name='proms-analysis', daemon=True).start()
            return dict(self.job)

    def progress(self):
        with self.lock:
            if self.job and self.job['status'] == 'running' and self._job_started is not None:
                self.job['elapsed'] = round(time.monotonic()-self._job_started,1)
            while True:
                try:
                    event = self.monitor.events.get_nowait()
                except queue.Empty:
                    break
                if event['kind'] in {'stage', 'start'}:
                    self.events.append({'message': event['message'], 'time': datetime.now().strftime('%H:%M:%S')})
                    if self.job and self.job['status'] == 'running':
                        self.job['phase'] = event['message']
                        self.phase_started = event['time']
                        self.job['step_current'] = event.get('current')
                        self.job['step_total'] = event.get('total')
                if event['kind'] == 'request_start':
                    self.active_request = {'method':event['method'], 'started':event['started']}
                elif event['kind'] in {'request_end', 'finish'}:
                    self.active_request = None
            if self.job:
                active = self.job['status'] == 'running'
                self.job['resources'] = self.resources.sample(self.job['id'], active)
                if active:
                    self.job['phase_elapsed'] = max(0, time.monotonic() - (self.phase_started or self._job_started or time.monotonic()))
                self.job['cancel_requested'] = self.cancel_event.is_set()
                self.job['network_wait'] = ({'method':self.active_request['method'], 'seconds':max(0,time.monotonic()-self.active_request['started'])} if self.active_request and active else None)
            return {'job': copy.deepcopy(self.job) if self.job else None, 'events': list(self.events)}


class DesktopServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, state, port=0, static_root=None):
        self.state = state
        self.token = secrets.token_urlsafe(32)
        self.static_root = Path(static_root or PROJECT_DIR / 'frontend' / 'dist').resolve()
        super().__init__(('127.0.0.1', port), DesktopHandler)
        self.origin = f'http://127.0.0.1:{self.server_port}'

    @property
    def url(self):
        return f'{self.origin}/#token={self.token}' + ('&page=batch' if self.state.start_page == 'batch' else '')


class DesktopHandler(BaseHTTPRequestHandler):
    server: DesktopServer

    def log_message(self, *args):
        pass

    def _reply(self, value, status=200):
        data = json.dumps(value, ensure_ascii=False, default=str).encode('utf-8')
        try:
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.end_headers()
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            # A closed page cannot receive an in-flight preview/draft reply.
            # The operation's own success/failure has already been determined.
            return

    def _authorized(self):
        token = self.headers.get('X-ProMS-Token', '')
        origin = self.headers.get('Origin')
        return secrets.compare_digest(token, self.server.token) and origin in (None, self.server.origin)

    def do_GET(self):
        parsed = urlparse(self.path)
        path, query = parsed.path, parse_qs(parsed.query)
        if path.startswith('/api/'):
            supplied = self.headers.get('X-ProMS-Token')
            if path == '/api/asset' and not supplied:
                supplied = query.get('token', [''])[0]
            if supplied != self.server.token or self.headers.get('Origin') not in (None, self.server.origin):
                return self._reply({'error': '本地会话已失效，请重新打开软件。'}, 403)
            try:
                if path == '/api/bootstrap':
                    return self._reply(self.server.state.bootstrap())
                if path == '/api/tasks':
                    return self._reply(self.server.state.tasks())
                if path == '/api/progress':
                    return self._reply(self.server.state.progress())
                if path == '/api/asset':
                    file = self.server.state.artifact(query['task'][0], query['path'][0])
                    if file.suffix.lower() not in {'.png', '.svg', '.jpg', '.jpeg', '.webp'}:
                        raise ValueError('此文件请在外部程序中打开。')
                    return self._file(file)
            except (ValueError, KeyError, OSError) as error:
                return self._reply({'error': str(error)}, 400)
            return self._reply({'error': '未找到接口。'}, 404)
        from urllib.parse import unquote
        file = (self.server.static_root / unquote(path).lstrip('/')).resolve()
        if not file.is_relative_to(self.server.static_root):
            return self._reply({'error': '无效路径。'}, 403)
        if path == '/':
            file = self.server.static_root / 'index.html'
        if not file.is_file():
            return self._reply({'error': '界面资源不存在，请先构建 frontend。'}, 404)
        self._file(file)

    def _file(self, file):
        data = file.read_bytes()
        self.send_response(200)
        self.send_header('Content-Type', mimetypes.guess_type(str(file))[0] or 'application/octet-stream')
        self.send_header('Content-Length', str(len(data)))
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        if not self._authorized():
            return self._reply({'error': '本地会话已失效，请重新打开软件。'}, 403)
        try:
            length = int(self.headers.get('Content-Length', 0))
            limit = 8_500_000 if urlparse(self.path).path.startswith('/api/batch/') else 1_000_000
            if length < 0 or length > limit:
                raise ValueError('请求过大。')
            values = json.loads(self.rfile.read(length) or '{}')
            if not isinstance(values, dict):
                raise ValueError('请求需要是对象。')
            state = self.server.state
            path = urlparse(self.path).path
            if path.startswith('/api/custom/'): result = state.custom.dispatch(path.removeprefix('/api/custom/'), values)
            elif path.startswith('/api/batch/'): result = state.batch.dispatch(path.removeprefix('/api/batch/'), values)
            elif path == '/api/settings': result = state.save_settings(values)
            elif path == '/api/runtime': result = state.check_runtime(values)
            elif path == '/api/draft': result = state.save_draft(values)
            elif path == '/api/workflow-draft': result = state.save_workflow_modules(values)
            elif path == '/api/presets': result = state.preset(values)
            elif path == '/api/task-config': result = state.task_config(values)
            elif path == '/api/input-preview': result = state.input_preview(values)
            elif path == '/api/apply-design': result = state.apply_design(values)
            elif path == '/api/result-tables': result = state.result_tables(values)
            elif path == '/api/result-table': result = state.result_table(values)
            elif path == '/api/choose': result = state.choose(values.get('kind', 'file'))
            elif path == '/api/inspect': result = state.inspect(values)
            elif path == '/api/check': result = state.check(values)
            elif path == '/api/run': result = state.start(values)
            elif path == '/api/cancel':
                state.cancel_event.set()
                result = {'requested': True}
            elif path == '/api/open': result = state.open_result(values)
            elif path == '/api/results/recycle': result = state.recycle_result(values)
            else: return self._reply({'error': '未找到接口。'}, 404)
            self._reply(result)
        except (ValueError, KeyError, OSError, PipelineError) as error:
            self._reply({'error': str(error)}, 400)
        except Exception:
            self._reply({'error': '操作未完成，请核对输入后重试。'}, 500)

