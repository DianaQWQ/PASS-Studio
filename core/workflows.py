"""Fixed business interfaces for the installed scientific engines."""
from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import shutil
import subprocess
import struct
import zlib
import xml.etree.ElementTree as ET
from pathlib import Path

from .business import digest, local, read_json, save_json, table

def field(key, label, ext):
    return {'key': key, 'label': label, 'ext': ext}

SETTING = field('settings', '模块参数 CSV（key,value）', '.csv')
PROTEIN = field('protein', '蛋白预处理结果目录', 'folder')
ACETYL = field('acetyl', '乙酰化预处理结果目录', 'folder')
MODES = {
    'prosearch': ('ProSearch PASS · FragPipe 搜库',[],[]),
    'prosearch_targets': ('ProSearch PASS · PRM 靶标导出',
                        [field('peptides','靶肽清单','.csv|.tsv'),field('ions','combined_ion.tsv','.tsv')],[]),
    'diann': ('DIA-NN PASS · DIA 搜库',[],[]),
    'report': ('Report PASS · DIA-NN / Spectronaut 数据检查与报告',
               [field('source','蛋白矩阵或导出包','.tsv|.txt|.parquet|.zip')], []),
    'proms_batch': ('ProMS · 完整预设批处理（全部已安装阶段）',
                    [field('preset','完整 ProMS 预设 JSON','.json'),
                     field('batch','ProMS 批次 CSV','.csv')], ['online']),
    'fragpipe': ('ProSearch · FragPipe 搜库', [field('workflow','有效 workflow 文件','.workflow'),
                 field('manifest','FragPipe 样本清单','.fp-manifest')], ['dry_run','threads','ram']),
    'maxquant': ('MaxQuant · 搜库', [field('mqpar','与引擎版本匹配的 mqpar.xml','.xml'),
                                     field('command','对应版本 MaxQuantCmd.exe','.exe')], []),
    'prm': ('PRM PASS · 靶向定量', [field('samples','单个 .d 或包含 .d 的样本目录','folder'),
             field('schedule','采集靶标 CSV/TSV','.csv|.tsv|.txt'),
             field('preset','已有 PRM run.json 参数快照或定量预设 JSON','.json')], []),
    'acetyl_preprocess': ('ProMS · 乙酰化预处理', [field('input','标准 ace.xlsx','.xlsx'),field('centered','pro_centered.xlsx','.xlsx')], []),
    'acetyl_volcano': ('ProMS · 乙酰化火山图',[ACETYL,SETTING], []),
    'protein_heatmap_six': ('ProMS · 蛋白样本热图',[PROTEIN,SETTING], []),
    'protein_heatmap_mean': ('ProMS · 蛋白组均值热图',[PROTEIN,SETTING], []),
    'acetyl_heatmap_six': ('ProMS · 乙酰化样本热图',[ACETYL,SETTING], []),
    'acetyl_heatmap_mean': ('ProMS · 乙酰化组均值热图',[ACETYL,SETTING], []),
    'custom_volcano': ('ProMS · 自定义火山图',[field('data','已整理 FC/P 数据 CSV','.csv'),field('analysis','差异参数 CSV','.csv'),SETTING], []),
    'go_bubble': ('ProMS · GO 气泡图',[field('data','标准化 GO 绘图数据 CSV','.csv'),SETTING], []),
    'kegg_bubble': ('ProMS · KEGG 气泡图',[field('data','标准化 KEGG 绘图数据 CSV','.csv'),SETTING], []),
    'site_count': ('ProMS · 位点数量统计',[field('input','标准 ace.xlsx','.xlsx')], []),
    'site_volcano': ('ProMS · 位点火山图',[field('source','位点统计结果目录','folder'),SETTING], []),
    'external_venn': ('ProMS · 外部交集 Venn',[field('input_a','数据集 A','.xlsx|.csv|.tsv|.txt'),field('input_b','数据集 B','.xlsx|.csv|.tsv|.txt'),SETTING], []),
}
for kind, name in [('nine_quadrant','九象限图'),('gene_venn','基因交集'),('composition','组成图'),('de_bar','差异柱图'),('de_venn','差异 Venn')]:
    MODES[kind] = ('ProMS · '+name,[PROTEIN,ACETYL,SETTING],[])
