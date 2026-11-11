"""Read custom FC/P tables and render with the existing R volcano style."""
from __future__ import annotations

from app.output_paths import output_session
import csv,hashlib,json,math,re,shutil,tempfile,threading
from pathlib import Path
from app.xlsx_reader import load_workbook
from app.proteomics import CONFIG_DIR,PipelineError,RunResult,PLOT_FILES,_run_cli,_write_settings,read_settings

CUSTOM_KEYS=('input_sheet','header_row','gene_column','id_column','fc_column','p_column','fc_scale','fc_comparison','custom_up_fc','custom_down_fc','custom_p_threshold')
MISSING={'','na','n/a','nan','null'}

def digest(path):
    with Path(path).open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def _key(value):return re.sub(r'[^a-z0-9]','',str(value).lower())

def read_custom_volcano(path,dataset,settings=None,cancel_event=None,*,explicit_columns=False):
    settings=settings or {};path=Path(path).expanduser().resolve()
    if not path.is_file():raise PipelineError('自定义火山图输入文件不存在。')
    if dataset not in ('protein','acetyl'):raise PipelineError('未知的火山图数据类型。')
    try:header_row=int(settings.get('header_row','1'))
    except ValueError as exc:raise PipelineError('自定义表头行必须为整数。') from exc
    if not 1<=header_row<=100:raise PipelineError('自定义表头行必须在1至100之间。')
    sheet=str(settings.get('input_sheet','')).strip()
    if path.suffix.lower()=='.xlsx':
        book=load_workbook(path,read_only=True,data_only=True)
        try:
            if not sheet:sheet=next((s for s in (('All_Filtered','All') if dataset=='acetyl' else ('All',)) if s in book.sheetnames),book.sheetnames[0])
            if sheet not in book.sheetnames:raise PipelineError('Excel中不存在所选工作表：'+sheet)
            rows=list(book[sheet].iter_rows(values_only=True))
        finally:book.close()
    elif path.suffix.lower() in ('.csv','.tsv','.txt'):
        sheet='CSV/TSV'
        with path.open(encoding='utf-8-sig',newline='') as f:rows=list(csv.reader(f,delimiter='\t' if path.suffix.lower() in ('.tsv','.txt') else ','))
    else:raise PipelineError('自定义火山图支持 XLSX、CSV、TSV 或制表符TXT。')
    if len(rows)<header_row:raise PipelineError('指定表头行超过文件行数。')
    headers=[str(v or '').strip() for v in rows[header_row-1]]
    named=[v for v in headers if v]
    if len(named)!=len(set(named)):raise PipelineError('表头包含重复列名，请先明确列。')
    def column(setting,aliases,required=False,prefix=False):
        chosen=str(settings.get(setting,'')).strip()
        if chosen:
            if chosen not in headers:raise PipelineError('输入表缺少指定列：'+chosen)
            return headers.index(chosen)
        if explicit_columns and setting in {'gene_column','id_column'}: return None
        for alias in aliases:
            found=[i for i,v in enumerate(headers) if _key(v)==alias]
            if len(found)==1:return found[0]
        if prefix:
            found=[i for i,v in enumerate(headers) if re.match(r'^FC\s*\(',v,re.I)]
            if len(found)==1:return found[0]
        if required:raise PipelineError('无法唯一识别'+setting+'，请在火山图参数中填写实际列名。')
        return None
    fci=column('fc_column',('fccorrected','fc','foldchange','ratio','log2fc','log2foldchange') if dataset=='acetyl' else ('fc','foldchange','ratio','log2fc','log2foldchange'),True,True)
    pi=column('p_column',('pvaluecorrected','pvalue','p') if dataset=='acetyl' else ('pvalue','p'),True)
    gi=column('gene_column',('genename','genesymbol','gene','symbol'))
    ii=column('id_column',('aceproteinaccession','proteinaccession','proteinid','accession','id'))
    scale=settings.get('fc_scale','自动')
    if scale not in ('自动','FC','log2FC'):raise PipelineError('FC数值类型必须为自动、FC或log2FC。')
    if scale=='自动':scale='log2FC' if _key(headers[fci]).startswith('log2') else 'FC'
    comparison=settings.get('fc_comparison','实验组/对照组')
    if comparison not in ('实验组/对照组','对照组/实验组'):raise PipelineError('请明确选择输入 FC 的比较方向。')
    data=[];audit=[]
    def number(raw,label,row):
        text=str(raw if raw is not None else '').strip()
        if text.lower() in MISSING:return None
        try:value=float(text)
        except ValueError as exc:raise PipelineError(f'第{row}行的{label}不是有效数字。') from exc
        if not math.isfinite(value):raise PipelineError(f'第{row}行的{label}不是有限数字。')
        return value
    for rownum,row in enumerate(rows[header_row:],header_row+1):
        if cancel_event is not None and cancel_event.is_set():raise PipelineError('本次绘图已取消。')
        if not any(str(v or '').strip() for v in row):continue
        cell=lambda i:row[i] if i is not None and i<len(row) else None
        fc=number(cell(fci),headers[fci],rownum);p=number(cell(pi),headers[pi],rownum)
        if p is not None and not 0<=p<=1:raise PipelineError(f'第{rownum}行的P值必须在0至1之间。')
        if fc is not None and scale=='log2FC':
            try:
                from app.matrix_input import convert_fc
                fc=convert_fc(fc,'log2FC')
            except OverflowError as exc:raise PipelineError(f'第{rownum}行的log2FC转换后溢出。') from exc
        if fc is not None and fc>0 and comparison=='对照组/实验组':
            from app.matrix_input import convert_fc
            fc=convert_fc(fc,'FC',True)
            if not math.isfinite(fc):raise PipelineError(f'第{rownum}行的反向FC转换后溢出。')
        identifier=str(cell(ii) or '').strip() or f'row_{rownum}'
        gene=str(cell(gi) or '').strip()
        if gene.lower() in MISSING:gene=identifier
        decision='included' if fc is not None and fc>0 and p is not None else 'missing_FC_or_P' if fc is None or p is None else 'nonpositive_FC'
        audit.append({'source_row':rownum,'protein_accession':identifier,'gene':gene,'decision':decision})
        if decision=='included':data.append({'input_excel_row':rownum,'protein_accession':identifier,'gene':gene,'fc':fc,'p_value':p})
    if not data:raise PipelineError('自定义表没有可绘制的有效FC和P值。')
    return {'path':str(path),'sheet':sheet,'columns':{'fc':headers[fci],'p':headers[pi],'gene':headers[gi] if gi is not None else '', 'id':headers[ii] if ii is not None else ''},'fc_scale':scale,'fc_comparison':comparison,'data':data,'audit':audit}

