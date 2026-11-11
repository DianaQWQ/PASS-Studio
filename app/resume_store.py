"""Atomic checkpoints: reuse only identical inputs, engine, and intact outputs.

No credentials or service responses are serialized. A checkpoint is local data,
never executable instructions. Resuming creates a new run and leaves it intact.
"""
from pathlib import Path
import hashlib
import json
import os
import sys
import time
from app.proteomics import PipelineError, RunResult


def digest(path):
    value = hashlib.sha256()
    with Path(path).open('rb') as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b''): value.update(chunk)
    return value.hexdigest()


def engine_signature():
    if getattr(sys, 'frozen', False): return digest(sys.executable)
    root = Path(__file__).resolve().parent.parent
    value = hashlib.sha256()
    for folder, pattern in (('app', '*.py'), ('R', '*'), ('scripts', '*'), ('config', '*')):
        for path in sorted((root / folder).rglob(pattern)):
            if path.is_file() and '__pycache__' not in path.parts:
                value.update(str(path.relative_to(root)).encode()); value.update(digest(path).encode())
    return value.hexdigest()


def path_snapshot(path):
    path = Path(path).resolve()
    if path.is_file(): return {str(path): digest(path)}
    if not path.is_dir(): return {str(path): None}
    # Include every file, including nested MaxQuant reference inputs. No guesses
    # about which optional annotations an adapter may consume.
    return {str(file.resolve()): digest(file) for file in sorted(path.rglob('*')) if file.is_file()}


def _input_cache():
    # The existing execution session owns this cache; no on-disk or global reuse.
    from app.david_timing import _SESSION
    owner = _SESSION.get()
    if owner is None: return {}
    while owner.parent is not None: owner = owner.parent
    if not hasattr(owner, '_input_hashes'): owner._input_hashes = {}
    return owner._input_hashes


def _fingerprint(path):
    stat = path.stat()
    return (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)


def input_digest(path, *, cache=None, stats=None):
    path = Path(path).expanduser().resolve()
    cache = _input_cache() if cache is None else cache
    before = _fingerprint(path); key = os.path.normcase(str(path))
    hit = cache.get(key)
    if hit is not None and hit[0] == before:
        if stats is not None: stats['cache_hits'] += 1
        return hit[1]
    start = time.monotonic()
    value = digest(path)
    if _fingerprint(path) != before:
        raise PipelineError('输入文件在SHA256校验期间发生变化：' + str(path))
    cache[key] = (before, value)
    if stats is not None:
        stats['hash_reads'] += 1; stats['hash_bytes'] += before[2]
        stats['hash_seconds'] += time.monotonic()-start
    return value


def _collect_paths(value):
    paths = set()
    def visit(item):
        if isinstance(item, dict):
            for key,child in item.items():
                if key in {'matrix_files','graph_inputs','gene_set_inputs'} and isinstance(child,str):
                    try:visit(json.loads(child))
                    except ValueError:pass
                else:visit(child)
        elif isinstance(item, (list, tuple)):
            for child in item: visit(child)
        elif isinstance(item, str) and item and Path(item).is_absolute():
            path = Path(item).resolve()
            if path.is_dir(): paths.update(p.resolve() for p in path.rglob('*') if p.is_file())
            else: paths.add(path)
    visit(value)
    return paths


def _hash_inputs(paths, stats=None):
    cache = _input_cache()
    stats = stats if stats is not None else dict(hash_reads=0,hash_bytes=0,hash_seconds=0.,cache_hits=0)
    return {str(path): input_digest(path,cache=cache,stats=stats) if path.is_file() else None
            for path in sorted(set(paths))}


def input_snapshot(value):
    # Generic directory behavior is deliberately unchanged, including outputs.
    return _hash_inputs(_collect_paths(value))


