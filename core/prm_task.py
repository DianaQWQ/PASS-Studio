"""PRM PASS template discovery, native validation and result checks."""
import csv
import os
from pathlib import Path
import subprocess
import tempfile

from .business import read_json, save_json

BRIDGE = Path(__file__).resolve().parents[1] / 'frontend' / 'ai' / 'prm_bridge.py'


def probe(suite, plan=None):
    from .workflows import prm_install
    install = prm_install(suite)
    python = suite / 'runtime' / 'python312' / 'python.exe'
    if not python.is_file():
        raise ValueError('请先安装共享 Python 环境')
    with tempfile.TemporaryDirectory(prefix='pass-prm-') as tmp:
        folder = Path(tmp)
        request = dict(action='templates', install=str(install), target=tmp,
                       references={'templates':str(install/'data'/'templates')})
        if plan:
            request.update(action='inspect', references=plan['references'],
                           schedule=plan['files']['schedule'], options=plan['options'])
        path = folder / 'request.json'
        save_json(path, request)
        try:
            proc = subprocess.run([str(python), '-B', '-X', 'utf8', str(BRIDGE), str(path)],
                                  cwd=tmp, env=dict(os.environ, PYTHONUTF8='1'),
                                  capture_output=True, timeout=100, stdin=subprocess.DEVNULL,
                                  creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        except subprocess.TimeoutExpired as exc:
            raise ValueError('PRM 检查超时，请检查 Skyline 和输入文件') from exc
        if proc.returncode:
            lines = proc.stderr.decode('utf8','replace').strip().splitlines()
            raise ValueError(lines[-1][:400] if lines else '无法检查 PRM 参数')
        return read_json(folder / 'bridge-result.json')


def preset_options(preset):
    if not isinstance(preset, dict):
        raise ValueError('请选择 PRM 预设或历史 run.json')
    ids = preset.get('template_ids') or [preset.get('template_id')]
    if not isinstance(ids, list) or len(ids) != 1 or not isinstance(ids[0], str) or not ids[0]:
        raise ValueError('只支持一个已确认模板的预设或历史 run.json')
    quant = preset.get('quantitation') or preset
    if not isinstance(quant, dict):
        raise ValueError('定量设置格式错误')
    options = {k:quant[k] for k in ('ms1_extraction','ms2_extraction','ms2_ppm','ion_mobility',
                                     'qc','integrate_all','rt_filter') if k in quant}
    if 'ms2_extraction' in options:
        options.pop('ms2_ppm', None)
    options['ion_ranks'] = quant.get('ion_ranks', {k:quant[k] for k in
                                                   ('ms1_fixed','ms1_top','ms2_top') if k in quant})
    algorithms = preset.get('integration_algorithms') or preset.get('algorithms') or preset.get('algorithm')
    if isinstance(algorithms, dict):
        algorithms = {k:(v['id'] if isinstance(v,dict) else v) for k,v in algorithms.items()}
    if not algorithms:
        raise ValueError('预设缺少积分算法 ID')
    return dict(template_id=ids[0], algorithm_id=algorithms, **options)


def summarize(target, receipt):
    folder = Path(receipt['folder']).resolve()
    if receipt.get('status') != 'complete' or not folder.is_relative_to(target.resolve()):
        raise ValueError('PRM 任务未完成或输出目录异常')
    job = read_json(folder / 'run.json')
    if job.get('status') != 'complete':
        raise ValueError('PRM 运行记录未确认完成')
    path = folder / 'quantification.csv'
    count = review = unknown = 0
    examples = []
    with path.open(encoding='utf-8-sig',newline='') as f:
        for row in csv.DictReader(f):
            count += 1
            qc = (row.get('qc') or '').strip()
            if not qc:
                unknown += 1
            elif qc not in ('未触发规则','有积分'):
                review += 1
                if len(examples) < 3:
                    examples.append({k:row.get(k,'')[:180] for k in ('sample','sequence','qc')})
    if not count or count != job.get('quant_rows'):
        raise ValueError('PRM 定量表为空或行数与运行记录不一致')
    return dict(samples=job['total'], rows=count, review=review, unknown=unknown,
                examples=examples, source=str(path), fragments=job.get('fragment_rows'))