def custom_thresholds(settings):
    values={key:str(settings.get('custom_'+key,default)) for key,default in (('up_fc','1.5'),('down_fc','0.667'),('p_threshold','0.05'))}
    try:up,down,p=(float(values[k]) for k in ('up_fc','down_fc','p_threshold'))
    except ValueError as exc:raise PipelineError('自定义表的FC和P阈值必须为数字。') from exc
    if not all(math.isfinite(v) for v in (up,down,p)) or not (up>1 and 0<down<1 and 0<p<1):raise PipelineError('自定义阈值要求上调FC>1、0<下调FC<1、0<P<1。')
    return values

@output_session
def run_custom_volcano(path,dataset,settings,cancel_event=None):
    source=Path(path).expanduser().resolve();before=digest(source)
    parsed=read_custom_volcano(source,dataset,settings,cancel_event);thresholds=custom_thresholds(settings)
    analysis={**read_settings(CONFIG_DIR/'analysis-defaults.csv'),**thresholds}
    style={k:v for k,v in settings.items() if k not in CUSTOM_KEYS}
    with tempfile.TemporaryDirectory(prefix='proms-volcano-') as temp:
        folder=Path(temp);normalized=folder/'plot_input.csv'
        with normalized.open('w',encoding='utf-8-sig',newline='') as f:
            writer=csv.DictWriter(f,fieldnames=('input_excel_row','protein_accession','gene','fc','p_value'));writer.writeheader();writer.writerows(parsed['data'])
        analysis_file=folder/'analysis.csv';plot_file=folder/'plot.csv'
        _write_settings(analysis_file,analysis);_write_settings(plot_file,style)
        if digest(source)!=before:raise PipelineError('读取期间输入文件发生变化，未开始绘图。')
        result=_run_cli('run_custom_volcano.R',['--data',str(normalized),'--analysis',str(analysis_file),'--plot',str(plot_file)],PLOT_FILES,None,cancel_event=cancel_event,expected_stage='custom_volcano',dataset=dataset)
    snapshot=result.run_dir/('source_input'+source.suffix.lower());shutil.copyfile(source,snapshot)
    if digest(source)!=before or digest(snapshot)!=before:raise PipelineError('绘图期间输入文件发生变化，请重新运行。')
    audit=result.run_dir/'input_audit.csv'
    with audit.open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=('source_row','protein_accession','gene','decision'));writer.writeheader();writer.writerows(parsed['audit'])
    settings_file=result.run_dir/'import_settings.json'
    settings_file.write_text(json.dumps({'dataset':dataset,'source_file':str(source),'source_sha256':before,'sheet':parsed['sheet'],'columns':parsed['columns'],'fc_scale':parsed['fc_scale'],'thresholds':thresholds,'settings':settings},ensure_ascii=False,indent=2),encoding='utf-8')
    metrics={**result.metrics,'dataset':dataset,'source_type':'custom_file','source_file':str(source),'source_sha256':before,'source_sheet':parsed['sheet'],'fc_scale':parsed['fc_scale'],'excluded_input_rows':str(len(parsed['audit'])-len(parsed['data']))}
    with (result.run_dir/'run_info.tsv').open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.writer(f,delimiter='\t');writer.writerow(('key','value'));writer.writerows(metrics.items())
    return RunResult(result.run_dir,metrics,{**result.files,'输入审核 CSV':audit,'输入文件副本':snapshot,'导入与列设置':settings_file},result.log)
