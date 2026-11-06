"""Payload-free DAVID timings. Observation only: no retries or cancellation checks."""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import replace, is_dataclass
from datetime import datetime
from functools import wraps
from pathlib import Path
import time
import inspect
import sys
import json
from uuid import uuid4

from app.runtime_progress import request_event, redact

_SESSION = ContextVar('david_timing', default=None)
_SPANS = ContextVar('timing_spans', default=())
_METHOD = ContextVar('david_method', default='')
METHODS = frozenset(('authenticate', 'addList', 'setCurrentSpecies', 'getCurrentSpecies',
    'setCategories', 'getChartReport', 'getConversionTypes', 'getSpecies',
    'getAllPopulationNames', 'getCurrentPopulation', 'setCurrentPopulation',
    'getCurrentList', 'setCurrentList', 'getListReport'))


class Session:
    def __init__(self, parent, key=None, generic=False):
        self.parent = parent
        self.key = key
        self.generic = generic
        self.context = {}
        self.phase = None
        self.started = time.monotonic()
        self.path = None
        self.pending = None
        self.cancel = None
        self.records = []
        self.lines = []

    def write(self, line):
        self.lines.append(line)
        if self.path is not None:
            with self.path.open('a', encoding='utf-8') as handle:
                handle.write(line + '\n')
        if self.parent is not None:
            self.parent.write(line)

    def record(self, item):
        self.records.append(item)
        if self.parent is not None:
            self.parent.record(item)


def timing_target(folder, cancel_event=None):
    session = _SESSION.get()
    if session is None:
        return
    if cancel_event is not None:
        session.cancel = cancel_event
    if session.path is not None:
        return
    folder = Path(folder)
    name = 'module-timing' if session.generic else 'david-timing'
    path = folder / (name + '.log')
    index = 2
    while path.exists():
        path = folder / (name + '-' + str(index) + '.log'); index += 1
    session.path = path
    with path.open('x', encoding='utf-8') as handle:
        handle.write('运行计时；单调时钟耗时；父子包含时间不能相加；不含请求参数或正文。\n')
        handle.write('\n'.join(session.lines) + ('\n' if session.lines else ''))
    session.write('计时位置：' + redact(str(folder)))


def locate(module='', dataset=''):
    session = _SESSION.get()
    if session is None:
        return
    from app.output_paths import _COMPARISON
    comparison = _COMPARISON.get()
    session.context.update(比较=redact(comparison.name if comparison else '本次比较'))
    if module: session.context['模块'] = redact(module)
    if dataset: session.context['组学'] = redact(dataset)


def ensure_failure_target():
    session = _SESSION.get()
    if session is not None and session.path is None:
        from app.output_paths import record_run_dir
        timing_target(session.pending or record_run_dir('失败计时记录'))


def phase(message, code):
    # Only existing, trusted phase markers. Never persist arbitrary error text.
    session = _SESSION.get()
    if session is None or not (code.startswith(('R/', 'scripts/')) or
            code in ('app/maxquant_import.py → digest', 'app/maxquant_reference.py',
                     'app/maxquant_import.py → source', 'app/maxquant_peptides.py → append_to')):
        return
    if message.startswith('已写入 '): return
    close_phase('complete')
    session.phase = span('步骤', redact(message), location=redact(code))
    session.phase_entry = session.phase.__enter__()


def close_phase(state=None):
    session = _SESSION.get()
    if session is not None and session.phase is not None:
        active = session.phase; session.phase = None
        entry = session.phase_entry
        if state is not None: entry['status'] = state
        elif sys.exc_info()[0] is not None: entry['status'] = 'failed'
        active.__exit__(None, None, None)


def decision(name, state):
    session = _SESSION.get()
    if session is None: return
    from app.runtime_progress import emit
    emit(('复用：' if state=='reused' else '跳过/阻止：') + name, 'app/resume_store.py')
    with span('续跑/调度', name) as item:
        item['status'] = state


