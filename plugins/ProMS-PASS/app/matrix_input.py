"""Explicit file-to-matrix adapter; never manufactures a preprocessing run."""
from dataclasses import dataclass
from pathlib import Path
import csv
import hashlib
import json
import math
import numpy as np
from app.proteomics import PipelineError, RunResult
from app.david_custom import inspect_source
from app.david_timing import timed_step

SAMPLE_QC_KINDS = ('intensity_boxplot', 'sample_detection')
KINDS = ('pca', 'pearson', 'rsd', *SAMPLE_QC_KINDS, 'heatmap_six', 'heatmap_mean')
CUSTOM = '自定义文件'
RESULT = '本软件分析结果'
SCALES = ('原始强度', '归一化强度', 'log2值')
RSD_COMPLETE = '完整三重复'
RSD_COMPANY = '公司报告对照'
QC_SITE = '位点原始强度'
QC_GENE = '基因汇总原始强度'


def convert_fc(value, scale, reverse=False):
    """Shared explicit orientation adapter; never recalculates P values."""
    if scale == 'log2FC' and math.isfinite(value): value = 2**value
    if reverse and math.isfinite(value): value = 1/value
    return value

def batch_file(row, stage):
    """Per-chart files belong to a batch row, independently of reusable rules."""
    try:
        files=json.loads(row.get('matrix_files','') or '{}')
        if not isinstance(files,dict):raise ValueError('需要按图形保存的文件路径')
    except (ValueError,TypeError) as exc:raise PipelineError('本行矩阵文件设置无效：'+str(exc)) from exc
    return str(files.get(stage) or row.get(stage.split('_',1)[0]+'_matrix_file',''))

def is_matrix(key):
    return any(key == f'{d}_{k}' for d in ('protein','acetyl') for k in KINDS)

def options(value):
    try:
        result = json.loads(value or '{}') if isinstance(value,str) else dict(value or {})
        if not isinstance(result,dict):raise ValueError('需要键值设置')
        if 'path' in result:raise ValueError('文件路径应保存在批次输入中，不放入可复用规则')
        unknown=set(result)-{'sheet','header_row','id_column','label_column','scale','case_group','control_group','samples','fc_column','p_column','fc_scale','comparison','up_fc','down_fc','p_threshold'}
        if unknown:raise ValueError('未知矩阵导入设置：'+'、'.join(sorted(unknown)))
        return result
    except (ValueError,TypeError) as exc:raise PipelineError('矩阵导入设置无效：'+str(exc)) from exc

def inspect_file(path, rules):
    if Path(path).suffix.lower() not in ('.xlsx','.csv','.tsv'):
        raise PipelineError(f'自定义矩阵仅支持XLSX、CSV、TSV：{path}')
    return inspect_source(dict(path=str(path),sheet=rules.get('sheet',''),
                               header_row=rules.get('header_row',1),has_header=True))

def processing_rule(kind, scale, rsd_rule=RSD_COMPLETE):
    if kind not in KINDS:raise PipelineError('不支持的矩阵图：'+str(kind))
    if scale not in SCALES:raise PipelineError('请明确选择数据尺度：原始强度、归一化强度或log2值。')
    if kind in ('pca','pearson','rsd', *SAMPLE_QC_KINDS) and scale=='log2值':
        raise PipelineError(f'{kind}当前算法使用非负线性强度；不接受log2值，避免重复log2或改变零值/RSD规则。')
    if kind == 'rsd' and rsd_rule == RSD_COMPANY:
        return '每组独立使用至少2个正值；样本SD/均值×100；RSD≤60%进入绘图。'
    return {
        'pca':'任一组至少2个正重复的特征；非正值视为缺失，log2后以特征均值填补，再按特征中心化/样本SD缩放做PCA。',
        'pearson':'使用所选强度直接计算Pearson；按样本对保留有限观测，零值保留；不取log2、不归一化。',
        'rsd':'每组独立保留完整正值三重复；样本SD/均值×100；不取log2、不归一化。',
        'intensity_boxplot':'逐样本绘制正强度的 log10 分布，零值和缺失保留在输入统计中。',
        'sample_detection':'逐样本统计正值、零值和缺失，分母是输入矩阵的总条目数。',
        'heatmap_six':'仅按指定FC/P阈值筛选，上下调各前N；所选数值逐特征Z-score，沿用原聚类和缺失规则；不再log2、归一化或中心化输入。',
        'heatmap_mean':'仅按指定FC/P阈值筛选，上下调各前N；展示所选尺度的组均值（缺失按原na.rm规则）；不再log2、归一化或中心化。',
    }[kind]

