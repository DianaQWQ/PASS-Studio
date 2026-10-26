"""Per-worker output destinations; imported run roots follow the active task."""
from __future__ import annotations
import contextlib,contextvars,functools,os
from pathlib import Path

_ACTIVE_ROOT=contextvars.ContextVar('proms_output_root',default=None)
_ACTIVE_TASK=contextvars.ContextVar('proms_output_task',default=None)

def current_run_root(fallback):
    selected=_ACTIVE_ROOT.get()
    return selected if selected is not None else Path(fallback)

class RuntimeRunRoot(os.PathLike):
    def __init__(self,fallback):self.fallback=Path(fallback)
    def _path(self):return current_run_root(self.fallback)
    def __fspath__(self):return str(self._path())
    def __str__(self):return str(self._path())
    def __repr__(self):return f'RuntimeRunRoot({str(self._path())!r})'
    def __truediv__(self,value):return self._path()/value
    def __getattr__(self,name):return getattr(self._path(),name)

@contextlib.contextmanager
def bind_task(root,task):
    root_token=_ACTIVE_ROOT.set(Path(str(root)).expanduser().resolve());task_token=_ACTIVE_TASK.set(task)
    try:yield
    finally:_ACTIVE_TASK.reset(task_token);_ACTIVE_ROOT.reset(root_token)

@contextlib.contextmanager
def scoped_run_root(root):
    """Nest module outputs within the current task, preserving its error routing."""
    token=_ACTIVE_ROOT.set(Path(root).expanduser().resolve())
    try:yield
    finally:_ACTIVE_ROOT.reset(token)

def note_output_error(error):
    task=_ACTIVE_TASK.get()
    if task is not None:task.errors.append(error)

def operation_scope(app,project,dataset,title):
    library=getattr(app,'results_library',None)
    if library is None:return contextlib.nullcontext()
    return library.execution_scope(project=project or '默认项目',dataset=dataset,title=title)

def route_worker(kind):
    """Bind an entire GUI operation including every nested module to one task."""
    def decorate(function):
        @functools.wraps(function)
        def wrapped(owner,*args,**kwargs):
            app=owner if kind=='main' else owner.app
            project=(getattr(owner,'_history_project',None) or getattr(owner,'_batch_project',None)
                     or getattr(owner,'_run_project',None) or getattr(app,'active_project_name',None) or '默认项目')
            if kind=='main':
                dataset='protein' if args[0]=='preprocess' else 'acetyl'
                title=getattr(app,'active_task_title','蛋白组预处理' if dataset=='protein' else '乙酰化组预处理')
            elif kind=='graph':
                spec=getattr(owner,"_run_spec",None) or owner.modules[args[0]]
                from app.graph_ui import _result_dataset
                dataset=_result_dataset(source_kind=spec.source_kind,module_key=args[0],settings=args[2])
                title=spec.label
            elif kind=='graph_batch':dataset=args[0];title=('蛋白组' if dataset=='protein' else '乙酰化组')+'批量绘图'
            elif kind=='david':dataset=args[1];title='DAVID 基因列表' if args[8] else 'DAVID 富集分析'
            elif kind=='preparation':dataset=getattr(owner,'_history_dataset','other');title='原始结果整理'
            elif kind=='maxquant':dataset='joint' if args[2].get('mode','both')=='both' else args[2]['mode'];title='MaxQuant 原始结果整理'
            else:dataset='batch';title='预设批处理 · '+args[0].name
            try:
                with operation_scope(app,project,dataset,title):return function(owner,*args,**kwargs)
            except Exception as error:
                # Never fall back to the installation directory when the selected root fails.
                if kind=='main':owner.events.put((args[0],'error',error))
                elif kind=='graph_batch':owner.batch_events.put(('error',error))
                else:owner.events.put(('error',error))
        return wrapped
    return decorate