def timed_step(label):
    def decorate(function):
        @wraps(function)
        def wrapped(*args, **kwargs):
            if _SESSION.get() is None: return function(*args, **kwargs)
            close_phase()
            with span('步骤', label, location=function.__module__+'.'+function.__name__):
                try:return function(*args, **kwargs)
                finally:close_phase()
        return wrapped
    return decorate


def _cancelled(session):
    while session is not None:
        if session.cancel is not None and session.cancel.is_set():
            return True
        session = session.parent
    return False


@contextmanager
def span(kind, name, location=""):
    session = _SESSION.get()
    locate()
    started = time.monotonic()
    wall = datetime.now().astimezone().isoformat(timespec='milliseconds')
    identity = uuid4().hex[:12]
    context = dict(session.context) if session else {}
    stack = _SPANS.get()
    entry = {'id': identity, 'children': 0.0, 'status': 'complete'}
    token = _SPANS.set((*stack, entry))
    method = name if kind == '接口' else _METHOD.get()
    context_text = ' '.join(k+'='+str(v) for k,v in context.items())
    line = f'[{wall}] 开始 {kind}={name} 记录={identity} 父记录={stack[-1]["id"] if stack else "无"} 层级={len(stack)} {context_text} 位置={location}'
    if session is not None:
        session.write(line)
    if kind == '接口':
        request_event('request_start', identity, method, started, cancel_event=session.cancel if session else None)
    if kind in ('模块', '步骤', 'R子进程', 'Excel导出', '响应解析'):
        request_event('timing_start', identity, name, started, module=context.get('模块',''),
                      location=location, depth=len(stack), cancel_event=session.cancel if session else None)
    status = 'complete'
    error = ''
    try:
        yield entry
    except BaseException as exc:
        status = 'failed'
        # Only exception class; exception text can contain a server echo of input.
        error = type(exc).__name__
        raise
    finally:
        ended = time.monotonic()
        if status == "complete": status = entry["status"]
        if _cancelled(session):
            status = 'cancelled'
        seconds = 0.0 if status in ('reused','skipped','blocked') else max(0.0, ended - started)
        own_seconds = max(0.0, seconds-entry['children'])
        _SPANS.reset(token)
        if stack: stack[-1]['children'] += seconds
        item = dict(kind=kind, name=name, method=method, status=status, seconds=seconds,
                    own_seconds=own_seconds, context=context, depth=len(stack), identity=identity)
        if session is not None:
            session.record(item)
            session.write(f'[{datetime.now().astimezone().isoformat(timespec="milliseconds")}] '
                f'结束 {kind}={name} 记录={identity} 状态={status} 耗时={seconds:.6f}s '
                f'自身={own_seconds:.6f}s 位置=DavidSOAPClient.call/{method} {context_text}' if kind == '接口' else
                f'[{datetime.now().astimezone().isoformat(timespec="milliseconds")}] '
                f'结束 {kind}={name} 记录={identity} 状态={status} 耗时={seconds:.6f}s 自身={own_seconds:.6f}s 接口={method or "无"} 位置={location} {context_text}')
            if error:
                session.write(f'记录={identity} 异常类型={error}')
        if kind in ('模块', '步骤', 'R子进程', 'Excel导出', '响应解析'):
            request_event('timing_end', identity, name, started, seconds=seconds, state=status, depth=len(stack), location=location)
        if kind == '接口':
            request_event('request_end', identity, method, started, ended=ended,
                          seconds=seconds, state=status, error=error)


def timed_request(function):
    @wraps(function)
    def wrapped(self, method, *arguments):
        # An unsupported arbitrary string must never become logged user data.
        name = method if method in METHODS else '不支持的接口'
        token = _METHOD.set(name)
        try:
            with span('接口', name):
                return function(self, method, *arguments)
        finally:
            _METHOD.reset(token)
    return wrapped


def timed_excel(function):
    @wraps(function)
    def wrapped(*args, **kwargs):
        with span('Excel导出', '工作簿保存'):
            return function(*args, **kwargs)
    return wrapped