@dataclass
class CustomMatrix:
    file: Path
    rules: dict
    sheet: str
    matrix: np.ndarray
    ids: list
    genes: list
    row_numbers: list
    samples: list
    groups: list
    columns: list
    case: str
    control: str
    md5: str
    sha256: str
    raw_rows: list
    fc: list
    p: list
    thresholds: dict
    rule: str

    @property
    def run_dir(self): return self.file.parent

    def verify(self):
        if hashlib.sha256(self.file.read_bytes()).hexdigest()!=self.sha256:
            raise PipelineError('自定义矩阵文件在运行期间发生变化：'+str(self.file))

    def provenance(self):
        return dict(source_mode=CUSTOM,source_file=str(self.file),source_sheet=self.sheet,
                    source_sha256=self.sha256,input_scale=self.rules['scale'],processing_rule=self.rule,
                    source_rows=str(len(self.ids)),comparison=f'{self.case}/{self.control}')

    def save(self, folder):
        self.verify()
        settings=folder/'matrix-import.json'
        with settings.open('x',encoding='utf-8') as f:
            json.dump(dict(schema_version=1,**self.provenance(),rules=self.rules,
                           samples=self.samples,groups=self.groups,thresholds=self.thresholds),f,ensure_ascii=False,indent=2)
        raw=folder/'matrix-input.csv'
        with raw.open('x',encoding='utf-8-sig',newline='') as f:
            writer=csv.writer(f);writer.writerow(('source_row','original_identifier','original_label',*self.columns,'original_FC_or_log2FC','original_P'))
            writer.writerows(self.raw_rows)
        return {'自定义矩阵导入设置':settings,'自定义矩阵原始所选数据':raw}

