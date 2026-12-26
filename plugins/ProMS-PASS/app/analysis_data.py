"""Versioned preprocessing tables. Legacy results are adapted without rewriting."""
from pathlib import Path
import json
from app.proteomics import PipelineError, RunResult
from app.xlsx_reader import load_workbook
from app.resume_store import digest

TABLES = {
    'protein': {
        'matrix': ('pro_centered.xlsx', 'Normalized_FC_Pval'),
        'qc': ('pro_centered.xlsx', 'Normalized_FC_Pval'),
        'all': ('pro_DE.xlsx', 'All'), 'up': ('pro_DE.xlsx', 'Up'), 'down': ('pro_DE.xlsx', 'Down'),
    },
    'acetyl': {
        'matrix': ('ace_pro_merged.xlsx', 'All_Filtered'),
        'qc': ('ace_pro_merged.xlsx', 'Merged_Data'),
        'all': ('ace_pro_merged.xlsx', 'All_Filtered'),
        'up': ('ace_pro_merged.xlsx', 'Up (FC>=1.5 & P<0.05)'),
        'down': ('ace_pro_merged.xlsx', 'Down (FC<=0.667 & P<0.05)'),
    },
}
SUPPLEMENTAL_TABLES = {
    'protein': {
        'case_specific': ('pro_DE.xlsx', '实验组特异检出'),
        'control_specific': ('pro_DE.xlsx', '对照组特异检出'),
    },
    'acetyl': {
        'case_specific': ('ace_pro_merged.xlsx', '实验组特异检出'),
        'control_specific': ('ace_pro_merged.xlsx', '对照组特异检出'),
        'uncorrected': ('ace_pro_merged.xlsx', '未校正补充比较'),
    },
}
NAME = 'analysis-data.json'


def _layout(dataset):
    try: return {role: {'file': file, 'sheet': sheet} for role, (file, sheet) in TABLES[dataset].items()}
    except KeyError as exc: raise PipelineError('未注册的数据类型：' + str(dataset)) from exc


def _supplemental_layout(dataset):
    try: return {role: {'file': file, 'sheet': sheet} for role, (file, sheet) in SUPPLEMENTAL_TABLES[dataset].items()}
    except KeyError as exc: raise PipelineError('未注册的数据类型：' + str(dataset)) from exc


def validate(result, dataset):
    path = result.run_dir / NAME
    if not path.exists(): return result  # explicit version-zero adapter
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        layout = _layout(dataset)
        if data['schema_version'] != 1 or data['dataset'] != dataset or data['tables'] != layout:
            raise ValueError('数据类型、版本或工作表约定不兼容')
        supplemental = data.get('supplemental_tables')
        if supplemental is not None:
            expected_extra = _supplemental_layout(dataset)
            if not isinstance(supplemental, dict) or any(
                role not in expected_extra or entry != expected_extra[role]
                for role, entry in supplemental.items()
            ):
                raise ValueError('补充工作表约定不兼容')
        required = {entry['file'] for entry in layout.values()}
        if supplemental:
            required.update(entry['file'] for entry in supplemental.values())
        if not required.issubset(data['assets']): raise ValueError('缺少数据文件校验')
        for name, expected in data['assets'].items():
            asset = (result.run_dir / name).resolve()
            if not asset.is_relative_to(result.run_dir.resolve()) or not asset.is_file():
                raise ValueError('文件缺失或路径越界：' + name)
            if digest(asset) != expected: raise ValueError('结果文件已改变：' + name)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise PipelineError('预处理数据接口校验失败：' + str(exc)) from exc
    return RunResult(result.run_dir, result.metrics, {**result.files, '数据接口说明': path}, result.log)


def table_for(result, dataset, role):
    validate(result, dataset)
    try: entry = _layout(dataset)[role]
    except KeyError as exc: raise PipelineError('未注册的数据用途：' + role) from exc
    return result.run_dir / entry['file'], entry['sheet']


from app.david_timing import timed_step

@timed_step('预处理标准数据导出')
def publish(result, dataset):
    layout = _layout(dataset)
    extra_layout = _supplemental_layout(dataset)
    assets = {}; headers = {}; supplemental = {}; supplemental_headers = {}
    for name in sorted({entry['file'] for entry in layout.values()}):
        file = result.run_dir / name
        book = load_workbook(file, read_only=True, data_only=True)
        try:
            for role, entry in layout.items():
                if entry['file'] == name:
                    if entry['sheet'] not in book: raise PipelineError('新结果缺少工作表：' + entry['sheet'])
                    headers[role] = [str(value or '') for value in next(book[entry['sheet']].values, ())]
            for role, entry in extra_layout.items():
                if entry['file'] == name and entry['sheet'] in book:
                    supplemental[role] = entry
                    supplemental_headers[role] = [str(value or '') for value in next(book[entry['sheet']].values, ())]
        finally: book.close()
        assets[name] = digest(file)
    for name in ('sample-design.csv', 'analysis.csv', 'run_info.tsv', 'sample-contract.json', 'protein-reuse.json'):
        if (result.run_dir / name).is_file(): assets[name] = digest(result.run_dir / name)
    payload = {'schema_version': 1, 'dataset': dataset, 'tables': layout,
               'headers': headers, 'assets': assets}
    if supplemental:
        payload['supplemental_tables'] = supplemental
        payload['supplemental_headers'] = supplemental_headers
    with (result.run_dir / NAME).open('x', encoding='utf-8') as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
    return validate(result, dataset)
