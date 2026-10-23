"""Versioned module contracts shared by forms, help, preflight and runners."""
from __future__ import annotations
import math
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, field, replace

@dataclass(frozen=True)
class ParameterSpec:
    key: str
    label: str
    default: str
    choices: tuple[str, ...] = ()
    kind: str = "text"
    unit: str = ""
    minimum: float | None = None
    maximum: float | None = None
    minimum_inclusive: bool = True
    maximum_inclusive: bool = True
    description: str = ""
    required: bool = False
    editable: bool = True

    def validate(self, value: object) -> str:
        text = str(value).strip()
        if not self.editable and text != str(self.default):
            raise ValueError(f"{self.label}为该模块固定规则：{self.default}")
        if self.required and not text:
            raise ValueError(f"{self.label}不能为空")
        if self.choices and text not in self.choices:
            raise ValueError(f"{self.label}须选择："+"、".join(self.choices))
        if self.kind in ("number", "integer"):
            try:
                number = float(text)
            except (ValueError, TypeError) as exc:
                raise ValueError(f"{self.label}须为数字") from exc
            if not math.isfinite(number) or (self.kind == "integer" and number != int(number)):
                raise ValueError(f"{self.label}须为有限"+("整数" if self.kind=="integer" else "数字"))
            if self.minimum is not None and (number < self.minimum or (not self.minimum_inclusive and number == self.minimum)):
                raise ValueError(f"{self.label}须 {'≥' if self.minimum_inclusive else '>'} {self.minimum:g}")
            if self.maximum is not None and (number > self.maximum or (not self.maximum_inclusive and number == self.maximum)):
                raise ValueError(f"{self.label}须 {'≤' if self.maximum_inclusive else '<'} {self.maximum:g}")
        return text

    def hint(self) -> str:
        bounds=[]
        if self.minimum is not None: bounds.append(("≥" if self.minimum_inclusive else ">")+f"{self.minimum:g}")
        if self.maximum is not None: bounds.append(("≤" if self.maximum_inclusive else "<")+f"{self.maximum:g}")
        return "；".join(filter(None,(self.unit, " ".join(bounds), "固定规则" if not self.editable else "", self.description)))

@dataclass(frozen=True)
class InputSpec:
    key: str
    label: str
    kind: str = "file"  # file, directory
    extensions: tuple[str, ...] = ()
    required: bool = True
    description: str = ""

@dataclass(frozen=True)
class OutputSpec:
    key: str
    label: str
    filename: str = ""
    kind: str = "data"

@dataclass(frozen=True)
class ModuleContract:
    key: str
    label: str
    version: str
    inputs: tuple[InputSpec, ...]
    outputs: tuple[OutputSpec, ...] = ()
    parameters: tuple[ParameterSpec, ...] = ()
    dependencies: tuple[str, ...] = ()
    datasets: tuple[str, ...] = ()
    description: str = ""
    method: str = ""
    sample_requirement: str = ""
    runner: Callable | None = field(default=None, repr=False, compare=False)

    def validate_settings(self, settings: Mapping[str, object] | None = None) -> dict[str,str]:
        supplied=dict(settings or {})
        unknown=set(supplied)-{p.key for p in self.parameters}
        if unknown: raise ValueError("未知参数："+ "、".join(sorted(unknown)))
        return {p.key:p.validate(supplied.get(p.key,p.default)) for p in self.parameters}

    def manifest(self) -> dict:
        return {key:value for key,value in asdict(replace(self,runner=None)).items() if key!="runner"}

_REGISTRY: dict[str,ModuleContract]={}

def register_module(contract: ModuleContract) -> None:
    import re
    if not re.fullmatch(r"[a-z][a-z0-9_]*",contract.key) or not contract.version:
        raise ValueError("模块须有合法标识和明确版本")
    if contract.key in _REGISTRY: raise ValueError("模块已注册："+contract.key)
    for fields in (contract.inputs, contract.outputs, contract.parameters):
        keys=[item.key for item in fields]
        if len(keys)!=len(set(keys)): raise ValueError("模块字段标识重复")
    for parameter in contract.parameters:
        if parameter.default or not parameter.required: parameter.validate(parameter.default)
    _REGISTRY[contract.key]=contract

