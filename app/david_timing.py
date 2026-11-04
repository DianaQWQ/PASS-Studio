"""Payload-free DAVID timings. Observation only: no retries or cancellation checks."""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import replace
from datetime import datetime
from functools import wraps
from pathlib import Path
import time
from uuid import uuid4

from app.runtime_progress import request_event, redact

_SESSION = ContextVar('david_timing', default=None)
_METHOD = ContextVar('david_method', default='')
METHODS = frozenset(('authenticate', 'addList', 'setCurrentSpecies', 'getCurrentSpecies',
    'setCategories', 'getChartReport', 'getConversionTypes', 'getSpecies',
    'getAllPopulationNames', 'getCurrentPopulation', 'setCurrentPopulation',
    'getCurrentList', 'setCurrentList', 'getListReport'))


class Session:
    def __init__(self, parent):
        self.parent = parent
        self.path = None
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
    session.path = Path(folder) / 'david-timing.log'
    session.cancel = cancel_event
    with session.path.open('x', encoding='utf-8') as handle:
        handle.write('DAVID 计时日志；耗时使用单调时钟；不含请求参数或正文。\n')
    session.write('计时位置：' + redact(str(session.path.parent)))


def _cancelled(session):
    while session is not None:
        if session.cancel is not None and session.cancel.is_set():
            return True
        session = session.parent
    return False


@contextmanager
def span(kind, name):
    session = _SESSION.get()
    started = time.monotonic()
    wall = datetime.now().astimezone().isoformat(timespec='milliseconds')
    identity = uuid4().hex[:12]
    method = name if kind == '接口' else _METHOD.get()
    line = f'[{wall}] 开始 {kind}={name} 记录={identity}'
    if session is not None:
        session.write(line)
    if kind == '接口':
        request_event('request_start', identity, method, started, cancel_event=session.cancel if session else None)
    status = 'complete'
    error = ''
    try:
        yield
    except BaseException as exc:
        status = 'failed'
        # Only exception class; exception text can contain a server echo of input.
        error = type(exc).__name__
        raise
    finally:
        ended = time.monotonic()
        if _cancelled(session):
            status = 'cancelled'
        seconds = max(0.0, ended - started)
        item = dict(kind=kind, name=name, method=method, status=status, seconds=seconds)
        if session is not None:
            session.record(item)
            session.write(f'[{datetime.now().astimezone().isoformat(timespec="milliseconds")}] '
                f'结束 {kind}={name} 记录={identity} 状态={status} 耗时={seconds:.6f}s '
                f'位置=DavidSOAPClient.call/{method}' if kind == '接口' else
                f'[{datetime.now().astimezone().isoformat(timespec="milliseconds")}] '
                f'结束 {kind}={name} 记录={identity} 状态={status} 耗时={seconds:.6f}s 接口={method or "无"}')
            if error:
                session.write(f'记录={identity} 异常类型={error}')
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


def timed_run(function):
    @wraps(function)
    def wrapped(*args, **kwargs):
        session = Session(_SESSION.get())
        token = _SESSION.set(session)
        result = None
        failure = None
        status = 'failed'
        try:
            result = function(*args, **kwargs)
            status = getattr(result, 'metrics', {}).get('status', getattr(result, 'status', 'complete'))
        except BaseException as exc:
            failure = exc
            raise
        finally:
            try:
                if session.path is not None:
                    if _cancelled(session):
                        status = 'cancelled'
                    summary = [f'DAVID 计时汇总：任务状态={status}；接口耗时包含 SOAP XML 解析，解析时间单列，勿重复相加。']
                    for kind in ('接口', '响应解析', 'Excel导出'):
                        names = dict.fromkeys(r['name'] for r in session.records if r['kind'] == kind)
                        for name in names:
                            rows = [r for r in session.records if r['kind'] == kind and r['name'] == name]
                            summary.append(f'{kind} {name}：{len(rows)} 次，合计 {sum(r["seconds"] for r in rows):.6f}s，'
                                + '，'.join(f'{state}={sum(r["status"]==state for r in rows)}' for state in ('complete','failed','cancelled')))
                    # Child summaries stay local; only underlying records propagate.
                    with session.path.open('a', encoding='utf-8') as handle:
                        handle.write('\n'.join(summary) + '\n')
                    if failure is not None and hasattr(failure, 'log'):
                        failure.log += '\n' + '\n'.join(session.lines + summary) + '\n'
                    if result is not None:
                        log = result.log + '\n' + '\n'.join(session.lines + summary) + '\n'
                        # Existing task log is created by its owner before returning.
                        for filename in ('analysis.log', 'batch.log'):
                            path = session.path.parent / filename
                            if path.is_file():
                                with path.open('a', encoding='utf-8') as handle:
                                    handle.write('\n' + '\n'.join(session.lines + summary) + '\n')
                        updates = dict(log=log)
                        if hasattr(result, 'files'):
                            updates['files'] = {**result.files, 'DAVID 接口计时日志': session.path}
                        result = replace(result, **updates)
            finally:
                # Do not retain an exception traceback (and its open readers)
                # in this wrapper frame after the original exception propagates.
                failure = None
                _SESSION.reset(token)
        return result
    return wrapped
