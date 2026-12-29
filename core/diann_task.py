"""DIA-NN PASS task adapter. Only the installed native engine constructs commands."""
import os
import re
import subprocess
import tempfile
from pathlib import Path

from .business import digest, local, read_json, save_json

BRIDGE = Path(__file__).resolve().parents[1]/'frontend'/'ai'/'diann_bridge.py'
FLAGS = ('cam','excision','oxidation','nAc','mbr','contaminants')
NUMBERS = ('ms1','ms2','window','low','high','fdr')
PARAMS = ('misses','varMods','charge','maxPepLen')


def installation(suite):
    base = suite/'plugins'/'dia-nn-pass'
    pointer = base/'current.txt'
    version = pointer.read_text(encoding='utf-8-sig').strip()
    if not re.fullmatch(r'v\d+\.\d+\.\d+(?:\.\d+)?', version):
        raise ValueError('DIA-NN PASS 版本无效')
    entries = list((base/'releases'/version).glob('*/engine.py'))
    if len(entries) != 1:
        raise ValueError('请检查托管版 DIA-NN PASS')
    return entries[0].parent, pointer


def settings(suite):
    install, _ = installation(suite)
    path = install/'config'/'settings.json'
    saved = read_json(path) if path.is_file() else {}
    profiles = []
    for item in read_json(install/'profiles.json'):
        custom = saved.get('presetSettings',{}).get(item['id'],{})
        params = dict(misses=item['misses'] if item['misses'] is not None else (3 if item['kind']=='ptm' else 1),
                      charge=item['maxCharge'] or 4, varMods=item['varMods'], maxPepLen=40)
        params.update(custom.get('params',{}))
        options = dict(ms1=15,ms2=15,window=6,low=0,high=0,fdr=1,**dict.fromkeys(FLAGS,True))
        options.update(saved.get('options',{}))
        options.update(custom.get('options',{}))
        profiles.append(dict(id=item['id'],name=item['name'],params=params,options=options))
    default = Path(os.environ.get('LOCALAPPDATA',str(Path.home())))/'PASS-Studio'/'DIA-runs'
    return dict(profiles=profiles,engine=saved.get('engine',''),fasta=saved.get('fasta',''),
                threads=saved.get('threads',min(8,os.cpu_count() or 1)),
                destination=saved.get('destination') or str(default))


def invoke(plan, folder, config, log=None):
    request = folder/'diann-request.json'
    receipt = folder/'diann-result.json'
    save_json(request,dict(action='inspect' if log is None else 'run', config=config,
                           install=plan['module_root'], history=plan['library_history'],
                           receipt=str(receipt),progress=str(folder/'diann-progress.json')))
    try:
        proc = subprocess.run([plan['engine'],'-B','-X','utf8',str(BRIDGE),str(request)],
                              cwd=folder,stdin=subprocess.DEVNULL,stdout=log or subprocess.PIPE,
                              stderr=subprocess.STDOUT if log else subprocess.PIPE,
                              creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),
                              timeout=90 if log is None else None)
    except subprocess.TimeoutExpired as exc:
        raise ValueError('DIA-NN 数据预检超时') from exc
    if proc.returncode:
        if log:
            log.flush()
            with (folder/'execution.log').open('rb') as f:
                f.seek(max(0,f.seek(0,2)-2048))
                data = f.read()
        else:
            data = proc.stderr
        lines = data.decode('utf8','replace').strip().splitlines()
        raise ValueError(lines[-1][:500] if lines else 'DIA-NN PASS 运行失败')
    return read_json(receipt)


def prepare(business, files, options):
    from .workflows import manifest_hash
    install, pointer = installation(business.suite)
    python = install/'python312'/'python.exe'
    paths = {}
    for key in ('engine','fasta','destination'):
        if not files.get(key) or not local(Path(files[key])):
            raise ValueError('请选择本机绝对路径：'+key)
        paths[key] = Path(files[key]).resolve()
    if not paths['destination'].is_dir():
        raise ValueError('请选择已存在的结果根目录')
    raw = files.get('samples')
    if not isinstance(raw,list) or not raw:
        raise ValueError('请添加 DIA 样本')
    samples = []
    for value in raw:
        path = Path(value).resolve()
        if not local(path) or path.suffix.lower() not in ('.d','.raw','.mzml','.dia'):
            raise ValueError('请选择 .d、.raw、.mzML 或 .dia 数据')
        samples.append(str(path))
    code = options['profile']
    if not re.fullmatch('[a-z0-9_]+',code):
        raise ValueError('无效预设')
    task = dict(id=code,raw=samples,options={k:options[k] for k in FLAGS+NUMBERS},
                **{k:options[k] for k in PARAMS})
    cfg = dict(name=options.get('title') or 'PASS AI',engine=str(paths['engine']),fasta=str(paths['fasta']),
               destination=str(paths['destination']),threads=options['threads'],jobs=1,tasks=[task])
    plan = dict(kind='diann',name='DIA-NN PASS · 搜库',stages=['diann'],module_root=str(install),
                engine=str(python),library_history=str(business.config/'dia-nn-library-history'),
                options={'title':cfg['name'],'config':cfg},files={'fasta':cfg['fasta']},
                references={f'raw_{i+1}':s for i,s in enumerate(samples)},snapshot_directories=[])
    with tempfile.TemporaryDirectory(prefix='pass-dia-') as tmp:
        info = invoke(plan,Path(tmp),cfg)
    plan['diann_preview'] = info
    if info['task']['contaminants']:
        plan['references']['crap'] = info['task']['contaminants']
    plan['sha256'] = {'fasta':digest(paths['fasta'])}
    plan['reference_sha256'] = {k:manifest_hash(Path(v)) for k,v in plan['references'].items()}
    plan['engine_sha256'] = {str(p):digest(p) for p in
                             (pointer,python,paths['engine'],install/'engine.py',install/'profiles.json')}
    return plan


def report_input(search, summary):
    matrix = search/'report.pg_matrix.tsv'
    if matrix.is_file():
        with matrix.open(encoding='utf-8-sig') as stream:
            next(stream, None)
            if any(row.strip() for row in stream):
                return str(matrix)
        summary['warnings'].append('蛋白矩阵为空，请复核 FASTA、采集参数和筛选结果。不能据此前体行数判断蛋白数量。')
        return ''
    return str(search/'report.parquet')


def run(root, plan, log):
    from .workflows import verify
    cfg = plan['options']['config']
    result = invoke(plan,root,cfg,log)
    folder = Path(result['folder']).resolve()
    if folder.parent != Path(cfg['destination']).resolve():
        raise ValueError('结果目录不匹配')
    task = folder/cfg['tasks'][0]['id']
    summary = read_json(task/'summary.json')
    report = task/'search'/'report.parquet'
    if not report.is_file() or not report.stat().st_size:
        raise ValueError('缺少 DIA-NN 主报告')
    verify(plan)
    plan['native_result'] = str(folder)
    downstream = report_input(report.parent, summary)
    plan['diann_summary'] = dict(summary,report=str(report),downstream=downstream,
                                 status='review' if summary['warnings'] or summary.get('engineWarnings') else result['status'])
    plan['output_sha256'] = {'report.parquet':digest(report)}


def progress(root):
    folder = Path(read_json(root/'diann-progress.json')['folder'])
    state = read_json(folder/'status.json')
    task = next(iter(state['tasks'].values()))
    return 'DIA-NN · '+task['stage']+' '+str(task.get('detail',''))[:150]