def extra_modules() -> tuple[ModuleContract,...]:
    return tuple(_REGISTRY.values())

def parameter_metadata(parameter: ParameterSpec, graph_key: str) -> ParameterSpec:
    """Renderer-specific bounds; broad or unknown fields remain explicitly free text."""
    key=parameter.key
    python=graph_key.endswith(("_pca","_rsd","_pearson"))
    enrichment=graph_key in ("go_bubble","kegg_bubble")
    volcano=graph_key in ("volcano","acetyl_volcano")
    kw={}
    if key=="font_size":
        kw=dict(kind="number",unit="pt",minimum=4 if python or enrichment else 6,
                maximum=24 if python else 36,description="基准字号，图中文字按样式比例调整")
    elif key=="top_n": kw=dict(kind="integer",minimum=1,maximum=100,unit="项/侧或类")
    elif key in ("label_top_each","label_count"):
        kw=dict(kind="integer",minimum=0,maximum=10 if key=="label_count" else 100)
    elif key in ("up_fc","fc_threshold"):
        kw=dict(kind="number",minimum=1,minimum_inclusive=False,unit="倍")
    elif key=="down_fc": kw=dict(kind="number",minimum=0,maximum=1,minimum_inclusive=False,maximum_inclusive=False,unit="倍")
    elif key=="p_threshold": kw=dict(kind="number",minimum=0,maximum=1,minimum_inclusive=False,maximum_inclusive=False,description="原始 P 值")
    elif key=="benjamini_threshold": kw=dict(kind="number",minimum=0,maximum=1,minimum_inclusive=False,description="Benjamini 多重检验校正值")
    elif key=="ellipse_level": kw=dict(kind="number",minimum=0.01,maximum=0.99,description="视觉散布范围；不是置信区间")
    elif key in ("header_row_a","header_row_b"): kw=dict(kind="integer",minimum=1)
    elif key=="point_alpha": kw=dict(kind="number",minimum=0,maximum=1,minimum_inclusive=False)
    elif key=="point_size": kw=dict(kind="number",minimum=0,maximum=20,minimum_inclusive=False)
    # Plot dimensions/DPI already vary by renderer. Declare type here; each
    # renderer retains its exact, independently tested numerical limits.
    elif key in ("width_in","height_in"): kw=dict(kind="number",minimum=0,minimum_inclusive=False,unit="英寸",description="最终范围由绘图引擎校验")
    elif key=="dpi": kw=dict(kind="integer",minimum=1,unit="DPI",description="最终范围由绘图引擎校验")
    return replace(parameter,**kw)

def analysis_parameters() -> tuple[ParameterSpec,...]:
    return (
        ParameterSpec("case_group","实验组","SCRaV",required=True),
        ParameterSpec("control_group","对照组","Con",required=True),
        ParameterSpec("min_nonzero_per_group","每组最少非零","2",kind="integer",minimum=2),
        ParameterSpec("up_fc","上调 FC","1.5",kind="number",minimum=1,minimum_inclusive=False),
        ParameterSpec("down_fc","下调 FC","0.667",kind="number",minimum=0,maximum=1,minimum_inclusive=False,maximum_inclusive=False),
        ParameterSpec("p_threshold","原始 P 阈值","0.05",kind="number",minimum=0,maximum=1,minimum_inclusive=False,maximum_inclusive=False),
        ParameterSpec("round_digits","保留小数位","6",kind="integer",minimum=0,maximum=12),
    )

