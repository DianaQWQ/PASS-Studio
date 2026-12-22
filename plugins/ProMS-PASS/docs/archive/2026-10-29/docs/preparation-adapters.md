# 原始结果整理：开发扩展接口

## 分层

| 部件 | 职责 | 定义位置 |
| --- | --- | --- |
| PreparationSource | 输入来自哪个软件、如何定位文件、通用设置、分组建议和快照恢复 | preparation.py；具体实现在各来源模块 |
| PreparationDataset | 数据类型、输入识别器、样本要求、独立参数、输出与衔接 | preparation.py |
| PreparationRunner | 实际整理函数及明确支持的数据类型；同一运行器可组合处理其支持的类型 | preparation.py |
| PreparationRegistry | 注册与校验；未知来源、未声明类型不调用其他组学运行器 | preparation.py |
| PreparationPlan | 来源、选择类型、样本映射、来源设置和按类型分开的参数 | preparation.py |
| PreparationPanel | 根据注册信息生成选项、参数、结果清单和后续按钮 | preparation_ui.py |
| MaxQuant内置适配器 | 现有蛋白/乙酰化、配套注释、样本限制、输出文件与衔接 | preparation_builtins.py；maxquant_import.py负责真实解析 |

公共调度只负责校验、分配任务目录、调用明确运行器和验证输出。没有为新组学提供默认的生物学计算，也不按名字把未知类型映射到acetyl。

## 接入新类型

先实现并用真实数据验证输入识别器和整理运行器，再注册。下面只展示注册方式，示例并未提供泛素化科学分析实现：

```python
from app.preparation import (
    PreparationDataset, PreparationRunner, PreparedOutput, SampleRule,
)
from app.module_contracts import ParameterSpec


def register_my_type(registry, inspect_my_table, run_my_preparation):
    registry.register_runner(PreparationRunner(
        key="my_modification", source_key="maxquant",
        datasets=("my_modification",), run=run_my_preparation,
    ))
    registry.register_dataset(PreparationDataset(
        key="my_modification", source_key="maxquant", label="我的修饰组",
        input_files=("my_sites.txt",), inspect=inspect_my_table,
        runner_key="my_modification",
        outputs=(PreparedOutput(
            key="table", label="修饰位点表", filename="my_sites.xlsx",
            role="my_modification_input", pipeline_input="my_modification_file",
        ),),
        parameters=(ParameterSpec(
            "localization_min", "位点定位可信度下限", "0.75",
            kind="number", minimum=0, maximum=1,
        ),),
        samples=SampleRule(
            minimum=(("case", 2), ("control", 2)),
            description="两组，每组至少两个样本",
        ),
        description="经本模块验证的位点整理规则",
    ))
```

在应用初始化注册阶段调用注册函数，重启应用即可由同一界面显示。无需修改公共选择器、参数表单或调度循环。当前内置注册入口是default_registry()调用的preparation_builtins.register_builtins；新增来源/类型可以在独立模块实现，再从启动注册入口显式调用。不会自动执行目录中任意插件脚本。

### 输入识别约定

`inspect(root)`返回`available`、`samples`、`files`，可附带columns等来源信息。样本名须与SampleMap中的experiment一致。来源`locate(source, profiles)`会收到已注册的全部类型，可按它们声明的文件名定位；MaxQuant提供maxquant_tsv_inspector作为表头读取辅助。

新软件格式先注册PreparationSource，声明locate、input_kind（directory或file）、通用参数、可用分组及可选自动参考/恢复函数，再注册自己的运行器与类型。样本要求由SampleRule声明；非定量整理可明确声明minimum=()、exact=()，不强制分组。

### 运行器约定

`run(context)`接收PreparationContext，含当前来源、明确选择的数据类型、样本、各自参数、检查信息及cancel_event。须在当前RUNS_DIR分配的新模块目录内写入文件并返回RunResult，status为complete后才发布已声明输出。

每个数据类型都应独立核对原始字段、共享蛋白/位点、多修饰强度、缺失值及参考版本的含义，并保存来源、参数、哈希和审计。来源位置和真实格式由适配器校验，公共框架不推断科学口径。

参数按source_options和dataset_options[dataset_key]隔离。同名参数不跨类型覆盖。未选类型的草稿可以保留，运行时只把所选类型的参数传给对应运行器；草稿在选中该类型后才完整校验。不支持的来源、类型或参数报错。声明输出文件缺失、越出任务目录或不同文件占用同一pipeline_input时，不发布为成功。

### 后续衔接

PreparedOutput.role表示用途，pipeline_input可将真实文件传给预设中声明相应输入的后续模块。PreparationDataset可提供handoff及handoff_label以新增按钮；未声明时显示尚未接入，不会自动进入现有乙酰化流程。不同组学的预处理实现应单独验证后接入。

## 兼容性与验证

旧MaxQuant配置经legacy_plan转换；旧pro/ace结果可原位读取。外部接口stage标识maxquant_import和旧maxquant_dir仅保留为历史兼容，界面及新CSV使用通用名称。

测试覆盖：独立新增类型和第二种来源、同名参数隔离、各自样本要求、输出校验、部分完成、相对路径迁移、动态表单与按钮、新旧预设/CSV读取，以及现有MaxQuant两表的数值回归。

历史maxquant_ui.py保留兼容代码；主界面和预设当前使用preparation_ui.py。新增来源或组学请维护注册模块，避免修改历史专用界面。
