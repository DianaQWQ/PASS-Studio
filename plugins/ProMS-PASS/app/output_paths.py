"""Per-worker output destinations; imported run roots follow the active task."""
from __future__ import annotations
import contextlib,contextvars,functools,os
import json,re,threading
from datetime import datetime
from uuid import uuid4
from pathlib import Path

_ACTIVE_ROOT=contextvars.ContextVar('proms_output_root',default=None)
_ACTIVE_TASK=contextvars.ContextVar('proms_output_task',default=None)
_LAYOUT_ROOT=contextvars.ContextVar('proms_layout_root',default=None)
_COMPARISON=contextvars.ContextVar('proms_comparison',default=None)
_DESTINATION=contextvars.ContextVar('proms_module_destination',default=None)
_DIRECTORY_LOCK=threading.RLock()

MODULE_NAMES={
    'preprocess':'蛋白组预处理','acetyl':'乙酰化矫正','volcano':'蛋白组火山图',
    'acetyl-volcano':'乙酰化火山图','proteomics':'蛋白组分析和火山图',
    'nine_quadrant':'九象限散点图','gene_venn':'联合基因韦恩图',
    'composition':'联合组学组成柱图','de_bar':'联合差异基因柱图','de_venn':'联合差异基因韦恩图',
    'pca':'PCA主成分图','rsd':'RSD分布图','pearson':'Pearson相关热图',
    'intensity_boxplot':'样本强度箱线图','sample_detection':'样本检出数柱状图',
    'heatmap_up':'上调热图','heatmap_down':'下调热图',
    'heatmap_six':'差异热图_六样本','heatmap_mean':'差异热图_组均值',
    'go':'GO气泡图','go_bubble':'GO气泡图','kegg':'KEGG气泡图','kegg_bubble':'KEGG气泡图',
    'david':'GO和KEGG富集','maxquant':'数据整理','summary':'预处理上下调柱图',
    'site_count':'乙酰化位点数量统计','site_volcano':'乙酰化位点数火山图',
    'external_venn':'外部集合韦恩图','coverage':'乙酰化酶家族覆盖图',
    'scatter_protein':'蛋白组乙酰化酶散点图','scatter_acetyl':'乙酰化酶散点图',
    'protein-reuse':'蛋白组复用输入','protein-correction':'蛋白组矫正输入',
    'custom-volcano':'自定义火山图','input-import':'输入整理',
}

def _component(value):
    text=re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_',str(value)).strip(' .')[:80] or '本次比较'
    if re.fullmatch(r'(?i)(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?',text):text='_'+text
    return text

class _Comparison:
    def __init__(self,name):self.name=_component(name);self.folder=None
    def resolve(self,root):
        if self.folder is None:
            root.mkdir(parents=True,exist_ok=True)
            for index in range(1,100000):
                folder=root/(self.name if index==1 else f'{self.name}_{index}')
                try:folder.mkdir()
                except FileExistsError:continue
                self.folder=folder;break
        return self.folder
    def cleanup(self):
        if self.folder is not None:
            try:self.folder.rmdir()
            except OSError:pass

def comparison_folder(root=None):
    base=Path(root or _LAYOUT_ROOT.get() or current_run_root('.')).resolve()
    comparison=_COMPARISON.get()
    if comparison is None:
        comparison=_Comparison('本次比较')
    with _DIRECTORY_LOCK:return comparison.resolve(base)

@contextlib.contextmanager
def comparison_scope(name):
    comparison=_Comparison(name);token=_COMPARISON.set(comparison)
    try:yield
    finally:comparison.cleanup();_COMPARISON.reset(token)

@contextlib.contextmanager
def child_output(folder):
    """Direction-level output inside an already allocated module."""
    token=_DESTINATION.set(Path(folder))
    try:yield
    finally:_DESTINATION.reset(token)

