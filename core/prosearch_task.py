"""Workspace adapter around the ProSearch PASS FragPipe workflow implementation."""
import csv
import os
import re
import sys
import tempfile
from pathlib import Path

from .business import digest, local, read_json, save_json

if not getattr(sys, 'frozen', False):
    source = str(Path(__file__).resolve().parents[1]/'plugins'/'ProSearch-PASS')
    if source not in sys.path:
        sys.path.insert(0, source)

import prosearch as fp
from preset_library import PresetLibrary, preset_summaries
from prm_targets import preview_prm, write_prm_csv


def presets(config):
    return PresetLibrary(config/'prosearch-pass').entries()


def settings(config):
    path = config/'prosearch-pass'/'settings.json'
    saved = read_json(path) if path.is_file() else {}
    toolbox = config/'toolbox.json'
    engines = read_json(toolbox).get('engines',{}) if toolbox.is_file() else {}
    return dict(presets=preset_summaries(presets(config)), types=list(fp.DATA_TYPES),
                installation=engines.get('fragpipe') or saved.get('installation',''),
                preset=saved.get('preset',fp.DEFAULT_PRESET), workflow=saved.get('workflow',''),
                output_parent=saved.get('output_parent',''), fasta=saved.get('fasta',''),
                threads=saved.get('threads',min(8,os.cpu_count() or 1)), ram=saved.get('ram',16),
                tools=saved.get('tools',''),python=saved.get('python',''),diann=saved.get('diann',''))


def sample_rows(path):
    return [vars(s) for s in fp.read_manifest(Path(path))]


def make_job(plan):
    opts = plan['options']
    return fp.Job(installation=plan['module_root'], workflow=plan['files'].get('workflow',''),
                  output_parent=opts['output_parent'], samples=[fp.Sample(**s) for s in opts['samples']],
                  fasta=plan['files']['fasta'], preset=opts['preset'], tools=opts['tools'],
                  python=opts['python'], diann=opts['diann'], threads=opts['threads'],
                  ram=opts['ram'],dry_run=opts['dry_run'])


def check_manifest(rows):
    if not isinstance(rows,list) or not rows:
        raise ValueError('请添加样本或导入 FragPipe 样本清单')
    samples = []
    seen = set()
    for row in rows:
        if not local(Path(row['path'])):
            raise ValueError('请选择本机样本')
        sample = fp.Sample(**row).checked(Path.cwd())
        if sample.path.casefold() in seen:
            raise ValueError('重复样本：'+sample.path)
        seen.add(sample.path.casefold())
        if not re.fullmatch(r'[\w. -]*',sample.experiment) or sample.experiment.strip() in ('.','..'):
            raise ValueError('实验名仅支持文字、数字、空格、点、短横线和下划线')
        if sample.replicate and not sample.replicate.isdecimal():
            raise ValueError('重复编号必须为整数或留空')
        samples.append(vars(sample))
    return samples


