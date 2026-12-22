"""One dependency plan shared by the editor, batch rows and execution."""
from dataclasses import dataclass

FLOW_LABELS = {"蛋白组": "protein", "乙酰化组": "acetyl", "联合分析": "joint", "自定义组合": "custom"}
FIELD_LABELS = {
    'protein_matrix_file':'蛋白组矩阵默认文件（可逐图覆盖）', 'acetyl_matrix_file':'乙酰化组矩阵默认文件（可逐图覆盖）', 'matrix_inputs':'本行矩阵导入设置', 'matrix_files':'本行各图矩阵文件',
    'graph_inputs':'逐图输入及参数',
    "gene_set_name":"自定义集合名称", "foreground_file":"独立前景文件（或导入/粘贴）", "background_file":"独立背景文件（或导入/粘贴）", "gene_set_inputs":"基因集导入设置",
    "label": "比较名称", "protein_maxquant_dir": "总蛋白组 MaxQuant 输出目录",
    "acetyl_maxquant_dir": "乙酰化 MaxQuant 输出目录",
    "protein_result_dir": "对应蛋白组分析结果（文件夹）",
    "sample_map_file": "样本对应表 CSV（名称不同时填写）",
    "protein_file": "蛋白组 Excel", "ace_file": "乙酰化位点 Excel",
    "protein_centered_file": "手动中心化文件（高级）",
    "preparation_source": "MaxQuant 输出目录（旧预设来源）",
    "preprocess_dir": "已有蛋白组预处理结果", "acetyl_dir": "已有乙酰化预处理结果",
    "site_dir": "已有位点统计结果", "external_file": "第一份外部输入",
    "external_file_2": "第二份外部输入", "enzyme_coverage_file": "酶家族计数 CSV",
    "enzyme_points_file": "酶散点 Excel", "enrichment_path": "已有 DAVID Chart 表或目录",
}

@dataclass(frozen=True)
class CompiledWorkflow:
    stages: tuple
    required: tuple
    produced: tuple
    preview: str
    matrix_stages: tuple = ()
    custom_background_mode: str | None = None
    binding_preset: object = None

    def missing(self, row):
        if self.binding_preset is not None and row.get('graph_inputs'):
            from app.custom_inputs import row_missing
            return tuple(row_missing(self.binding_preset,row))
        missing = []
        background_mode=self.custom_background_mode
        custom={}
        if background_mode is not None:
            import json
            try:custom=json.loads(row.get('gene_set_inputs','') or '{}')
            except (ValueError,TypeError):custom={}
            background_mode=custom.get('background_mode',background_mode)
        for key in self.required:
            if key=='background_file' and self.custom_background_mode is not None and background_mode!='file':continue
            value = row.get(key, "")
            if key=='gene_set_name':value=value or row.get('label','')
            if key in {'foreground_file','background_file'}:
                import json
                try:own=json.loads(row.get('gene_set_inputs','') or '{}').get('foreground' if key=='foreground_file' else 'background',{})
                except (ValueError,TypeError):own={}
                value=value or own.get('path') or own.get('text')
            if key == "protein_result_dir":
                value = value or row.get("protein_centered_file", "")
            if key.endswith('_matrix_file') and not value:
                from app.matrix_input import batch_file
                stages=[k for k in self.matrix_stages if k.startswith(key.split('_')[0]+'_')]
                try:value='已逐图指定' if stages and all(batch_file(row,k) for k in stages) else ''
                except Exception:value=''
                if value:continue
            if key in ("protein_maxquant_dir", "acetyl_maxquant_dir") and sum(k.endswith("maxquant_dir") for k in self.required)==1:
                value = value or row.get("preparation_source", "") or row.get("maxquant_dir", "")
            if not str(value).strip(): missing.append(key)
        if self.custom_background_mode is not None:
            background=custom.get('background',{})
            if background_mode=='file' and not (row.get('background_file') or background.get('path') or background.get('text')) and 'background_file' not in missing:missing.append('background_file')
            if background_mode=='source' and not (background.get('source_dir') or background.get('mapping_source')):missing.append('gene_set_inputs')
        return tuple(missing)

