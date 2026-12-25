"""Local DIA-NN PASS. Each run is immutable except for its own progress and output."""
import concurrent.futures as cf
import csv
import ctypes, hashlib, json, math, os, re, shutil, sqlite3, subprocess, sys, threading, time, uuid, zipfile, tempfile
from pathlib import Path, PurePosixPath
from collections import Counter
from functools import lru_cache
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE/'runtime'))
ROOT=HERE
VERSION='0.4.16'
PRESETS={p['id']:p for p in json.loads((HERE/'profiles.json').read_text('utf-8-sig'))}
DEFAULT_ENGINE=Path(os.environ.get('DIA_NN_EXE') or ROOT/'engine'/'2.7.0'/'diann.exe')
DEFAULT_FASTA=ROOT/'databases'/'human-reviewed.fasta'
HIDE=getattr(subprocess,'CREATE_NO_WINDOW',0)
def decode_log(data):
    try:return data.decode('utf-8')
    except UnicodeDecodeError:return data.decode('mbcs' if os.name=='nt' else 'utf-8','replace')
def save(p,obj):
    tmp=p.with_name(p.name+'.'+uuid.uuid4().hex+'.tmp')
    tmp.write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding='utf-8')
    tmp.replace(p)
def read(p):return json.loads(p.read_text('utf-8-sig'))
@lru_cache(maxsize=16)
def fasta_metadata(file,size,modified_ns):
    """Summarize FASTA headers and hash the same bytes used for the count."""
    sources=Counter();species=Counter();checksum=hashlib.sha256()
    with file.open('rb') as stream:
        for raw in stream:
            checksum.update(raw)
            line=raw.removeprefix(b'\xef\xbb\xbf').lstrip()
            if not line.startswith(b'>'):continue
            header=line[1:].decode('utf-8','replace').strip()
            prefix=header.partition('|')[0].lower()
            sources[prefix if prefix in ('sp','tr') else 'other']+=1
            name=re.search(r'\bOS=(.*?)(?=\s+[A-Z]{2}=|$)',header)
            taxon=re.search(r'\bOX=(\d+)\b',header)
            if name or taxon:species[(name[1].strip() if name else '',taxon[1] if taxon else '')]+=1
    current=file.stat()
    if current.st_size!=size or current.st_mtime_ns!=modified_ns:raise OSError('FASTA changed during reading')
    entries=sum(sources.values())
    if not entries:return None
    names={('sp',):'UniProtKB/Swiss-Prot (reviewed)',('tr',):'UniProtKB/TrEMBL (unreviewed)',('sp','tr'):'UniProtKB (Swiss-Prot / TrEMBL)'}
    source=names.get(tuple(sorted(sources)))
    return {'entries':entries,'source':source,'species':[{'name':name,'taxon':taxon,'entries':count} for (name,taxon),count in species.most_common(3)],
            'speciesCount':len(species),'unannotatedEntries':entries-sum(species.values()),'sha256':checksum.hexdigest()}
def saved_fasta_metadata(location,expected_hash=None):
    if not location:return None
    try:
        file=Path(location)
        if not file.is_absolute() or file.suffix.lower() not in ('.fa','.faa','.fasta'):return None
        info=file.stat()
        data=fasta_metadata(file,info.st_size,info.st_mtime_ns)
    except (OSError,TypeError,ValueError):return None
    if not data:return None
    if expected_hash and data['sha256'].lower()!=str(expected_hash).lower():return {'verification':'changed'}
    return {**data,'verification':'verified' if expected_hash else 'unverified'}
def search_observations(folder):
    """Extract algorithm values explicitly reported by the historical DIA-NN log."""
    file=folder/'search'/'engine.log'
    result={'calibration':[],'scanWindow':[],'neuralNetworks':False,'proteinInference':False}
    if not file.is_file():return None
    try:
        with file.open('rb') as stream:
            for raw in stream:
                line=decode_log(raw)
                calibration=re.search(r'Calibrating with mass accuracies\s+([\d.]+)\s*\(MS1\),\s*([\d.]+)\s*\(MS2\)',line)
                if calibration:
                    value=list(calibration.groups())
                    if value not in result['calibration']:result['calibration'].append(value)
                window=re.search(r'Scan window radius set to\s+(\d+)',line)
                if window and window[1] not in result['scanWindow']:result['scanWindow'].append(window[1])
                if 'Training neural networks' in line:result['neuralNetworks']=True
                if 'inference performed using proteotypic peptides' in line or 'Assembling protein groups' in line:result['proteinInference']=True
    except OSError:return None
    return result
