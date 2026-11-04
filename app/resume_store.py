"""Atomic checkpoints: reuse only identical inputs, engine, and intact outputs.

No credentials or service responses are serialized. A checkpoint is local data,
never executable instructions. Resuming creates a new run and leaves it intact.
"""
from pathlib import Path
import hashlib
import json
import os
import sys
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


def input_snapshot(value):
    found = {}
    def visit(item):
        if isinstance(item, dict):
            for child in item.values(): visit(child)
        elif isinstance(item, (list, tuple)):
            for child in item: visit(child)
        elif isinstance(item, str) and item and Path(item).is_absolute():
            found.update(path_snapshot(item))
    visit(value)
    return found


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
                    if isinstance(result.get('gene_set_inputs'),str) and result['gene_set_inputs']:
                        result['gene_set_inputs']=json.dumps(relocate(json.loads(result['gene_set_inputs'])),ensure_ascii=False,sort_keys=True)
                    return result
                return value
            data=relocate(data)
        return data
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise PipelineError('无法读取续跑记录（旧版本结果不支持续跑）：' + str(exc)) from exc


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
        return restore_result(record) if record else None

    def put(self, key, result):
        self.data['steps'][key] = result_record(result)
        self.data.get('partial', {}).pop(key, None)
        self.save()

    def partial(self, key, result):
        self.data.setdefault('partial', {})[key] = str(result.run_dir)
        self.save()
