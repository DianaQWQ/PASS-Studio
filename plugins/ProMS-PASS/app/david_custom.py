"""Independent DAVID lists: explicit table selection and local, declarative preview.

No network calls. Direct identifiers do not depend on a preprocessing run.
"""
from __future__ import annotations
import csv, hashlib, io, json, re
from pathlib import Path
from app.proteomics import PipelineError
from app.david_inputs import ID_TYPES, EMPTY, normalize_id
from app.xlsx_reader import load_workbook

MODES = {'预处理结果分析': 'preprocessed', '自定义基因集分析': 'custom'}
ISSUES = {'empty', 'invalid'}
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
        header = int(spec.get('header_row',1)) if spec.get('path') else 1
        has_header = bool(spec.get('has_header',True)) if spec.get('path') else False
        if header<1 or header>len(rows): raise ValueError('表头/起始行超出实际行范围')
        width = max((len(r) for r in rows[header-1:]),default=0)
        names = [_text(v) for v in rows[header-1]] if has_header else []
        columns = [f'{i+1}: '+(names[i] if i<len(names) and names[i] else '未命名列') for i in range(width)]
        start = header if has_header else header-1
        return dict(source=source,sheets=sheets,sheet=sheet,columns=columns,headers=names,
                    original_rows=[(i+1,tuple(row)) for i,row in enumerate(rows)],
                    rows=[(i+1,tuple(row)+(None,)*(width-len(row))) for i,row in enumerate(rows) if i>=start],needs_sheet=False)
    except Exception as exc:
        if isinstance(exc,PipelineError): raise
        raise PipelineError(f'文件读取失败：{source}；工作表 {sheet or "未选择"}；{exc}') from exc

def removed_input_message(config):
    roles=[]
    for role,title in (('foreground','前景'),('background','背景')):
        spec=config.get(role,{})
        if spec.get('conversion','direct')!='direct' or spec.get('conditions'):
            roles.append(title)
    return ('、'.join(roles)+'的编号转换／条件筛选功能已移除；请重新提供已在外部处理好的编号列表，并重新预览。') if roles else ''


def selected_column(table, spec):
    if table['needs_sheet']:
        raise PipelineError(table['source']+'：请选择工作表：'+'、'.join(table['sheets']))
    column = spec.get('column') if spec.get('path') else 0
    if column is None and len(table['columns']) == 1:
        column = 0
    if type(column) is not int or not 0 <= column < len(table['columns']):
        raise PipelineError(f'{table["source"]} / {table["sheet"]}：请明确选择提交编号列。')
    expected = spec.get('column_header')
    if spec.get('path') and expected and expected != table['columns'][column]:
        raise PipelineError(f'已保存的编号列表头已失效，原选择保留，请重新绑定：{expected}')
    return column