def batch_parameters(folder):
    """Read only the parameter and provenance records saved with this batch."""
    root=Path(folder)
    def optional(relative):
        file=root/relative
        try:return read(file) if file.is_file() else None
        except (OSError,ValueError,TypeError):return None
    config=optional('config.json')
    if not isinstance(config,dict):config=None
    tasks={}
    for task in (config or {}).get('tasks') or []:
        if not isinstance(task,dict):continue
        key=task.get('id')
        if key not in PRESETS:continue
        tasks[key]={name:optional(f'{key}/{path}') for name,path in (
            ('inputs','inputs.json'),('plan','plan.json'),
            ('predictionCommand','prediction/command.json'),('searchCommand','search/command.json'),
            ('sampleMap','sample-map.json'))}
        tasks[key]['searchObservations']=search_observations(root/key)
        if 'contaminants' in task:
            tasks[key]['contaminantDatabase']=saved_fasta_metadata(task['contaminants'])
    versions=optional('versions.json')
    fasta_hash=versions.get('fastaSHA256') if isinstance(versions,dict) else None
    databases={}
    if config:
        databases={'primary':saved_fasta_metadata(config.get('fasta'),fasta_hash),
                   'contaminants':saved_fasta_metadata(config.get('contaminants'))}
    return {'config':config,'versions':versions,'tasks':tasks,'databases':databases}
