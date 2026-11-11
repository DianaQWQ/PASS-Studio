"""Serve isolated synthetic general plotting acceptance; never opens Tk."""
import argparse
from dataclasses import replace
import json
from pathlib import Path
import sys
import threading

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests.test_generic_plots import fixtures
from app.desktop_api import DesktopState, DesktopServer
from app.generic_plots import digest
from app import presets


def main():
    args=argparse.ArgumentParser();args.add_argument('--output',required=True);args.add_argument('--reuse',action='store_true');args.add_argument('--exe');opts=args.parse_args()
    root=Path(opts.output).resolve()
    if not opts.reuse: root.mkdir(parents=True,exist_ok=False)
    if opts.reuse: f=json.loads((root/'connection.json').read_text(encoding='utf-8'))['fixtures']
    else: f=fixtures(root/'inputs')
    before={str(p):digest(p) for p in (root/'inputs').iterdir()}
    if not opts.reuse: (root/'input-sha256-before.json').write_text(json.dumps(before,ensure_ascii=False,indent=2),encoding='utf-8')
    else: assert before==json.loads((root/'input-sha256-before.json').read_text(encoding='utf-8'))
    if opts.exe:
        import os, subprocess
        request=root/'frozen-request.json'
        request.write_text(json.dumps({'output':str(root),'fixtures':f,'synthetic_only':True},ensure_ascii=False),encoding='utf-8')
        env={k:v for k,v in os.environ.items() if not k.startswith(('PROMS_','R_','PYTHON','DOTNET','WEBVIEW2','VIRTUAL_ENV','CONDA','LC_'))}
        env['PATH']=str(Path(env['SYSTEMROOT'])/'System32')+';'+env['SYSTEMROOT']
        env['PROMS_PASS_DATA_DIR']=str(root/'frozen-profile')
        process=subprocess.Popen([str(Path(opts.exe).resolve()),'--verify-general-server',str(request)],cwd=env['SYSTEMROOT'],env=env,creationflags=subprocess.CREATE_NO_WINDOW)
        print('Frozen synthetic server PID '+str(process.pid),flush=True)
        raise SystemExit(process.wait())
    state=DesktopState(root/'preferences.json');state.settings={'project':'通用绘图合成验收','results_root':str(root/'results'),'rscript':''}
    state.open_legacy=lambda:(_ for _ in ()).throw(AssertionError('Legacy forbidden'))
    presets.PRESETS_DIR=root/'presets'
    from app import david_email_settings
    david_email_settings.load_email=lambda:''
    spec=presets.STAGES['generic_pca']
    def controlled(context):
        if (root/'fail-next-pca.flag').is_file():
            (root/'fail-next-pca.flag').unlink();raise RuntimeError('Synthetic one-step failure')
        while (root/'hold-pca.flag').is_file() and not context.cancel_event.is_set():threading.Event().wait(.05)
        return spec.executor(context)
    presets.STAGES['generic_pca']=replace(spec,executor=controlled)
    server=DesktopServer(state)
    connection={'url':server.url,'output':str(root),'fixtures':f,'version':state.bootstrap()['version'],'scope':'synthetic, offline general plotting; real Python rendering in React; controlled batch fault/cancel'}
    (root/'connection.json').write_text(json.dumps(connection,ensure_ascii=False,indent=2),encoding='utf-8')
    print(server.url,flush=True);server.serve_forever()


if __name__=='__main__':main()