def new_run_dir(module, *, dataset='', root=None, label=None, defer_timing=False):
    """Allocate the final path before any result file is written."""
    from app.proteomics import RUNS_DIR
    base=Path(_LAYOUT_ROOT.get() or root or str(RUNS_DIR)).resolve()
    name=label or MODULE_NAMES.get(module,module)
    if dataset and module not in {'preprocess','acetyl','volcano','acetyl-volcano'}:
        prefix={'protein':'蛋白组','蛋白组':'蛋白组','acetyl':'乙酰化组','乙酰化组':'乙酰化组','乙酰化':'乙酰化组','custom':'自定义基因集','both':'蛋白组与乙酰化组'}.get(dataset,dataset)
        if module=='maxquant':prefix=prefix.replace('乙酰化组','乙酰化')
        name=prefix+name
    with _DIRECTORY_LOCK:
        forced=_DESTINATION.get()
        if forced is not None:
            forced.parent.mkdir(parents=True,exist_ok=True)
            path=forced;index=2
            while path.exists() and any(p.is_file() and p.name!='运行目录.json' for p in path.iterdir()):
                path=forced.with_name(forced.name+f'_{index}');index+=1
            path.mkdir(parents=True,exist_ok=True)
            registry=path.parent/'运行目录.json'
        else:
            parent=comparison_folder(base)
            numbers=[int(m.group(1)) for p in parent.iterdir() if (m:=re.match(r'^(\d+)_',p.name)) and p.is_dir()]
            index=max(numbers,default=0)+1
            while True:
                path=parent/f'{index:02d}_{_component(name)}'
                try:path.mkdir();break
                except FileExistsError:index+=1
            registry=parent/'运行目录.json'
        records=json.loads(registry.read_text(encoding='utf-8')) if registry.is_file() else []
        comparison=_COMPARISON.get()
        records.append(dict(run_id=uuid4().hex,module=module,dataset=dataset,directory=path.name,
                            comparison=comparison.name if comparison else '本次比较',
                            execution_order=int(path.name.split('_')[0]) if forced is None else None,
                            created_at=datetime.now().isoformat(timespec='seconds')))
        temp=registry.with_name(registry.name+'.'+uuid4().hex+'.tmp')
        temp.write_text(json.dumps(records,ensure_ascii=False,indent=2),encoding='utf-8');temp.replace(registry)
        from app.david_timing import locate, timing_target
        locate(name, dataset)
        if defer_timing:
            from app.david_timing import _SESSION
            if _SESSION.get() is not None:_SESSION.get().pending = path
        else:timing_target(path)
        return path

def record_run_dir(label,root=None):
    """Batch/preparation control files are records, not numbered analysis steps."""
    from app.proteomics import RUNS_DIR
    base=Path(_LAYOUT_ROOT.get() or root or str(RUNS_DIR)).resolve()/'运行记录'
    base.mkdir(parents=True,exist_ok=True)
    for index in range(1,100000):
        path=base/(_component(label)+(f'_{index}' if index>1 else ''))
        try:
            path.mkdir()
            from app.david_timing import timing_target
            timing_target(path)
            return path
        except FileExistsError:continue

def output_session(function):
    @functools.wraps(function)
    def wrapped(*args,**kwargs):
        from app.david_timing import timed_run, ensure_failure_target
        execute = timed_run(function, generic=True)
        def run():
            try:return execute(*args, **kwargs)
            except BaseException:
                ensure_failure_target()
                raise
        if _LAYOUT_ROOT.get() is not None:return run()
        from app.proteomics import RUNS_DIR
        import inspect
        root=inspect.signature(function).bind_partial(*args,**kwargs).arguments.get('root')
        root=root or function.__globals__.get('RUNS_DIR',RUNS_DIR)
        root=Path(str(root))/f'{datetime.now():%Y%m%d_%H%M%S}_运行_{uuid4().hex[:8]}'
        with scoped_run_root(root):return run()
    return wrapped

def cli_run_dir(script,options,stage,dataset=''):
    values=dict(zip(options[::2],options[1::2]))
    dataset=dataset or values.get('--dataset','')
    key={'preprocess':'preprocess','volcano':'volcano','acetyl_volcano':'acetyl-volcano',
         'custom_volcano':'custom-volcano','graph_matrix':values.get('--kind',''),
         'enzyme_graph':values.get('--kind',''),'external_venn':'external_venn',
         'site_count':'site_count','site_volcano':'site_volcano'}.get(stage,stage or script)
    return new_run_dir(key,dataset=dataset,defer_timing=True)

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
    tokens=[]
    if task is not None or _LAYOUT_ROOT.get() is None:
        tokens=[(_LAYOUT_ROOT,_LAYOUT_ROOT.set(Path(str(root)).resolve())),
                (_COMPARISON,_COMPARISON.set(_Comparison(getattr(task,'project','本次比较'))))]
    try:yield
    finally:
        if tokens:
            comparison=_COMPARISON.get()
            if comparison is not None:comparison.cleanup()
        for variable,token in reversed(tokens):variable.reset(token)
        _ACTIVE_TASK.reset(task_token);_ACTIVE_ROOT.reset(root_token)

@contextlib.contextmanager
def scoped_run_root(root):
    """Nest module outputs within the current task, preserving its error routing."""
    token=_ACTIVE_ROOT.set(Path(root).expanduser().resolve())
    layout=_LAYOUT_ROOT.set(Path(root).expanduser().resolve())
    own_comparison=_Comparison('本次比较');comparison=_COMPARISON.set(own_comparison)
    try:yield
    finally:own_comparison.cleanup();_COMPARISON.reset(comparison);_LAYOUT_ROOT.reset(layout);_ACTIVE_ROOT.reset(token)

def note_output_error(error):
    from app.runtime_progress import note_error
    note_error(error)
    task=_ACTIVE_TASK.get()
    if task is not None:task.errors.append(error)