def digest(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def number(x,lo,hi,name,integer=True):
    try:n=float(x)
    except (TypeError,ValueError):raise ValueError(name+' 未填写或格式错误')
    if not lo<=n<=hi or (integer and not n.is_integer()): raise ValueError(f'{name} 范围为 {lo}–{hi}')
    return int(n) if integer else n
def search_options(data):
    options={key:number(data.get(key,default),0,500,key,key=='window')
             for key,default in [('ms1',0),('ms2',0),('window',6)]}
    for key in ('cam','excision','mbr','oxidation','nAc','contaminants'):
        options[key]=data.get(key,True)
        if type(options[key]) is not bool:raise ValueError(key)
    options['fdr']=number(data.get('fdr',1),0.01,5,'前体 FDR (%)',False)
    low=number(data.get('low',0),0,3000,'前体下限',False)
    high=number(data.get('high',0),0,4000,'前体上限',False)
    if (low or high) and not 0<low<high:raise ValueError('前体范围应同时填写或均为 0')
    return {**options,'low':low,'high':high}
def preset_parameters(preset,data):
    is_ptm=preset['kind']=='ptm'
    return dict(misses=number(data.get('misses',preset['misses'] if preset['misses'] is not None else (3 if is_ptm else 1)),0,4,'漏切次数'),
                varMods=number(data.get('varMods',preset['varMods']),1 if is_ptm else 0,5,'可变修饰数'),
                charge=number(data.get('charge',preset['maxCharge'] or 4),2,6,'最大电荷'),
                maxPepLen=number(data.get('maxPepLen',40),7,math.inf,'最长肽长'))
def path(x):
    x=str(x or '').strip().strip('"')
    if not x or any(ord(c)<32 for c in x) or '"' in x:raise ValueError('缺少路径或路径含无效字符')
    p=Path(x)
    if not p.is_absolute():raise ValueError('请选择绝对路径 '+x)
    return p.resolve()
def archive_runs(p):
    with zipfile.ZipFile(p) as ar:
        entries=set(ar.namelist())
        return sorted(n[:-13] for n in entries if n.lower().endswith('.d/analysis.tdf') and n+'_bin' in entries and not n.startswith('__MACOSX/'))
def inputs(items):
    out=[];seen=set()
    for item in items:
        raw,sep,member=item.partition('::')
        f=path(raw)
        if f.is_file() and f.suffix.lower()=='.zip':
            dirs=archive_runs(f)
            if not dirs:raise ValueError('ZIP 内没有完整 Bruker .d 目录')
            if not sep and len(dirs)==1:member=dirs[0]
            if member not in dirs:raise ValueError('ZIP 含多个样本，请用选择按钮指定 .d 目录')
            key=str(f)+'::'+member
        elif f.is_dir() and f.suffix.lower()=='.d' and not sep:
            if not all((f/k).is_file() and (f/k).stat().st_size for k in ('analysis.tdf','analysis.tdf_bin')):raise ValueError('不完整的 .d 数据 '+str(f))
            key=str(f)
        elif f.is_file() and f.suffix.lower() in ('.raw','.mzml','.dia') and f.stat().st_size and not sep:key=str(f)
        else:raise ValueError('找不到原始数据或格式不支持 '+str(f))
        label=Path(member or str(f)).stem.casefold()
        if label in seen:raise ValueError('同一任务中存在同名样本 '+label)
        seen.add(label);out.append(key)
    if not out:raise ValueError('请添加样本')
    return out
def prepare(data):
    if not str(data.get('engine') or '').strip():raise ValueError('请在运行设置中选择 DIA-NN 命令行程序 diann.exe')
    if not str(data.get('fasta') or '').strip():raise ValueError('请选择与样品物种一致的 FASTA')
    engine=path(data['engine']);fa=path(data['fasta']);dest=path(data['destination'])
    if not engine.is_file() or engine.name.lower()!='diann.exe':raise ValueError('请选择命令行 diann.exe，不能选 DIA-NN.exe 图形界面')
    if not fa.is_file() or fa.suffix.lower() not in ('.fa','.faa','.fasta'):raise ValueError('请选择未压缩的 FASTA')
    with fa.open('rb') as f:
        if not f.read(4096).lstrip(b'\xef\xbb\xbf \t\r\n').startswith(b'>'):raise ValueError('FASTA 格式不正确')
    if any(x.suffix.lower()=='.d' for x in (dest,*dest.parents)):raise ValueError('请将结果保存在原始 .d 目录之外')
    if re.search(r'[\u3400-\u9fff\uf900-\ufaff\U00020000-\U000323AF]',str(dest)):
        raise ValueError(f'结果目录路径含中文，请改用英文目录。批次名可用中文。当前目录为 {dest}')
    if not str(dest).isascii() or len(str(dest))>120:raise ValueError('DIA-NN 的 Parquet 写入器需要较短的英文结果路径。请用 D:\\DIA-NN-PASS\\runs 等目录，批次名称可用中文。')
    cpu=os.cpu_count() or 1
    threads=number(data.get('threads',8),1,cpu,'线程数')
    jobs=number(data.get('jobs',1),1,4,'并行数')
    if threads*jobs>cpu:raise ValueError('并发数 × 线程数超过本机逻辑处理器数')
    name=data.get('name','DIA').strip()
    if not re.fullmatch(r'[\w\- ]{1,55}',name):raise ValueError('批次名称限 1–55 个汉字、字母、数字、空格、下划线或短横线')
    defaults={**data,**data.get('options',{})}
    if isinstance(defaults.get('contaminants'),str):defaults['contaminants']=bool(defaults['contaminants'])
    contaminant_file=None
    tasks=[];ids=set()
    for t in data['tasks']:
        code=t['id']
        if code not in PRESETS or code in ids:raise ValueError('分析类型无效或重复')
        ids.add(code);p=PRESETS[code];is_ptm=p['kind']=='ptm'
        try:
            params=preset_parameters(p,t)
            options=search_options({**defaults,**t.get('options',{})})
            if options['contaminants'] and contaminant_file is None:
                contaminant_file=next(engine.parent.glob('camprotR*cRAP*.fasta'),None)
                if contaminant_file is None:raise ValueError('当前引擎目录未找到 cRAP 污染物库')
        except ValueError as exc:raise ValueError(f"{p['name']}：{exc}") from exc
        files=inputs(t['raw'])
        tasks.append(dict(id=code,name=p['name'],raw=files,**params,options=options,
            contaminants=str(contaminant_file) if options['contaminants'] else '',
            scoring='Proteoforms' if is_ptm else 'Generic',mbr=options['mbr'] and len(files)>1))
    if not tasks:raise ValueError('请至少启用一个任务')
    groups={str(k):str(v).strip() for k,v in data.get('groups',{}).items() if str(v).strip()}
    return dict(version=VERSION,name=name,engine=str(engine),fasta=str(fa),destination=str(dest),threads=threads,jobs=jobs,tasks=tasks,groups=groups,template=data.get('template'))
def dimensions(raw,opts):
    if opts['low']:return [opts['low'],opts['high']]
    limits=[]
    for f in raw:
        if f.suffix.lower()!='.d':raise ValueError('非 Bruker 数据请手动填写前体 m/z 范围')
        with sqlite3.connect((f/'analysis.tdf').as_uri()+'?mode=ro&immutable=1',uri=True) as conn:
            a,b=conn.execute('select min(IsolationMz-IsolationWidth/2),max(IsolationMz+IsolationWidth/2) from DiaFrameMsMsWindows').fetchone()
            if not a or not b or b<=a:raise ValueError('没有 DIA 隔离窗，请核实采集方法')
            limits.append((math.floor(a),math.ceil(b)))
    return [min(a for a,b in limits),max(b for a,b in limits)]
def commands(config,t,raw,folder):
    o=t['options'] if 'options' in t else config['options'];p=PRESETS[t['id']];ptm=p['kind']=='ptm'
    a,b=dimensions(raw,o)
    base=[config['engine'],'--threads',str(config['threads']),'--fasta',config['fasta']]
    contaminants=t.get('contaminants',config.get('contaminants'))
    if contaminants:base+=['--fasta',contaminants,'--cont-quant-exclude','cRAP']
    if o['cam']:base+=['--fixed-mod','UniMod:4,57.021464,C']
    if ptm:base+=['--var-mod',f"UniMod:{p['unimod']},{p['mass']},{p['sites']}"]
    if t['varMods']:
        if o['oxidation']:base+=['--var-mod','UniMod:35,15.994915,M']
        if o['nAc']:base+=['--var-mod','UniMod:1,42.010565,*n']
    pred=folder/'prediction';search=folder/'search';lib=pred/'library.predicted.speclib'
    gen=base+['--fasta-search','--predictor','--gen-spec-lib','--cut','K*,R*,!*P','--missed-cleavages',str(t['misses']),
      '--var-mods',str(t['varMods']),'--min-pep-len','7','--max-pep-len',str(t.get('maxPepLen',40)),'--min-pr-charge','2','--max-pr-charge',str(t['charge']),
      '--min-pr-mz',str(a),'--max-pr-mz',str(b),'--out-lib',str(pred/'library.parquet'),'--out',str(pred/'predict.parquet'),'--temp',str(pred/'temp')]
    if o['excision']:gen+=['--met-excision']
    run=base+['--lib',str(lib),'--out',str(search/'report.parquet'),'--temp',str(search/'temp'),'--matrices','--qvalue',str(o['fdr']/100)]
    if ptm:run+=['--proteoforms']
    elif t['varMods']:run+=['--no-peptidoforms']
    if t['mbr']:run+=['--reanalyse','--gen-spec-lib','--out-lib',str(search/'empirical.parquet')]
    for k,flag in [('ms1','--mass-acc-ms1'),('ms2','--mass-acc'),('window','--window')]:
        if o[k]:run+=[flag,str(o[k])]
    for f in raw:run+=['--f',str(f)]
    return gen,run,lib
def inspect_report(folder,n,ptm,percent=1):
    import pyarrow.parquet as pq
    path=folder/'report.parquet'
    if not path.is_file():raise RuntimeError('缺少主报告，请检查 DIA-NN 日志')
    pf=pq.ParquetFile(path)
    cols=pf.schema_arrow.names
    if 'Q.Value' not in cols or 'Run' not in cols:raise RuntimeError('主报告缺少 Run 或 Q.Value')
    runs=set();passed=0;target=0;match=set();p90=p99=0
    qmax=percent/100
    keys=[k for k in ('Run','Q.Value','Global.Q.Value','Modified.Sequence','Precursor.Id','Channel') if k in cols]
    pat=None
    if ptm:
        if not {'Modified.Sequence','Precursor.Id'}<=set(cols):raise RuntimeError('缺少修饰序列或前体 ID')
        p=PRESETS[ptm]
        pat=re.compile('['+p['sites']+r']\(UniMod:'+str(p['unimod'])+r'\)',re.I)
    for block in pf.iter_batches(batch_size=32768,columns=keys):
        d=block.to_pydict()
        for i,(run,q,g,seq) in enumerate(zip(d['Run'],d['Q.Value'],d.get('Global.Q.Value',d['Q.Value']),d.get('Modified.Sequence',['']*block.num_rows))):
            if run:runs.add(run)
            if q is not None and g is not None and q<=qmax and g<=qmax:
                passed+=1
                if pat and pat.search(seq or ''):
                    target+=1
                    match.add((run,d['Precursor.Id'][i],d['Channel'][i] if 'Channel' in d else ''))
    site=folder/'report.site_report.parquet'
    site_rows=pq.ParquetFile(site).metadata.num_rows if site.is_file() else None
    warnings=[]
    if ptm and site_rows:
        table=pq.ParquetFile(site)
        for block in table.iter_batches(batch_size=32768,columns=['Run','Precursor.Id','Channel','Residue','Modification','Occupied','Probability']):
            for row in block.to_pylist():
                if (row['Run'],row['Precursor.Id'],row.get('Channel','')) not in match:continue
                if row['Modification']!='UniMod:'+str(p['unimod']) or row['Residue'] not in set(p['sites']) or row['Occupied']!=1:continue
                prob=row['Probability'] or 0
                p90+=int(prob>=.90-1e-7);p99+=int(prob>=.99-1e-7)
        if not p90:warnings.append('无定位概率 ≥0.90 的目标位点行')
    if not passed:warnings.append(f'未检出通过 {percent:g}% 筛选的前体')
    if len(runs)!=n:warnings.append(f'报告检出 {len(runs)}/{n} 个运行，请检查日志')
    if ptm and not target:warnings.append('未检出通过筛选的目标修饰前体')
    if ptm and not site_rows:warnings.append('未生成有效位点报告')
    return dict(rows=pf.metadata.num_rows,runs=sorted(runs),fdr=percent,passed=passed,target=target if pat else None,site_rows=site_rows,p90=p90 if ptm else None,p99=p99 if ptm else None,warnings=warnings)

def library_fingerprint(command,engine_hash,recorded_fasta=None):
    args=command[1:]
    args=list(args)
    fasta_count=0
    for i,flag in enumerate(args[:-1]):
        if flag=='--fasta':
            fasta_count+=1
            if recorded_fasta is not None and fasta_count!=1:
                raise ValueError('旧批次缺少污染物库校验记录')
            args[i+1]=recorded_fasta if recorded_fasta is not None else digest(Path(args[i+1]))
        if flag in ('--out','--out-lib','--temp','--threads'):args[i+1]=''
    if not fasta_count or not engine_hash:raise ValueError('缺少引擎或 FASTA 校验记录')
    return [engine_hash,*args]


class LibraryHistory:
    def __init__(self,home):
        self.home=Path(home)
        self.lock=threading.RLock()

    def _record(self,folder,task):
        identifier=hashlib.sha256(os.path.normcase(str(folder.resolve())).encode()+b'\0'+task.encode()).hexdigest()
        return self.home/'records'/(identifier+'.json')

    def entries(self):
        with self.lock:
            records=[]
            for file in (self.home/'records').glob('*.json'):
                try:records.append(read(file))
                except (OSError,ValueError):continue
            return sorted(records,key=lambda r:r['created'],reverse=True)

    def _blob(self,sha):
        if not re.fullmatch(r'[a-f0-9]{64}',sha):raise ValueError('谱库校验值无效')
        return self.home/'spectral-libraries'/(sha+'.speclib')

    def register(self,folder,task,name,source,checkpoint,reason=''):
        record=self._record(folder,task)
        with self.lock:
            if record.exists():return
            item=dict(name=name,task=task,source=str(source),folder=str(folder),
                      created=source.stat().st_mtime,count=checkpoint['count'],reason=reason)
            if not reason:
                expected=checkpoint['sha256']
                target=self._blob(expected)
                target.parent.mkdir(parents=True,exist_ok=True)
                if not target.is_file() or digest(target)!=expected:
                    tmp=target.with_suffix('.'+uuid.uuid4().hex+'.tmp')
                    try:
                        shutil.copyfile(source,tmp)
                        if digest(tmp)!=expected:raise ValueError('谱库 SHA-256 与建库记录不一致')
                        tmp.replace(target)
                    finally:tmp.unlink(missing_ok=True)
                item.update(key=checkpoint['key'],sha256=expected)
            record.parent.mkdir(parents=True,exist_ok=True)
            save(record,item)

    def scan(self,root):
        root=Path(root)
        if not root.is_dir():return 0
        batches=[root] if (root/'status.json').is_file() else root.iterdir()
        added=0
        for folder in batches:
            status=folder/'status.json'
            if not status.is_file():continue
            try:state=read(status)
            except (OSError,ValueError):continue
            for key in state.get('tasks',{}).keys() & PRESETS.keys():
                prediction=folder/key/'prediction'
                lib=prediction/'library.predicted.speclib'
                marker=prediction/'checkpoint.json'
                if state['tasks'][key].get('libraryReused') or self._record(folder,key).exists() or not lib.is_file():continue
                try:
                    reason=''
                    if marker.is_file():
                        info=read(marker)
                    else:
                        log=decode_log((prediction/'engine.log').read_bytes())
                        match=re.search(r'([\d,]+) precursors generated',log)
                        if not match or not re.search(r'(?m)^Finished\s*$',log):continue
                        count=int(match[1].replace(',',''))
                        info=dict(count=count,sha256=digest(lib))
                        try:
                            versions=read(folder/'versions.json')
                            argv=read(prediction/'command.json')
                            if not re.fullmatch(r'[a-f0-9]{64}',versions['fastaSHA256']):raise ValueError()
                            info['key']=library_fingerprint(argv,versions['engineSHA256'],versions['fastaSHA256'])
                        except (OSError,ValueError,KeyError) as error:
                            reason=str(error) if isinstance(error,ValueError) and str(error) else '旧批次缺少可核验的建库记录'
                    if info['count']>0 and lib.stat().st_size>=64:
                        self.register(folder,key,state.get('name') or folder.name,lib,info,reason)
                        added+=1
                except (OSError,ValueError,KeyError,TypeError):
                    continue
        return added

    def match(self,task,fingerprint,target):
        for item in self.entries():
            if item['task']!=task or item.get('key')!=fingerprint:continue
            try:
                source=self._blob(item['sha256'])
                target.parent.mkdir(parents=True,exist_ok=True)
                shutil.copyfile(source,target)
                if digest(target)==item['sha256']:return item
            except (OSError,ValueError,KeyError):
                pass
            target.unlink(missing_ok=True)
        return None


class Batch:
    def __init__(self,config,resume=None,library_history=None):
        self.cfg=prepare(config)
        self.libraries=library_history or LibraryHistory(ROOT/'config'/'library-history')
        self.resume=Path(resume) if resume else None
        self.stop=threading.Event();self.lock=threading.RLock()
        self.io_lock=threading.Lock();self.cache={}
        slug=re.sub(r'[^A-Za-z0-9_-]+','_',self.cfg['name']).strip('_') or 'DIA'
        self.folder=path(self.cfg['destination'])/(time.strftime('%Y%m%d-%H%M%S')+'_'+slug+'_'+uuid.uuid4().hex[:8])
        self.folder.mkdir(parents=True,exist_ok=False)
        self.state=dict(name=self.cfg['name'],folder=str(self.folder),status='running',tasks={t['id']:dict(name=t['name'],stage='queued',scoring=t['scoring'],mbr=t['mbr']) for t in self.cfg['tasks']})
        save(self.folder/'config.json',self.cfg);self.set()
    def save_quant_checkpoint(self,folder,signature,copied):
        log=folder/'engine.log'
        if not log.is_file():return
        temp=folder/'temp'
        quant={name:hash_value for name,hash_value in copied.items()
               if (temp/name).is_file() and digest(temp/name)==hash_value}
        for line in decode_log(log.read_bytes()).splitlines():
            if 'Second pass:' in line:break
            prefix='Quantification information saved to '
            if prefix not in line:continue
            source=Path(line.split(prefix,1)[1].strip()).resolve()
            if source.parent==temp.resolve() and source.suffix=='.quant' and source.is_file() and source.stat().st_size:
                quant[source.name]=digest(source)
        save(folder/'quant-checkpoint.json',dict(signature=signature,files=quant))
    def copy_quant(self,key,folder,signature):
        if not self.resume:return {}
        source=self.resume/key/'search'
        try:
            saved=read(source/'quant-checkpoint.json')
            if saved['signature']!=signature:return {}
        except (OSError,ValueError,KeyError):return {}
        copied={}
        for name,hash_value in saved['files'].items():
            if Path(name).name!=name or not name.endswith('.quant'):continue
            existing=source/'temp'/name
            try:
                if digest(existing)!=hash_value:continue
                temp=folder/'temp';temp.mkdir(parents=True,exist_ok=True)
                shutil.copyfile(existing,temp/name);copied[name]=hash_value
            except FileNotFoundError:continue
        return copied
    def snapshot(self):
        with self.lock:return json.loads(json.dumps(self.state))
    def set(self,key='',**patch):
        with self.lock:
            item=self.state['tasks'][key] if key else self.state
            if key and 'stage' in patch and patch['stage']!=item['stage']:
                now=time.time()
                if 'stageStarted' in item:
                    timings=item.setdefault('stageSeconds',{})
                    timings[item['stage']]=round(now-item['stageStarted'],1)
                patch['stageStarted']=now
            item.update(patch)
            save(self.folder/'status.json',self.state)
    def check(self):
        if self.stop.is_set():raise InterruptedError('用户已取消')
    def extract(self,entry,key):
        if '::' not in entry:return Path(entry)
        with self.io_lock:
            self.check()
            if entry in self.cache:return self.cache[entry]
            src,member=entry.split('::',1)
            short=PurePosixPath(member).name
            if not re.fullmatch(r'[^<>:"/\\|?*\x00-\x1f]+\.d',short,re.I):raise ValueError('压缩包内的样本名无法安全解压')
            folder=self.folder/'input'/hashlib.sha256(entry.encode()).hexdigest()[:12]/short
            folder.mkdir(parents=True,exist_ok=False)
            with zipfile.ZipFile(src) as z:
                names=[member+'/'+k for k in ['analysis.tdf','analysis.tdf_bin']]
                if any(z.namelist().count(x)!=1 for x in names):raise ValueError('压缩包中的 TDF 文件重复或缺失')
                total=sum(z.getinfo(x).file_size for x in names);copied=0
                if total+2*1024**3>shutil.disk_usage(folder).free:raise ValueError('解压所需磁盘空间不足')
                for x in names:
                    with z.open(x) as r,(folder/PurePosixPath(x).name).open('xb') as w:
                        while chunk:=r.read(4*1024**2):
                            self.check();w.write(chunk);copied+=len(chunk)
                            if copied%(64*1024**2)<len(chunk):self.set(key,detail=f'正在解压 {short}  {copied*100/total:.0f}%')
            self.cache[entry]=folder
            return folder
    def execute(self,key,cmd,stage,folder):
        self.check();self.set(key,stage=stage,detail='正在启动 DIA-NN')
        folder.mkdir(parents=True,exist_ok=True);(folder/'temp').mkdir(exist_ok=True)
        save(folder/'command.json',cmd)
        if len(subprocess.list2cmdline(cmd))>28000:
            # Only repeated input paths go in a cfg. Options remain explicit.
            cut=cmd.index('--f')
            cfg=folder/'samples.cfg'
            cfg.write_text('\n'.join('--f "'+p+'"' for p in cmd[cut+1::2])+'\n',encoding='utf-8')
            cmd=cmd[:cut]+['--cfg',str(cfg)]
        logfile=folder/'engine.log'
        with logfile.open('wb') as output:
            proc=subprocess.Popen(cmd,cwd=folder,stdout=output,stderr=subprocess.STDOUT,creationflags=HIDE,stdin=subprocess.DEVNULL)
            try:
                self.set(key,pid=proc.pid)
                last=''
                second_pass=False
                while proc.poll() is None:
                    if self.stop.wait(.6):raise InterruptedError('用户已取消')
                    with logfile.open('rb') as r:
                        r.seek(max(0,logfile.stat().st_size-4096))
                        lines=decode_log(r.read()).splitlines()
                    line=next((s.strip() for s in reversed(lines) if s.strip()),'')
                    if line and line!=last:
                        last=line
                        progress={}
                        if stage=='search':
                            second_pass=second_pass or any('Second pass:' in entry for entry in lines)
                            match=next((m for entry in reversed(lines) if (m:=re.search(r'File #(\d+)/(\d+)',entry))),None)
                            if match:progress=dict(currentSample=int(match[1]),sampleCount=int(match[2]))
                            progress['searchPass']=2 if second_pass else 1
                        self.set(key,detail=line[:320],**progress)
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:proc.wait(timeout=8)
                    except subprocess.TimeoutExpired:proc.kill();proc.wait()
                self.set(key,pid=None,**{stage+'Exit':proc.returncode})
        self.check()
        log=decode_log(logfile.read_bytes())
        faulty=[s for s in log.splitlines() if re.search(r'(?i)unrecogni[sz]ed option|(?:^|\]\s*)ERROR[: ]|fatal error|unrecognised command|unknown option|cannot open file',s)]
        if proc.returncode or faulty or not re.search(r'(?m)^Finished\s*$',log):
            raise RuntimeError('DIA-NN 退出码 '+str(proc.returncode)+'。'+(faulty[0] if faulty else '未正常结束，请查看 '+str(logfile)))
        return log
    def compatible_raw(self,raw,d,key,staging):
        # The Bruker reader can reject non-ASCII paths even when DIA-NN returns 0.
        result=[];mapping={}
        for i,src in enumerate(raw):
            if str(src).isascii() and len(str(src))<230:
                result.append(src);continue
            alias=src.name if src.name.isascii() and len(src.name)<140 else 'sample_'+hashlib.sha256(str(src).encode()).hexdigest()[:12]+src.suffix
            dest=staging/str(i)/alias
            dest.parent.mkdir(parents=True)
            if src.is_dir():dest.mkdir()
            items=[(src/n,dest/n) for n in ('analysis.tdf','analysis.tdf_bin')] if src.is_dir() else [(src,dest)]
            for original,copy in items:
                self.check()
                if original.is_relative_to(self.folder/'input'):
                    try:os.link(original,copy);continue
                    except OSError:pass
                if original.stat().st_size+2*1024**3>shutil.disk_usage(staging).free:raise ValueError('本地兼容路径缓存空间不足')
                self.set(key,detail='正在准备英文兼容路径 '+src.name)
                with original.open('rb') as r,copy.open('xb') as w:
                    while block:=r.read(4*1024**2):
                        self.check();w.write(block)
            result.append(dest);mapping[dest.stem]=str(src)
        if len({p.stem.casefold() for p in result})!=len(result):raise ValueError('样本兼容名称重复')
        if mapping:save(d/'sample-map.json',mapping)
        return result
    def worker(self,t):
        key=t['id'];d=self.folder/key;d.mkdir()
        staging=None
        try:
            self.check();self.set(key,stage='input',detail='核对样本和采集窗口')
            raw=[self.extract(f,key) for f in t['raw']]
            audit=[dict(path=str(p),bytes=(p/'analysis.tdf_bin' if p.is_dir() else p).stat().st_size,mtime=(p/'analysis.tdf_bin' if p.is_dir() else p).stat().st_mtime_ns) for p in raw]
            save(d/'inputs.json',audit)
            if any(not str(f).isascii() or len(str(f))>=230 for f in raw):
                cache=ROOT/'cache';cache.mkdir(exist_ok=True)
                staging=tempfile.TemporaryDirectory(dir=cache,prefix='raw-')
                raw=self.compatible_raw(raw,d,key,Path(staging.name))
            pred,search,lib=commands(self.cfg,t,raw,d)
            fingerprint=library_fingerprint(pred,self.engine_hash)
            cached=self.libraries.match(key,fingerprint,lib)
            if cached:
                count=cached['count']
            else:
                text=self.execute(key,pred,'prediction',d/'prediction')
                n=re.search(r'([\d,]+) precursors generated',text)
                count=int(n[1].replace(',','')) if n else 0
            if not count or not lib.is_file() or lib.stat().st_size<64:raise RuntimeError('预测库生成失败或前体数为 0')
            with lib.open('rb') as f:
                if len(f.read(64))!=64:raise RuntimeError('预测库无法读取')
            library_hash=digest(lib)
            checkpoint=dict(key=fingerprint,count=count,sha256=library_hash)
            save(lib.parent/'checkpoint.json',checkpoint)
            if not cached:
                try:self.libraries.register(self.folder,key,self.cfg['name'],lib,checkpoint)
                except (OSError,ValueError) as error:self.set(key,libraryIndexWarning=str(error))
            self.set(key,precursors=count,library=str(lib),libraryReused=bool(cached),
                     libraryOrigin=cached['source'] if cached else str(lib))
            opts=t['options']
            quant_safe=all(opts[k] for k in ('ms1','ms2','window')) and list(map(str,raw))==t['raw']
            signature=None;copies={}
            if quant_safe:
                source_files=[p/k for p in raw if p.is_dir() for k in ('analysis.tdf','analysis.tdf_bin')]
                source_files.extend(p for p in raw if p.is_file())
                signature=dict(library=library_hash,prediction=fingerprint,task=t,inputs=[digest(p) for p in source_files])
                copies=self.copy_quant(key,d/'search',signature)
                if copies:
                    search.insert(search.index('--f'),'--use-quant')
                    self.set(key,quantReused=len(copies))
            save(d/'plan.json',{'prediction':pred,'search':search})
            try:
                search_log=self.execute(key,search,'search',d/'search')
            finally:
                if signature:self.save_quant_checkpoint(d/'search',signature,copies)
            self.check()
            self.set(key,stage='checking',detail='校验主报告和位点报告')
            summary=inspect_report(d/'search',len(raw),key if t['scoring']=='Proteoforms' else None,t['options']['fdr'])
            qc={}
            for phase,filename in [('first','report-first-pass.stats.tsv'),('final','report.stats.tsv')]:
                stats=d/'search'/filename
                if stats.is_file():
                    with stats.open(encoding='utf-8-sig',newline='') as stream:
                        qc[phase]=[{k:row.get(k,'') for k in ('File.Name','Precursors.Identified','Proteins.Identified')}
                                   for row in csv.DictReader(stream,delimiter='\t')]
            summary['sampleQC']=qc
            summary['engineWarnings']=list(dict.fromkeys(line for line in search_log.split('The following warnings or errors')[0].splitlines() if line.startswith('WARNING:')))
            save(d/'summary.json',summary)
            self.set(key,stage='review' if summary['warnings'] else 'done',detail='；'.join(summary['warnings']) or '已验证报告',**summary)
        except InterruptedError:self.set(key,stage='cancelled',detail='已取消')
        except Exception as exc:
            import traceback
            (d/'error.txt').write_text(traceback.format_exc(),encoding='utf-8')
            self.set(key,stage='failed',detail=str(exc))
        finally:
            if staging and Path(staging.name).resolve().parent==(ROOT/'cache').resolve():staging.cleanup()
    def run(self):
        try:
            self.libraries.scan(self.folder.parent)
            self.engine_hash=digest(path(self.cfg['engine']))
            save(self.folder/'versions.json',{'program':VERSION,'engineSHA256':self.engine_hash,'fastaSHA256':digest(path(self.cfg['fasta'])),'attribution':'Processed using DIA-NN'})
            if not self.cfg['fasta'].isascii():
                local=self.folder/'reference.fasta'
                shutil.copyfile(self.cfg['fasta'],local)
                self.cfg['fasta']=str(local)
            with cf.ThreadPoolExecutor(self.cfg['jobs']) as pool:
                list(pool.map(self.worker,self.cfg['tasks']))
            stages=[v['stage'] for v in self.snapshot()['tasks'].values()]
            self.set(status=next((s for s in ('failed','cancelled','review') if s in stages),'done'))
        except Exception as exc:self.set(status='failed',error=str(exc))
        return self.snapshot()


def export_results(folder):
    folder=Path(folder)
    config=read(folder/'config.json')
    state=read(folder/'status.json')
    target=folder/'delivery'
    target.mkdir(exist_ok=True)
    for name in ('config.json','status.json','versions.json','performance.json'):
        if (folder/name).is_file():shutil.copy2(folder/name,target/name)
    with (target/'samples.tsv').open('w',encoding='utf-8-sig',newline='') as stream:
        writer=csv.writer(stream,delimiter='\t')
        writer.writerow(['Task','Sample','Group','Raw path'])
        for task in config['tasks']:
            for raw in task['raw']:
                sample=Path(raw.split('::')[-1]).stem
                writer.writerow([task['id'],sample,config.get('groups',{}).get(sample,''),raw])
    for key in state['tasks'].keys() & PRESETS.keys():
        task=target/key;task.mkdir(exist_ok=True)
        for source in [*(folder/key/'search').glob('report*'), folder/key/'summary.json',folder/key/'plan.json',
                       folder/key/'sample-map.json',folder/key/'inputs.json']:
            if source.is_file():shutil.copy2(source,task/source.name)
    protein=target/'global'/'report.pg_matrix.tsv'
    if protein.is_file():
        with protein.open(encoding='utf-8-sig',newline='') as stream:
            columns=next(csv.reader(stream,delimiter='\t'),[])
        group_map=config.get('groups',{})
        samples=[]
        aliases=folder/'global'/'sample-map.json'
        # Preserve the original column header for the custom-matrix picker.
        names={alias:Path(original).stem for alias,original in read(aliases).items()} if aliases.is_file() else {}
        for column in columns:
            short=Path(column).stem
            sample=names.get(short,short)
            if sample in group_map:
                samples.append(dict(column=column,sample=sample,group=group_map[sample],order=len(samples)+1))
        if samples and 'Protein.Group' in columns:
            save(target/'proms-matrix-rules.json',dict(id_column='Protein.Group',
                 label_column='Genes' if 'Genes' in columns else '',samples=samples))
    return target
if __name__=='__main__':
    batch=Batch(read(Path(sys.argv[1])))
    print(batch.folder,flush=True);res=batch.run();print(json.dumps(res,ensure_ascii=False))
    sys.exit(0 if res['status']=='done' else 2 if res['status']=='review' else 1)
