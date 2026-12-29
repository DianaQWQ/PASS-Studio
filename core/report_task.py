"""Report PASS adapter for the workspace task runner."""
import csv
import json
import math
import os
import re
import subprocess
from pathlib import Path
from .business import digest, local, save_json


def installation(suite):
    plugin = suite / 'plugins' / 'spectronaut-pass'
    pointer = plugin / 'current.txt'
    version = pointer.read_text(encoding='utf-8-sig').strip()
    if not re.fullmatch(r'v\d+\.\d+\.\d+(?:\.\d+)?', version):
        raise ValueError('Report PASS 版本无效')
    entries = list((plugin / 'releases' / version).glob('*/cli.py'))
    python = suite / 'runtime' / 'python312' / 'python.exe'
    if len(entries) != 1 or not python.is_file():
        raise ValueError('请安装托管版 Report PASS 并检查共享环境')
    return python, entries[0], pointer


def invoke(python, cli, args, log=None):
    try:
        proc = subprocess.run([str(python), '-X', 'utf8', str(cli), *map(str, args)],
                              cwd=cli.parent, env=dict(os.environ, PYTHONIOENCODING='utf-8'),
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=log or subprocess.PIPE,
                              creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
                              timeout=600 if log is None else None)
    except subprocess.TimeoutExpired as exc:
        raise ValueError('数据检查超时，请直接选择蛋白矩阵') from exc
    if proc.returncode:
        error = (proc.stderr or b'').decode('utf8', 'replace').strip().splitlines()
        raise ValueError(error[-1][:400] if error else 'Report PASS 执行失败，请查看 execution.log')
    return json.loads(proc.stdout.decode('utf-8-sig'))


def inspect(suite, source):
    path = Path(source).resolve()
    if not local(path) or not path.is_file() or path.suffix.lower() not in ('.zip','.parquet','.tsv','.txt'):
        raise ValueError('请选择本地 DIA-NN 或 Spectronaut 导出文件')
    python, cli, _ = installation(suite)
    fingerprint = digest(path)
    data = invoke(python, cli, ['inspect', path])
    data['fingerprint'] = fingerprint
    return {k:data[k] for k in ('fingerprint','source_kind','total_proteins','samples','species','species_options')}


def prepare(business, plan, source, opts):
    python, cli, pointer = installation(business.suite)
    info = inspect(business.suite, source)
    before = info['fingerprint']
    if opts.get('fingerprint') != before:
        raise ValueError('输入已改变，请重新选择文件')
    groups = opts.get('groups')
    samples = info['samples']
    if not isinstance(groups, list) or len(groups) != len(samples):
        raise ValueError('请重新读取样本并核对分组')
    case, control = (str(opts.get(k,'')).strip() for k in ('case','control'))
    if case == control or any(not re.fullmatch(r'[\w. -]{1,60}', g) for g in (case,control)):
        raise ValueError('请填写不同的处理组和对照组，仅使用文字、数字、空格、点、横线或下划线')
    assignments = []
    for sample, item in zip(samples, groups):
        if item['column'] != sample['column']:
            raise ValueError('样本列已改变，请重新读取')
        group = item['group'].strip()
        if group not in ('',case,control):
            raise ValueError('分组须与比较名称一致，不参与的样本请清空组名')
        assignments.append(dict(column=sample['column'], name=sample['name'], group=group, included=int(bool(group))))
    if len({s['column'] for s in assignments}) != len(samples):
        raise ValueError('存在重复样本列')
    counts = {g:sum(s['group']==g for s in assignments) for g in (case,control)}
    if min(counts.values()) < 2:
        raise ValueError('每组至少需要两个样本')
    species = opts.get('species')
    if species not in [s['latin'] for s in info['species_options']]:
        raise ValueError('请确认物种')
    try:
        fc, p = float(opts['fc']), float(opts['p'])
    except (TypeError, ValueError) as exc:
        raise ValueError('FC 和显著性阈值需要填写数字') from exc
    if not math.isfinite(fc) or not fc > 1 or not 0 < p < 1:
        raise ValueError('FC 必须大于 1，P 阈值应介于 0 和 1 之间')
    if opts['sig'] not in ('raw_p','bh_fdr') or opts['test'] not in ('student','welch'):
        raise ValueError('统计方法无效')
    enrichment = opts.get('enrichment','none')
    if enrichment not in ('none','david','string'):
        raise ValueError('富集方式无效')
    email = str(opts.get('email','')).strip() if enrichment == 'david' else ''
    if enrichment == 'david' and not re.fullmatch(r'[\w.+-]+@[\w.-]+\.\w+', email):
        raise ValueError('请输入 DAVID 注册邮箱')
    ppi = opts.get('ppi') is True
    if (ppi or enrichment != 'none') and opts.get('online') is not True:
        raise ValueError('联网分析需要明确同意提交基因列表和物种等参数')
    title = str(opts.get('title','')).strip()
    if not re.fullmatch(r'[\w. -]{0,80}',title):
        raise ValueError('项目名仅支持文字、数字、空格、点、横线和下划线')
    plan.update(engine=str(python), module_root=str(cli.parent), options=dict(
        title=title, species=species, case=case, control=control, groups=assignments, counts=counts,
        fc=fc, p=p, sig=opts['sig'], test=opts['test'], enrichment=enrichment, email=email, ppi=ppi,
        source_kind=info['source_kind'], total_proteins=info['total_proteins']))
    prefix = re.sub(r'\.pg_matrix\.tsv$|\.parquet$', '', source.name, flags=re.I)
    for suffix in ('.pr_matrix.tsv','.stats.tsv','.log.txt'):
        path = source.with_name(prefix + suffix)
        if path.is_file():
            plan['references'][suffix] = str(path)
    plan['engine_sha256'] = {str(x):digest(x) for x in (python,pointer,*cli.parent.glob('*.py'))}
    plan['reference_sha256'] = {k:digest(Path(v)) for k,v in plan['references'].items()}
    plan['sha256'] = {'source':before}
    return plan


def run(root, plan, log):
    o = plan['options']
    (root / 'result').mkdir()
    groups = root / 'groups.csv'
    with groups.open('w', encoding='utf-8-sig', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=['column','name','group','included'])
        writer.writeheader()
        writer.writerows(o['groups'])
    args = ['analyze', plan['files']['source'], '--groups',groups, '--output',root/'result',
            '--compare='+o['case']+':'+o['control'], '--species',o['species'], '--title='+o['title'],
            '--sig',o['sig'],'--ttest',o['test'],'--up-fc',o['fc'],'--down-fc',1/o['fc'],
            '--p-threshold',o['p'],'--enrichment',o['enrichment']]
    if not o['ppi']:
        args.append('--no-ppi')
    if o['email']:
        args.append('--david-email='+o['email'])
    result = invoke(plan['engine'], Path(plan['module_root'])/'cli.py', args, log)
    item = result['deliverables'][0]
    for path in (result['report_html'], item['de_excel']):
        if not Path(path).is_file() or not Path(path).resolve().is_relative_to(root.resolve()):
            raise ValueError('未找到本次任务生成的网页或差异表')
    save_json(root/'report-result.json', result)
    plan['report'] = {k:item[k] for k in ('summary','enrichment_status','ppi_status','report_html','de_excel')}
    plan['stage'] = 'Report PASS'