def prepare(business,files,options):
    from .workflows import manifest_hash
    config = settings(business.config)
    samples = check_manifest(options.get('samples'))
    threads,ram = options['threads'],options['ram']
    if type(threads)!=int or not 0<=threads<=(os.cpu_count() or 1) or type(ram)!=int or not 0<=ram<=1024:
        raise ValueError('请核对线程数与内存（GB），0 表示自动')
    if type(options.get('dry_run')) is not bool:
        raise ValueError('请明确选择预演或正式搜库')
    for key in ('installation','output_parent','fasta'):
        if not local(Path(files.get(key,''))):
            raise ValueError('请选择本机路径：'+key)
    parent = fp.checked_output_parent(files['output_parent'])
    if not parent.is_dir() or any(p.suffix.lower()=='.d' for p in [parent,*parent.parents]):
        raise ValueError('请选择原始样本之外已存在的英文结果目录')
    engine = fp.find_installation(files['installation'])
    java = fp.java_launcher(engine)
    preset_id = options.get('preset','')
    preset = presets(business.config).get(preset_id)
    if preset_id and not preset:
        raise ValueError('预设已失效，请重新选择')
    selected = {'fasta':str(Path(files['fasta']).resolve())}
    if not preset:
        if not local(Path(files.get('workflow',''))) or Path(files['workflow']).suffix.lower()!='.workflow':
            raise ValueError('请选择本机 .workflow 文件')
        selected['workflow'] = files['workflow']
    refs = {f'raw_{i+1}':s['path'] for i,s in enumerate(samples)}
    opts = dict(samples=samples,threads=threads,ram=ram,preset=preset_id,output_parent=str(parent),
                dry_run=options['dry_run'],**{k:config[k] for k in ('tools','python','diann')})
    plan = dict(kind='prosearch',name='ProSearch PASS · FragPipe',engine=java,module_root=str(engine),
                options=opts,files=selected,stages=['prosearch'],references=refs,snapshot_directories=[])
    job = make_job(plan)
    with tempfile.TemporaryDirectory(prefix='pass-fp-') as tmp:
        job.output_parent = tmp
        checked = fp.prepare_job(job,preset=preset)
        meta = read_json(checked.folder/'job.json')
        text = (checked.folder/'inputs'/'run.workflow').read_text(encoding='utf8')
    keys = ('msfragger.digest_min_length','msfragger.digest_max_length','msfragger.allowed_missed_cleavage_1',
            'msfragger.search_enzyme_name_1','msfragger.num_enzyme_termini','ionquant.run-ionquant')
    params = {k:v.strip() for line in text.splitlines() for k,_,v in [line.partition('=')] if k in keys}
    plan['search_preview'] = dict(title=meta['workflow_preset_title'] or Path(selected['workflow']).name,
                                  workflow_hash=meta['workflow_effective_sha256'],params=params,
                                  jars=meta['engine_jars'])
    code = [Path(java),*(engine/'lib').glob('fragpipe-*.jar')]
    if opts['tools']:
        code.extend(Path(opts['tools']).glob('MSFragger*.jar'))
    code.extend(Path(opts[k]) for k in ('python','diann') if opts[k])
    plan['engine_sha256'] = {str(p):digest(p) for p in code}
    plan['sha256'] = {k:digest(Path(v)) for k,v in selected.items()}
    plan['reference_sha256'] = {k:manifest_hash(Path(v)) for k,v in refs.items()}
    return plan


def run(root,plan,log):
    job = make_job(plan)
    preset = presets(root.parent.parent).get(job.preset)
    if job.preset and not preset:
        raise ValueError('预设已删除，请重新生成方案')
    prepared = fp.prepare_job(job,preset=preset)
    plan['native_result'] = str(prepared.folder)
    if digest(prepared.folder/'inputs'/'run.workflow') != plan['search_preview']['workflow_hash']:
        raise ValueError('预设或工作流已改变，请重新生成方案')
    save_json(root/'ai-run.json',plan)
    def progress(line):
        log.write((line+'\n').encode('utf8'))
        log.flush()
    receipt = fp.FragPipeProcess().run(prepared,progress)
    plan['exit_code'] = receipt['exit_code']
    if receipt['status'] not in ('dry_run_finished','complete'):
        raise ValueError(receipt.get('error') or 'FragPipe 未完成')
    if job.dry_run:
        plan['verification']='dry-run'
    tables = []
    for item in receipt['reports']:
        path = prepared.output/item
        rows = None
        if path.suffix.lower()=='.tsv':
            with path.open('rb') as stream:
                next(stream,None)
                rows=sum(1 for row in stream if row.strip())
        tables.append(dict(file=item,rows=rows))
    plan['search_summary'] = dict(samples=len(job.samples),tables=tables,
                                  folder=str(prepared.output),dry_run=job.dry_run)


def export_targets(root,plan):
    paths = plan['files']
    preview = preview_prm(Path(paths['peptides']),Path(paths['ions']))
    out = root/'result'
    out.mkdir()
    if preview.rows:
        write_prm_csv(out/'targets-full.csv',preview)
        write_prm_csv(out/'targets-instrument.csv',preview,include_gene=False)
    save_json(out/'review.json',dict(unmatched=preview.unmatched,incomplete=preview.incomplete,
                                     filtered=preview.filtered))
    plan['target_summary'] = dict(targets=preview.target_count,ions=len(preview.rows),
                                  unmatched=len(preview.unmatched),incomplete=len(preview.incomplete),
                                  filtered=len(preview.filtered),folder=str(out))
