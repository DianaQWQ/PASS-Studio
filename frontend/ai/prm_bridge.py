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
backend.set_skyline(request['references']['skyline'])
samples = [path for key, path in request['references'].items() if key.startswith('raw_')]
job = backend.start(samples, '', {}, output_dir=str(target / 'runs'),
                    rt_file=request['schedule'], project_name='PASS AI',
                    **request['options'])
while job and job['status'] == 'running':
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
