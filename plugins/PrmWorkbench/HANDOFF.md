# PRM-PASS 交接文档

本文对应 **PRM-PASS `v1.7.1`**。本机工作目录为 `PASS-Studio/plugins/PrmWorkbench`。

## 启动和构建

双击 `PRM-PASS-v1.7.1.exe`。运行需要 Windows、64 位 Python 3.12、Edge WebView2 和 SkylineCmd。当前工作台直接调用 SkylineCmd 完成提取和积分。已构建的前端入口为 `frontend/dist/index.html`，启动程序由 `build_launcher.py` 基于 `launcher/Program.cs` 与 `frontend/package.json` 版本号编译生成。

从全新源码部署时，在项目目录使用以下命令。已有 `runtime` 和 `frontend/node_modules` 时，可直接从前端构建命令开始。运行时所需 Python 依赖见 `requirements.txt`，本机验收使用 Python 3.12.10、Node.js 24.20.0 和 Skyline 26.1.0.266。

```powershell
python -m pip install -r requirements.txt --target runtime
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run build
python build_launcher.py
& '.\PRM-PASS-v1.7.1.exe' --check
```

`--check` 验证前端入口、SkylineCmd 能否执行及 Matplotlib 绘图后端。若需指定 SkylineCmd，在 **参数模板 → 本机 Skyline** 配置。更换本地源码或前端构建后，关闭工作台再重新启动，以载入新版代码。

## 无重标双路定量（v1.6.0 新增）

1. 内置模板 `label-free-prm-1.0`（`无重标 prm-PASEF · 双路定量`）通过顶部 **分析模式** 一键切换，兼容 Bruker 原始 CSV、Skyline Transition List 及常见表格（支持 `.csv`/`.tsv`/`.txt` 与逗号/制表符/分号分隔、UTF-8/UTF-16/GB18030，兼容 `M/Z`/`Mass [m/z]`、`RT [s]`/`RT（min）`/`RT`/`Start RT`+`End RT`、`IM[1/K0]`、`Gene`/`Protein`/`External ID`、`Peptide`/`Sequence`/`Description`、可选省略 `m/z`、常见修饰与侧翼残基写法，支持长达 60+ aa 非酶切肽段及高电荷前体，自动识别单 `M` 氧化 `+15.994915 Da`）。
2. 并行执行 MS1（严格固定单同位素峰 `M`）与 MS2（理论 `b/y` `z=1..3` 发现 → 批次一致共洗脱且 `≥0.025 Da` 非近同质去重 Top-N 碎片锁定，默认 Top 6）。默认采用 **自定义平滑算法2**（9 点 Savitzky–Golay 平滑 + 自适应宽峰基线 + 低谷回弹截断 + `≤3%` 跨越贴靠防过冲；对于高速过采样宽峰的 MS2 自动扩展时间尺度平滑窗口，兼顾尖峰与含肩峰/双峰顶/Pro-Pro 异构宽峰）。
3. 报告 `quantification.csv` 与 `fragments.csv` 不输出任何 L/H 比值列，直接输出扣背景后的净峰面积并生成 `peak-areas.png`，同时自动生成 `peak-grid-ms1.png` 和 `peak-grid-ms2.png` 全批积分峰形总览图；大样本批次自动省略公共样本前后缀、按样本数自适应分栏与动态 DPI（避免纵向压扁与超出 WebView2 纹理上限），并在结果页「面积图」「积分峰形图」内提供按目标前体逐个切换（大样本批次的积分峰形图默认展开单前体大图，同时可切回全部前体总览并支持铺满宽度与单独导出 PNG，单前体图按需缓存于 `plot-cache/`）；由于 Skyline 26.1 对导入列表使用 `<transition_data>` protobuf 存储，无重标模式的初次结果读取与手动「更新积分」均通过 `label_free.skyr` 报告导出完成。

## OXT 双路定量

