"""Use the installed DIA-NN PASS interpreter and native batch API."""
import json
import sys
from pathlib import Path

request = json.loads(Path(sys.argv[1]).read_text(encoding='utf8'))
sys.path.insert(0, request['install'])
import engine

cfg = engine.prepare(request['config'])
task = cfg['tasks'][0]
if request['action'] == 'inspect':
    files = [Path(f) for f in task['raw']]
    bounds = engine.dimensions(files, task['options'])
    for raw in files:
        if raw.suffix.lower() == '.d':
            engine.dimensions([raw], {'low':0})
    result = dict(task=task, bounds=bounds, version=engine.VERSION)
else:
    batch = engine.Batch(cfg, library_history=engine.LibraryHistory(Path(request['history'])))
    engine.save(Path(request['progress']), {'folder': str(batch.folder)})
    state = batch.run()
    row = state['tasks'][task['id']]
    if state['status'] not in ('done','review'):
        raise RuntimeError(state.get('error') or row.get('detail') or state['status'])
    result = dict(folder=str(batch.folder), status=state['status'])
engine.save(Path(request['receipt']),result)
