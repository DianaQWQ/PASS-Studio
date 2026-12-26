"""Analysis/plot navigation and isolated drafts, using registered runners only."""
import copy,hashlib,json
from app.proteomics import PipelineError
from app.desktop_workspace import workspace_key,save_project_draft,recipe,attempt_records
from app.desktop_custom import module_catalog,shape
from app.matrix_input import SAMPLE_QC_KINDS

def families():
    result=[]
    for key,label in [('pca','PCA'),('pearson','Pearson'),('rsd','RSD'),('intensity_boxplot','样本强度箱线图'),('sample_detection','样本检出数柱状图'),('heatmap','矩阵热图'),('mean_heatmap','分组均值热图'),('volcano','火山图'),('venn','Venn'),('scatter','散点图'),('bar','柱状图')]:
        old={'heatmap':'heatmap_six','mean_heatmap':'heatmap_mean'}.get(key,key)
        variants=[] if key in SAMPLE_QC_KINDS else ['generic_'+key,'generic_'+key+':library']
        if key in {'pca','pearson','rsd','heatmap','mean_heatmap',*SAMPLE_QC_KINDS}:variants += [p+old+s for p in ('protein_','acetyl_') for s in ('',':file')]
        if key=='volcano':variants+=['volcano','volcano:file','acetyl_volcano','acetyl_volcano:file']
        if key=='venn':variants+=['external_venn','external_venn:library']
        result.append({'key':key,'label':label,'group':'探索性绘图' if key in {'pca','pearson','rsd',*SAMPLE_QC_KINDS} else '通用绘图','variants':variants})
    used={k for f in result for k in f['variants']}
    result += [{'key':m['key'],'label':m['label'],'group':'富集结果绘图' if m['key'] in {'go_bubble','kegg_bubble'} else '专项图','variants':[m['key'],m['key']+':library']} for m in module_catalog('all') if m['key'] not in used|{'david_enrichment','site_count'}]
    return result

def validate(v):
    if not isinstance(v,dict) or v.get('schema_version')!=1 or set(v)-{'schema_version','module','sources','values','results'}:raise PipelineError('新版工作区草稿无法转换；原文保留。')
    if not isinstance(v.get('values'),dict) or not isinstance(v.get('sources'),dict) or not isinstance(v.get('results',{}),dict):raise PipelineError('新版工作区草稿字段无法转换，原文保留。')
    for slot,entry in v.get('values',{}).items():
        shape({'module':entry['module'],'modules':{entry['module']:entry['value']}})
        if slot.split(':')[0]!=entry['module']:raise PipelineError('来源草稿与运行器不一致，原文保留。')
    allowed={f['key']:f['variants'] for f in families()}
    allowed.update(david_enrichment=['david_enrichment','david_enrichment:result'],site_count=['site_count'])
    if v.get('module') not in allowed or any(key not in allowed or value not in allowed[key] for key,value in v['sources'].items()):raise PipelineError('模块或数据来源无法转换，原文保留。')
    result=copy.deepcopy(v);result['results']=attempt_records(v.get('results',{}))
    return result

