"""Explicit synthetic acceptance runner for the frozen package. Never used by normal analysis."""
from __future__ import annotations
from dataclasses import asdict,replace
import hashlib,json,threading,time
from pathlib import Path

def tree_hashes(folder):
    return {str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(Path(folder).rglob('*')) if p.is_file()}

def synthetic_inputs(folder):
    from openpyxl import Workbook
    folder.mkdir(parents=True,exist_ok=False)
    samples=[f'{g}_{i}' for g in ('SCRaV','Con') for i in (1,2,3)]
    protein=folder/'合成 protein.xlsx';acetyl=folder/'合成 acetyl.xlsx'
    book=Workbook();sheet=book.active;sheet.title='Synthetic'
    sheet.append(['Protein accession','Protein description','Gene name','Unique peptides',*[f'LFQ intensity {s}' for s in samples]])
    for i in range(1,91):
        effect=(2.8,.35,1.0)[i%3];base=1000+i*45
        values=[base*effect*k for k in (.94,1.03,1.08)]+[base*k for k in (.92,1.02,1.07)]
        sheet.append([f'XP_SYNTH_{i:04d}','SYNTHETIC ONLY',f'SYNTH_G{i:04d}',2,*values])
    book.save(protein);book.close()
    book=Workbook();sheet=book.active;sheet.title='Synthetic'
    sheet.append(['SYNTHETIC ONLY — NOT EXPERIMENTAL DATA'])
    sheet.append(['Protein accession','Position','Amino acid','Protein description','Gene name','Modified sequence',*[f'Intensity {s}' for s in samples]])
    for i in range(1,91):
        for site in (1,2):
            effect=(3.4,.25,1.1)[(i//3)%3];base=500+i*13+site*7
            values=[base*effect*k for k in (.93,1.03,1.06)]+[base*k for k in (.95,1.01,1.08)]
            sheet.append([f'XP_SYNTH_{i:04d}',str(10*site),'K','SYNTHETIC ONLY',f'SYNTH_G{i:04d}','_AAK(ac)AA_',*values])
    book.save(acetyl);book.close();return protein,acetyl

def run(output):
    from app.desktop_api import DesktopState
    from app import presets,proteomics
    from app.proteomics import PipelineError
    root=Path(output).resolve();root.mkdir(parents=True,exist_ok=False)
    report={'scope':'synthetic frozen executable; local host only','clean_windows':'NOT_RUN','checks':[],'runs':{}}
    protein,acetyl=synthetic_inputs(root/'inputs');before=tree_hashes(root/'inputs')
    state=DesktopState(root/'preferences.json');state.settings={'project':'便携验收 中文 空格','results_root':str(root/'results'),'rscript':''}
    def check(label,condition=True):
        if not condition:raise RuntimeError(label)
        report['checks'].append(label)
    def execute(config):
        job=state.batch.start({'config':config,'workspace':dict(state.settings)})
        deadline=time.monotonic()+600
        while state.job['status']=='running' and time.monotonic()<deadline:time.sleep(.05)
        if state.job['status']=='running':state.cancel_event.set();raise RuntimeError('Verification timed out')
        return json.loads(json.dumps(state.job))
    config=state.batch.catalog()['config'];config['preset']['name']='合成全流程'
    selected={'preprocess','acetyl','volcano','acetyl_volcano','protein_pca','protein_heatmap_six','acetyl_pca','acetyl_heatmap_six'}
    config['preset']['stages']=[s for s in presets.STAGES if s in selected]
    config['items']=[{'label':'合成一','protein_file':str(protein),'ace_file':str(acetyl)}]
    config['resume_id']=config['replot_id']=''
    try:
        original=presets.STAGES['protein_pca']
        def fail_once(context):raise PipelineError('验收受控故障：PCA 单次中断')
        presets.STAGES['protein_pca']=replace(original,executor=fail_once)
        try:first=execute(config)
        finally:presets.STAGES['protein_pca']=original
        report['runs']['partial']=first
        check('Real R protein/acetyl preprocessing, R volcano/heatmap and Python plotting execute',first['status']=='partial')
        done={s['stage']:s for s in first['batch']['rows'][0]['steps']}
        check('Both R preprocessing branches completed',all(done[s]['status']=='complete' for s in ('preprocess','acetyl')))
        check('R volcano and heatmap branches completed',all(done[s]['status']=='complete' for s in ('volcano','acetyl_volcano','protein_heatmap_six','acetyl_heatmap_six')))
        check('Python acetyl PCA completed',done['acetyl_pca']['status']=='complete')
        preserved=tree_hashes(first['batch']['run_dir'])
        history=next(h for h in state.batch.history() if h['task']==first['task_id'])
        resume=state.batch.restore({'action':'resume','id':history['id']});second=execute(resume);report['runs']['resume']=second
        check('Resume completes failed Python PCA',second['status']=='complete')
        second_steps={s['stage']:s for s in second['batch']['rows'][0]['steps']}
        check('Resume reuses original successful R output',second_steps['preprocess']['run_dir']==done['preprocess']['run_dir'])
        check('Original checkpoint files remain byte-identical',preserved==tree_hashes(first['batch']['run_dir']))
        history=next(h for h in state.batch.history() if h['task']==second['task_id'])
        replot=state.batch.restore({'action':'replot','id':history['id']})
        replot['preset']['graph_settings']['protein_pca']={'font_size':'14'}
        third=execute(replot);report['runs']['replot']=third
        check('Replot completes using changed plot parameters',third['status']=='complete')
        third_steps={s['stage']:s for s in third['batch']['rows'][0]['steps']}
        check('Replot preserves R analysis while regenerating PCA',third_steps['preprocess']['run_dir']==done['preprocess']['run_dir'] and third_steps['protein_pca']['run_dir']!=second_steps['protein_pca']['run_dir'])
        cancel=json.loads(json.dumps(config));cancel['preset']['name']='取消验收';cancel['preset']['stages']=['preprocess','protein_pca']
        real_popen=proteomics.subprocess.Popen;observed=[]
        def cancel_r(command,*args,**kwargs):
            process=real_popen(command,*args,**kwargs)
            if 'rscript' in str(command[0]).lower():
                observed.append(process.pid);threading.Timer(.25,state.cancel_event.set).start()
            return process
        proteomics.subprocess.Popen=cancel_r
        try:fourth=execute(cancel)
        finally:proteomics.subprocess.Popen=real_popen
        report['runs']['cancel']=fourth
        check('Cancel interrupts a real bundled R child',fourth['status']=='cancelled' and bool(observed))
        check('Original synthetic input SHA256 unchanged',before==tree_hashes(root/'inputs'))
        report['input_sha256']=before;report['status']='passed'
    except Exception as error:
        report['status']='failed';report['error']=str(error);raise
    finally:(root/'verification.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')

def gui(output):
    """Initialize actual pywebview with bundled .NET/WebView2, inspect React, then close."""
    import webview
    from app.desktop_api import DesktopState,DesktopServer
    from app.portable_runtime import resource_dir,data_dir
    state=DesktopState();state.start_page='batch';server=DesktopServer(state)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    webview.settings['WEBVIEW2_RUNTIME_PATH']=str(resource_dir()/'runtime/WebView2')
    window=webview.create_window('ProMS PASS portable verification',server.url,width=1280,height=900)
    state.window=window;report={'clean_windows':'NOT_RUN','status':'pending'}
    def loaded():
        try:
            deadline=time.monotonic()+40
            while time.monotonic()<deadline:
                valid=window.evaluate_js("!!document.querySelector('[aria-label=\"新版批处理工作区\"]')")
                if valid:break
                time.sleep(.2)
            from app.version import APP_VERSION
            version=window.evaluate_js("document.querySelector('.status-version')?.textContent.trim()")
            no_runtime=window.evaluate_js("document.querySelector('.status-runtime') === null")
            window.evaluate_js("Array.from(document.querySelectorAll('.nav-button')).find(b => b.textContent.trim() === '设置').click()")
            deadline=time.monotonic()+10
            while time.monotonic()<deadline:
                settings=window.evaluate_js("!!document.querySelector('.page-settings')")
                if settings:break
                time.sleep(.1)
            no_diagnostics=window.evaluate_js("document.querySelector('.runtime-inspector') === null")
            tools=window.evaluate_js("Array.from(document.querySelectorAll('button')).some(b => b.textContent.includes('更多分析工具'))")
            passed=valid and version=='v'+APP_VERSION and no_runtime and settings and no_diagnostics and not tools
            report.update(status='passed' if passed else 'failed',react_batch=bool(valid),version=version,
                          runtime_entry_removed=bool(no_runtime),settings_diagnostics_removed=bool(no_diagnostics and settings),
                          legacy_tools_removed=not bool(tools),body=window.evaluate_js('document.body.innerText').replace(server.token,'[session]'))
        except Exception as error:report.update(status='failed',error=str(error))
        finally:
            Path(output).write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8');window.destroy()
    window.events.loaded+=loaded
    try:webview.start(gui='edgechromium',storage_path=str(data_dir()/'webview'))
    finally:server.shutdown();server.server_close()
    if report['status']!='passed':raise RuntimeError('Portable GUI acceptance failed')


def general_server(manifest):
    """Explicit release acceptance only: frozen runners, synthetic local fixture."""
    import importlib.util
    from app.desktop_api import DesktopState, DesktopServer
    from app import presets, david_email_settings
    request=json.loads(Path(manifest).read_text(encoding='utf-8'))
    root=Path(request['output']).resolve()
    if not request.get('synthetic_only') or not (root/'input-sha256-before.json').is_file():
        raise RuntimeError('Only explicitly prepared synthetic acceptance directories are supported')
    state=DesktopState(root/'preferences.json')
    state.settings={'project':'通用绘图合成验收','results_root':str(root/'results'),'rscript':''}
    presets.PRESETS_DIR=root/'presets';david_email_settings.load_email=lambda:''
    if request.get('workspace_acceptance'):
        from app import david_analysis
        import xml.etree.ElementTree as ET
        class OfflineClient:
            def __init__(self,*args,**kwargs):self.population='0';self.calls=[]
            def call(self,method,*args):
                self.calls.append(method)
                if method=='setCurrentPopulation':self.population=str(args[0])
                value=self.population if method=='getCurrentPopulation' else request['offline_david_responses'][method]
                raw=('<Envelope><'+method+'Response><return>'+value+'</return></'+method+'Response></Envelope>').encode()
                tree=ET.fromstring(raw)
                if method=='getChartReport':
                    node=next(n for n in tree.iter() if n.tag=='return');kegg=ET.fromstring(ET.tostring(node))
                    kegg.find('categoryName').text='KEGG_PATHWAY';kegg.find('termName').text='hsa04151:Synthetic pathway'
                    tree.find('getChartReportResponse').append(kegg);raw=ET.tostring(tree)
                return tree,raw
        david_analysis.DavidSOAPClient=OfflineClient
        for key,fail,hold in (('protein_pca','fail-next-pca.flag','hold-pca.flag'),('generic_pca','fail-next-generic.flag','hold-generic.flag')):
            stage=presets.STAGES[key]
            def control(context,stage=stage,fail=fail,hold=hold):
                if (root/fail).is_file():(root/fail).unlink();raise RuntimeError('Synthetic one-step failure')
                while (root/hold).is_file() and not context.cancel_event.is_set():time.sleep(.05)
                return stage.executor(context)
            presets.STAGES[key]=replace(stage,executor=control)
    original=presets.STAGES['generic_pca']
    def controlled(context):
        failure=root/'fail-next-pca.flag'
        if failure.is_file():failure.unlink();raise RuntimeError('Synthetic one-step failure')
        while (root/'hold-pca.flag').is_file() and not context.cancel_event.is_set():time.sleep(.05)
        return original.executor(context)
    if not request.get('workspace_acceptance'):presets.STAGES['generic_pca']=replace(original,executor=controlled)
    server=DesktopServer(state)
    old=[name for name in ('app.main','app.graph_ui','app.preset_ui','tkinter','_tkinter') if importlib.util.find_spec(name) is not None]
    if old: raise RuntimeError('Historical UI unexpectedly bundled: '+', '.join(old))
    connection={'url':server.url,'output':str(root),'fixtures':request['fixtures'],
                'version':state.bootstrap()['version'],'scope':'synthetic frozen EXE, React forms and actual Python rendering; no Tk modules; controlled batch failure/cancel',
                'legacy_modules_absent':True,'clean_windows':'NOT_RUN'}
    if request.get('workspace_acceptance'):connection['scope']='Synthetic frozen EXE; actual React/Python/R; explicit offline DAVID response fixture, not real online validation'
    (root/'connection.json').write_text(json.dumps(connection,ensure_ascii=False,indent=2),encoding='utf-8')
    server.serve_forever()