for kind,name in [('coverage','酶覆盖图'),('scatter_protein','蛋白酶散点图'),('scatter_acetyl','乙酰化酶散点图')]:
    MODES[kind] = ('ProMS · '+name,[field('input','已整理输入表','.xlsx|.csv|.tsv|.txt'),SETTING],[])
for kind,name in [('generic_heatmap','通用热图'),('generic_mean_heatmap','通用均值热图'),('generic_venn','通用 Venn'),('generic_scatter','通用散点图'),('generic_bar','通用柱图')]:
    MODES[kind] = ('ProMS · '+name,[field('data','规范化绘图 CSV','.csv'),SETTING],[])


def manifest_hash(path):
    if path.is_file():
        return digest(path)
    if not path.is_dir():
        raise ValueError('输入路径不存在：'+str(path))
    h = hashlib.sha256()
    files = sorted(p for p in path.rglob('*') if p.is_file() and not p.is_symlink())
    if not files:
        raise ValueError('输入目录为空：'+str(path))
    for p in files:
        h.update(p.relative_to(path).as_posix().encode('utf8'))
        h.update(digest(p).encode('ascii'))
    return h.hexdigest()


def schemas():
    return [{'id':key,'name':value[0],'fields':value[1],'options':value[2]} for key,value in MODES.items()]


def prm_install(suite):
    base = suite / 'plugins' / 'prm-pass'
    version = (base / 'current.txt').read_text(encoding='utf8').strip()
    parent = base / 'releases' / version
    roots = [p.parent for p in parent.glob('*/engine.py')]
    if len(roots) != 1:
        raise ValueError('未找到唯一的 PRM PASS engine.py')
    return roots[0]


def r_command(mode, inputs, target):
    a = lambda k: str(inputs[k])
    if mode == 'acetyl_preprocess':
        return 'run_acetyl_preprocess.R',[a('input'),a('centered'),str(target)]
    if mode == 'acetyl_volcano':
        return 'run_acetyl_volcano.R',['--acetyl-dir',a('acetyl'),'--plot',a('settings')]
    if mode.endswith(('heatmap_six','heatmap_mean')) and not mode.startswith('generic'):
        dataset,kind=mode.split('_',1)
        return 'run_graph_matrix.R',['--kind',kind,'--dataset',dataset,'--source-dir',a(dataset),'--settings',a('settings')]
    if mode == 'custom_volcano':
        return 'run_custom_volcano.R',['--data',a('data'),'--analysis',a('analysis'),'--plot',a('settings')]
    if mode in ('go_bubble','kegg_bubble'):
        return 'run_graph_enrichment.R',['--kind',mode.split('_')[0],'--data',a('data'),'--settings',a('settings'),'--output-prefix',str(target/mode)]
    if mode == 'site_count':
        return 'run_graph_site.R',['--mode','count','--input',a('input')]
    if mode == 'site_volcano':
        return 'run_graph_site.R',['--mode','volcano','--source-dir',a('source'),'--settings',a('settings')]
    if mode == 'external_venn':
        return 'run_graph_external_venn.R',['--input-a',a('input_a'),'--input-b',a('input_b'),'--settings',a('settings')]
    if mode in ('nine_quadrant','gene_venn','composition','de_bar','de_venn'):
        return 'run_graph_joint.R',[mode,a('protein'),a('acetyl'),a('settings'),str(target)]
    if mode in ('coverage','scatter_protein','scatter_acetyl'):
        return 'run_graph_enzyme.R',['--kind',mode,'--input',a('input'),'--settings',a('settings')]
    if mode.startswith('generic_'):
        return 'run_generic_style.R',['--kind',mode,'--data',a('data'),'--settings',a('settings')]
    raise ValueError('未注册的执行模块')