def preview_list(spec,id_type,species):
    message=removed_input_message({'foreground':spec})
    if message:raise PipelineError(message)
    if id_type not in ID_TYPES:raise PipelineError('编号类型未实现，不能静默替换。')
    try:before=hashlib.sha256(Path(spec['path']).read_bytes()).hexdigest() if spec.get('path') else ''
    except OSError as exc:raise PipelineError('文件读取失败：'+str(spec.get('path'))+'；'+str(exc)) from exc
    table=inspect_source(spec)
    column=selected_column(table,spec)
    # A display-only mapping from the same selected table. Never infer an ID
    # column, convert symbols to IDs, or affect the submitted set/statistics.
    from app.pathway_gene_names import _add_member_name
    name_columns=[i for i,name in enumerate(table['headers']) if name.casefold()=='gene name']
    member_mapping={};member_ambiguous=set()
    audit=[];identifiers=[];seen=set();selected=0
    for number,row in table['rows']:
        raw=_text(row[column]);entry=dict(source_file=table['source'],sheet=table['sheet'],column=table['columns'][column],source_row=str(number),raw_id=raw,normalized_id='',submitted_id='',decision='',candidates='',normalization='',detail='')
        selected+=1;value=normalize_id(raw,id_type)
        entry['normalized_id']=value
        if value!=raw and value:entry['normalization']='RefSeq 去版本号/统一大小写' if id_type=='REFSEQ_PROTEIN' else '编号规范化'
        if raw.upper() in EMPTY:entry['decision']='empty'
        elif not value:entry['decision']='invalid'
        else:
            entry['candidates']=value;entry['submitted_id']=value
            if value.casefold() in seen:entry['decision']='duplicate'
            else:entry['decision']='included';seen.add(value.casefold());identifiers.append(value)
            if len(name_columns)==1:
                _add_member_name(member_mapping,member_ambiguous,value,row[name_columns[0]],id_type)
            elif len(name_columns)>1:
                # Duplicate headers cannot identify one authoritative name.
                member_ambiguous.add(value)
        audit.append(entry)
    counts={decision:sum(r['decision']==decision for r in audit) for decision in (*sorted(ISSUES),'duplicate','included')}
    source_hash=hashlib.sha256(Path(spec['path']).read_bytes()).hexdigest() if spec.get('path') else hashlib.sha256(str(spec.get('text','')).encode()).hexdigest()
    if before and before!=source_hash:raise PipelineError('导入期间文件已变化，请重新预览：'+str(spec['path']))
    return dict(source=table['source'],sheet=table['sheet'],column=table['columns'][column],raw_count=len(table['rows']),selected_count=selected,
                unique_count=len(identifiers),counts=counts,identifiers=identifiers,audit=audit,source_sha256=source_hash,
                member_name_columns=[table['columns'][i] for i in name_columns],
                member_name_mapping={key:sorted(names) for key,names in member_mapping.items()},member_name_ambiguous=sorted(member_ambiguous))

def preview_inputs(config,id_type,species):
    from app.david_analysis import _species_choice
    species=_species_choice(species)[0]
    name=str(config.get('set_name','')).strip()
    if not name:raise PipelineError('请填写自定义集合名称。')
    message=removed_input_message(config)
    if message:raise PipelineError(message)
    try:fg=preview_list(config.get('foreground',{}),id_type,species)
    except PipelineError as exc:raise PipelineError('前景：'+str(exc)) from exc
    mode=config.get('background_mode','david');bg=None
    if mode=='file':
        try:bg=preview_list(config.get('background',{}),id_type,species)
        except PipelineError as exc:raise PipelineError('背景：'+str(exc)) from exc
    elif mode=='source':
        from app.david_inputs import select_table
        spec=config.get('background',{})
        try:selection=select_table(spec.get('source_dir',spec.get('mapping_source','')),spec.get('source_dataset',spec.get('mapping_dataset','protein')),'up',id_type,background=True)
        except PipelineError as exc:raise PipelineError('背景（已有分析全部可比较集合）：'+str(spec.get('source_dir',spec.get('mapping_source','')))+'；'+str(exc)) from exc
        if selection.source_species and selection.source_species.casefold()!=species.casefold():raise PipelineError('背景物种与所选研究物种不一致。')
        bg=dict(source=str(selection.source_file),sheet=selection.sheet,column=selection.gene_column,identifiers=list(selection.genes),raw_count=len(selection.audit),selected_count=len(selection.audit),unique_count=len(selection.genes),counts={},audit=[],source_sha256=selection.source_sha256)
    elif mode!='david':raise PipelineError('背景模式无效。')
    missing=[v for v in fg['identifiers'] if v.casefold() not in {x.casefold() for x in bg['identifiers']}] if bg else []
    problems=sum(sum(p['counts'].get(k,0) for k in ISSUES) for p in (fg,bg) if p)
    # Preserve direct-only legacy preview fingerprints; retired decisions are fixed zero, never executed.
    def signature_counts(item):
        return {**dict.fromkeys(('unmatched','conflict','one_to_many','filter_invalid','filtered_out'),0),**item['counts']} if item['counts'] else {}
    signature=hashlib.sha256(json.dumps([[p['identifiers'],p['source_sha256'],p['selected_count'],signature_counts(p)] for p in (fg,bg) if p],ensure_ascii=False,sort_keys=True).encode()).hexdigest()
    changed=bool(config.get('expected_selection_signature') and config['expected_selection_signature']!=signature)
    return dict(selection_signature=signature,preview_changed=changed,set_name=name,species=species,id_type=id_type,foreground=fg,background=bg,background_mode=mode,
                background_missing=missing,issue_count=problems,valid=not changed and bool(fg['identifiers']) and (bg is None or bool(bg['identifiers'])) and not missing and (not problems or bool(config.get('allow_valid_only'))))