1. 在 **新建任务** 选择同一采集方法的 Bruker `.d` 文件夹。2026-10-12 的 CSF OXT 数据使用 **CSF OXT · 40 min** 模板，内置 `CYIQNCPLG` 的轻重标和一价、二价前体。一价用于定量，二价可供诊断。
2. 在 **采集预设 CSV** 选择 `prmPasefTargets.csv`。已有采集列保留，`External ID` 记录蛋白名称，`Description` 记录轻重标，`Peptide` 记录肽段序列。OXT 至少需要一价轻标和重标两行，二价前体按 CSV 中的记录导入。文件中的 `RT [s]` 和总窗宽 `RT Range [s]` 按秒读取。该批预设的一价轻标和重标 RT 分别为 22.4 和 22.5 min，一价共用采集窗口为 20.0–24.9 min。
3. 在 **定量设置** 分别选择 MS1 和 MS2 的积分边界算法和色谱提取，并检查全离子对共同积分（Integrate All）、提取 RT 范围、离子淌度过滤、定量离子及质控阈值。MS1 需要只用 M 时选 **固定 M**。按重标面积排名时，先确定该路线的边界，再按 Skyline 实测重标净面积锁定每针的轻重标配对离子。
4. 选择结果输出目录并开始分析。工作台并行运行 MS1 和 MS2，分别显示进度，全部完成后汇总结果。**轻/重比值** 展示两路 L/H、rdotp 和质控。**离子峰面积** 显示实际入选的轻重标离子，完整诊断峰面积可查 `fragments.csv`。在 **比值图 → 复核数据…** 逐针查看净面积、背景面积和积分图。
5. 手调时从对应路线点 **查看入选离子**，在 Skyline 保存边界后回工作台点 **更新积分**。在 Skyline 另存时，用 **选择 .sky…** 关联另存文件。若不同样本的入选离子组合不同，分别选择对应样品组。更新沿用已选离子，生成调整前后对照、报告和新比值图。

## 积分和质控口径

| 算法 | 积分边界 |
| --- | --- |
| 自定义算法1（MS1） | 轻、重标各自在峰脚确定边界，由 Skyline 分别积分 |
| 自定义平滑算法2（MS1） | 轻、重标 M 色谱分别做 9 点 Savitzky–Golay 平滑，按回基线点或低谷定界 |
| 自定义算法1（MS2） | 轻、重标分别沿碎片合成色谱确定边界，由 Skyline 分别积分 |
| 自定义平滑算法2（MS2） | 每针按 Skyline 临时窗口的重标净面积选碎片。轻、重标各自合并入选碎片并做 9 点 Savitzky–Golay 平滑，按回基线点或低谷定界。最终定量沿用该针的入选碎片 |

重标模式还支持无重标模式的 MS1 算法 3、4、5、7、8，以及 MS2 算法 5 和 6。MS1 算法 7/8 参考各自的采集预设 RT，轻标需匹配重标峰。MS2 算法 6 分别沿用同一针中对应轻、重标的实际 MS1 边界，配对碎片不足时保留可用边界并标记待复核。

OXT 默认使用自定义平滑算法2，旧预设的 Skyline 自动积分选项载入时转为算法2。两种算法使用同一套定量配置。模板默认双路 Centroided 10 ppm，MS1 提取可单独设为 TOF 30,000。MS2 默认按重标净面积选前 2 对，`run.json` 会保存各针最终锁定的离子组合供复核及手调使用。

自定义算法的参数在 `assets/custom1-ms1.json`、`integration_algorithms.py` 和 `ms1_boundaries.py`。两路均在预期重标 RT ±18 s 内定位重标峰顶。MS1 在重标峰顶前后 5 s 内找轻标 M 的峰顶。MS2 分别合计轻标和重标的配对碎片色谱，各自按半高峰宽和峰脚信号选窗，每个窗至少保留 8 个采样点。算法1遇到孤立低点后短暂回升时，可用后续低信号确认峰脚。边界净信号超过 MS1 的 12% 或 MS2 的 20% 峰高阈值，以及移动边界一个采样点后 L/H 的最大相对变化超过 20%，都会标记待复核。

自定义平滑算法2取平滑信号首次降到局部基线上方净峰高 1% 以内的点。MS1 在峰顶两侧各 1.5 倍半高峰宽内寻找，至少保留 7 个采样点。MS2 在距峰顶 0.5–2.5 倍半高峰宽处寻找，至少保留 8 个采样点。找不到回基线点时，两路均可选同侧净信号不超过净峰高 20% 的最低局部谷点，并标为待复核。任一标签缺少有效边界时标记为无候选窗口。Skyline 在未平滑的色谱上计算净面积。