def prepare(business, mode, files, options):
    if mode == 'prosearch':
        from .prosearch_task import prepare as prepare_search
        return prepare_search(business,files,options)
    if mode == 'diann':
        from .diann_task import prepare as prepare_diann
        return prepare_diann(business, files, options)
    if mode not in MODES:
        raise ValueError('未注册的业务模块')
    name, fields, _ = MODES[mode]
    if mode == 'prm' and options.get('template_id'):
        fields = [f for f in fields if f['key'] != 'preset']
    if set(files) != {f['key'] for f in fields}:
        raise ValueError('请填写该模块全部必选输入')
    paths = {k:Path(v).resolve() for k,v in files.items()}
    for spec in fields:
        p = paths[spec['key']]
        valid = p.is_dir() if spec['ext']=='folder' else p.is_file() and p.suffix.lower() in spec['ext'].split('|')
        if not local(p) or not valid:
            raise ValueError('输入格式不匹配：'+spec['label'])
    plan={'kind':mode,'name':name,'files':{k:str(v) for k,v in paths.items()},
          'stages':[mode],'options':{},'references':{},'snapshot_directories':[]}
    if mode == 'prosearch_targets':
        plan.update(engine='ProSearch PASS',module_root=str(business.suite),engine_sha256={},
                    sha256={k:digest(v) for k,v in paths.items()},reference_sha256={})
        return plan
    if mode == 'report':
        from .report_task import prepare as prepare_report
        return prepare_report(business, plan, paths['source'], options)
    cfg=read_json(business.config/'toolbox.json')
    if mode == 'proms_batch':
        executable=Path(cfg['tools']['proms-pass']['localDir'])
        install=executable.parent/'_internal'
        rscript=Path(cfg['engines']['rscript'])
        powershell=shutil.which('pwsh.exe') or shutil.which('powershell.exe')
        if not powershell or not executable.is_file() or not (install/'python313.dll').is_file():
            raise ValueError('完整批处理需要当前 ProMS PASS Windows Python 3.13 发行包')
        preset=read_json(paths['preset'])
        stages=preset.get('stages')
        if not isinstance(stages,list) or not stages: raise ValueError('分析预设未选择任何阶段')
        online=options.get('online') is True
        if 'david_enrichment' in stages and not online: raise ValueError('该预设含 DAVID 在线分析，请单独确认提交数据')
        design=preset.get('design_file','')
        references={}
        if design and not design.startswith('bundled:'):
            ref=Path(design).resolve()
            if not local(ref) or not ref.is_file(): raise ValueError('预设中的样本设计文件不可读')
            references['design']=str(ref)
        rows=table(paths['batch'])
        path_keys={'protein_file','ace_file','protein_centered_file','preprocess_dir','acetyl_dir','site_dir',
                   'external_file','external_file_2','enzyme_coverage_file','enzyme_points_file','enrichment_path',
                   'maxquant_dir','protein_maxquant_dir','acetyl_maxquant_dir','protein_result_dir','sample_map_file',
                   'foreground_file','background_file','protein_matrix_file','acetyl_matrix_file'}
        if not rows or any(not row.get('label') for row in rows): raise ValueError('批次 CSV 需要至少一行及明确比较名称')
        def capture(value):
            # Structured overrides can contain additional explicit local inputs.
            if isinstance(value,dict):
                return {k:capture(v) for k,v in value.items()}
            if isinstance(value,list):
                return [capture(v) for v in value]
            if isinstance(value,str) and Path(value).is_absolute():
                ref=Path(value).resolve()
                if not local(ref) or not ref.exists(): raise ValueError('批次引用不可读：'+value)
                references['ref_'+str(len(references))]=str(ref)
                return str(ref)
            return value
        for row in rows:
            for key, val in tuple(row.items()):
                if not key or val is None: raise ValueError('批次 CSV 列数不一致')
                if key in path_keys and val:
                    ref=Path(val).resolve()
                    if not local(ref) or not ref.exists(): raise ValueError('批次输入不存在：'+val)
                    references['ref_'+str(len(references))]=str(ref)
                    row[key]=str(ref)
                elif key in ('preparation_overrides','gene_set_inputs','matrix_inputs','matrix_files','graph_inputs') and val:
                    row[key]=json.dumps(capture(json.loads(val)),ensure_ascii=False)
        capture(preset)
        plan.update(engine=powershell,module_root=str(install),stages=stages,references=references,
                    options={'online':online,'rows':rows,'executable':str(executable),'rscript':str(rscript)})
        code=[executable,install/'python313.dll',rscript,*((install/'R').glob('*.R')),*((install/'scripts').glob('*.R'))]
    elif mode == 'maxquant':
        command=paths.pop('command')
        if command.name.casefold()!='maxquantcmd.exe': raise ValueError('请选择 MaxQuantCmd.exe')
        xml=ET.parse(paths['mqpar']).getroot()
        if xml.tag!='MaxQuantParams': raise ValueError('无效 mqpar.xml')
        if (xml.findtext('sendEmail') or '').lower()=='true':
            raise ValueError('请在 mqpar 中关闭邮件通知')
        version=xml.findtext('maxQuantVersion')
        version_reader=shutil.which('powershell.exe') or shutil.which('pwsh.exe')
        check=subprocess.run([version_reader,'-NoProfile','-Command',
                              '(Get-Item -LiteralPath $env:PASS_MQ_CMD).VersionInfo.FileVersion'],
                             env={**os.environ,'PASS_MQ_CMD':str(command)},capture_output=True,
                             text=True,creationflags=subprocess.CREATE_NO_WINDOW)
        if check.returncode or check.stdout.strip()!=version:
            raise ValueError('mqpar 与 MaxQuantCmd 的版本不一致')
        references={}
        for i,node in enumerate(xml.findall('./filePaths/string')):
            p=Path(node.text or '').resolve()
            if not local(p) or not p.exists(): raise ValueError('MaxQuant 原始样本不存在')
            references[f'raw_{i+1}']=str(p)
        for i,node in enumerate(xml.findall('.//fastaFilePath')):
            p=Path(node.text or '').resolve()
            if not local(p) or not p.is_file(): raise ValueError('MaxQuant FASTA 不存在')
            references[f'fasta_{i+1}']=str(p)
        if not any(k.startswith('raw_') for k in references) or not any(k.startswith('fasta_') for k in references):
            raise ValueError('mqpar 缺少样本或 FASTA')
        if xml.findtext('pluginFolder') or xml.findtext('andromeda20AltModelPath') or xml.findtext('intensityPredictionFolder'):
            raise ValueError('自定义插件或预测模型路径需在原生 MaxQuant 中执行')
        plan.update(files={k:str(v) for k,v in paths.items()},engine=str(command),
                    module_root=str(command.parent),options={'version':version,'original_xml':str(paths['mqpar'])},
                    references=references)
        code=[command,*command.parent.glob('MaxQuantCmd.*'),*command.parent.glob('MaxQuantLib*.dll')]
    elif mode == 'fragpipe':
        engine=Path(cfg['engines']['fragpipe'])
        java=engine/'jre'/'bin'/'java.exe'
        jar=engine/'lib'/'fragpipe-24.0.jar'
        if not java.is_file() or not jar.is_file():
            raise ValueError('需配置 FragPipe 24.0 安装目录')
        threads=int(options.get('threads') or 0)
        ram=int(options.get('ram') or 0)
        if not 1<=threads<=(os.cpu_count() or 1) or not 1<=ram<=1024:
            raise ValueError('线程数或内存大小无效')
        workflow=paths['workflow'].read_text(encoding='utf-8-sig')
        db=re.search(r'^database\.db-path=(.+)$',workflow,re.M)
        if not db: raise ValueError('workflow 未声明 FASTA')
        fasta=Path(db.group(1).strip().replace(r'\:',':').replace(r'\\','\\')).resolve()
        if not local(fasta) or not fasta.is_file(): raise ValueError('workflow FASTA 不存在')
        raw=[]
        with paths['manifest'].open(encoding='utf-8-sig',newline='') as stream:
            for row in csv.reader(stream,delimiter='\t'):
                if len(row)!=4 or not row[1] or not row[2].isdigit():
                    raise ValueError('FragPipe manifest 必须为四列：原始文件、实验、重复、数据类型')
                p=Path(row[0]).resolve()
                if not local(p) or not p.exists(): raise ValueError('原始文件不存在：'+row[0])
                raw.append(p)
        if not raw or len(set(raw))!=len(raw): raise ValueError('样本清单为空或重复')
        plan.update(engine=str(java),module_root=str(engine),options={'threads':threads,'ram':ram,'dry_run':options.get('dry_run') is True},
                    references={'fasta':str(fasta),**{f'raw_{i+1}':str(p) for i,p in enumerate(raw)}})
        code=[java,jar]
    elif mode == 'prm':
        install=prm_install(business.suite)
        python=business.suite/'runtime'/'python312'/'python.exe'
        skyline=Path(cfg['engines']['skyline'])
        if not python.is_file() or not skyline.is_file(): raise ValueError('共享 Python 或 SkylineCmd 不可用')
        sample=paths.pop('samples')
        samples=[sample] if sample.suffix.lower()=='.d' else sorted(p for p in sample.iterdir() if p.is_dir() and p.suffix.lower()=='.d')
        if not samples or any(not (p/'analysis.tdf').is_file() or not (p/'analysis.tdf_bin').is_file() for p in samples):
            raise ValueError('请选择完整的 Bruker .d 样本目录')
        from .prm_task import preset_options, probe
        settings = (preset_options(read_json(paths['preset'])) if 'preset' in paths
                    else {'template_id':options['template_id']})
        plan.update(files={k:str(v) for k,v in paths.items()}, engine=str(python),module_root=str(install),
                    options=settings,references={
                    'skyline':str(skyline),'templates':str(install/'data'/'templates'),
                    **{f'raw_{i+1}':str(p) for i,p in enumerate(samples)}})
        plan['prm_preview'] = probe(business.suite, plan)
        code=[business.suite/'plugins'/'prm-pass'/'current.txt',python,skyline,*install.glob('*.py'),*install.glob('*.sky'),*install.glob('*.skyr')]
        code += [p for p in (install/'assets').rglob('*') if p.is_file()]
    else:
        install=Path(cfg['tools']['proms-pass']['localDir']).parent/'_internal'
        rscript=Path(cfg['engines']['rscript'])
        script,_=r_command(mode,paths,Path('output'))
        if not rscript.is_file() or not (install/'scripts'/script).is_file(): raise ValueError('ProMS R 模块未安装')
        plan.update(engine=str(rscript),module_root=str(install),snapshot_directories=[k for k,p in paths.items() if p.is_dir()])
        code=[rscript,install/'scripts'/script,*((install/'R').glob('*.R'))]
    plan['sha256']={k:manifest_hash(Path(v)) for k,v in plan['files'].items()}
    plan['reference_sha256']={k:manifest_hash(Path(v)) for k,v in plan['references'].items()}
    plan['engine_sha256']={str(p):digest(p) for p in code}
    return plan