def dispatch(state,action,v):
    page=v.get('page','plot')
    if page not in {'plot','analysis'}:raise PipelineError('未知工作区。')
    path=state.settings_path.with_name(state.settings_path.stem+'-separated-'+page+'.json')
    if action=='restore-workflow':
        if page!='plot':raise PipelineError('历史绘图配置须在绘图页恢复。')
        old=recipe(v['config'] if 'config' in v else state.task_config({'task':v['task']}))
        if old['mode']!='graph':raise PipelineError('此配置属于数据分析页。')
        catalog=dispatch(state,'catalog',{'page':'plot'})
        if catalog['draft_error']:raise PipelineError(catalog['draft_error'])
        draft=catalog['draft']
        for chart in old['charts']:
            key=('acetyl_volcano' if old['dataset']=='acetyl' else 'volcano') if chart=='volcano' else old['dataset']+'_'+chart
            settings=copy.deepcopy(old['graph_settings'].get(chart,{}))
            external=settings.get('matrix_source')=='自定义文件' or old['source'].lower().endswith(('.xlsx','.csv','.tsv','.txt'))
            slot=key+':file' if external else key
            field=old['dataset']+'_matrix_file' if external and chart!='volcano' else 'acetyl_dir' if old['dataset']=='acetyl' else 'preprocess_dir'
            entry={'module':key,'value':{'inputs':{field:old['source']},'settings':settings}}
            shape({'module':key,'modules':{key:entry['value']}})
            family=next(f for f in families() if slot in f['variants'])
            draft['values'][slot]=entry;draft['sources'][family['key']]=slot;draft['module']=family['key']
        return dispatch(state,'draft',{'page':'plot','config':draft,'workspace':v['workspace']})
    if action=='catalog':
        modules=module_catalog('all');old1=state.custom.catalog({'scope':'general'});old2=state.custom.catalog({'scope':'omics'})
        draft={'schema_version':1,'module':'pca' if page=='plot' else 'david_enrichment','sources':{},'values':{},'results':{}}
        for old in (old1,old2):
            for key,value in old['draft']['modules'].items():draft['values'][key]={'module':key,'value':value}
        if page=='plot':
            previous=old1['draft']['module']
            family=next((f for f in families() if previous in f['variants']),None)
            if family:draft.update(module=family['key'],sources={family['key']:previous})
        error=old1['draft_error'] or old2['draft_error'];notes=[];has_project=False
        if path.is_file():
            try:has_project=workspace_key(state.settings) in json.loads(path.read_text(encoding='utf-8'))['projects']
            except (OSError,ValueError,KeyError,TypeError) as exc:error='原草稿保留，停止自动保存：'+str(exc)
        if not has_project and page=='plot':
            try:
                old=state._drafts().get(workspace_key(state.settings))
                if old and old.get('mode')=='graph':
                    for chart in old.get('charts',[]):
                        key=('acetyl_volcano' if old['dataset']=='acetyl' else 'volcano') if chart=='volcano' else old['dataset']+'_'+chart
                        settings=copy.deepcopy(old.get('graph_settings',{}).get(chart,{}))
                        external=settings.get('matrix_source')=='自定义文件' or str(old.get('source','')).lower().endswith(('.xlsx','.csv','.tsv','.txt'))
                        slot=key+':file' if external else key
                        field=(old['dataset']+'_matrix_file') if external and chart!='volcano' else 'acetyl_dir' if old['dataset']=='acetyl' else 'preprocess_dir'
                        entry={'module':key,'value':{'inputs':{field:old.get('source','')},'settings':settings}}
                        shape({'module':key,'modules':{key:entry['value']}})
                        draft['values'].setdefault(slot,entry)
                        family=next(f for f in families() if slot in f['variants'])
                        draft['sources'][family['key']]=slot;draft['module']=family['key']
                    notes.append('已将旧分析草稿中的绘图配置迁移到对应图形和来源；原文件保留。')
            except (OSError,ValueError,TypeError,KeyError,StopIteration,PipelineError) as exc:error='旧绘图草稿无法完整转换，原文保留，停止自动保存：'+str(exc)
        if path.is_file():
            try:draft=validate(json.loads(path.read_text(encoding='utf-8'))['projects'].get(workspace_key(state.settings),draft))
            except (ValueError,TypeError,KeyError,PipelineError) as exc:error='原草稿保留，停止自动保存：'+str(exc)
        return {**old2,'modules':modules,'families':families(),'draft':draft,'draft_error':error,'migration_notes':notes}
    if action=='draft':
        config=validate(v['config'])
        if any(v['workspace'].get(k)!=state.settings[k] for k in ('project','results_root')):raise PipelineError('项目已切换，未保存。')
        save_project_draft(path,workspace_key(state.settings),config,validate,bool(v.get('reset')));return {'saved':True}
    raise PipelineError('未知新版工作区操作。')

def david_result_preview(value):
    from app.david_inputs import select_table,apply_file
    s=value['settings'];inputs=value['inputs'];dataset=s.get('dataset','protein');path=inputs.get('preprocess_dir' if dataset=='protein' else 'acetyl_dir','')
    directions=('up','down') if s.get('direction')=='both' else (s.get('direction','up'),)
    rows=[];prepared=[];counts={};sheets={}
    for direction in directions:
        fore=select_table(path,dataset,direction,s.get('id_type','REFSEQ_PROTEIN'),loc_policy=s.get('loc_policy','keep'))
        back=None
        if s.get('background_mode','david')!='david':
            back=select_table(path,dataset,direction,s.get('id_type','REFSEQ_PROTEIN'),background=True,loc_policy=s.get('loc_policy','keep'))
            if s['background_mode']=='file':
                back = apply_file(
                    back, inputs.get('background_file') or s.get('background_file', ''),
                    s.get('loc_policy', 'keep'), allow_external_ids=True,
                )
        if back and {x.casefold() for x in fore.genes}-{x.casefold() for x in back.genes}:raise PipelineError('前景有编号不在背景内，未提交。')
        if fore.source_species and fore.source_species!=s.get('species'):raise PipelineError('所选物种与来源物种不一致。')
        prepared.append([direction,list(fore.genes),list(back.genes) if back else None,fore.source_sha256])
        from collections import Counter
        counts[direction]={'foreground':dict(Counter(r['decision'] for r in fore.audit)),'background':dict(Counter(r['decision'] for r in back.audit)) if back else {}}
        sheets[direction]={'foreground':fore.sheet,'background':back.sheet if back else 'DAVID 默认背景'}
        rows += [[direction,'前景',x] for x in fore.genes]
        if back:rows += [[direction,'背景',x] for x in back.genes]
    signature=hashlib.sha256(json.dumps(prepared,ensure_ascii=False).encode()).hexdigest()
    return {'valid':True,'summary':f'实际提交列表共 {len(rows)} 项；请核对后确认联网。','details':{'来源工作表':json.dumps(sheets,ensure_ascii=False),'导入与过滤决定':json.dumps(counts,ensure_ascii=False)},'columns':['方向','集合','实际编号'],'rows':rows,'selection_signature':signature}
