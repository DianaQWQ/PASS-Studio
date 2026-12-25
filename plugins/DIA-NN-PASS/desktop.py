import os,sys,threading,time,json,traceback,uuid,zipfile
from pathlib import Path
from engine import HERE,ROOT,Batch,VERSION,DEFAULT_ENGINE,DEFAULT_FASTA,PRESETS,archive_runs,save,read
import webview
from webview.dom import DOMEventHandler
from engine import prepare,dimensions,decode_log,batch_parameters,preset_parameters,search_options,export_results,digest,LibraryHistory
from performance import PerformanceMonitor
from recycle_bin import recycle
HOME=ROOT/('test-config' if '--test-port' in sys.argv else 'config')
HOME.mkdir(exist_ok=True)
PREF=HOME/'settings.json'
TERMINAL_STATES={'done','review','failed','cancelled'}
def history(folder):
    try:
        records=[]
        for p in sorted((p for p in folder.iterdir() if p.is_dir() and (p/'status.json').is_file()),reverse=True)[:50]:
            try:
                data=read(p/'status.json')
                if Path(data['folder']).resolve()==p.resolve() and isinstance(data['tasks'],dict):records.append(data)
            except (OSError,ValueError,TypeError,KeyError):continue
        return records
    except OSError:return []

class Api:
    def __init__(self):
        self._lock=threading.Lock()
        self._active=False
        self._state=None
        self._job=None
        self._folder=ROOT/'runs'
        self._valid=set()
        self._cancel=threading.Event()
        self._monitor=None
        self._monitor_lock=threading.Lock()
        self._sample=None
        self._sample_time=0
        self._peak={}
        self._queue_file=HOME/'queue.json'
        self._queue=read(self._queue_file) if self._queue_file.exists() else []
        self._enabled=False
        self._closing=False
        studio_home=os.environ.get('PASS_STUDIO_HOME') if '--test-port' not in sys.argv else None
        self._libraries=LibraryHistory(Path(studio_home)/'dia-nn-library-history' if studio_home else HOME/'library-history')
        for item in self._queue:
            if item['state']=='running':item['state']='interrupted'
    def templates(self):
        file=HOME/'project-templates.json'
        return read(file) if file.exists() else {}
    def library_records(self,root=None):
        if root:
            location=Path(root)
            if not location.is_absolute() or not location.is_dir():raise ValueError('请选择一个已存在的结果目录')
            self._libraries.scan(location)
        return self._libraries.entries()
    def save_template(self,name,payload):
        name=name.strip()
        if not name:raise ValueError('请输入方案名称')
        config=prepare(payload)
        with self._lock:
            templates=self.templates()
            revision=templates.get(name,{}).get('revision',0)+1
            config['template']={'name':name,'revision':revision,'fastaSHA256':digest(Path(config['fasta'])),
                                'engineSHA256':digest(Path(config['engine']))}
            for task in config['tasks']:task['raw']=[]
            config['groups']={}
            templates[name]=dict(revision=revision,config=config)
            save(HOME/'project-templates.json',templates)
            return templates
    def initial(self):
        prefs=read(PREF) if PREF.exists() else {}
        cfg=dict(engine=str(DEFAULT_ENGINE) if DEFAULT_ENGINE.is_file() else '',fasta=str(DEFAULT_FASTA) if DEFAULT_FASTA.is_file() else '',destination=str(ROOT/'runs'),threads=min(8,os.cpu_count() or 1),jobs=1)
        cfg.update(prefs)
        self._folder=Path(cfg['destination'])
        style=HOME/'diann-appearance.json'
        return dict(version=VERSION,presets=list(PRESETS.values()),cfg=cfg,cores=os.cpu_count(),history=self.history(),studio=self.get_studio_appearance(),appearance=read(style) if style.exists() else {})
    def get_studio_appearance(self):
        if not os.environ.get('PASS_APPEARANCE_FILE'):return dict(managed=False,appearance={})
        file=Path(os.environ['PASS_APPEARANCE_FILE'])
        try:return dict(managed=True,appearance=read(file))
        except (OSError,ValueError):return dict(managed=False,appearance={})
    def save_appearance(self,appearance):
        with self._lock:save(HOME/'diann-appearance.json',appearance)
    def save_presets(self,settings):
        presets={key:{'params':preset_parameters(PRESETS[key],value['params']),
                      'options':search_options(value['options']) if value['options'] else {}}
                 for key,value in settings.items() if key in PRESETS}
        with self._lock:
            prefs=read(PREF) if PREF.exists() else {}
            save(PREF,{**prefs,'presetSettings':presets})
        return True
    def check_engine(self,exe):
        file=Path(exe.strip().strip('"'))
        return file.name.lower()=='diann.exe' and file.is_file()
    def precheck(self,payload):
        try:
            cfg=prepare(payload)
            for t in cfg['tasks']:
                raw=[Path(k) for k in t['raw'] if '::' not in k]
                if raw:dimensions(raw,t['options'])
            warnings=[]
            if cfg['template']:
                for key,token in (('fasta','fastaSHA256'),('engine','engineSHA256')):
                    if digest(Path(cfg[key]))!=cfg['template'][token]:warnings.append(key.upper()+' 与已保存方案不同')
                saved=self.templates().get(cfg['template']['name'],{}).get('config',{})
                previous={t['id']:{k:v for k,v in t.items() if k not in ('raw','mbr')} for t in saved.get('tasks',[])}
                for task in cfg['tasks']:
                    changed=[k for k in ('options','misses','varMods','charge','maxPepLen') if previous.get(task['id'],{}).get(k)!=task.get(k)]
                    if changed:warnings.append(task['name']+' · '+', '.join(changed))
            if cfg['groups']:
                missing={Path(f.split('::')[-1]).stem for t in cfg['tasks'] for f in t['raw']}-cfg['groups'].keys()
                if missing:raise ValueError('以下样本尚未填写组别：'+'、'.join(sorted(missing)))
            return dict(ok=True,warnings=warnings,compressed=any('::' in f for t in cfg['tasks'] for f in t['raw']))
        except Exception as exc:return dict(error=str(exc))
    def logs(self,folder):
        if folder not in self._valid:return ''
        out=[]
        for key,p in PRESETS.items():
            for stage in ('prediction','search'):
                log=Path(folder)/key/stage/'engine.log'
                if not log.is_file():continue
                with log.open('rb') as stream:
                    stream.seek(max(0,log.stat().st_size-20000))
                    lines=decode_log(stream.read()).splitlines()[-100:]
                out.append('──── '+p['name']+' / '+stage+' ────')
                out.extend(lines)
        return '\n'.join(out)
    def history(self,destination=None):
        with self._lock:
            if destination and Path(destination).is_absolute():self._folder=Path(destination)
            records=history(self._folder)
            self._valid.update(r['folder'] for r in records)
            return records
    def delete_result(self,folder):
        with self._lock:
            if folder not in self._valid:
                raise ValueError('请重新选择批次')
            requested=Path(folder)
            target=requested.resolve(strict=True)
            if (not target.is_dir() or target.parent!=self._folder.resolve()
                    or requested.is_symlink() or requested.is_junction()):
                raise ValueError('无法确认所选批次的结果目录')
            if self._active and self._job and self._job.folder==target:
                raise ValueError('正在运行的批次不能删除')
            record=read(target/'status.json')
            if Path(record['folder']).resolve()!=target or record['status'] not in TERMINAL_STATES:
                raise ValueError('请选择当前目录中已结束的批次')
            config=read(target/'config.json')
            if Path(config['destination']).resolve()!=target.parent:
                raise ValueError('结果目录与批次配置不一致')
            inputs=[config[key] for key in ('engine','fasta','contaminants') if config.get(key)]
            for task in config['tasks']:
                inputs.extend(task['raw'])
                if task.get('contaminants'):
                    inputs.append(task['contaminants'])
            if any(Path(entry.split('::',1)[0]).resolve().is_relative_to(target) for entry in inputs):
                raise ValueError('结果目录包含原始输入，无法移入回收站')
            recycle(target)
            self._valid.discard(folder)
            if (self._state or {}).get('folder')==folder:self._state=None
            return True
    def performance(self):
        with self._monitor_lock:
            now=time.monotonic()
            if self._sample is not None and now-self._sample_time<0.5:return self._sample
            if self._monitor is None:self._monitor=PerformanceMonitor()
            job=self._job if self._active else None
            tasks=[task for task in job.snapshot()['tasks'].values() if task.get('pid')] if job else []
            sample=self._monitor.sample(tasks,job.cfg['threads'] if job else None)
            if job:
                for proc in sample['processes']:
                    key=proc['name']+' / '+proc['stage']
                    peak=self._peak.setdefault(key,dict(memory=0,cpuEquivalent=0))
                    for metric in peak:peak[metric]=max(peak[metric],proc[metric] or 0)
            self._sample,self._sample_time=sample,now
            return sample
    def pick(self,kind):
        folder=kind in ('destination','folder','run')
        items=self._window.create_file_dialog(webview.FileDialog.FOLDER if folder else webview.FileDialog.OPEN,
             allow_multiple=kind=='files') or []
        if isinstance(items,str):items=[items]
        if not items:return []
        if kind=='folder':
            return self.discover(items)
        if kind=='files':return self.discover(items)
        return list(items)
    def discover(self,items):
        samples=[]
        for item in items:
            root=Path(item)
            scanning=root.is_dir() and root.suffix.lower()!='.d'
            candidates=sorted(root.iterdir()) if scanning else [root]
            for file in candidates:
                suffix=file.suffix.lower()
                if file.is_file() and suffix=='.zip':
                    try:
                        members=archive_runs(file)
                        if not members and not scanning:raise ValueError('ZIP 中没有完整 Bruker .d：'+str(file))
                    except (OSError,ValueError,zipfile.BadZipFile):
                        if scanning:continue
                        raise
                    samples.extend(str(file)+'::'+member for member in members)
                elif (file.is_file() and suffix in ('.raw','.mzml','.dia')) or (file.is_dir() and suffix=='.d'):
                    samples.append(str(file))
        return list(dict.fromkeys(samples))
    def queue(self):
        with self._lock:
            return dict(enabled=self._enabled,items=[{**{k:v for k,v in item.items() if k not in ('payload','resume')},
                'threads':item['payload']['threads'],'jobs':item['payload']['jobs']} for item in self._queue])
    def queue_action(self,action,identifier=''):
        with self._lock:
            item=next((entry for entry in self._queue if entry['id']==identifier),None)
            if action=='resume':self._enabled=True
            elif action=='remove' and item and item['state']!='running':self._queue.remove(item)
            elif action=='retry' and item and item['state'] in ('failed','cancelled','interrupted'):
                item['resume']=item.get('folder')
                item['state']='queued';self._enabled=True
            elif action=='up' and item and item['state']=='queued':
                index=self._queue.index(item)
                other=next((i for i in range(index-1,-1,-1) if self._queue[i]['state']=='queued'),None)
                if other is not None:self._queue[other],self._queue[index]=item,self._queue[other]
            save(self._queue_file,self._queue)
            self._dispatch()
        return self.queue()
    def start(self,payload,resume=None):
        checked=self.precheck(payload)
        if checked.get('error'):return checked
        with self._lock:
            if resume and resume not in self._valid:raise ValueError('未知批次')
            item=dict(id=uuid.uuid4().hex,name=payload['name'],state='queued',payload=payload,resume=resume)
            self._queue.append(item)
            self._enabled=True
            save(self._queue_file,self._queue)
            self._dispatch()
        return {'ok':True}
    def _dispatch(self):
        if self._active or self._closing or not self._enabled:return
        item=next((entry for entry in self._queue if entry['state']=='queued'),None)
        if item is None:return
        item['state']='running'
        save(self._queue_file,self._queue)
        self._active=True
        self._job=None
        self._cancel=threading.Event()
        self._state=dict(status='checking',tasks={})
        threading.Thread(target=self._run,args=(item,),daemon=False).start()
    def _run(self,item):
        payload=item['payload']
        started=time.monotonic()
        stop_sampling=threading.Event()
        sampling=None
        try:
            job=Batch(payload,item.get('resume'),self._libraries)
            with self._monitor_lock:self._peak={};self._sample=None
            with self._lock:
                self._job=job
                item['folder']=str(job.folder)
                save(self._queue_file,self._queue)
                self._valid.add(str(job.folder))
                self._folder=job.folder.parent
                if self._cancel.is_set():job.stop.set()
                prefs=read(PREF) if PREF.exists() else {}
                prefs.update({k:payload[k] for k in ('engine','fasta','threads','jobs','destination')})
                save(PREF,prefs)
            def sample_job():
                while not stop_sampling.wait(1.7):
                    try:self.performance()
                    except OSError:return
            sampling=threading.Thread(target=sample_job,daemon=True)
            sampling.start()
            self._state=job.run()
            stop_sampling.set();sampling.join()
            with self._monitor_lock:
                metrics=dict(elapsedSeconds=round(time.monotonic()-started),
                             threads=job.cfg['threads'],jobs=job.cfg['jobs'],peak=self._peak)
                save(job.folder/'performance.json',metrics)
                job.set(performance=metrics)
                self._state=job.snapshot()
                item['elapsedSeconds']=metrics['elapsedSeconds']
        except Exception as exc:
            self._state={'status':'failed','error':str(exc),'tasks':{}}
            (HOME/'last-error.txt').write_text(traceback.format_exc(),encoding='utf-8')
        finally:
            stop_sampling.set()
            if sampling:sampling.join()
            with self._lock:
                self._active=False
                item['state']=self._state['status']
                save(self._queue_file,self._queue)
                self._dispatch()
    def status(self):
        job=self._job
        return dict(running=self._active,state=job.snapshot() if self._active and job else self._state)
    def export(self,folder):
        if folder not in self._valid:raise ValueError('未知批次')
        if read(Path(folder)/'status.json')['status'] not in TERMINAL_STATES:raise ValueError('请等待分析结束')
        target=export_results(folder)
        os.startfile(str(target))
        return str(target)
    def cancel(self):
        self._cancel.set()
        if self._job:self._job.stop.set()
        return True
    def show(self,folder,key=''):
        if folder not in self._valid:raise ValueError('未知批次')
        d=Path(folder)
        if key in PRESETS:
            d=d/key
            if (d/'search'/'report.parquet').is_file():d=d/'search'
        if d.is_dir():os.startfile(str(d))
    def reuse(self,folder):
        if folder not in self._valid:raise ValueError('未知批次')
        return read(Path(folder)/'config.json')
    def batch_parameters(self,folder):
        if folder not in self._valid:raise ValueError('未知批次')
        return batch_parameters(folder)