def verify(plan):
    for group, hashes in [('files','sha256'),('references','reference_sha256')]:
        for k, path in plan.get(group,{}).items():
            if manifest_hash(Path(path))!=plan[hashes][k]:
                raise ValueError('输入快照已变更：'+k)

def extract_embedded(executable, target):
    """Read the installed PyInstaller archive without starting the desktop."""
    data=Path(executable).read_bytes()
    cookie=struct.Struct('!8sIIII64s')
    position=data.rfind(b'MEI\x0c\x0b\x0a\x0b\x0e')
    if position<0: raise ValueError('ProMS 可执行程序不含支持的 Python 归档')
    _,length,offset,size,version,_=cookie.unpack_from(data,position)
    if version!=313: raise ValueError('ProMS 运行时版本变化，需重新验证桥接')
    start=position+cookie.size-length
    toc=data[start+offset:start+offset+size]
    entry=struct.Struct('!IIIIBc')
    cursor=0
    extracted=set()
    while cursor<len(toc):
        length,at,n,original,compressed,kind=entry.unpack_from(toc,cursor)
        if length<entry.size: raise ValueError('无效的 Python 归档')
        name=toc[cursor+entry.size:cursor+length].rstrip(b'\0').decode('utf8')
        if name in ('PYZ.pyz','struct'):
            content=data[start+at:start+at+n]
            if compressed: content=zlib.decompress(content)
            if len(content)!=original: raise ValueError('归档长度校验失败')
            (target/('proms.pyz' if name=='PYZ.pyz' else 'struct.bin')).write_bytes(content)
            extracted.add(name)
        cursor+=length
    if extracted!={'PYZ.pyz','struct'}: raise ValueError('找不到 ProMS Python 模块')


