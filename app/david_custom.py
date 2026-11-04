"""Independent DAVID lists: explicit table selection and local, declarative preview.

No network calls. Direct identifiers do not depend on a preprocessing run.
"""
from __future__ import annotations
import csv, gzip, hashlib, io, json, math, re
from pathlib import Path
from app.proteomics import PipelineError, CONFIG_DIR
from app.david_inputs import ID_TYPES, EMPTY, normalize_id, _description_species
from app.xlsx_reader import load_workbook

MODES = {'预处理结果分析': 'preprocessed', '自定义基因集分析': 'custom'}
CONVERSIONS = {'直接使用编号': 'direct', '已有结果映射': 'result', '同物种参考注释': 'reference'}
OPERATORS = {'文本等于': 'eq', '文本不等于': 'ne', '文本属于集合': 'in',
             '文本不属于集合': 'not_in', '文本包含': 'contains',
             '数值大于': 'gt', '数值大于等于': 'ge', '数值小于': 'lt',
             '数值小于等于': 'le', '数值等于': 'num_eq'}
ISSUES = {'empty', 'invalid', 'unmatched', 'conflict', 'one_to_many', 'filter_invalid'}
AUDIT_FIELDS = ('source_file','sheet','column','source_row','raw_id','normalized_id',
                'submitted_id','decision','candidates','normalization','detail')

def _text(value):
    return '' if value is None else str(value).strip()

def inspect_source(spec):
    """Read all sheets' names, then only the explicitly selected table."""
    path = Path(str(spec.get('path',''))).expanduser()
    pasted = str(spec.get('text',''))
    source = str(path.resolve()) if spec.get('path') else '直接粘贴'
    sheet = str(spec.get('sheet',''))
    try:
        if spec.get('path'):
            if not path.is_file(): raise ValueError('文件不存在')
            suffix = path.suffix.lower()
            if suffix == '.xlsx':
                book = load_workbook(path,read_only=True,data_only=True)
                try:
                    sheets = list(book.sheetnames)
                    if not sheet:
                        if len(sheets)>1: return dict(source=source,sheets=sheets,needs_sheet=True,columns=[],rows=[])
                        sheet = sheets[0]
                    if sheet not in sheets: raise ValueError('不存在工作表 '+sheet+'；可选：'+'、'.join(sheets))
                    rows = [tuple(row) for row in book[sheet].iter_rows(values_only=True)]
                finally: book.close()
            elif suffix in {'.csv','.tsv','.txt'}:
                raw = path.read_text(encoding='utf-8-sig')
                delimiter = '\t' if suffix=='.tsv' or (suffix=='.txt' and '\t' in raw) else ','
                rows = list(csv.reader(io.StringIO(raw),delimiter=delimiter));sheets=['文本表'];sheet='文本表'
            else: raise ValueError('仅支持 XLSX、CSV、TSV、TXT')
        else:
            if not pasted.strip(): raise ValueError('请导入文件或粘贴编号')
            # Pasted lists are explicitly a sequence of identifiers, not a table.
            rows = [(token,) for token in re.split(r'[\s,;]+',pasted.strip())];sheets=['粘贴列表'];sheet='粘贴列表'
        if not rows: raise ValueError('内容为空')
        header = int(spec.get('header_row',1))
        has_header = bool(spec.get('has_header',True)) if spec.get('path') else False
        if header<1 or header>len(rows): raise ValueError('表头/起始行超出实际行范围')
        width = max((len(r) for r in rows[header-1:]),default=0)
        names = [_text(v) for v in rows[header-1]] if has_header else []
        columns = [f'{i+1}: '+(names[i] if i<len(names) and names[i] else '未命名列') for i in range(width)]
        start = header if has_header else header-1
        return dict(source=source,sheets=sheets,sheet=sheet,columns=columns,
                    rows=[(i+1,tuple(row)+(None,)*(width-len(row))) for i,row in enumerate(rows) if i>=start],needs_sheet=False)
    except Exception as exc:
        if isinstance(exc,PipelineError): raise
        raise PipelineError(f'文件读取失败：{source}；工作表 {sheet or "未选择"}；{exc}') from exc

