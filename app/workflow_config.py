"""One dependency plan shared by the editor, batch rows and execution."""
from dataclasses import dataclass

FLOW_LABELS = {"蛋白组": "protein", "乙酰化组": "acetyl", "联合分析": "joint", "自定义组合": "custom"}
FIELD_LABELS = {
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

    def missing(self, row):
        missing = []
        for key in self.required:
            value = row.get(key, "")
            if key=='gene_set_name':value=value or row.get('label','')
            if key in {'foreground_file','background_file'}:
                import json
                try:own=json.loads(row.get('gene_set_inputs','') or '{}').get('foreground' if key=='foreground_file' else 'background',{})
                except (ValueError,TypeError):own={}
                value=value or own.get('path') or own.get('text')
            if key == "protein_result_dir":
                value = value or row.get("protein_centered_file", "")
            if key in ("protein_maxquant_dir", "acetyl_maxquant_dir") and sum(k.endswith("maxquant_dir") for k in self.required)==1:
                value = value or row.get("preparation_source", "") or row.get("maxquant_dir", "")
            if not str(value).strip(): missing.append(key)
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
    return CompiledWorkflow(tuple(preset.stages), tuple(required), tuple(sorted(produced)), " → ".join(labels))

def active_row(preset, item):
    """Preserve hidden drafts in the UI/CSV, exclude them from execution."""
    from dataclasses import asdict
    row = asdict(item) if not isinstance(item, dict) else dict(item)
    plan = compile_workflow(preset)
    keys = {"label", *plan.required}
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
    if values.get('gene_set_inputs'):
        import json
        from app.path_relocation import relocate_values
        try:values['gene_set_inputs']=json.dumps(relocate_values(json.loads(values['gene_set_inputs'])),ensure_ascii=False,sort_keys=True)
        except ValueError:pass
    return values
