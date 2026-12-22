"""Native batch runner using the installed app's own preset and task library."""
import app.presets as presets
import app.results_library as library
import os
import json
import dataclasses
from pathlib import Path

request = json.loads(Path(os.environ['PASS_AI_PROMS_REQUEST']).read_text(encoding='utf8'))
raw = json.loads(Path(request['preset']).read_text(encoding='utf-8-sig'))
preset = presets.decode_preset(raw)
if 'david_enrichment' in preset.stages and not request.get('online'):
    raise ValueError('DAVID 在线提交须明确确认。')
if request.get('design'):
    preset = dataclasses.replace(preset, design_file=request['design'])
rows = request['rows']
allowed = {field.name for field in dataclasses.fields(presets.BatchItem)}
if any(set(row)-allowed for row in rows):
    raise ValueError('批次 CSV 存在此版本不支持的列')
items = [presets.BatchItem(**row) for row in rows]
email = ''
if 'david_enrichment' in preset.stages:
    prefs = json.loads(Path(request['user_preferences']).read_text(encoding='utf-8-sig'))
    email = str(prefs.get('david_email','')).strip()
    if not email:
        raise ValueError('请先在 ProMS PASS 配置 DAVID 注册邮箱。')

def progress(event):
    # Keep registration contact out of logs.
    message = str(event.message).replace(email, '[contact]') if email else str(event.message)
    print(event.label, event.stage, event.state, message, flush=True)

output = Path(request['output'])
with library.ResultsLibrary(output / 'runs').execution_scope(project='PASS AI', dataset='batch', title=preset.name) as execution:
    result = presets.run_batch(preset, items, david_email=email, progress=progress)
    receipt = {'folder':str(execution.folder),'status':str(result.status),
               'items':[{'label':item.label,'status':str(item.status)} for item in result.items]}
(output / 'batch-receipt.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2),encoding='utf8')
if receipt['status'] != 'complete' or any(item['status'] != 'complete' for item in receipt['items']):
    raise RuntimeError('批次未全部完成，详见任务运行记录。')