def module_catalog() -> tuple[ModuleContract,...]:
    from app.graphs import catalog
    contracts=[
        ModuleContract("data_preparation","原始结果整理","1.0",(InputSpec("source","来源结果",kind="file_or_directory"),),(
            OutputSpec("index","整理索引","preparation-summary.json"),OutputSpec("plan","整理配置","preparation-plan.json")),
            description="按注册来源和数据类型整理输入表，输出用途与后续入口由适配器声明",
            method="来源识别、样本与参数校验、明确运行器、输出验证与结果衔接；不为未知组学选择计算逻辑"),
        ModuleContract("maxquant_import","MaxQuant 原始结果整理","1.0",(
            InputSpec("source_dir","MaxQuant结果目录",kind="directory"),),(
            OutputSpec("protein","蛋白组输入","pro.xlsx"),OutputSpec("acetyl","乙酰化输入","ace.xlsx"),
            OutputSpec("design","样本设计","sample-design.csv"),OutputSpec("audit","整理明细","整理明细.csv")),
            datasets=("protein","acetyl"),description="MaxQuant TSV整理为前处理输入；不进行丰度矫正或统计",
            method="蛋白LFQ；K位点总Intensity；一组一行代表蛋白，不拆分共享强度",
            sample_requirement="蛋白组每组至少两样本；乙酰化两组各三重复"),
        ModuleContract("preprocess","蛋白组预处理","1.1",(
            InputSpec("input_file","蛋白组定量表",extensions=(".xlsx",)),
            InputSpec("design_file","样本设计",extensions=(".csv",))),(
            OutputSpec("centered","中心化结果","pro_centered.xlsx"),
            OutputSpec("differential","差异结果","pro_DE.xlsx")),
            analysis_parameters(),datasets=("protein",),description="中心化与原始P差异筛选",
            method="正强度 log2 后双侧等方差 t 检验",sample_requirement="两组；每组至少满足有效重复阈值。矩阵图另需三对三"),
        ModuleContract("acetyl","乙酰化组预处理","1.0",(
            InputSpec("ace_file","位点表",extensions=(".xlsx",)),
            InputSpec("protein_file","蛋白中心化表",extensions=(".xlsx",))),(
            OutputSpec("merged","矫正结果","ace_pro_merged.xlsx"),),
            parameters=(ParameterSpec("up_fc","上调 FC","1.5",kind="number",editable=False),
                        ParameterSpec("down_fc","下调 FC","0.667",kind="number",editable=False),
                        ParameterSpec("p_threshold","原始P阈值","0.05",kind="number",editable=False),
                        ParameterSpec("min_nonzero_per_group","每组有效重复","2",kind="integer",editable=False)),
            dependencies=("蛋白组中心化结果",),datasets=("acetyl",),description="按基因汇总位点并按蛋白丰度矫正",
            method="矫正正值 log2 后双侧等方差 t 检验",sample_requirement="两组各三个重复；导入向导可映射自定义列"),
        ModuleContract("gene_annotation","LOC 基因注释","1.0",
            (InputSpec("source","差异结果",kind="file_or_directory",extensions=(".xlsx",)),),
            (OutputSpec("annotated","注释表","annotated_results.xlsx"),OutputSpec("audit","审计表","annotation_audit.csv"),
             OutputSpec("reference","本次参考","reference.csv")),
            parameters=(ParameterSpec("dataset","数据类型","protein",("protein","acetyl")),
                        ParameterSpec("species","研究物种","",required=True),
                        ParameterSpec("taxonomy_id","NCBI Taxonomy ID","",kind="integer",minimum=1,required=True),
                        ParameterSpec("reference_file","可选本地参考","")),
            description="同物种公开参考核对；追加注释而不覆盖原列",method="明确GeneID、名称/别名或RefSeq对应；歧义不自动取一个"),
        ModuleContract("david_enrichment","DAVID GO/KEGG","1.2",
            (InputSpec("source_dir","预处理或注释目录",kind="directory"),
             InputSpec("foreground_file","可选自定义前景",required=False),
             InputSpec("background_file","可选自定义背景",required=False)),
            (OutputSpec("genes","提交基因列表","gene_list.csv"),OutputSpec("go","GO Chart","go_chart.csv"),
             OutputSpec("kegg","KEGG Chart","kegg_chart.csv")),
            parameters=(ParameterSpec("dataset","数据类型","protein",("protein","acetyl")),
                        ParameterSpec("direction","方向","up",("up","down")),
                        ParameterSpec("species","研究物种","",required=True),
                        ParameterSpec("id_type","编号类型","OFFICIAL_GENE_SYMBOL",("OFFICIAL_GENE_SYMBOL","ENTREZ_GENE_ID","REFSEQ_PROTEIN")),
                        ParameterSpec("background_mode","背景选择","david",("david","source","file")),
                        ParameterSpec("loc_policy","LOC策略","keep",("keep","exclude")),
                        ParameterSpec("ease_threshold","EASE上限","1.0",kind="number",minimum=0,maximum=1,minimum_inclusive=False),
                        ParameterSpec("min_count","最少命中","2",kind="integer",minimum=1,maximum=100000)),
            description="RefSeq去版本号；DEP/DAP自动背景和自定义列表/背景；记录服务实际背景",method="不跨物种推断；自定义背景不回退；FDR百分数统一转换为0–1；邮箱不进入规范记录"),
    ]
    input_keys={"protein":("protein_dir",),"acetyl":("acetyl_dir",),"protein+acetyl":("protein_dir","acetyl_dir"),
                "site":("site_dir",),"enrichment":("enrichment_path",),"external":("external_file",),
                "external_pair":("external_file","external_file_2")}
    for spec in catalog():
        contracts.append(ModuleContract(spec.key,spec.label,"1.1" if spec.key in ("volcano","acetyl_volcano") else "1.0",
            tuple(InputSpec(key,key,kind="file_or_directory" if spec.key in ("volcano","acetyl_volcano") else "directory" if key.endswith("_dir") else "file") for key in input_keys[spec.source_kind]),
            (OutputSpec("run","独立图形/数据运行目录",kind="run"),),spec.parameters,
            datasets=(spec.source_kind,),description=spec.description,
            sample_requirement="两组各三个重复" if spec.key.endswith(("_pca","_pearson","_rsd","_heatmap_six","_heatmap_mean")) else "由模块输入定义"))
    seen={item.key for item in contracts}
    if seen & set(_REGISTRY): raise ValueError("扩展模块与内置标识冲突")
    return tuple(contracts)+extra_modules()