自定义积分1初次积分时，MS1 固定 M 或按排名选一对均跳过 M+1 共洗脱检查。选择多对时用 M+1 作为伴随峰检查，其峰顶与主峰的偏差上限为 1.1 个扫描周期，并要求信号高于局部基线。手调后的 MS1 汇总可触发 idotp 低于 0.90 的独立提示。

L/H 是入选轻标峰面积之和除以入选重标峰面积之和。按排名定量时，任一入选对缺少正面积会使 L/H 留空。自定义积分的 **通过筛查** 要求找到候选窗口、有可计算的比值且无质控标记。**待复核** 仍可能给出试算值。**无候选窗口** 表示算法没有选出可用的积分边界。历史任务中的旧规则提示来自任务生成时的报告，重新分析会按当前规则生成独立结果。

## 文件和维护入口

| 路径 | 用途 |
| --- | --- |
| `desktop.py`、`frontend/src/` | 桌面桥接和 React 界面，峰面积表筛选及分页在 `DesktopApi.table`，比值图交互视图在 `RatioPlot` |
| `engine.py`、`inputs.py`、`templates.py` | 任务编排、SkylineCmd、采集预设解析和方法匹配（失败调用栈同时写入 `skyline.log` 与 `run.json`） |
| `quantitation_settings.py` | MS1/MS2 提取、离子淌度过滤、Integrate All、提取 RT 范围及质控阈值的校验与 Skyline XML 写入 |
| `assets/oxt-ms1.sky`、`assets/oxt-ms2.sky`、`oxt.py` | OXT 的 Skyline 模板（默认固定 0.1 1/K0 淌度过滤）和定量汇总 |
| `integration_algorithms.py`、`ms1_boundaries.py`、`peak_rules.py` | 算法注册、轻重标独立边界、MS1 平滑找峰脚和边界稳定性检查 |
| `selected_projects.py`、`skyline_view.py`、`integration_updates.py`、`ratio_plot.py` | 入选离子工程、Skyline 平铺视图（Tiled）、手调报告版本和比值图 |
| `tests/`、`pyproject.toml` | 单元测试套件（`python -m unittest discover -s tests`） |
| `data/templates/`、`data/config.json` | 本机模板和 SkylineCmd 配置。`config.json` 在保存配置后生成 |
| `data/runs/`、`data/run-locations/` | 默认结果目录和自定义输出路径索引 |
| `data/selected-results/` | Skyline 查看副本、色谱缓存和已保存工程的关联。副本可能含手调边界 |

OXT 单次任务的 `run.json` 记录输入路径、算法、离子数、Skyline 版本和命令退出状态。`ms1/`、`ms2/` 各有 Skyline 工程，自定义积分另外保存 XIC、参数、边界和筛查记录。初次报告为 `quantification.csv`、`fragments.csv` 和 `light-heavy-ratios.png`。手调后生成的报告与对照位于 `integration-updates/`。

迁移时一并保存代码、数据目录、外部结果目录和关联的 `.sky` 文件。运行索引以及部分 Skyline 工程引用绝对路径，换盘或换机时要核对这些路径。需要回看色谱时要一起保留 `.sky` 和 `.skyd`，再核对原始 `.d` 的位置。应用内 **删除结果…** 用于回收单条已结束的任务及其查看副本。`D:\skyline` 里的 `OXT_20261012_*` 目录存放早期分析工程和试验结果，可用来追溯算法和数据来源。

## 验收基准

- 启动检查需成功读取 Skyline 版本并报告 `FigureCanvasAgg`。
- 用 2026-10-12 的 6 针 OXT 和采集预设，在相同 MS1 提取、MS1 前 1 对、MS2 前 2 对设置下分别运行两种边界算法。核对 `run.json` 的 6/6 导入、命令退出状态和每针入选离子，确认模板与入选组合一致，再检查双路报告、边界和比值图。
- 先用单一路线修改一个样品的边界并保存，再在工作台更新积分。核对 `comparison.csv` 的样品、路线和变化值以及更新后的比值图。
