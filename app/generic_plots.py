"""Dataset-independent plots. No omics resolver, annotation or differential filter.

The original omics runners remain unchanged. These adapters use the existing
table reader, numeric FC conversion, Pearson kernel and task/output contracts.
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
from pathlib import Path

import numpy as np

from app.graphs import GraphSpec, GraphParameter as P
from app.proteomics import PipelineError, RunResult
from app.output_paths import output_session, new_run_dir

MATRIX_KEYS = {'generic_pca', 'generic_pearson', 'generic_rsd', 'generic_heatmap', 'generic_mean_heatmap'}
LABELS = {'generic_pca':'PCA 主成分图', 'generic_pearson':'Pearson 相关图',
          'generic_rsd':'RSD 分布图', 'generic_heatmap':'矩阵热图',
          'generic_mean_heatmap':'分组均值热图', 'generic_volcano':'火山图',
          'generic_venn':'集合 Venn 图', 'generic_scatter':'散点图', 'generic_bar':'柱状图'}


def catalog():
    common = (P('title','图标题',''), P('width_in','宽度（英寸）','7',kind='number',minimum=2,maximum=30),
              P('height_in','高度（英寸）','5',kind='number',minimum=2,maximum=30),
              P('dpi','PNG 分辨率','200',kind='integer',minimum=72,maximum=600))
    table = (P('input_sheet','工作表',''),P('header_row','表头行','1',kind='integer',minimum=1,maximum=100),
             P('id_column','编号列',''),P('label_column','标签列',''))
    result=[]
    for key, label in LABELS.items():
        if key in MATRIX_KEYS:
            params=table+(P('samples','样本配置','[]'),
                          P('transform','数值变换','无',('无','log2')),
                          P('standardize','PCA 特征标准化','是',('是','否')),
                          P('row_scale','热图行标准化','无',('无','Z-score')))
            description='行是条目，列是样本；自行选择样本数、名称、任意分组和顺序。'
            group='矩阵'
        elif key=='generic_volcano':
            params=table+(P('fc_column','FC 列',''),P('p_column','P 值列',''),
                          P('fc_scale','FC 尺度','FC',('FC','log2FC')),
                          P('fc_comparison','输入方向','实验组/对照组',('实验组/对照组','对照组/实验组')),
                          P('custom_up_fc','正向 FC 阈值','1.5'),P('custom_down_fc','负向 FC 阈值','0.667'),
                          P('custom_p_threshold','P 值阈值','0.05'))
            description='读取已有 FC/P 表，仅绘图，不计算差异检验。'
            group='表格'
        elif key=='generic_venn':
            params=tuple(p for role in ('a','b') for p in (P('sheet_'+role,'工作表',''),
                         P('header_row_'+role,'表头行','1',kind='integer',minimum=1,maximum=100),
                         P('column_'+role,'编号列',''),P('label_'+role,'集合名称','Set '+role.upper())))
            description='比较两个编号集合；仅去首尾空白、去重，区分大小写，不转换编号。'
            group='集合'
        else:
            params=table+(P('x_column','X 列',''),P('y_column','Y 列',''),)
            description='选择普通表格的坐标和标签列；直接绘制输入数值，不进行检验或汇总。'
            group='表格'
        result.append(GraphSpec(key,label,'external_pair' if key=='generic_venn' else 'external',
                                description,params+common,group))
    return tuple(result)


def defaults(key, supplied=None):
    spec=next((g for g in catalog() if g.key==key),None)
    if spec is None: raise PipelineError('未知通用绘图模块。')
    supplied=supplied or {}
    if set(supplied)-{p.key for p in spec.parameters}: raise PipelineError('存在无法转换的通用绘图参数，请修正原设置。')
    try: return {p.key:p.validate(supplied.get(p.key,p.default)) for p in spec.parameters}
    except ValueError as exc: raise PipelineError(str(exc)) from exc


def checkpoint(cancel_event):
    if cancel_event is not None and cancel_event.is_set(): raise PipelineError('本次绘图已取消。')


def digest(path):
    with Path(path).open('rb') as stream: return hashlib.file_digest(stream,'sha256').hexdigest()


def read_table(path, sheet, header):
    from app.david_custom import inspect_source
    data=inspect_source({'path':str(path),'sheet':sheet,'header_row':int(header),'has_header':True})
    if data['needs_sheet']: raise PipelineError('请选择工作表。')
    headers=[c.split(': ',1)[1] for c in data['columns']]
    if len(set(headers))!=len(headers): raise PipelineError('表头包含重复列名，请修正后再选列。')
    data['headers']=headers
    return data


def column(table, name, required=True):
    if not name and not required: return None
    if name not in table['headers']: raise PipelineError('请选择有效列：'+str(name))
    return table['headers'].index(name)


def numeric(raw, row, name):
    text=str(raw if raw is not None else '').strip()
    if text.lower() in {'','na','n/a','nan','null'}: return math.nan
    try: value=float(text)
    except (ValueError,TypeError) as exc: raise PipelineError(f'第 {row} 行 {name} 不是数值。') from exc
    if not math.isfinite(value): raise PipelineError(f'第 {row} 行 {name} 不是有限数值。')
    return value


def matrix(path, s, cancel_event=None):
    table=read_table(path,s['input_sheet'],s['header_row'])
    ii=column(table,s['id_column'],False);li=column(table,s['label_column'],False)
    try:
        samples=json.loads(s['samples'])
        if not isinstance(samples,list) or len(samples)<2: raise ValueError('至少选择两个样本列')
        for sample in samples:
            if not isinstance(sample,dict) or set(sample)-{'column','sample','group','order'}: raise ValueError('样本字段无效')
            if not sample.get('sample','').strip(): raise ValueError('样本名称不能为空')
            order=float(sample.get('order',''))
            if not order.is_integer() or order<1: raise ValueError('样本顺序须为正整数')
            sample['order']=int(order)
            sample['sample']=sample['sample'].strip()
        if any(len({x[k] for x in samples})!=len(samples) for k in ('column','sample','order')): raise ValueError('样本列、名称和顺序不能重复')
        samples=sorted(samples,key=lambda x:float(x['order']))
    except (ValueError,TypeError,KeyError) as exc: raise PipelineError('样本配置需要修正：'+str(exc)) from exc
    indices=[column(table,x['column']) for x in samples]
    if ii in indices or li in indices: raise PipelineError('编号/标签列不能同时作为样本数值列。')
    ids=[];labels=[];rows=[];audit=[]
    for number,row in table['rows']:
        checkpoint(cancel_event)
        if not any(str(v if v is not None else '').strip() for v in row): continue
        values=[numeric(row[i],number,table['headers'][i]) for i in indices]
        if s['transform']=='log2':
            if any(math.isfinite(v) and v<=0 for v in values): raise PipelineError(f'第 {number} 行含非正数，不能进行 log2；请修改尺度设置。')
            values=[math.log2(v) if math.isfinite(v) else v for v in values]
        identifier=str(row[ii] if ii is not None and row[ii] is not None else f'row_{number}').strip()
        label=str(row[li] if li is not None and row[li] is not None else identifier)
        ids.append(identifier);labels.append(label);rows.append(values);audit.append([number,identifier,label,*values])
    if not rows: raise PipelineError('没有可绘制的矩阵行。')
    return {'matrix':np.array(rows,dtype=float),'samples':samples,'ids':ids,'labels':labels,
            'columns':['原始行','编号','标签',*[x['sample'] for x in samples]],'rows':audit}


def prepare(key, inputs, supplied, cancel_event=None):
    s=defaults(key,supplied);path=Path(inputs.get('external_file','')).expanduser().resolve()
    if not path.is_file(): raise PipelineError('请选择输入文件。')
    hashes={str(path):digest(path)}
    if key in MATRIX_KEYS:
        data=matrix(path,s,cancel_event);a=data['matrix'];samples=data['samples']
        groups=list(dict.fromkeys(x.get('group','').strip() for x in samples))
        if key in {'generic_rsd','generic_mean_heatmap'} and '' in groups: raise PipelineError('请为每个样本填写分组。')
        if key=='generic_rsd':
            if s['transform']!='无': raise PipelineError('RSD 使用输入原值，请将数值变换设为无。')
            values=[];omitted={}
            for group in groups:
                cols=[i for i,x in enumerate(samples) if x.get('group','').strip()==group]
                if len(cols)<2: raise PipelineError('RSD 每组至少需要两个样本：'+group)
                block=a[:,cols];keep=np.all(np.isfinite(block)&(block>0),axis=1)
                v=np.std(block[keep],axis=1,ddof=1)/np.mean(block[keep],axis=1)*100
                if not len(v): raise PipelineError('分组没有完整正值行用于 RSD：'+group)
                values.append(v);omitted[group]=int((~keep).sum())
            data.update(plot=values,groups=groups,omitted=omitted)
        elif key=='generic_pca':
            keep=np.sum(np.isfinite(a),axis=1)>=2
            b=a[keep].copy()
            if not len(b): raise PipelineError('PCA 每个条目至少需要两个有效数值。')
            missing=~np.isfinite(b);b[missing]=np.broadcast_to(np.nanmean(b,axis=1)[:,None],b.shape)[missing]
            deviations=np.std(b,axis=1,ddof=1);vary=deviations>0;b=b[vary]
            if b.shape[0]<2: raise PipelineError('PCA 至少需要两个非恒定条目。')
            b=b-np.mean(b,axis=1)[:,None]
            if s['standardize']=='是': b/=deviations[vary,None]
            u,d,vt=np.linalg.svd(b.T,full_matrices=False)
            if len(d)<2 or np.sum(d*d)==0: raise PipelineError('矩阵无法生成两个主成分。')
            data.update(plot=u[:,:2]*d[:2],variance=d*d/np.sum(d*d),retained=int(vary.sum()),imputed=int(missing[vary].sum()))
        elif key=='generic_pearson':
            from app.pearson_compute import _pairwise_pearson
            corr=np.empty((a.shape[1],a.shape[1]));counts=np.zeros_like(corr,dtype=int)
            for i in range(a.shape[1]):
                checkpoint(cancel_event)
                for j in range(a.shape[1]): corr[i,j],counts[i,j]=_pairwise_pearson(a,i,j)
            if not np.isfinite(corr).any(): raise PipelineError('没有足够的非恒定成对数值用于 Pearson 相关。')
            data.update(plot=corr,pair_counts=counts)
        else:
            if not np.all(np.isfinite(a)): raise PipelineError('热图存在缺失值，请修正输入；不会静默填补。')
            names=[x['sample'] for x in samples]
            if key=='generic_mean_heatmap':
                a=np.column_stack([a[:,[i for i,x in enumerate(samples) if x['group'].strip()==g]].mean(axis=1) for g in groups]);names=groups
            if s['row_scale']=='Z-score':
                sd=a.std(axis=1,ddof=1)
                if np.any(sd==0): raise PipelineError('存在恒定行，无法做行 Z-score；请关闭标准化或修正输入。')
                a=(a-a.mean(axis=1)[:,None])/sd[:,None]
            data.update(plot=a,plot_columns=names)
        data['summary']=f"读取 {a.shape[0]} 行，{len(samples)} 个样本；分组 {len([g for g in groups if g])} 个。未进行差异筛选。"
    elif key=='generic_volcano':
        from app.graph_custom_volcano import read_custom_volcano,custom_thresholds
        if not s['fc_column'] or not s['p_column']: raise PipelineError('请明确选择 FC 和 P 值列。')
        parsed=read_custom_volcano(path,'protein',{**s,'gene_column':s['label_column']},cancel_event,explicit_columns=True)
        thresholds=custom_thresholds(s)
        data={'parsed':parsed,'thresholds':thresholds,'columns':['原始行','编号','标签','FC','P'],
              'rows':[[r['input_excel_row'],r['protein_accession'],r['gene'],r['fc'],r['p_value']] for r in parsed['data']],
              'summary':f"绘制 {len(parsed['data'])} 行，未绘制 {len(parsed['audit'])-len(parsed['data'])} 行；不进行差异检验。"}
    elif key=='generic_venn':
        sets=[];rows=[];counts={}
        for role in ('a','b'):
            own=path if role=='a' else Path(inputs.get('external_file_2','')).expanduser().resolve()
            if not own.is_file(): raise PipelineError('请选择第二个集合文件。')
            hashes[str(own)]=digest(own);t=read_table(own,s['sheet_'+role],s['header_row_'+role]);idx=column(t,s['column_'+role])
            raw=[str(row[idx]).strip() for _,row in t['rows'] if row[idx] is not None and str(row[idx]).strip()]
            ids=set(raw)
            if not ids: raise PipelineError('集合不能为空：'+role.upper())
            sets.append(ids);counts[role]={'nonempty':len(raw),'unique':len(ids),'duplicates':len(raw)-len(ids)}
        for identifier in sorted(sets[0]|sets[1]): rows.append([identifier,identifier in sets[0],identifier in sets[1]])
        data={'sets':sets,'columns':['编号',s['label_a'],s['label_b']],'rows':rows,'counts':counts,
              'summary':f'集合 A {len(sets[0])} 个，集合 B {len(sets[1])} 个，交集 {len(sets[0]&sets[1])} 个；编号不转换。'}
    else:
        t=read_table(path,s['input_sheet'],s['header_row']);xi=column(t,s['x_column']);yi=column(t,s['y_column']);li=column(t,s['label_column'],False)
        rows=[]
        for n,row in t['rows']:
            checkpoint(cancel_event)
            if not any(v is not None and str(v).strip() for v in row): continue
            x=numeric(row[xi],n,s['x_column']) if key=='generic_scatter' else str(row[xi] if row[xi] is not None else '')
            y=numeric(row[yi],n,s['y_column'])
            if not math.isfinite(y) or key=='generic_scatter' and not math.isfinite(x): raise PipelineError(f'第 {n} 行坐标缺失，请修正输入。')
            rows.append([x,y,str(row[li] if row[li] is not None else '') if li is not None else ''])
        if not rows: raise PipelineError('没有可绘制的数值行。')
        data={'columns':[s['x_column'],s['y_column'],'标签'],'rows':rows,'summary':f'直接绘制 {len(rows)} 行；不进行聚合或统计检验。'}
    checkpoint(cancel_event)
    if any(digest(p)!=h for p,h in hashes.items()): raise PipelineError('读取期间输入发生变化，请重新检查。')
    return s,data,hashes


def preview(key, value):
    _,data,_=prepare(key,value.get('inputs',{}),value.get('settings',{}))
    details={k:json.dumps(data[k],ensure_ascii=False) if isinstance(data[k],dict) else data[k] for k in ('retained','imputed','omitted','counts') if k in data}
    clean=lambda x: None if isinstance(x,(float,np.floating)) and not math.isfinite(x) else x
    return {'valid':True,'summary':data['summary'],'details':details,'columns':data['columns'],
            'rows':[[clean(v) for v in row] for row in data['rows'][:50]]}


@output_session
def run(key, inputs, settings, cancel_event=None):
    from app.paper_style import apply_mpl, attach_export_record
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.patches import Circle
    s,data,hashes=prepare(key,inputs,settings,cancel_event)
    folder=new_run_dir(key,label=LABELS[key]);files={}
    fig=None
    try:
        with plt.rc_context({'font.family':['DejaVu Sans','Microsoft YaHei'],'font.size':9,'svg.fonttype':'none'}):
            fig,ax=plt.subplots(figsize=(float(s['width_in']),float(s['height_in'])))
            if key=='generic_pca':
                points=data['plot'];groups=list(dict.fromkeys(x.get('group','').strip() or 'Samples' for x in data['samples']))
                for group in groups:
                    indices=[i for i,x in enumerate(data['samples']) if (x.get('group','').strip() or 'Samples')==group]
                    ax.scatter(points[indices,0],points[indices,1],label=group,s=28)
                for i,sample in enumerate(data['samples']): ax.annotate(sample['sample'],points[i],xytext=(4,3),textcoords='offset points',fontsize=8)
                ax.set(xlabel=f"PC1 ({data['variance'][0]*100:.1f}%)",ylabel=f"PC2 ({data['variance'][1]*100:.1f}%)");ax.legend(frameon=False)
            elif key in {'generic_pearson','generic_heatmap','generic_mean_heatmap'}:
                a=data['plot'];correlation=key=='generic_pearson'
                im=ax.imshow(a,aspect='auto',cmap='RdBu_r' if correlation or s['row_scale']=='Z-score' else 'viridis',**({'vmin':-1,'vmax':1} if correlation else {}))
                names=[x['sample'] for x in data['samples']] if correlation else data['plot_columns']
                ax.set_xticks(range(len(names)),names,rotation=55,ha='right')
                ynames=names if correlation else data['labels']
                if len(ynames)<=50: ax.set_yticks(range(len(ynames)),ynames)
                else: ax.set_yticks([]);ax.set_ylabel(f'{len(ynames)} rows (input order)')
                fig.colorbar(im,ax=ax,label='Pearson r' if correlation else s['row_scale'] if s['row_scale']!='无' else 'Value')
            elif key=='generic_rsd':
                ax.boxplot(data['plot'],tick_labels=data['groups'],showfliers=False);ax.set_ylabel('RSD (%)')
            elif key=='generic_volcano':
                rows=data['parsed']['data'];up=float(data['thresholds']['up_fc']);down=float(data['thresholds']['down_fc']);p=float(data['thresholds']['p_threshold'])
                x=np.log2([r['fc'] for r in rows]);y=-np.log10(np.maximum([r['p_value'] for r in rows],np.finfo(float).tiny))
                colors=['#bb4649' if r['fc']>=up and r['p_value']<p else '#3478b6' if r['fc']<=down and r['p_value']<p else '#b9bdc3' for r in rows]
                ax.scatter(x,y,c=colors,s=14,alpha=.8);ax.axhline(-math.log10(p),ls='--',lw=.7,color='gray')
                for v in (up,down): ax.axvline(math.log2(v),ls='--',lw=.7,color='gray')
                ax.set(xlabel='log2(FC), forward direction',ylabel='−log10(P)')
            elif key=='generic_venn':
                a,b=data['sets']
                for center,color in (((.4,.5),'#6b91b5'),((.65,.5),'#c19b71')): ax.add_patch(Circle(center,.25,color=color,alpha=.45))
                for x,n in ((.3,len(a-b)),(.525,len(a&b)),(.75,len(b-a))): ax.text(x,.5,str(n),ha='center',va='center',fontsize=14)
                ax.text(.3,.82,s['label_a'],ha='center');ax.text(.75,.82,s['label_b'],ha='center');ax.set(xlim=(0,1.05),ylim=(.12,.95),aspect='equal');ax.axis('off')
            elif key=='generic_scatter':
                rows=data['rows'];ax.scatter([r[0] for r in rows],[r[1] for r in rows],s=24,color='#447ba3')
                for x,y,label in rows:
                    if label: ax.annotate(label,(x,y),xytext=(3,3),textcoords='offset points',fontsize=8)
                ax.set(xlabel=s['x_column'],ylabel=s['y_column'])
            else:
                rows=data['rows'];ax.bar(range(len(rows)),[r[1] for r in rows],color='#6892ad');ax.set_xticks(range(len(rows)),[r[0] for r in rows],rotation=55,ha='right');ax.set_ylabel(s['y_column'])
            ax.set_title(s['title']);apply_mpl(fig);fig.tight_layout()
            for suffix in ('png','pdf','svg'):
                checkpoint(cancel_event);target=folder/('plot.'+suffix);fig.savefig(target,dpi=int(s['dpi']),facecolor='white');files['图形 '+suffix.upper()]=target
        checkpoint(cancel_event)
        if any(digest(p)!=h for p,h in hashes.items()): raise PipelineError('输入文件在绘图过程中发生变化。')
        def write_csv(name,headers,rows):
            target=folder/name
            with target.open('x',encoding='utf-8-sig',newline='') as stream:
                writer=csv.writer(stream);writer.writerow(headers);writer.writerows(rows)
            files[name]=target
        write_csv('selected-input.csv',data['columns'],data['rows'])
        if key in {'generic_heatmap','generic_mean_heatmap','generic_pearson'}:
            names=[x['sample'] for x in data['samples']] if key=='generic_pearson' else data['plot_columns']
            write_csv('plot-data.csv',['Label',*names],[[label,*row] for label,row in zip(names if key=='generic_pearson' else data['labels'],data['plot'])])
        if key=='generic_pca': write_csv('pca-scores.csv',['Sample','Group','PC1','PC2'],[[x['sample'],x.get('group',''),*row] for x,row in zip(data['samples'],data['plot'])])
        if key=='generic_rsd': write_csv('rsd-values.csv',['Group','RSD'],[[g,float(v)] for g,values in zip(data['groups'],data['plot']) for v in values])
        if key=='generic_volcano': write_csv('input-audit.csv',['Source row','ID','Label','Decision'],[[r['source_row'],r['protein_accession'],r['gene'],r['decision']] for r in data['parsed']['audit']])
        metadata={'module_key':key,'dataset':'general','status':'complete','summary':data['summary'],'input_sha256':json.dumps(hashes,ensure_ascii=False)}
        manifest=folder/'run_info.tsv'
        with manifest.open('x',encoding='utf-8-sig',newline='') as stream:
            writer=csv.writer(stream,delimiter='\t');writer.writerow(['key','value']);writer.writerows(metadata.items())
        config=folder/'plot-settings.json';config.write_text(json.dumps({'module':key,'settings':s,'input_sha256':hashes},ensure_ascii=False,indent=2),encoding='utf-8')
        details=folder/'processing-details.json'
        details.write_text(json.dumps({k:data[k] for k in ('retained','imputed','omitted','counts') if k in data},ensure_ascii=False,indent=2),encoding='utf-8')
        files.update({'运行记录':manifest,'绘图参数':config})
        files['处理明细']=details
        return attach_export_record(RunResult(folder,metadata,files,data['summary']),s)
    finally:
        if fig is not None: plt.close(fig)