def _matches(value,condition):
    op=condition.get('op');target=str(condition.get('value',''));text=_text(value)
    if op=='eq':return text==target
    if op=='ne':return text!=target
    if op in {'in','not_in'}:
        found=text in {s.strip() for s in re.split(r'[,;\n]',target)}
        return found if op=='in' else not found
    if op=='contains':return target in text
    if op not in {'gt','ge','lt','le','num_eq'}:raise ValueError('不支持的条件运算符')
    a,b=float(text),float(target)
    if not math.isfinite(a) or not math.isfinite(b):raise ValueError('条件值不是有限数值')
    return {'gt':a>b,'ge':a>=b,'lt':a<b,'le':a<=b,'num_eq':a==b}[op]

def _mapping(spec,id_type,species):
    mode=spec.get('conversion','direct')
    if mode=='direct':return {},set()
    source_type=spec.get('input_id_type',id_type)
    if source_type not in ID_TYPES:raise PipelineError('本地映射失败：输入编号类型无效。')
    mapping={};uncertain=set()
    def add(raw,target,ambiguous=False):
        key=normalize_id(_text(raw),source_type);value=normalize_id(_text(target),id_type)
        if key and value:mapping.setdefault(key,set()).add(value)
        if key and ambiguous:uncertain.add(key)
    if mode=='result':
        from app.david_analysis import _source
        from app.analysis_data import table_for
        dataset=spec.get('mapping_dataset','protein')
        result,file,sheet=_source(spec.get('mapping_source',''),dataset,'up')
        if result.metrics.get('species') and result.metrics['species'].casefold()!=species.casefold():raise PipelineError('本地映射失败：已有结果物种与所选物种不同。')
        if result.metrics.get('stage')=='gene-annotation':sheet='All' if dataset=='protein' else 'All_Filtered'
        else:file,sheet=table_for(result,dataset,'all')
        book=load_workbook(file,read_only=True,data_only=True)
        try:
            rows=book[sheet].iter_rows(values_only=True);headers=tuple(next(rows,()))
            names={'REFSEQ_PROTEIN':'ACE protein accession' if dataset=='acetyl' and 'ACE protein accession' in headers else 'Protein accession',
                   'ENTREZ_GENE_ID':'NCBI GeneID','OFFICIAL_GENE_SYMBOL':'Gene name annotated' if 'Gene name annotated' in headers else 'Gene name'}
            for typ in (source_type,id_type):
                if headers.count(names[typ])!=1:raise PipelineError(f'本地映射失败：{file} / {sheet} 缺少唯一的 {names[typ]} 列。')
            for row in rows:
                data=dict(zip(headers,row));taxon=_description_species(_text(data.get('Protein description')))
                if taxon and taxon.casefold()!=species.casefold():raise PipelineError('本地映射失败：映射表物种不同，未跨物种转换。')
                add(data.get(names[source_type]),data.get(names[id_type]),data.get('Annotation status')=='ambiguous')
        finally:book.close()
    elif mode=='reference':
        from app.david_analysis import _species_choice
        meta=Path(CONFIG_DIR)/'maxquant-reference/reference.json'
        record=json.loads(meta.read_text(encoding='utf-8-sig'));path=meta.parent/record['filename']
        if str(record.get('taxonomy_id'))!=_species_choice(species)[1]:raise PipelineError('本地映射失败：没有所选物种的已登记参考注释，未跨物种转换。')
        if hashlib.sha256(path.read_bytes()).hexdigest()!=record['sha256']:raise PipelineError('本地映射失败：参考注释校验失败。')
        with gzip.open(path,'rt',encoding='utf-8-sig') if path.suffix=='.gz' else path.open(encoding='utf-8-sig') as f:
            headers=[h.lstrip('# ') for h in next(csv.reader(f,delimiter='\t'))]
            names={'REFSEQ_PROTEIN':'product_accession','ENTREZ_GENE_ID':'GeneID','OFFICIAL_GENE_SYMBOL':'symbol'}
            if not {names[source_type],names[id_type]}<=set(headers):raise PipelineError('本地映射失败：参考注释缺少所选编号类型字段。')
            for row in csv.DictReader(f,fieldnames=headers,delimiter='\t'):
                if row.get('feature')=='CDS':add(row.get(names[source_type]),row.get(names[id_type]))
    else:raise PipelineError('本地映射失败：转换方式无效。')
    return mapping,uncertain