def _maxquant_dependencies(source, options):
    """Files used by current built-in location/header/reference selection and importer.

    Presence guards retain selection changes. No RAW/mqpar/extension blacklist.
    Invalid input still reaches the existing module validator; discovery does not
    validate table headers, samples or scientific parameters a second time.
    """
    from pathlib import PureWindowsPath
    from app.proteomics import CONFIG_DIR
    selected = Path(source).expanduser().resolve()
    if selected.is_file(): selected = selected.parent
    choices = (selected, selected/'txt', selected/'combined/txt', selected/'results/combined/txt')
    names = ('proteinGroups.txt','Acetyl (K)Sites.txt')
    paths = set(); txt = None
    for folder in choices:
        paths.update(folder/name for name in names)
        if any((folder/name).is_file() for name in names): txt = folder; break
    if txt is None: return paths
    paths.update(txt/name for name in ('evidence.txt','peptides.txt'))
    project = txt.parent.parent.parent if txt.parent.name=='combined' and txt.parent.parent.name=='results' else txt.parent.parent if txt.parent.name=='combined' else txt
    manifest = project/'reference/source_manifest.json'; paths.add(manifest)
    chosen = None
    if manifest.is_file():
        try:
            data = json.loads(manifest.read_text(encoding='utf-8-sig'))
            for key in ('combined_fasta','reference_fasta'):
                name = PureWindowsPath(str(data.get(key,''))).name
                if not name: continue
                candidate = project/'reference'/name; paths.add(candidate)
                if candidate.is_file() and chosen is None: chosen = candidate
        except (OSError,ValueError,TypeError): pass
    if chosen is None:
        # This is exactly the nonrecursive FASTA-candidate selection in search_reference.
        paths.update(p for p in (project/'reference').glob('*') if p.is_file() and p.suffix.lower() in ('.fasta','.faa','.fa'))
    metadata = CONFIG_DIR/'maxquant-reference/reference.json'; paths.add(metadata)
    if metadata.is_file():
        try:
            record = json.loads(metadata.read_text(encoding='utf-8-sig'))
            paths.add(metadata.parent/record['filename'])
        except (OSError,ValueError,KeyError,TypeError): pass
    for key in ('fasta_file','reference_file'):
        if options.get(key): paths.add(Path(options[key]).expanduser().resolve())
    return {p.resolve() for p in paths}


