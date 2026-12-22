"""Register a synthetic historical graph configuration for visible restore tests."""
import argparse,hashlib,json,sys,urllib.request
from pathlib import Path
from urllib.parse import urlsplit,parse_qs
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.desktop_api import DesktopState
from app.desktop_workspace import recipe,write_json


def prepare(root):
    root=Path(root);path=root/'connection.json';c=json.loads(path.read_text(encoding='utf-8'))
    url=urlsplit(c['url']);token=parse_qs(url.fragment)['token'][0]
    request=urllib.request.Request(url.scheme+'://'+url.netloc+'/api/bootstrap',headers={'X-ProMS-Token':token})
    settings=json.loads(urllib.request.urlopen(request).read())['settings']
    state=DesktopState(root/'preferences.json');state.settings=settings
    report=json.loads((root/'workspace-interactions-verification.json').read_text(encoding='utf-8'))
    task=state._task(report['modules']['preprocess']['task'])
    source=next(r['source_dir'] for r in task['records'] if any(f['path'].lower().endswith('pro_de.xlsx') for f in r['files']))
    config=recipe({'mode':'graph','dataset':'protein','source':source,'charts':['pca'],'graph_settings':{'pca':{'title':'Historical synthetic style','dpi':'80'}}})
    with state.library.execution_scope(project=settings['project'],dataset='protein',title='旧绘图合成任务') as execution:
        write_json(execution.folder/'analysis-config.json',config)
        state._execute(config)
    file=execution.folder/'analysis-config.json'
    c['legacy_fixture']={'task':execution.task['id'],'title':'旧绘图合成任务','source':source,'config':str(file),'sha256':hashlib.sha256(file.read_bytes()).hexdigest()}
    path.write_text(json.dumps(c,ensure_ascii=False,indent=2),encoding='utf-8')
    print('Synthetic historical configuration registered: '+execution.task['id'])


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('root');prepare(p.parse_args().root)