def preview_list(spec,id_type,species):
    if id_type not in ID_TYPES:raise PipelineError('编号类型未实现，不能静默替换。')
    try:before=hashlib.sha256(Path(spec['path']).read_bytes()).hexdigest() if spec.get('path') else ''
    except OSError as exc:raise PipelineError('文件读取失败：'+str(spec.get('path'))+'；'+str(exc)) from exc
    table=inspect_source(spec)
    if table['needs_sheet']:raise PipelineError(table['source']+'：请选择工作表：'+'、'.join(table['sheets']))
    column=spec.get('column',0 if len(table['columns'])==1 else None)
    if not isinstance(column,int) or not 0<=column<len(table['columns']):raise PipelineError(f'{table["source"]} / {table["sheet"]}：请明确选择提交编号列。')
    conditions=spec.get('conditions',[]);logic=spec.get('logic','AND')
    if logic not in {'AND','OR'}:raise PipelineError('筛选条件只能按 AND 或 OR 组合。')
    for c in conditions:
        if not isinstance(c.get('column'),int) or not 0<=c['column']<len(table['columns']) or c.get('op') not in OPERATORS.values():raise PipelineError('筛选条件的列或运算符无效。')
        if c['op'] in {'gt','ge','lt','le','num_eq'}:
            try:assert math.isfinite(float(c['value']))
            except (ValueError,TypeError,AssertionError):raise PipelineError('数值筛选条件需要有限数字：'+str(c.get('value')))
    try:mapping,uncertain=_mapping(spec,id_type,species)
    except PipelineError:raise
    except Exception as exc:raise PipelineError('本地映射失败：'+str(exc)) from exc
    audit=[];identifiers=[];seen=set();selected=0
    mode=spec.get('conversion','direct');source_type=id_type if mode=='direct' else spec.get('input_id_type',id_type)
    for number,row in table['rows']:
        raw=_text(row[column]);entry=dict(source_file=table['source'],sheet=table['sheet'],column=table['columns'][column],source_row=str(number),raw_id=raw,normalized_id='',submitted_id='',decision='',candidates='',normalization='',detail='')
        try:keep=(all if logic=='AND' else any)([_matches(row[c['column']],c) for c in conditions]) if conditions else True
        except (ValueError,TypeError):entry.update(decision='filter_invalid',detail='数值条件遇到空值或非数值；请核对原始行');audit.append(entry);continue
        if not keep:entry['decision']='filtered_out';audit.append(entry);continue
        selected+=1;value=normalize_id(raw,source_type)
        entry['normalized_id']=value
        if value!=raw and value:entry['normalization']='RefSeq 去版本号/统一大小写' if source_type=='REFSEQ_PROTEIN' else '编号规范化'
        if raw.upper() in EMPTY:entry['decision']='empty'
        elif not value:entry['decision']='invalid'
        else:
            targets={value} if mode=='direct' else mapping.get(value,set())
            entry['candidates']='; '.join(sorted(targets))
            if value in uncertain:entry['decision']='conflict'
            elif not targets:entry['decision']='unmatched'
            elif len(targets)>1:entry['decision']='one_to_many' if source_type=='OFFICIAL_GENE_SYMBOL' else 'conflict'
            else:
                target=next(iter(targets));entry['submitted_id']=target
                if target.casefold() in seen:entry['decision']='duplicate'
                else:entry['decision']='included';seen.add(target.casefold());identifiers.append(target)
        audit.append(entry)
    counts={decision:sum(r['decision']==decision for r in audit) for decision in (*sorted(ISSUES),'duplicate','included','filtered_out')}
    source_hash=hashlib.sha256(Path(spec['path']).read_bytes()).hexdigest() if spec.get('path') else hashlib.sha256(str(spec.get('text','')).encode()).hexdigest()
    if before and before!=source_hash:raise PipelineError('导入期间文件已变化，请重新预览：'+str(spec['path']))
    return dict(source=table['source'],sheet=table['sheet'],column=table['columns'][column],raw_count=len(table['rows']),selected_count=selected,
                unique_count=len(identifiers),counts=counts,identifiers=identifiers,audit=audit,source_sha256=source_hash,conditions=conditions,condition_labels=[dict(column=table["columns"][c["column"]],op=c["op"],value=c.get("value","")) for c in conditions],logic=logic)

