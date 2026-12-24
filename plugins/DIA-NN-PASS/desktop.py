import os,sys,threading,time,json,traceback
from pathlib import Path
from engine import HERE,ROOT,Batch,VERSION,DEFAULT_ENGINE,DEFAULT_FASTA,PRESETS,archive_runs,save,read
import webview
from engine import prepare,dimensions,decode_log,batch_parameters,preset_parameters,search_options
HOME=ROOT/('test-config' if '--test-port' in sys.argv else 'config')
HOME.mkdir(exist_ok=True)
PREF=HOME/'settings.json'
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
            return dict(ok=True,compressed=any('::' in f for t in cfg['tasks'] for f in t['raw']))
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
        if destination and Path(destination).is_absolute():self._folder=Path(destination)
        records=history(self._folder)
        self._valid.update(r['folder'] for r in records)
        return records
    def pick(self,kind):
        folder=kind in ('destination','folder','run')
        items=self._window.create_file_dialog(webview.FileDialog.FOLDER if folder else webview.FileDialog.OPEN,
             allow_multiple=kind=='files') or []
        if isinstance(items,str):items=[items]
        if not items:return []
        if kind=='folder':
            root=Path(items[0])
            if root.suffix.lower()=='.d':return [str(root)]
            return sorted(str(p) for p in root.iterdir() if (p.is_dir() and p.suffix.lower()=='.d') or (p.is_file() and p.suffix.lower() in ('.raw','.mzml','.dia')))
        if kind=='files':
            out=[]
            for f in items:
                if f.lower().endswith('.zip'):
                    runs=archive_runs(Path(f))
                    if not runs:raise ValueError('未找到具有 analysis.tdf 和 analysis.tdf_bin 的 .d')
                    out.extend(f+'::'+k for k in runs)
                else:out.append(f)
            return out
        return list(items)
    def start(self,payload):
        with self._lock:
            if self._active:return {'error':'已有任务在运行'}
            self._active=True
            self._job=None
            self._cancel=threading.Event()
            self._state=dict(status='checking',tasks={})
            threading.Thread(target=self._run,args=(payload,),daemon=False).start()
            return {'ok':True}
    def _run(self,payload):
        try:
            job=Batch(payload)
            self._job=job
            self._valid.add(str(job.folder))
            self._folder=job.folder.parent
            if self._cancel.is_set():job.stop.set()
            with self._lock:
                prefs=read(PREF) if PREF.exists() else {}
                prefs.update({k:payload[k] for k in ('engine','fasta','threads','jobs','destination')})
                save(PREF,prefs)
            self._state=job.run()
        except Exception as exc:
            self._state={'status':'failed','error':str(exc),'tasks':{}}
            (HOME/'last-error.txt').write_text(traceback.format_exc(),encoding='utf-8')
        finally:self._active=False
    def status(self):
        job=self._job
        return dict(running=self._active,state=job.snapshot() if self._active and job else self._state)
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
    def close():
        if api._active:
            if api._window.create_confirmation_dialog('分析中','关闭会取消本批次未完成的任务。确定取消并退出？'):
                api.cancel()
            else:return False
    api._window.events.closing+=close
    webview.start(gui='edgechromium',private_mode=False,storage_path=str(HOME/('webview-test' if '--test-port' in sys.argv else 'webview')))
if __name__=='__main__':
    try:main()
    except Exception as e:
        (HOME/'startup-error.txt').write_text(traceback.format_exc(),encoding='utf-8')
        import ctypes
        ctypes.windll.user32.MessageBoxW(None,str(e),'DIA-NN PASS',16)
        sys.exit(1)