def batch_input_snapshot(preset, rows, config, design=None, folder=None):
    """Project only known MaxQuant built-ins; other sources keep full validation."""
    from dataclasses import asdict, replace
    from app.presets import preparation_plan
    from app.preparation import PreparationPlan
    from app.david_timing import span
    from app.runtime_progress import emit
    start = time.monotonic(); origins = []; paths = set()
    with span('步骤','输入依赖发现',location='app.resume_store.batch_input_snapshot'):
        emit('发现本流程实际输入依赖','app/resume_store.py')
        base = preparation_plan(preset) if 'maxquant_import' in preset.stages else None
        if base is None or base.source_key!='maxquant' or not set(base.datasets)<={'protein','acetyl'}:
            paths = _collect_paths(config)
        else:
            for item in rows:
                row = asdict(item)
                plans = []
                if preset.source_layout=='separate':
                    overrides = json.loads(item.preparation_overrides) if item.preparation_overrides else {}
                    for dataset in base.datasets:
                        source = row.get(dataset+'_maxquant_dir') or row.get('preparation_source') or row.get('maxquant_dir','')
                        own = overrides.get(dataset) or preset.preparation_by_dataset.get(dataset)
                        plan = PreparationPlan.from_dict(own) if own else base
                        plans.append(replace(plan,source_dir=source,datasets=(dataset,)))
                else:
                    source = row.get('preparation_source') or row.get('maxquant_dir','')
                    plans.append(preparation_plan(preset,source))
                # Preserve generic behavior for extension adapters.
                if any(p.source_key!='maxquant' or not set(p.datasets)<={'protein','acetyl'} for p in plans):
                    paths.update(_collect_paths(config)); break
                for plan in plans:
                    if plan.source_dir:
                        paths.update(_maxquant_dependencies(plan.source_dir,plan.source_options))
                        origins.append(dict(source_dir=plan.source_dir,datasets=list(plan.datasets)))
                for key in ('preparation_source','maxquant_dir','protein_maxquant_dir','acetyl_maxquant_dir','preparation_overrides'):
                    row.pop(key,None)
                paths.update(_collect_paths(row))
                for key in ('protein_file','ace_file','protein_centered_file','preprocess_dir','acetyl_dir','site_dir','external_file','external_file_2','enzyme_coverage_file','enzyme_points_file','enrichment_path','protein_result_dir','sample_map_file','foreground_file','background_file'):
                    if row.get(key): paths.update(_collect_paths(str(Path(row[key]).expanduser().resolve())))
            settings = asdict(preset)
            for key in ('preparation_settings','preparation_by_dataset','maxquant_settings','design_file'): settings.pop(key,None)
            paths.update(_collect_paths(settings))
        if design is not None: paths.add(Path(design).resolve())
        if preset.david_settings.get('analysis_mode')=='custom' and 'david_enrichment' in preset.stages:
            from app.david_custom import batch_inputs
            for row in rows: paths.update(_collect_paths(batch_inputs(preset.david_settings,asdict(row))))
    discovery_seconds = time.monotonic()-start
    stats = dict(hash_reads=0,hash_bytes=0,hash_seconds=0.,cache_hits=0)
    existing = [p for p in paths if p.is_file()]
    total_bytes = sum(p.stat().st_size for p in existing)
    with span('步骤',f'输入SHA256校验：{len(existing)}文件，{total_bytes}字节',location='app.resume_store.input_digest'):
        emit(f'输入SHA256校验 · {len(existing)} 文件 · {total_bytes} 字节','app/resume_store.py')
        result = _hash_inputs(paths,stats)
    report = dict(schema_version=1,policy='actual-maxquant-dependencies-v1',origins=origins,
                  file_count=len(existing),total_bytes=total_bytes,missing_guards=len(paths)-len(existing),
                  discovery_seconds=discovery_seconds,**stats,files=result)
    if folder is not None:
        with (Path(folder)/'input-snapshot.json').open('x',encoding='utf-8') as handle:
            json.dump(report,handle,ensure_ascii=False,indent=2)
    emit(f'输入快照完成：{len(existing)}文件；哈希 {stats["hash_seconds"]:.3f}秒；缓存命中 {stats["cache_hits"]}', 'app/resume_store.py')
    return result


def read_checkpoint(path, kind):
    path = Path(path)
    if path.is_dir(): path = path / 'resume.json'
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        if data['schema_version'] != 1 or data['kind'] != kind or not isinstance(data['steps'], dict):
            raise ValueError('记录类型或版本不兼容')
        from app.path_relocation import path_map, resolve_reference
        if path_map():
            def relocate(value):
                if isinstance(value,str):return resolve_reference(value)
                if isinstance(value,list):return [relocate(item) for item in value]
                if isinstance(value,dict):
                    result={resolve_reference(key):relocate(item) for key,item in value.items()}
                    for key in ('gene_set_inputs','matrix_files','graph_inputs'):
                        if isinstance(result.get(key),str) and result[key]:
                            result[key]=json.dumps(relocate(json.loads(result[key])),ensure_ascii=False,sort_keys=True)
                    return result
                return value
            data=relocate(data)
        return data
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise PipelineError('无法读取续跑记录（旧版本结果不支持续跑）：' + str(exc)) from exc


def checkpoint_file(entry):
    from app.results_library import native_path
    for key in ('path','source'):
        path=native_path(entry.get(key) or '')
        if path.name=='resume.json' and path.is_file():return path
    return None