def main():
    api=Api()
    if '--test-port' in sys.argv:
        webview.settings['REMOTE_DEBUGGING_PORT']=int(sys.argv[sys.argv.index('--test-port')+1])
    def asset(name):return (HERE/name).read_text(encoding='utf-8')
    html=asset('index.html').replace('/*STYLES*/',asset('workbench.css')+'\n'+asset('ui.css')).replace('/*SCRIPTS*/',asset('theme.js')+'\n'+asset('paths.js')+'\n'+asset('ui.js'))
    api._window=webview.create_window('DIA-NN PASS v'+VERSION,html=html,js_api=api,width=1320,height=840,min_size=(840,580),background_color='#ededed',text_select=True)
    def on_drop(event):
        files=[f['pywebviewFullPath'] for f in event.get('dataTransfer',{}).get('files',[]) if f.get('pywebviewFullPath')]
        if files:api._window.evaluate_js('importDrop('+json.dumps(files)+')')
    def loaded():
        doc=api._window.dom.document
        doc.events.dragenter+=DOMEventHandler(lambda _:None,True,True)
        doc.events.dragover+=DOMEventHandler(lambda _:None,True,True,debounce=200)
        doc.events.drop+=DOMEventHandler(on_drop,True,True)
    api._window.events.loaded+=loaded
    def close():
        if api._active:
            if api._window.create_confirmation_dialog('分析中','关闭会取消本批次未完成的任务。确定取消并退出？'):
                with api._lock:api._closing=True
                api.cancel()
            else:return False
        else:
            with api._lock:api._closing=True
    api._window.events.closing+=close
    try:
        webview.start(gui='edgechromium',private_mode=False,storage_path=str(HOME/('webview-test' if '--test-port' in sys.argv else 'webview')))
    finally:
        with api._monitor_lock:
            if api._monitor:api._monitor.close()
if __name__=='__main__':
    try:main()
    except Exception as e:
        (HOME/'startup-error.txt').write_text(traceback.format_exc(),encoding='utf-8')
        import ctypes
        ctypes.windll.user32.MessageBoxW(None,str(e),'DIA-NN PASS',16)
        sys.exit(1)
