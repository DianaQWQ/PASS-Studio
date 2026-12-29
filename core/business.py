"""Business reads and reproducible execution of published ProMS CLI modules."""
from __future__ import annotations

import csv
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import threading
import time
import uuid
from collections import Counter
from datetime import datetime
from pathlib import Path

from .assistant import SECRET


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def save_json(path, data):
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    for attempt in range(20):
        try:
            temp.replace(path)
            return
        except PermissionError:
            if attempt == 19:
                raise
            time.sleep(.05)


def table(path, delimiter=','):
    with path.open(encoding='utf-8-sig', newline='') as stream:
        return list(csv.DictReader(stream, delimiter=delimiter))


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def local(path):
    return path.is_absolute() and not str(path).startswith(('\\\\', '//'))


class Business:
    def __init__(self, config, suite, state):
        self.config = config
        self.suite = suite
        self.state = state
        self.run_root = config / 'ai-runs'
        self.plans = {}
        self.lock = threading.Lock()

    def roots(self):
        paths = []
        if len(self.suite.parents) >= 2:
            workspace = self.suite.parents[1]
            paths += [workspace / 'pass1215' / name for name in ('交付', 'PASS结果')]
            paths += [workspace / name for name in ('output', 'PRM')]
        for parent in (self.config / 'prosearch-pass' / 'run_roots.json', self.config / 'ai-roots.json'):
            try:
                paths += [Path(p) for p in read_json(parent)['folders']]
            except (OSError, ValueError, KeyError, TypeError):
                pass
        paths.append(self.run_root)
        return list(dict.fromkeys(p for p in paths if local(p)))

    def add_root(self, path):
        if not local(path) or not path.is_dir():
            raise ValueError('请选择本机任务目录。')
        file = self.config / 'ai-roots.json'
        roots = read_json(file)['folders'] if file.exists() else []
        save_json(file, {'folders': list(dict.fromkeys([*roots, str(path)]))})

    def catalog(self):
        records = {}
        inaccessible = []
        seen = set()
        budget = 1600

        def visit(path, depth):
            nonlocal budget
            if budget <= 0 or depth > 5 or path in seen:
                return
            budget -= 1
            seen.add(path)
            try:
                children = list(path.iterdir())
            except OSError:
                if path.exists() or depth:
                    inaccessible.append(str(path))
                return
            names = {child.name: child for child in children}
            manifest = names.get('task.json') or names.get('ai-run.json') or names.get('job.json')
            if not manifest and 'quantification.csv' in names and 'run.json' in names:
                manifest = names['run.json']
            native = re.match(r'^(fragpipe|maxquant|diann)-\d{8}', path.name, re.I)
            if manifest or native or 'prmPasefTargets.csv' in names:
                kind = ('search' if native or (manifest and manifest.name == 'job.json') else
                        'prm' if 'prmPasefTargets.csv' in names else 'proms')
                record = {'id': hashlib.sha256(str(path).encode()).hexdigest()[:12],
                          'name': path.name, 'kind': kind, 'path': str(path),
                          'status': '未知（无已验证状态记录）'}
                if manifest:
                    try:
                        data = read_json(manifest)
                        record.update({k: data[k] for k in ('project', 'title', 'status', 'created_at',
                                                            'finished_at', 'engine', 'exit_code', 'dry_run') if k in data})
                        if manifest.name == 'run.json':
                            record.update(kind='prm', title=data.get('project_name') or 'PRM PASS',
                                          has_results=data.get('status')=='complete')
                        if data.get('kind') in ('prosearch','prosearch_targets'):
                            record.update(kind='prosearch',workflow=data['kind'],
                                          has_results=data.get('status')=='complete')
                        if data.get('kind') == 'diann':
                            record.update(kind='diann',has_results=bool(data.get('diann_summary')))
                        if data.get('kind') == 'report':
                            record.update(kind='report', title=data['options'].get('title') or 'Report PASS',
                                          has_results=bool(data.get('report')))
                        if data.get('kind') in ('fragpipe','maxquant','prm'):
                            kind = 'prm' if data['kind']=='prm' else 'search'
                            record['kind'] = kind
                            record['workflow'] = data['kind']
                            record['dry_run'] = data.get('options',{}).get('dry_run',False)
                    except (OSError, ValueError, TypeError):
                        record['status'] = '任务清单不可读'
                records[record['id']] = record
                if record['kind'] == 'proms':
                    record['has_results'] = (path / '总览数据' / '差异蛋白汇总.csv').is_file() or (path / 'preprocess' / 'run_info.tsv').is_file()
                return
            for child in children:
                try:
                    if child.is_dir() and not child.is_symlink() and not child.name.startswith('.') and not child.name.endswith('.d'):
                        visit(child, depth + 1)
                except OSError:
                    inaccessible.append(str(child))

        for root in self.roots():
            visit(root, 0)
        # Include known run names even when the filesystem prevents reading their contents.
        for path in inaccessible:
            if re.match(r'^(fragpipe|maxquant|diann)-\d{8}', Path(path).name, re.I):
                ident = hashlib.sha256(path.encode()).hexdigest()[:12]
                records[ident] = {'id': ident, 'name': Path(path).name, 'kind': 'search',
                                  'path': path, 'status': '访问受限，无法确认'}
        ordered = sorted(records.values(), key=lambda item: str(item.get('created_at', item['name'])), reverse=True)
        return {'tasks': ordered[:80], 'inaccessible': inaccessible[:15],
                'truncated': budget <= 0 or len(ordered) > 80}

    def status(self):
        state = self.state()
        return [{'id': t['id'], 'name': t['name'], 'version': t['activeVersion'],
                 'ready': t['ready'], 'running': bool((t.get('process') or {}).get('running'))}
                for t in state['tools']]

    def parameters(self):
        file = self.config / 'prosearch-pass' / 'settings.json'
        cfg = read_json(file)
        values = {k: cfg.get(k) for k in ('preset', 'workflow', 'fasta', 'output_parent', 'threads', 'ram')}
        checks = []
        for field in ('fasta', 'workflow'):
            value = values[field]
            if value and isinstance(value, str) and local(Path(value)):
                checks.append({'field': field, 'exists': Path(value).is_file()})
            elif not value:
                checks.append({'field': field, 'note': '未显式设置，可能由预设决定'})
        for field in ('threads', 'ram'):
            try:
                value = float(values[field])
                valid = math.isfinite(value) and value > 0 and (field != 'threads' or value.is_integer())
            except (TypeError, ValueError):
                valid = False
            checks.append({'field': field, 'positive': valid})
        if values['threads'] and str(values['threads']).isdigit():
            checks.append({'field': 'threads', 'logical_cpu_count': os.cpu_count()})
        return {'source': str(file), 'saved_config': values, 'checks': checks}

    def task(self, ident, catalog):
        record = next((t for t in catalog['tasks'] if t['id'] == ident), None)
        if not record:
            raise ValueError('任务 ID 不在当前目录索引。')
        return record, Path(record['path'])

    def log_files(self, root):
        found = []
        for parent in [root, root / '完整结果' / '运行记录' / '批处理记录']:
            try:
                found += [p for p in parent.iterdir() if p.is_file() and
                          (p.suffix.lower() == '.log' or p.name.lower() in ('stdout.txt', 'stderr.txt'))]
            except OSError:
                pass
        return sorted(set(found), key=lambda p: (p.name not in ('batch.log', 'fragpipe.log', 'execution.log'), p.name))[:4]

    def detail(self, ident, mode, catalog, gene='', comparison=''):
        record, folder = self.task(ident, catalog)
        result = {'task': record}
        if record['kind']=='prosearch' and mode in ('results','parameters'):
            task = read_json(folder/'ai-run.json')
            result['source'] = str(folder/'ai-run.json')
            result['parameters'] = task.get('search_preview',{})
            result['options'] = task.get('options',{})
            result['inputs'] = task.get('files',{})
            if mode=='results':
                result['results'] = task.get('search_summary') or task.get('target_summary')
            return result
        if record['kind'] == 'diann' and mode in ('results','parameters'):
            task = read_json(folder/'ai-run.json')
            result['source'] = str(folder/'ai-run.json')
            result['parameters'] = task.get('diann_preview')
            if mode == 'results':
                result['results'] = task.get('diann_summary',{})
            return result
        if record['kind'] == 'prm' and mode in ('results', 'parameters'):
            ai_path = folder / 'ai-run.json'
            native = folder
            if ai_path.is_file():
                task = read_json(ai_path)
                result['parameters'] = task.get('prm_preview') or task.get('options', {})
                result['source'] = str(ai_path)
                if mode == 'parameters' or task.get('status') != 'complete':
                    return result
                native = Path(task.get('native_result', folder/'result')).resolve()
                if not native.is_relative_to(folder.resolve()):
                    raise ValueError('PRM 结果必须位于本次任务目录')
            elif (folder/'run.json').is_file():
                job = read_json(folder/'run.json')
                result['source'] = str(folder/'run.json')
                result['parameters'] = {k:job.get(k) for k in ('template_ids','workflow','integration_algorithms')}
                if mode == 'parameters' or job.get('status') != 'complete':
                    return result
            else:
                return result
            from .prm_task import summarize
            result['prm_summary'] = summarize(native, dict(folder=str(native),status='complete'))
            source = native/'quantification.csv'
            rows = table(source)
            keys = ('sample','sequence','charge','ms1_ratio','ms2_auto_ratio','ms1_area','ms2_area',
                    'ms1_screened_ratio','ms2_screened_ratio','qc')
            result['quantification'] = {'source':str(source),'count':len(rows),
                                        'rows':[{k:r[k] for k in keys if k in r} for r in rows[:8]]}
            return result
        if record['kind'] == 'report' and mode != 'logs':
            task = read_json(folder / 'ai-run.json')
            result['source'] = str(folder / 'ai-run.json')
            result['parameters'] = {k:v for k,v in task['options'].items() if k not in ('email','groups')}
            result['results'] = task.get('report', {})
            return result
        if mode == 'logs':
            logs = []
            for path in self.log_files(folder):
                try:
                    with path.open('rb') as f:
                        size = f.seek(0, 2)
                        f.seek(max(0, size - 120000))
                        text = f.read().decode('utf-8-sig', errors='replace')
                    lines = text.splitlines()
                    errors = [line[:350] for line in lines if re.search(
                        r'\b(error|exception|failed|fatal|traceback)\b|失败|报错|异常', line, re.I)
                        and not re.search(r'\bfailed=0\b|错误[：:]?\s*0', line)]
                    logs.append({'file': str(path), 'truncated': size > 120000,
                                 'matches': [SECRET.sub(r'\1[已隐藏]', t) for t in errors[:8]],
                                 'tail': SECRET.sub(r'\1[已隐藏]', '\n'.join(lines[-8:])[-1200:])})
                except OSError:
                    logs.append({'file': str(path), 'error': '访问受限'})
            result['logs'] = logs
            if (folder / 'job.json').is_file():
                data = read_json(folder / 'job.json')
                result['job_source'] = str(folder / 'job.json')
                result['error_record'] = SECRET.sub(r'\1[已隐藏]', str(data.get('error', ''))[:1200])
            return result
        if mode == 'parameters':
            for relative in ('job.json', '完整结果/运行记录/批处理记录/preset.json', 'preset.json', 'ai-run.json'):
                path = folder / relative
                if path.is_file():
                    data = read_json(path)
                    result['source'] = str(path)
                    result['parameters'] = {k: data[k] for k in
                                            ('name', 'stages', 'design_file', 'analysis', 'plot', 'workflow', 'david_settings',
                                             'engine', 'installation', 'workflow_original', 'workflow_preset',
                                             'workflow_preset_title', 'workflow_effective_sha256', 'fasta', 'dry_run')
                                            if k in data}
                    if relative == 'job.json':
                        fasta = data.get('fasta')
                        if isinstance(fasta, str) and local(Path(fasta)):
                            try:
                                with Path(fasta).open('rb') as f:
                                    sample = f.read(180000).decode('utf-8', errors='replace')
                                headers = [line for line in sample.splitlines() if line.startswith('>')]
                                taxa = Counter()
                                for header in headers:
                                    match = re.search(r'\bOS=(.*?)\s+OX=(\d+)', header)
                                    if match:
                                        taxa[f'{match[1]} (OX={match[2]})'] += 1
                                result['fasta_header_sample'] = {
                                    'source': fasta, 'sampled_headers': len(headers),
                                    'annotated_taxa': dict(taxa.most_common(12)),
                                    'note': '仅文件开头的注释抽样，不代表整个数据库'}
                            except OSError:
                                result['fasta_header_sample'] = {'source': fasta, 'note': 'FASTA 无法读取'}
                    break
            else:
                result['note'] = '未发现可识别的历史预设快照'
            return result
        if mode == 'results':
            if (folder / 'ai-run.json').is_file():
                task = read_json(folder / 'ai-run.json')
                if task.get('kind') in ('fragpipe','maxquant','prm','proms_batch'):
                    native = Path(task.get('native_result',str(folder/'result')))
                    result['execution_source'] = str(folder/'ai-run.json')
                    result['execution_status'] = task.get('status')
                    result['exit_code'] = task.get('exit_code')
                    if task['kind'] in ('fragpipe','maxquant'):
                        paths=list(native.rglob('psm.tsv'))+list(native.rglob('proteinGroups.txt'))
                        result['result_tables']=[]
                        for path in paths[:8]:
                            with path.open(encoding='utf-8-sig',newline='') as stream:
                                reader=csv.reader(stream,delimiter='\t')
                                header=next(reader,[])
                                count=sum(1 for _ in reader)
                            result['result_tables'].append({'source':str(path),'data_rows':count,'columns':header[:20]})
                    elif task['kind']=='proms_batch':
                        result['preprocessing']=[]
                        for path in native.rglob('run_info.tsv'):
                            values={r['key']:r['value'] for r in table(path,'\t')}
                            if values.get('module')=='preprocess':
                                result['preprocessing'].append({'source':str(path),'metrics':{
                                    k:values[k] for k in ('input_rows','kept_rows','up_rows','down_rows') if k in values}})
                    return result
            directory = folder / '总览数据'
            summary = directory / '差异蛋白汇总.csv'
            if summary.is_file():
                result['summary_source'] = str(summary)
                rows = table(summary)
                result['summary'] = [r for r in rows if not comparison or comparison.casefold() in r['比较'].casefold()]
                if gene:
                    result['matches'] = []
                    for row in result['summary']:
                        name = row['比较']
                        if Path(name).name != name:
                            continue
                        source = directory / (name + '.csv')
                        if not source.is_file():
                            continue
                        matches = [r for r in table(source) if gene.casefold() in
                                   {str(r.get(k, '')).casefold() for k in ('Gene', 'UniProt', 'GeneID')}]
                        result['matches'].append({'comparison': name, 'source': str(source),
                                                  'count': len(matches), 'rows': [
                            {k: r[k] for k in ('UniProt', 'Gene', 'GeneID', 'FC', 'P', '判定') if k in r}
                            for r in matches[:10]]})
            else:
                manifest = folder / 'preprocess' / 'run_info.tsv'
                if manifest.is_file():
                    result['summary_source'] = str(manifest)
                    result['metrics'] = {r['key']: r['value'] for r in table(manifest, '\t')
                                         if r['key'] in ('input_rows', 'kept_rows', 'up_rows', 'down_rows', 'pvalue_available')}
                    plot = folder / 'volcano' / 'volcano_data.csv'
                    if gene and plot.is_file():
                        matches = [r for r in table(plot) if gene.casefold() in
                                   {str(r.get(k, '')).casefold() for k in ('gene', 'protein_accession', 'NCBI GeneID')}]
                        result['matches'] = {'source': str(plot), 'count': len(matches), 'rows': [
                            {k: r[k] for k in ('protein_accession', 'gene', 'fc', 'p_value', 'group') if k in r}
                            for r in matches[:10]]}
                else:
                    result['note'] = '当前任务无支持的汇总 CSV 或预处理清单'
            return result
        if mode != 'status':
            raise ValueError('不支持的任务查询。')
        return result

    def prepare(self, files, case, control, volcano):
        if set(files) != {'input', 'design', 'preset'}:
            raise ValueError('请选择标准蛋白组 XLSX、样本设计 CSV 和预设 JSON。')
        paths = {k: Path(v).resolve() for k, v in files.items()}
        for key, ext in (('input', '.xlsx'), ('design', '.csv'), ('preset', '.json')):
            if not local(paths[key]) or paths[key].suffix.lower() != ext or not paths[key].is_file():
                raise ValueError('文件格式或路径不正确：' + key)
        preset = read_json(paths['preset'])
        keys = ('case_group', 'control_group', 'min_nonzero_per_group', 'up_fc', 'down_fc', 'p_threshold', 'round_digits')
        analysis = {key: str(preset['analysis'][key]) for key in keys}
        if case.strip():
            analysis['case_group'] = case.strip()
        if control.strip():
            analysis['control_group'] = control.strip()
        design = table(paths['design'])
        groups = Counter(row['group'] for row in design)
        if (not design or set(design[0]) != {'column', 'group'} or
                len({row['column'] for row in design}) != len(design) or
                any(not row['column'] for row in design) or
                set(groups) != {analysis['case_group'], analysis['control_group']} or len(groups) != 2):
            raise ValueError('样本设计必须是唯一 column,group 两列，并与处理组和对照组完全对应。')
        numbers = {k: float(analysis[k]) for k in keys[2:]}
        minimum = numbers['min_nonzero_per_group']
        digits = numbers['round_digits']
        if not (all(math.isfinite(v) for v in numbers.values()) and minimum.is_integer() and
                2 <= minimum <= min(groups.values()) and digits.is_integer() and 0 <= digits <= 12 and
                numbers['up_fc'] > 1 and 0 < numbers['down_fc'] <= 1 and 0 < numbers['p_threshold'] < 1):
            raise ValueError('预设统计阈值不符合 ProMS 分析规则。')
        cfg = read_json(self.config / 'toolbox.json')
        location = cfg['tools']['proms-pass']['localDir']
        install = Path(location).parent / '_internal'
        configured_r = cfg.get('engines', {}).get('rscript')
        rscript = Path(configured_r) if configured_r else install / 'runtime' / 'R' / 'bin' / 'x64' / 'Rscript.exe'
        if not rscript.is_file() or not (install / 'scripts' / 'run_preprocess.R').is_file():
            raise ValueError('未找到本机 ProMS PASS 自带的 R 分析模块。')
        stages = ['preprocess'] + (['volcano'] if volcano else [])
        if any(stage not in preset.get('stages', []) for stage in stages):
            raise ValueError('所选步骤未包含在该预设中。')
        plot = {key: str(value) for key, value in preset.get('plot', {}).items()}
        if volcano and not plot:
            raise ValueError('预设没有火山图参数。')
        identity = uuid.uuid4().hex
        code_files = [rscript, *(install / 'scripts' / ('run_' + stage + '.R') for stage in stages)]
        code_files += list((install / 'R').glob('*.R'))
        summary = {'id': identity, 'name': preset.get('name', paths['preset'].stem),
                   'files': {k: str(v) for k, v in paths.items()},
                   'sha256': {k: digest(v) for k, v in paths.items()},
                   'analysis': analysis, 'sample_counts': dict(groups), 'stages': stages,
                   'plot': plot if volcano else {}, 'engine': str(rscript), 'module_root': str(install),
                   'engine_sha256': {str(path): digest(path) for path in code_files},
                   'output': str(self.run_root / identity), 'status': '待确认'}
        self.plans[identity] = summary
        return summary

    def prepare_module(self, mode, files, options):
        from .workflows import prepare
        plan = prepare(self, mode, files, options)
        identity = uuid.uuid4().hex
        plan.update(id=identity, output=str(self.run_root / identity), status='待确认')
        self.plans[identity] = plan
        return plan

    def replay(self, identity):
        previous = self.run_status(identity)
        if previous.get('status') not in ('complete', 'validated', 'failed'):
            raise ValueError('只能复现已结束的任务。')
        keys = ('kind','name','files','stages','options','references','snapshot_directories','prm_preview','diann_preview','library_history','search_preview',
                'engine','module_root','sha256','reference_sha256','engine_sha256','analysis','plot','sample_counts')
        plan = {key:previous[key] for key in keys if key in previous}
        new_id = uuid.uuid4().hex
        plan.update(id=new_id, output=str(self.run_root/new_id), status='待确认', replay_of=identity)
        self.plans[new_id] = plan
        return plan

    def execute(self, identity):
        with self.lock:
            plan = self.plans.pop(identity, None)
            if not plan:
                raise ValueError('方案已执行或失效，请重新生成。')
            if plan.get('kind'):
                from .workflows import verify
                verify(plan)
            else:
                for k, path in plan['files'].items():
                    if digest(Path(path)) != plan['sha256'][k]:
                        raise ValueError('输入或预设已变更，请重新生成方案。')
            for path, checksum in plan['engine_sha256'].items():
                if digest(Path(path)) != checksum:
                    raise ValueError('分析引擎已更新，请重新生成方案。')
            root = Path(plan['output'])
            root.mkdir(parents=True)
            plan.update(status='queued', title=plan.get('options',{}).get('title') or plan['name'], project='PASS AI', created_at=datetime.now().isoformat())
            save_json(root / 'ai-run.json', plan)
            threading.Thread(target=self._run, args=(root, plan), daemon=False).start()
            return plan

    def _run(self, root, plan):
        install = Path(plan['module_root'])
        env = dict(os.environ)
        for key in ('PROMS_PASS_RUN_DIR', 'PROMS_PASS_PATH_MAP'):
            env.pop(key, None)
        plan['status'] = 'running'
        try:
            save_json(root / 'ai-run.json', plan)
            if plan.get('kind'):
                from .workflows import run
                plan['stage'] = plan['kind']
                save_json(root / 'ai-run.json', plan)
                with (root / 'execution.log').open('wb') as log:
                    run(root, plan, log)
                plan['status'] = 'validated' if plan.get('verification') == 'dry-run' else 'complete'
                return
            inputs = root / 'inputs'
            inputs.mkdir()
            for key, name in (('input', 'pro.xlsx'), ('design', 'design.csv'), ('preset', 'preset.json')):
                target = inputs / name
                shutil.copyfile(plan['files'][key], target)
                if digest(target) != plan['sha256'][key]:
                    raise ValueError('输入快照校验失败：' + key)
            for name, conf in (('analysis', plan['analysis']), ('plot', plan['plot'])):
                with (inputs / (name + '.csv')).open('w', encoding='utf-8', newline='') as f:
                    writer = csv.writer(f)
                    writer.writerow(('key', 'value'))
                    writer.writerows(conf.items())
            args = {
                'preprocess': ['--input', str(inputs / 'pro.xlsx'), '--design', str(inputs / 'design.csv'),
                               '--analysis', str(inputs / 'analysis.csv')],
                'volcano': ['--preprocess-dir', str(root / 'preprocess'), '--plot', str(inputs / 'plot.csv')],
            }
            with (root / 'execution.log').open('wb') as log:
                for stage in plan['stages']:
                    plan['stage'] = stage
                    save_json(root / 'ai-run.json', plan)
                    target = root / stage
                    target.mkdir()
                    env['PROMS_PASS_RUN_DIR'] = str(target)
                    command = [plan['engine'], str(install / 'scripts' / ('run_' + stage + '.R')), *args[stage]]
                    log.write(('\nStage: ' + stage + '\n').encode())
                    log.flush()
                    completed = subprocess.run(command, cwd=install, env=env, stdout=log,
                                               stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                               creationflags=subprocess.CREATE_NO_WINDOW)
                    if completed.returncode:
                        raise ValueError(f'{stage} 执行失败，退出码 {completed.returncode}')
                    manifest = dict((r['key'], r['value']) for r in table(target / 'run_info.tsv', '\t'))
                    if manifest.get('status') != 'complete':
                        raise ValueError('模块未生成完成状态清单：' + stage)
            plan['status'] = 'complete'
        except Exception as exc:
            plan.update(status='failed', error=str(exc))
        finally:
            save_json(root / 'ai-run.json', plan)

    def run_status(self, identity):
        if not re.fullmatch('[0-9a-f]{32}', identity):
            raise ValueError('无效任务 ID。')
        path = self.run_root / identity / 'ai-run.json'
        task = read_json(path)
        if task.get('kind') == 'prosearch' and task['status']=='running':
            try:
                with (path.parent/'execution.log').open('rb') as stream:
                    stream.seek(max(0,stream.seek(0,2)-2048))
                    lines=stream.read().decode('utf8','replace').splitlines()
                task['stage']='FragPipe · '+(lines[-1][-220:] if lines else '启动中')
            except OSError:
                pass
        if task.get('kind') == 'diann' and task['status'] == 'running':
            from .diann_task import progress
            try:
                task['stage'] = progress(path.parent)
            except (OSError, ValueError, KeyError, StopIteration):
                pass
        if task.get('kind') == 'prm' and task['status'] == 'running':
            try:
                progress = read_json(path.parent/'result'/'progress.json')
                task['stage'] = '{stage} · {completed}/{total} 个样本'.format(**progress)
            except (OSError, ValueError, KeyError):
                pass
        return task