def require_valid(preview):
    if preview.get('preview_changed'):raise PipelineError('输入内容或实际编号已改变，与已确认的预览不一致；请重新预览实际提交列表。')
    if not preview['foreground']['identifiers']:
        item=preview['foreground']
        examples='；'.join('行'+r['source_row']+' '+(r['raw_id'] or '[空]')+' ('+r['decision']+')' for r in item['audit'][:8])
        raise PipelineError(f"前景：全部无效或内容为空：{item['source']} / {item['sheet']} / {item['column']}；没有可提交编号。{examples}")
    if preview['background'] is not None and not preview['background']['identifiers']:raise PipelineError('背景：'+preview['background']['source']+' / '+preview['background']['sheet']+' / '+preview['background']['column']+'；没有可提交的有效背景编号。')
    if preview['background_missing']:raise PipelineError('前景（'+preview['foreground']['source']+'）编号不属于背景（'+preview['background']['source']+'；未提交、未取交集）：'+'、'.join(preview['background_missing']))
    if not preview['valid']:
        examples=[f"{r['source_file']} / {r['sheet']} / {r['column']} / 行{r['source_row']}：{r['raw_id'] or '[空]'} ({r['decision']})" for p in (preview['foreground'],preview['background']) if p for r in p['audit'] if r['decision'] in ISSUES]
        raise PipelineError('本地导入尚有问题；请修正，或明确勾选“仅使用可确定的有效条目”。\n'+'\n'.join(examples[:12]))

def reusable_rules(config, *, preserve_removed=False):
    """Store import defaults only; retain blocked legacy rules on read for repair."""
    message=removed_input_message(config)
    if message and not preserve_removed:raise PipelineError(message)
    allowed={'sheet','header_row','has_header','column','column_header'}
    result={role:{k:v for k,v in config.get(role,{}).items() if k in allowed} for role in ('foreground','background')}
    background=config.get('background',{})
    if config.get('background_mode')=='source':
        result['background']['source_dataset']=background.get('source_dataset',background.get('mapping_dataset','protein'))
    if message:
        # Read-only compatibility: these fields only trigger rejection, never execution.
        for role in result:
            spec=config.get(role,{})
            if spec.get('conversion','direct')!='direct':result[role]['conversion']=spec['conversion']
            if spec.get('conditions'):result[role]['conditions']=spec['conditions']
    return result


def batch_inputs(settings,row):
    try:
        rules=json.loads(settings.get('custom_rules','{}'));own=json.loads(row.get('gene_set_inputs','') or '{}')
    except (ValueError,TypeError) as exc:raise PipelineError('自定义基因集导入设置 JSON 无效。') from exc
    config={**own,'set_name':row.get('gene_set_name') or row.get('label'),
            'background_mode':own.get('background_mode',settings.get('background_mode','david'))}
    for role,field in (('foreground','foreground_file'),('background','background_file')):
        config[role]={**rules.get(role,{}),**own.get(role,{})}
        if row.get(field):config[role]['path']=row[field];config[role].pop('text',None)
    from app.path_relocation import relocate_values
    return relocate_values(config)