def run(root, plan, log):
    verify(plan)
    mode=plan['kind']
    if mode in ('prosearch','prosearch_targets'):
        from .prosearch_task import run as run_search, export_targets
        return (run_search(root,plan,log) if mode=='prosearch' else export_targets(root,plan))
    if mode == 'diann':
        from .diann_task import run as run_diann
        return run_diann(root, plan, log)
    if mode == 'report':
        from .report_task import run as run_report
        return run_report(root, plan, log)
    target=root/'result'
    target.mkdir()
    inputs_dir=root/'inputs'
    inputs_dir.mkdir()
    snapshots={}
    for key, value in plan['files'].items():
        src=Path(value)
        dst=inputs_dir/(key+src.suffix if src.is_file() else key)
        if src.is_dir(): shutil.copytree(src,dst)
        else: shutil.copyfile(src,dst)
        if manifest_hash(dst)!=plan['sha256'][key]: raise ValueError('复制输入校验失败')
        snapshots[key]=dst
    install=Path(plan['module_root'])
    env=dict(os.environ)
    for key in ('PROMS_PASS_RUN_DIR','PROMS_PASS_PATH_MAP'): env.pop(key,None)
    if mode=='proms_batch':
        bridge=Path(__file__).resolve().parents[1]/'frontend'/'ai'
        extract_embedded(plan['options']['executable'],inputs_dir)
        cfg={'internal':str(install),'executable':plan['options']['executable'],'rscript':plan['options']['rscript'],
             'output':str(target),'preset':str(snapshots['preset']),'rows':plan['options']['rows'],
             'design':plan['references'].get('design',''),'online':plan['options']['online'],
             'user_preferences':str(Path(os.environ.get('LOCALAPPDATA',''))/'ProMS PASS Portable'/'user-preferences.json')}
        request_file=inputs_dir/'request.json'
        save_json(request_file,cfg)
        args=[plan['engine'],'-NoProfile','-File',str(bridge/'proms_native.ps1'),str(request_file),
              str(bridge/'proms_boot.py'),str(bridge/'proms_batch.py')]
        cwd=inputs_dir
    elif mode=='maxquant':
        xml=ET.parse(snapshots['mqpar'])
        raw_dir=target/'raw'
        raw_dir.mkdir()
        for index,node in enumerate(xml.getroot().findall('./filePaths/string'),1):
            source=Path(plan['references'][f'raw_{index}'])
            destination=raw_dir/str(index)/source.name
            destination.parent.mkdir()
            if source.is_dir(): shutil.copytree(source,destination)
            else: shutil.copyfile(source,destination)
            if manifest_hash(destination)!=plan['reference_sha256'][f'raw_{index}']:
                raise ValueError('MaxQuant 样本快照校验失败')
            node.text=str(destination)
        for index,node in enumerate(xml.getroot().findall('.//fastaFilePath'),1):
            node.text=plan['references'][f'fasta_{index}']
        paths={'fixedSearchFolder':target/'search','fixedCombinedFolder':target/'combined',
               'customTxtFolder':target/'combined'/'txt'}
        for name,path in paths.items():
            node=xml.getroot().find(name)
            if node is not None: node.text=str(path)
        effective=inputs_dir/'effective-mqpar.xml'
        xml.write(effective,encoding='utf-8',xml_declaration=True)
        args=[plan['engine'],str(effective)]
        cwd=target
    elif mode=='fragpipe':
        args=[plan['engine'],'-Dfile.encoding=UTF-8','-cp',str(install/'lib'/'*'),'org.nesvilab.fragpipe.FragPipeMain',
              '--headless','--workflow',str(snapshots['workflow']),'--manifest',str(snapshots['manifest']),
              '--workdir',str(target),'--threads',str(plan['options']['threads']),'--ram',str(plan['options']['ram'])]
        if plan['options']['dry_run']: args.append('--dry-run')
        cwd=install
    elif mode=='prm':
        bridge=Path(__file__).resolve().parents[1]/'frontend'/'ai'/'prm_bridge.py'
        request={'install':str(install),'target':str(target),'schedule':str(snapshots['schedule']),
                 'references':plan['references'],'options':plan['options']}
        request_file=inputs_dir/'request.json'
        save_json(request_file,request)
        args=[plan['engine'],str(bridge),str(request_file)]
        cwd=root
        env['PYTHONUTF8']='1'
        env['PYTHONDONTWRITEBYTECODE']='1'
    else:
        script,params=r_command(mode,snapshots,target)
        args=[plan['engine'],str(install/'scripts'/script),*params]
        cwd=install
        env['PROMS_PASS_RUN_DIR']=str(target)
    plan['command']=args
    save_json(root/'ai-run.json',plan)
    proc=subprocess.run(args,cwd=cwd,env=env,stdout=log,stderr=subprocess.STDOUT,
                        stdin=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)
    plan['exit_code']=proc.returncode
    if mode == 'prm' and proc.returncode:
        receipt = target/'bridge-result.json'
        if receipt.is_file():
            raise ValueError(read_json(receipt).get('error') or 'PRM 执行失败')
        raise ValueError('PRM 执行失败，请查看任务目录中的 execution.log')
    if proc.returncode: raise ValueError(f'{mode} 执行失败，退出码 {proc.returncode}')
    if mode=='proms_batch':
        receipt=read_json(target/'batch-receipt.json')
        if receipt['status']!='complete': raise ValueError('ProMS 批次未全部完成')
        plan['native_result']=receipt['folder']
    elif mode=='maxquant':
        if not any(target.rglob('proteinGroups.txt')):
            raise ValueError('MaxQuant 未输出 proteinGroups.txt，请检查运行日志')
    elif mode=='fragpipe':
        if not plan['options']['dry_run'] and not any(p.is_file() for p in target.rglob('*.tsv')):
            raise ValueError('FragPipe 未生成可识别结果表')
        plan['verification']='dry-run' if plan['options']['dry_run'] else 'FragPipe exit 0 + TSV output'
    elif mode=='prm':
        receipt=read_json(target/'bridge-result.json')
        from .prm_task import summarize
        plan['prm_summary'] = summarize(target, receipt)
        plan['native_result']=receipt['folder']
    elif mode in ('go_bubble','kegg_bubble'):
        if not (target/(mode+'.png')).is_file() or not (target/(mode+'.pdf')).is_file(): raise ValueError('富集图输出缺失')
    else:
        metrics={r['key']:r['value'] for r in table(target/'run_info.tsv','\t')}
        if metrics.get('status')!='complete': raise ValueError('模块完成清单缺失')
    verify(plan)
    plan['output_sha256']={str(p.relative_to(root)):digest(p) for p in target.rglob('*')
                           if p.is_file() and p.suffix.lower() in ('.csv','.tsv','.xlsx','.pdf','.svg','.png','.json')}