@timed_step('读取及校验自定义矩阵')
def load_matrix(path, rules, kind, cancel_event=None, *, rsd_rule=RSD_COMPLETE):
    rules=options(rules);file=Path(path).expanduser().resolve()
    rule=processing_rule(kind,rules.get('scale',''),rsd_rule)
    try:data=file.read_bytes()
    except OSError as exc:raise PipelineError(f'无法读取自定义矩阵文件：{file}；{exc}') from exc
    checksum=hashlib.sha256(data).hexdigest();md5=hashlib.md5(data).hexdigest();del data
    table=inspect_file(file,rules)
    if table['needs_sheet']:raise PipelineError(f'{file}：请明确选择工作表：'+ '、'.join(table['sheets']))
    sheet=table['sheet'];names=[c.split(': ',1)[1] for c in table['columns']]
    def fail(message,column='未选择',row=None):
        raise PipelineError(f'{file}；工作表 {sheet}；列 {column}；原始行 {row if row is not None else rules.get("header_row",1)}：{message}')
    def column(name,optional=False):
        if optional and not name:return None
        from app.column_bindings import resolve_column
        try:return resolve_column(names, name)
        except PipelineError as exc:fail(str(exc),str(name or '未选择'))
    id_index=column(rules.get('id_column'));label_index=column(rules.get('label_column'),True)
    case=str(rules.get('case_group','')).strip();control=str(rules.get('control_group','')).strip()
    if not case or not control or case==control:fail('实验组与对照组名称必须明确、非空且不同')
    mapping=rules.get('samples',[])
    if not isinstance(mapping,list) or len(mapping)!=6:fail('当前矩阵图需要恰好六样本，两组各3重复')
    if any(not isinstance(s,dict) for s in mapping):fail('每个样本必须明确填写列、名称、分组和顺序')
    try:
        orders=[int(s['order']) for s in mapping]
        if set(orders)!=set(range(1,7)):raise ValueError()
        mapping=sorted(mapping,key=lambda s:int(s['order']))
    except (KeyError,TypeError,ValueError):fail('样本绘图顺序必须明确为1至6，不能重复；可据此指定组内顺序')
    columns=[s.get('column','') for s in mapping];samples=[str(s.get('sample','')).strip() for s in mapping];groups=[s.get('group','') for s in mapping]
    if len(set(columns))!=6 or len(set(samples))!=6 or not all(samples):fail('样本列/名称重复或为空，存在映射冲突','、'.join(columns))
    if groups.count(case)!=3 or groups.count(control)!=3:fail('样本分组必须与指定组名一致，两组各3重复')
    indices=[column(c) for c in columns]
    heat=kind.startswith('heatmap_');fc_index=column(rules.get('fc_column')) if heat else None;p_index=column(rules.get('p_column')) if heat else None
    try:thresholds=dict(up=float(rules.get('up_fc',1.5)),down=float(rules.get('down_fc',.667)),p=float(rules.get('p_threshold',.05))) if heat else {}
    except (ValueError,TypeError):fail('FC/P筛选阈值必须是数值')
    if heat and (not all(math.isfinite(x) for x in thresholds.values()) or not 0<thresholds['down']<1<thresholds['up'] or not 0<thresholds['p']<=1):fail('FC/P筛选阈值无效')
    if heat and rules.get('fc_scale') not in ('FC','log2FC'):fail('请明确选择FC或log2FC',rules.get('fc_column'))
    forward=f'{case}/{control}';reverse=f'{control}/{case}'
    if heat and rules.get('comparison') not in (forward,reverse):fail('请明确指定输入FC的比较方向：'+forward+' 或 '+reverse,rules.get('fc_column'))
    if heat:
        rule += f" 输入{rules['fc_scale']}列：{rules['fc_column']}，P列：{rules['p_column']}；输入方向{rules['comparison']}，绘图方向{forward}；缺失FC/P按原规则不进入差异候选。"
        if rules['fc_scale']=='log2FC':rule += ' log2FC明确转换为2^log2FC。'
        if rules['comparison']==reverse:rule += ' 反方向FC明确取倒数，P值不变。'
    def numeric(v,c,row,nonnegative=False):
        if v is None or isinstance(v,str) and v.strip() in ('','NA','N/A'):return math.nan
        try:
            if isinstance(v,bool):raise ValueError()
            x=float(v)
            if not math.isfinite(x) or nonnegative and x<0:raise ValueError()
            return x
        except (ValueError,TypeError):fail('需要有限数值'+('或缺失标记；强度不能为负' if nonnegative else '或缺失标记'),c,row)
    matrix=[];ids=[];genes=[];numbers=[];raw=[];fc=[];pv=[]
    for number,row in table['rows']:
        if cancel_event is not None and cancel_event.is_set():raise PipelineError('自定义矩阵导入已取消。')
        if not any(v is not None and str(v)!='' for v in row):fail('空数据行；未静默删除',row=number)
        identifier=row[id_index]
        if identifier is None or not str(identifier).strip():fail('缺少特征编号',rules['id_column'],number)
        label=row[label_index] if label_index is not None else identifier
        values=[numeric(row[i],c,number,rules['scale']!='log2值') for i,c in zip(indices,columns)]
        f=numeric(row[fc_index],rules['fc_column'],number) if heat else math.nan
        p=numeric(row[p_index],rules['p_column'],number) if heat else math.nan
        if heat:
            try:
                f=convert_fc(f,rules['fc_scale'])
                if math.isfinite(f) and f<=0:raise ValueError()
                if rules['comparison']==reverse:f=convert_fc(f,'FC',True)
                if not math.isnan(f) and not math.isfinite(f):raise ValueError()
            except (ValueError,OverflowError,ZeroDivisionError):fail('FC必须为有限正值；log2FC转换不得溢出',rules['fc_column'],number)
            if math.isfinite(p) and not 0<=p<=1:fail('P值必须在0至1之间',rules['p_column'],number)
        ids.append(str(identifier).strip());genes.append(str(label).strip() if label is not None and str(label).strip() else str(identifier).strip());numbers.append(number);matrix.append(values);fc.append(f);pv.append(p)
        raw.append((number,identifier,label,*[row[i] for i in indices],row[fc_index] if heat else None,row[p_index] if heat else None))
    if not matrix:fail('没有数据行')
    result=CustomMatrix(file,rules,sheet,np.asarray(matrix,dtype=float),ids,genes,numbers,samples,groups,columns,case,control,md5,checksum,raw,fc,pv,thresholds,rule)
    result.verify();return result

def preview(path,rules,kind,*,rsd_rule=RSD_COMPLETE):
    source=load_matrix(path,rules,kind,rsd_rule=rsd_rule)
    return dict(**source.provenance(),samples=source.samples,groups=source.groups,columns=source.columns,
                missing=int(np.isnan(source.matrix).sum()),zero=int((source.matrix==0).sum()),
                thresholds=source.thresholds,missing_FC=sum(math.isnan(x) for x in source.fc) if source.thresholds else 0,
                missing_P=sum(math.isnan(x) for x in source.p) if source.thresholds else 0,preview=source.raw_rows[:20])

def finish(result,source):
    files=source.save(result.run_dir)
    record=result.run_dir/'run_info.tsv'
    if record.is_file():
        with record.open(encoding='utf-8-sig',newline='') as f:existing={row[0] for row in csv.reader(f,delimiter='\t') if row}
        with record.open('a',encoding='utf-8',newline='') as f:
            csv.writer(f,delimiter='\t').writerows((k,v) for k,v in source.provenance().items() if k not in existing)
    return RunResult(result.run_dir,{**result.metrics,**source.provenance()},
                     {**result.files,**files},'来源：自定义文件；'+source.rule+'\n'+result.log)
