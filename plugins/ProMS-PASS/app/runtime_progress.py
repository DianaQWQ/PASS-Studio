"""Bounded, thread-safe runtime observations; no GUI or user data persistence."""
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
import queue
import re
import time
import io
import subprocess
import threading
from uuid import uuid4

_ACTIVE = ContextVar('runtime_progress', default=None)

def redact(value):
    text = re.sub(r'[\w.+-]+@[\w.-]+', '[邮箱]', str(value))
    return re.sub(r'(https?://)[^/\s@]+@', r'\1[认证]@', text)[:1200]

class RuntimeMonitor:
    def __init__(self):
        self.events = queue.Queue(maxsize=256)
        self.latest_start = None

    def put(self, event):
        if event['kind']=='start':self.latest_start=event
        try:
            self.events.put_nowait(event)
        except queue.Full:
            try: self.events.get_nowait()
            except queue.Empty: pass
            try: self.events.put_nowait(event)
            except queue.Full: pass

def emit(message, code='', current=None, total=None):
    from app.david_timing import phase
    phase(message, code)
    active = _ACTIVE.get()
    if active is None: return
    monitor, state = active
    monitor.put({'id': state['id'], 'kind': 'stage', 'time': time.monotonic(),
                 'message': redact(message), 'code': redact(code),
                 'current': current, 'total': total})


def request_event(kind, request_id, method, started, **details):
    active = _ACTIVE.get()
    if active is None:
        return
    monitor, state = active
    monitor.put({'id': state['id'], 'kind': kind, 'request_id': request_id,
                 'method': method, 'started': started, 'time': time.monotonic(), **details})

def note_error(error):
    active = _ACTIVE.get()
    if active is not None:
        active[1]['error'] = redact(error)

def final_state(status, message=''):
    active=_ACTIVE.get()
    if active is not None:
        active[1]['status']=status
        active[1]['error']=redact(message)

def consume_process_output(output, seen):
    """communicate(timeout) exposes cumulative captured bytes without a reader thread."""
    if not isinstance(output, (str, bytes)): return
    if isinstance(output, bytes): output=output.decode('utf-8',errors='replace')
    for line in output.splitlines():
        if not line.startswith('PROMS_PROGRESS|') or line in seen: continue
        parts=line.split('|',2)
        if len(parts)==3:
            seen.add(line);emit(parts[2],parts[1])

def communicate_live(process, timeout=None):
    """Read child lines concurrently on Windows; emit only on the worker thread.

    Windows communicate(timeout) provides no partial output, so a dedicated
    reader is necessary. Keep the full original log for existing error handling.
    """
    if not isinstance(process.stdout, io.IOBase):
        return process.communicate(timeout=timeout)
    state=getattr(process,'_proms_output',None)
    if state is None:
        state={'queue':queue.Queue(), 'lines':[], 'seen':set()}
        def read():
            try:
                for line in iter(process.stdout.readline, ''):
                    if not line:break
                    state['queue'].put(line)
            except (OSError,ValueError):pass
        state['thread']=threading.Thread(target=read,daemon=True)
        process._proms_output=state;state['thread'].start()
    def drain():
        while True:
            try:line=state['queue'].get_nowait()
            except queue.Empty:break
            state['lines'].append(line)
            consume_process_output(line,state['seen'])
    try:
        process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        drain();raise
    state['thread'].join(timeout=1)
    drain()
    return ''.join(state['lines']),None

@contextmanager
def operation(monitor, title, cancel_event=None):
    if monitor is None:
        yield
        return
    state = {'id': uuid4().hex, 'error': ''}
    token = _ACTIVE.set((monitor, state))
    monitor.put({'id':state['id'], 'kind':'start', 'time':time.monotonic(), 'message':redact(title)})
    try:
        yield
    except BaseException as exc:
        state['error'] = redact(exc)
        raise
    finally:
        cancelled = cancel_event is not None and cancel_event.is_set()
        monitor.put({'id':state['id'], 'kind':'finish', 'time':time.monotonic(),
                     'state':'cancelled' if cancelled else state.get('status') or ('failed' if state['error'] else 'complete'),
                     'message':state['error']})
        _ACTIVE.reset(token)

def observed(label, code):
    def decorate(function):
        @wraps(function)
        def wrapped(*args, **kwargs):
            emit(label, code)
            try:
                result = function(*args, **kwargs)
            except Exception as exc:
                emit(label + '：失败', code)
                note_error(exc)
                raise
            status = getattr(result, 'metrics', {}).get('status', getattr(result,'status','complete'))
            if status in ('failed','partial','cancelled'):
                note_error(label + '：' + status)
            emit(label + '：返回 ' + status, code)
            return result
        return wrapped
    return decorate