def unfinished_batches(library, project):
    """Use the existing project index; never search experiment directories."""
    from app.results_library import _identity
    candidates=[];seen=set();tasks=library.list_tasks(project=project);superseded=set()
    for task in tasks:
        for record in task.get('records',[]):
            for entry in record.get('files',[]):
                path=checkpoint_file(entry)
                if path is None:continue
                try:
                    saved=read_checkpoint(path,'batch')
                    if saved.get('resumed_from'):superseded.add(_identity(saved['resumed_from']))
                except PipelineError:continue
    for task in tasks:
        if task.get('status') in ('complete','completed'):continue
        for record in task.get('records',[]):
            for entry in record.get('files',[]):
                path=checkpoint_file(entry)
                if path is None or _identity(path) in seen or _identity(path) in superseded:continue
                try:
                    saved=read_checkpoint(path,'batch')
                except PipelineError:continue
                seen.add(_identity(path));pending=[]
                details=path.parent/'batch-details.json'
                if details.is_file():
                    try:
                        data=json.loads(details.read_text(encoding='utf-8'))
                        for row in data.get('rows',[]):
                            pending.extend(f"{row.get('label','')} · {step.get('stage','')} · {step.get('direction','')}" for step in row.get('steps',[]) if step.get('status') not in ('complete','empty'))
                    except (OSError,ValueError):pass
                candidates.append(dict(path=path,title=task.get('title','批次'),time=task.get('created_at',''),pending='；'.join(pending) or '检查原记录中的未完成步骤'))
    return candidates


def result_record(result):
    files = {key: str(Path(value).resolve()) for key, value in result.files.items()}
    # Include unlisted technical inputs needed by downstream modules.
    hashes = path_snapshot(result.run_dir)
    for file in files.values(): hashes.update(path_snapshot(file))
    valid = bool(files) and all(Path(file).is_file() for file in files.values())
    return {'run_dir': str(result.run_dir.resolve()), 'metrics': result.metrics,
            'files': files, 'hashes': hashes, 'reusable': valid}


def restore_result(record):
    if not record.get('reusable'): raise PipelineError('已完成步骤缺少可校验的输出，请重新运行。')
    try:
        for file, checksum in record['hashes'].items():
            if checksum is None or digest(file) != checksum: raise ValueError(file)
        return RunResult(Path(record['run_dir']), record['metrics'],
                         {key: Path(value) for key, value in record['files'].items()}, '已校验并复用此前完成结果。')
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise PipelineError('续跑结果文件缺失或已改变，请重新运行：' + str(exc)) from exc


class Checkpoint:
    def __init__(self, folder, kind, config, inputs, resume_from=None):
        self.path = Path(folder) / 'resume.json'
        signature = engine_signature()
        # JSON normalization makes tuples from presets compare to loaded lists.
        config = json.loads(json.dumps(config))
        self.data = {'schema_version': 1, 'kind': kind, 'config': config,
                     'inputs': inputs, 'engine': signature, 'steps': {}}
        if resume_from:
            old = read_checkpoint(resume_from, kind)
            if any(old.get(key) != self.data[key] for key in ('config', 'inputs', 'engine')):
                raise PipelineError('输入、参数或软件版本已改变，不能复用旧步骤；请开始新的运行。')
            for record in old['steps'].values(): restore_result(record)
            self.data['steps'] = old['steps']
            self.data['partial'] = old.get('partial', {})
            self.data['resumed_from'] = str(resume_from)
        self.save()

    def save(self):
        tmp = self.path.with_suffix('.tmp')
        with tmp.open('w', encoding='utf-8') as handle:
            json.dump(self.data, handle, ensure_ascii=False, indent=2)
            handle.flush(); os.fsync(handle.fileno())
        os.replace(tmp, self.path)

    def get(self, key):
        record = self.data['steps'].get(key)
        result = restore_result(record) if record else None
        if result is not None:
            from app.david_timing import decision
            decision(str(key), 'reused')
        return result

    def put(self, key, result):
        self.data['steps'][key] = result_record(result)
        self.data.get('partial', {}).pop(key, None)
        self.save()

    def partial(self, key, result):
        self.data.setdefault('partial', {})[key] = str(result.run_dir)
        self.save()