def _result_status(result, session):
    value = getattr(result, 'metrics', {}).get('status', getattr(result, 'status', 'complete'))
    if result is None:
        states = [r['status'] for r in session.records if r['kind']=='模块']
        if any(state in ('failed','partial','cancelled') for state in states):
            value = 'partial' if 'complete' in states else 'failed'
    return value if isinstance(value, str) else 'complete'


def timed_run(function, *, generic=False):
    @wraps(function)
    def wrapped(*args, **kwargs):
        key = (function.__module__, function.__name__)
        parent = _SESSION.get()
        if parent is not None and parent.key == key:
            return function(*args, **kwargs)
        close_phase()
        session = Session(parent, key, generic)
        bound = inspect.signature(function).bind_partial(*args, **kwargs).arguments
        session.cancel = bound.get('cancel_event')
        for field in ('direction', 'dataset', 'dataset_key', 'kind', 'spec_key'):
            value = bound.get(field)
            if isinstance(value, str) and len(value)<80:
                session.context[field] = redact(value)
        settings = bound.get('settings')
        if isinstance(settings, dict):
            for field in ('dataset','direction'):
                if isinstance(settings.get(field), str):session.context[field] = redact(settings[field])
        session.context['模块'] = function.__name__
        token = _SESSION.set(session)
        locate()
        result = None
        failure = None
        status = 'failed'
        try:
            with span('模块', function.__name__, location=function.__module__+'.'+function.__name__) as module_record:
                try:
                    result = function(*args, **kwargs)
                finally:
                    close_phase()
                module_record['status'] = _result_status(result, session)
            status = _result_status(result, session)
        except BaseException as exc:
            ensure_failure_target()
            failure = exc
            raise
        finally:
            try:
                if session.path is None and is_dataclass(result) and isinstance(getattr(result, 'run_dir', None), Path):
                    timing_target(result.run_dir)
                if session.path is not None:
                    if _cancelled(session):
                        status = 'cancelled'
                    summary = [f'{"模块" if session.generic else "DAVID"} 计时汇总：任务状态={status}；本层总耗时={time.monotonic()-session.started:.6f}s。父子记录均为包含耗时，不能相加；自身耗时扣除直接子步骤。接口包含SOAP解析。']
                    for kind in ('模块', '步骤', 'R子进程', '接口', '响应解析', 'Excel导出', '续跑/调度'):
                        names = dict.fromkeys(r['name'] for r in session.records if r['kind'] == kind)
                        for name in names:
                            rows = [r for r in session.records if r['kind'] == kind and r['name'] == name]
                            summary.append(f'{kind} {name}：{len(rows)} 次，合计 {sum(r["seconds"] for r in rows):.6f}s，'
                                + '，'.join(f'{state}={sum(r["status"]==state for r in rows)}' for state in ('complete','partial','failed','cancelled','reused','skipped','blocked')))
                    # Child summaries stay local; only underlying records propagate.
                    with session.path.open('a', encoding='utf-8') as handle:
                        handle.write('\n'.join(summary) + '\n')
                    if failure is not None and hasattr(failure, 'log'):
                        failure.log += '\n' + '\n'.join(session.lines + summary) + '\n'
                    if result is not None and is_dataclass(result):
                        log = getattr(result, 'log', '') + '\n' + '\n'.join(session.lines + summary) + '\n'
                        # Existing task log is created by its owner before returning.
                        for filename in ('analysis.log', 'batch.log'):
                            path = session.path.parent / filename
                            if path.is_file():
                                with path.open('a', encoding='utf-8') as handle:
                                    handle.write('\n' + '\n'.join(session.lines + summary) + '\n')
                        updates = dict(log=log) if hasattr(result, 'log') else {}
                        if hasattr(result, 'files'):
                            updates['files'] = {**result.files, ('模块计时日志' if session.generic else 'DAVID 接口计时日志'): session.path}
                        if updates: result = replace(result, **updates)
            finally:
                # Do not retain an exception traceback (and its open readers)
                # in this wrapper frame after the original exception propagates.
                failure = None
                _SESSION.reset(token)
        return result
    return wrapped
