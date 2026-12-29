"""Invoke the installed PRM PASS Workbench with isolated task storage."""
import json
import shutil
import sys
import time
from pathlib import Path

request = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
install = Path(request['install'])
target = Path(request['target'])
sys.path.insert(0, str(install / 'runtime'))
sys.path.insert(0, str(install))
from engine import Workbench

storage = target / 'workspace'
shutil.copytree(request['references']['templates'], storage / 'templates')
backend = Workbench(storage)
def emit(data):
    (target / 'bridge-result.json').write_text(json.dumps(data, ensure_ascii=False), encoding='utf8')


if request.get('action') == 'templates':
    emit({'templates':[{'id':t['id'], 'name':t['name']} for t in backend.templates.list()
                       if t.get('enabled',True)]})
    sys.exit(0)

backend.set_skyline(request['references']['skyline'])
samples = [path for key, path in request['references'].items() if key.startswith('raw_')]
if request.get('action') == 'inspect':
    opts = request['options']
    values = dict(algorithm_id=None, ion_ranks=None, ms1_extraction=None, ms2_ppm=None, sample_inputs=None)
    values.update(opts)
    state = backend._validate_start_plan(samples, '', {}, '', rt_file=request['schedule'], **values)
    template = state['selected'][0]
    preview = backend.preview(samples, '', request['schedule'], template_id=opts['template_id'])
    emit(dict(template=template['name'], workflow=template.get('workflow','ms2'),
              methods=sorted({x['ms_method'] for x in state['samples']}),
              sample_count=len(state['samples']), schedule_rows=len(preview['schedule']),
              targets=len(preview['oxt_targets'] or preview['targets']),
              algorithms={k:v.name for k,v in state['algorithms'].items()},
              quantitation=state['quantitation']))
    sys.exit(0)

job = backend.start(samples, '', {}, output_dir=str(target / 'runs'),
                    rt_file=request['schedule'], project_name='PASS AI',
                    **request['options'])
while job and job['status'] == 'running':
    progress = target / 'progress.tmp'
    progress.write_text(json.dumps({'stage':job.get('stage',''), 'completed':job.get('completed',0),
                                    'total':job.get('total',0)}), encoding='utf8')
    try:
        progress.replace(target / 'progress.json')
    except PermissionError:
        pass
    print(job.get('stage', ''), flush=True)
    time.sleep(2)
    job = backend.status()
if not job:
    raise RuntimeError('PRM 未返回任务状态')
if backend.worker:
    backend.worker.join()
receipt = {'status': job['status'], 'folder': job['output_folder'],
           'error': job.get('error', '')}
(target / 'bridge-result.json').write_text(json.dumps(receipt, ensure_ascii=False), encoding='utf-8')
if job['status'] != 'complete':
    raise RuntimeError(job.get('error') or job['status'])