def preview_inputs(config,id_type,species):
    from app.david_analysis import _species_choice
    species=_species_choice(species)[0]
    name=str(config.get('set_name','')).strip()
    if not name:raise PipelineError('请填写自定义集合名称。')
    fg=preview_list(config.get('foreground',{}),id_type,species)
    mode=config.get('background_mode','david');bg=None
    if mode=='file':bg=preview_list(config.get('background',{}),id_type,species)
    elif mode=='source':
        from app.david_inputs import select_table
        spec=config.get('background',{})
        selection=select_table(spec.get('mapping_source',''),spec.get('mapping_dataset','protein'),'up',id_type,background=True)
        if selection.source_species and selection.source_species.casefold()!=species.casefold():raise PipelineError('背景物种与所选研究物种不一致。')
        bg=dict(source=str(selection.source_file),sheet=selection.sheet,column=selection.gene_column,identifiers=list(selection.genes),raw_count=len(selection.audit),selected_count=len(selection.audit),unique_count=len(selection.genes),counts={},audit=[],source_sha256=selection.source_sha256,conditions=[],logic='AND')
    elif mode!='david':raise PipelineError('背景模式无效。')
    missing=[v for v in fg['identifiers'] if v.casefold() not in {x.casefold() for x in bg['identifiers']}] if bg else []
    problems=sum(sum(p['counts'].get(k,0) for k in ISSUES) for p in (fg,bg) if p)
    signature=hashlib.sha256(json.dumps([[p['identifiers'],p['source_sha256'],p['selected_count'],p['counts']] for p in (fg,bg) if p],ensure_ascii=False,sort_keys=True).encode()).hexdigest()
    changed=bool(config.get('expected_selection_signature') and config['expected_selection_signature']!=signature)
    return dict(selection_signature=signature,preview_changed=changed,set_name=name,species=species,id_type=id_type,foreground=fg,background=bg,background_mode=mode,
                background_missing=missing,issue_count=problems,valid=not changed and bool(fg['identifiers']) and (bg is None or bool(bg['identifiers'])) and not missing and (not problems or bool(config.get('allow_valid_only'))))

def require_valid(preview):
    if preview.get('preview_changed'):raise PipelineError('文件内容或编号转换已改变，与已确认的预览不一致；请重新预览实际提交列表。')
    if not preview['foreground']['identifiers']:
        item=preview['foreground']
        examples='；'.join('行'+r['source_row']+' '+(r['raw_id'] or '[空]')+' ('+r['decision']+')' for r in item['audit'][:8])
        raise PipelineError(f"全部无效或筛选后为空：{item['source']} / {item['sheet']} / {item['column']}；没有可提交编号。{examples}")
    if preview['background_missing']:raise PipelineError('前景编号不属于背景（未提交、未取交集）：'+'、'.join(preview['background_missing']))
    if not preview['valid']:
        examples=[f"{r['source_file']} / {r['sheet']} / {r['column']} / 行{r['source_row']}：{r['raw_id'] or '[空]'} ({r['decision']})" for p in (preview['foreground'],preview['background']) if p for r in p['audit'] if r['decision'] in ISSUES]
        raise PipelineError('本地导入尚有问题；请修正，或明确勾选“仅使用可确定的有效条目”。\n'+'\n'.join(examples[:12]))

def reusable_rules(config):
    """Paths, pasted data and collection labels belong to batch rows, not recipes."""
    return {role:{k:v for k,v in config.get(role,{}).items() if k not in {'path','text','mapping_source'}} for role in ('foreground','background')}

def batch_inputs(settings,row):
    try:
        rules=json.loads(settings.get('custom_rules','{}'));own=json.loads(row.get('gene_set_inputs','') or '{}')
    except (ValueError,TypeError) as exc:raise PipelineError('自定义基因集导入设置 JSON 无效。') from exc
    config={**own,'set_name':row.get('gene_set_name') or row.get('label'),
            'background_mode':settings.get('background_mode','david')}
    for role,field in (('foreground','foreground_file'),('background','background_file')):
        config[role]={**rules.get(role,{}),**own.get(role,{})}
        if row.get(field):config[role]['path']=row[field];config[role].pop('text',None)
    from app.path_relocation import relocate_values
    return relocate_values(config)