def record_execution(module_key: str):
    """Persist a contract on a newly executed task; loading old results stays read-only."""
    import functools, inspect
    def decorate(function):
        signature=inspect.signature(function)
        @functools.wraps(function)
        def wrapped(*args,**kwargs):
            result=function(*args,**kwargs)
            from app.proteomics import RunResult
            import json
            if not isinstance(result,RunResult) or not (result.run_dir/"run_info.tsv").is_file():
                return result
            contract=get_module(module_key)
            bound=signature.bind(*args,**kwargs);bound.apply_defaults()
            parameters={p.key:bound.arguments.get(p.key,p.default) for p in contract.parameters}
            effective=contract.validate_settings(parameters)
            record=result.run_dir/"module.json"
            if not record.exists():
                with record.open("x",encoding="utf-8") as handle:
                    json.dump({"schema_version":1,"contract":contract.manifest(),
                               "effective_parameters":effective,
                               "inputs":{item.key:str(bound.arguments.get(item.key,"")) for item in contract.inputs}},
                              handle,ensure_ascii=False,indent=2)
            return RunResult(result.run_dir,result.metrics,{**result.files,"模块与参数规范":record},result.log)
        return wrapped
    return decorate


def get_module(key: str) -> ModuleContract:
    return next(item for item in module_catalog() if item.key==key)