def compile_workflow(preset):
    from app.presets import STAGES, stage_required_inputs, stage_produced_inputs
    produced, required, labels = set(), [], []
    for stage in preset.stages:
        spec = STAGES[stage]
        for key in stage_required_inputs(spec, preset):
            if key not in produced and key not in required: required.append(key)
        produced.update(stage_produced_inputs(spec, preset))
        labels.append(spec.label)
        if stage in ("preprocess", "acetyl"): labels.append("预处理上下调柱图")
    from app.matrix_input import is_matrix,CUSTOM
    matrix_stages=tuple(k for k in preset.stages if is_matrix(k) and preset.graph_settings.get(k,{}).get('matrix_source')==CUSTOM)
    return CompiledWorkflow(tuple(preset.stages), tuple(required), tuple(sorted(produced)), " → ".join(labels),matrix_stages,preset.david_settings.get("background_mode","david") if "david_enrichment" in preset.stages and preset.david_settings.get("analysis_mode")=="custom" else None,preset)

def active_row(preset, item):
    """Preserve hidden drafts in the UI/CSV, exclude them from execution."""
    from dataclasses import asdict
    from pathlib import Path
    from app.path_relocation import resolve_reference
    row = asdict(item) if not isinstance(item, dict) else dict(item)
    plan = compile_workflow(preset)
    keys = {"label", *plan.required}
    if row.get('graph_inputs'):
        import json
        from app.custom_inputs import bindings
        from app.path_relocation import relocate_values
        own={k:v for k,v in bindings(row).items() if k in preset.stages}
        for entry in own.values():
            for field,path in entry.get('inputs',{}).items():
                if path and field not in {'gene_set_name','gene_set_inputs'}:
                    entry['inputs'][field]=str(Path(resolve_reference(path)).expanduser().resolve())
        row['graph_inputs']=json.dumps(relocate_values(own),ensure_ascii=False,sort_keys=True)
        keys.add('graph_inputs')
    if any(k.endswith('_matrix_file') for k in keys):keys.update(('matrix_inputs','matrix_files'))
    if preset.david_settings.get('analysis_mode')=='custom' and 'david_enrichment' in preset.stages:
        keys.update(('gene_set_inputs','background_file','foreground_file','gene_set_name'))
        # A label is the default collection name; no direction is inferred.
        if not row.get('gene_set_name'):row['gene_set_name']=row.get('label','')
    if "protein_result_dir" in keys: keys.update(("protein_centered_file", "sample_map_file"))
    if sum(k.endswith("maxquant_dir") for k in keys)==1: keys.update(("preparation_source", "maxquant_dir"))
    if "maxquant_import" in preset.stages:keys.add("preparation_overrides")
    if "preparation_source" in keys:keys.add("maxquant_dir")
    # Prefer explicit sources; the legacy alias must not become a second source.
    values = {k: str(v).strip() for k,v in row.items() if k in keys}
    for key in ('protein_matrix_file','acetyl_matrix_file'):
        if values.get(key):values[key]=str(Path(resolve_reference(values[key])).expanduser().resolve())
    if values.get('matrix_files'):
        import json
        own=json.loads(values['matrix_files'])
        if not isinstance(own,dict):raise ValueError('本行矩阵文件设置需要按图形保存的路径')
        own={k:str(Path(resolve_reference(v)).expanduser().resolve()) for k,v in own.items() if k in plan.matrix_stages and v}
        values['matrix_files']=json.dumps(own,ensure_ascii=False,sort_keys=True)
        for dataset in ('protein','acetyl'):
            stages=[k for k in plan.matrix_stages if k.startswith(dataset+'_')]
            if stages and all(own.get(k) for k in stages):values.pop(dataset+'_matrix_file',None)
    if values.get('gene_set_inputs'):
        import json
        from app.path_relocation import relocate_values
        try:values['gene_set_inputs']=json.dumps(relocate_values(json.loads(values['gene_set_inputs'])),ensure_ascii=False,sort_keys=True)
        except ValueError:pass
    return values
