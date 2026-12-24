# DIA-NN PASS v0.4.11

PASS Studio 的独立 DIA 搜库工具。支持常规蛋白组和五种 PTM 预设。每种流程从 FASTA 预测建库，验证谱库后再调用 DIA-NN 搜库。支持最多 4 项并行，默认同时执行 1 项。

## Windows 工作站安装

1. 从 [GitHub Release](https://github.com/DianaQWQ/PASS-Studio/releases/tag/DIA-NN-PASS/v0.4.11) 下载 Windows x64 便携 ZIP，完整解压到本地可写的短英文目录。
2. 从 PASS Studio v0.6.1 起，可以在内置工具列表中安装、启动和更新 DIA-NN PASS。独立便携版也支持直接双击 DIA-NN PASS.exe。
3. 确认已安装 Microsoft Edge WebView2 运行时，并按许可从 [DIA-NN 官方发布页](https://github.com/vdemichev/DiaNN/releases) 单独获取引擎。程序按 DIA-NN 2.7.0 Academia 验证。打开“运行设置”，选择命令行 diann.exe，保留其完整安装目录。也可预先指定 DIA_NN_EXE 环境变量。
4. 自备 FASTA 与原始数据。便携包包含 Python 3.12 和界面、报告读取依赖，不含 DIA-NN、蛋白库、实验数据或运行记录。使用者需遵守所选 DIA-NN 版本的许可。

## 第一次分析

1. 核对物种和制样方式。需要选择与样品物种匹配的未压缩 FASTA。默认另加 DIA-NN 安装目录中的 cRAP，如未安装可在搜库参数中取消该选项。若没有进行对应的半胱氨酸烷基化，请取消固定 CAM。
2. 填写批次名。批次名可用中文，结果根目录请使用较短的英文路径，默认保存在程序旁的 runs 目录。磁盘子目录使用时间、英文标识及随机后缀，完整名称保存在配置与历史里。
3. 在“搜库流程”选择单项，或点“预设库”勾选多项。点击任务名称，在右侧调整该任务的漏切、电荷、可变修饰上限、最长肽长，以及质量精度、扫描窗、FDR、前体范围、修饰、污染物库和 MBR。点击“应用预设”保存各任务的设置。点击“添加样品”，在弹窗顶部选择需要分配的任务。独立富集数据应分别添加。多样本 ZIP 请勾选包内所需样品。切换流程会保留原样品分配，只运行已勾选的任务。
4. 核对质量精度、修饰和前体范围。默认 MS1、MS2 为 15 ppm，填 0 让引擎自动估计。扫描窗默认 6 点，填 0 代表自动。Bruker dia-PASEF 默认从隔离窗读取前体范围，其他格式需手动设置上下限。
5. 点击“预检工作流”核对参数和输入，ZIP 的解压及 CRC 检查在运行时完成。确认后点击“开始搜库”。每项从 FASTA 预测建库，核验后使用自己的预测库搜库。并行数控制同时执行的任务数量，每项线程数乘并行数不能超过逻辑处理器数。整个人类库执行多可变修饰会占用大量内存，建议先用并行数 1。多样本 MBR 默认开启，单样本自动关闭。
6. 在右侧查看当前进度，按 Ctrl+J 展开日志。点“结果报告”或左栏最近任务查看结果、警告和目录。Ctrl+B 折叠侧栏，Ctrl+逗号进入设置。复用配置会新建独立结果目录。分析期间直接关闭窗口会要求确认取消。

## 中文路径提醒

选择文件、粘贴样品或复用配置时会检查完整目录、文件名和 ZIP 内的样品路径。结果目录含中文时请先改为英文路径。中文 FASTA 和样品可继续运行，程序会在需要时准备英文副本。引擎路径建议使用英文。批次名不受此限制。

## 默认方案

| 类型 | 打分 | 目标 | 可变上限 | 漏切 | 电荷 |
|---|---|---|---:|---:|---|
| 常规蛋白组 | Generic | 无 | 2 | 1 | 2–4 |
| 磷酸化 | Proteoforms | STY / UniMod:21 | 3 | 2 | 2–4 |
| 乙酰化 | Proteoforms | K / UniMod:1 | 3 | 2 | 2–4 |
| 泛素化残基 | Proteoforms | K / UniMod:121 | 3 | 2 | 2–4 |
| 琥珀酰化 | Proteoforms | K / UniMod:64 | 3 | 3，可调至 4 | 2–4 |
| 乳酰化 | Proteoforms | K / UniMod:2114 | 3 | 3，可调至 4 | 2–4 |

默认 Trypsin，肽长 7–30，固定 CAM (C)，允许起始甲硫氨酸切除。可变上限大于 0 时默认同时考虑氧化 (M) 和蛋白 N 端乙酰化，目标与附加修饰合计受上限约束。K-GG 仅按残基质量识别。泛素化来源需要结合实验复核。

## 核对结果

- 在结果报告页选中批次，再点击对应分析任务卡片。“分析参数”侧栏直接显示该任务及共享搜库配置、原始样本、实际引擎命令和版本哈希。修饰卡片以英文名称、位点和质量变化显示实际固定及可变修饰，同时标出未应用的修饰设置。批次设置可展开查看。未执行的阶段会显示未生成或未保存。
- Algorithm 区域显示显式搜库设置以及历史运行日志中的实际校准精度、扫描窗和算法证据。未留档的引擎高级模式标为默认且具体值未记录。
- 分析参数中的主 FASTA 区域显示从序列头识别的来源、物种和蛋白条目数，并与批次保存的 SHA-256 校验。cRAP 污染物库独立显示。
- 每个任务的 prediction 文件夹放预测库，search 文件夹放 report.parquet、矩阵、可用的位点报告及日志。每个阶段保留 command.json 和 engine.log。config.json、versions.json、inputs.json 记录参数、引擎与 FASTA 哈希以及输入信息。中文样本名如需用英文别名，会保存 sample-map.json，临时兼容路径在任务结束后清理。
- “通过筛选”统计 Q.Value 和可用的 Global.Q.Value 均不高于设定阈值的报告行，默认 1%。目标修饰还核对 Modified.Sequence 的残基及 UniMod 编号，K 乙酰化与蛋白 N 端乙酰化分开计算。
- 位点统计按运行、前体 ID 和通道关联前体报告，只计目标修饰、目标残基、Occupied 为 1 且 Probability 达到 0.90 或 0.99 的记录行。行数可能包含重复映射，不视作去重蛋白位点数。正式分析需另行检查定位、修饰肽型及蛋白层面的错误率。
- “待复核”表示已产生报告但存在空结果、样本未覆盖、未检出目标修饰或无合格位点等情况。检查引擎警告和实际样本后再决定是否采用。引擎退出码为 0 仍会核对日志、谱库及报告内容。

## 从源码运行

在 Windows x64 的 Python 3.12 环境中进入插件目录，执行以下命令。

    python -m pip install -r requirements.txt
    python -X utf8 desktop.py
    python -m unittest -v test_workflow

构建便携版需使用 Windows .NET Framework 编译启动器。先将官方 CPython 3.12 x64 嵌入式发行包解压至 .work/python312，再执行以下命令。

    python -m pip install -r requirements.txt --target .work/deps
    python build_windows.py --python-dir .work/python312 --deps .work/deps --output dist

界面沿用本仓库 ProSearch PASS 的工作台与主题组件。Python 及运行依赖的许可文件随便携版保留。
