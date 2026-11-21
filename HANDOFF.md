# prm-PASEF 定量工作台交接

本机工作目录为 `D:\skyline\PrmWorkbench`。本文记录 2026-11-21 的本地工作版本，界面版本号为 `1.0.0`。最新后端和 OXT 模板包含本地改动，交付或搬迁应以这份工作目录为准。

## 启动和构建

双击 `启动工作台.cmd`。运行需要 Windows、64 位 Python 3.12、Edge WebView2 和 SkylineCmd。当前工作台直接调用 SkylineCmd 完成提取和积分。已构建的前端入口为 `frontend/dist/index.html`。

从全新源码部署时，在项目目录使用以下命令。已有 `runtime` 和 `frontend/node_modules` 时，可直接从前端构建命令开始。运行时所需 Python 依赖见 `requirements.txt`，本机验收使用 Python 3.12.10、Node.js 24.20.0 和 Skyline 26.1.0.266。

```powershell
python -m pip install -r requirements.txt --target runtime
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run build
& '.\启动工作台.cmd' --check
```

`--check` 验证前端入口、SkylineCmd 能否执行及 Matplotlib 绘图后端。若需指定 SkylineCmd，在 **参数模板 → 本机 Skyline** 配置。更换本地源码或前端构建后，关闭工作台再重新启动，以载入新版代码。

## OXT 双路定量

1. 在 **新建任务** 选择同一采集方法的 Bruker `.d` 文件夹。2026-10-12 的 CSF OXT 数据使用 **CSF OXT · 40 min** 模板，内置 `CYIQNCPLG` 的轻重标和一价、二价前体。一价用于定量，二价可供诊断。
2. 在 **采集预设 CSV（预期 RT）** 选择 `prmPasefTargets.csv`。文件中的 `RT [s]` 和总窗宽 `RT Range [s]` 按秒读取，按 Q1 m/z 和电荷匹配。该批预设的一价轻标和重标 RT 分别为 22.4 和 22.5 min，一价共用采集窗口为 20.0–24.9 min。留空时用模板中的预期 RT 22.6 min。
3. 在 **定量设置** 选择算法与离子数。**自定义积分1 → MS1 跟随算法** 固定使用 M。**MS1 前 1 对** 按每针的重标净峰面积选第一名，第一名可能是 M、M+1 或 M+2。MS2 在自定义积分1下默认按每针重标净面积选前两对匹配碎片。
4. 选择结果输出目录并开始分析。**轻/重比值** 展示两路 L/H 和质控。**离子峰面积** 显示实际入选的轻重标离子，完整诊断峰面积可查 `fragments.csv`。**比值图** 展示样本与 L/H。
5. 手调时从对应路线点 **查看入选离子**，在 Skyline 保存边界后回工作台点 **更新积分**。在 Skyline 另存时，用 **选择 .sky…** 关联另存文件。若不同样本的入选离子组合不同，分别选择对应样品组。更新沿用已选离子，生成调整前后对照、报告和新比值图。

## 积分和质控口径

| 项目 | Skyline 自动积分 | 自定义积分1 |
| --- | --- | --- |
| MS1 提取 | Centroided 10 ppm | TOF 30,000 |
| MS1 默认定量 | 一价轻重标 M、M+1 | 一价轻重标 M |
| MS2 提取及默认定量 | Centroided 10 ppm，y3⁺ 和 b6⁺ | Centroided 10 ppm，逐针按重标面积选前两对碎片 |
| 积分边界 | 由 Skyline 选峰 | 工作台从 XIC 计算共同边界，回导 Skyline 并读取其实际净面积 |

自定义积分1的参数在 `assets/custom1-ms1.json`。当前规则在预期重标 RT ±18 s 内定位重标峰顶，按峰宽和峰边信号选轻重标共同窗口。窗口至少 8 个采样点，宽度需落在 2.65–4.8 倍重标峰半高宽。边界净信号高于各自主峰净峰高的 20%，或边界前后移动一个扫描点时 L/H 最大相对变化超过 20%，都会标记待复核。动态排名还检查入选组合是否随边界变化、入选对面积是否为正，以及试算排名与 Skyline 排名是否一致。

自定义积分1初次积分时，MS1 固定 M 或按排名选一对均跳过 M+1 共洗脱检查。设为前两对或前三对时，仍用 M+1 作为伴随峰检查，其峰顶与主峰的偏差上限为 1.1 个扫描周期，并要求信号高于局部基线。Skyline 自动积分或手调后的 MS1 汇总可触发 idotp 低于 0.90 的独立提示。

L/H 是入选轻标峰面积之和除以入选重标峰面积之和。按排名定量时，任一入选对缺少正面积会使 L/H 留空。自定义积分的 **通过筛查** 要求找到候选窗口、有可计算的比值且无质控标记。**待复核** 仍可能给出试算值。**无候选窗口** 表示算法没有选出可用的积分边界。历史任务中的旧规则提示来自任务生成时的报告，重新分析会按当前规则生成独立结果。

## 文件和维护入口

| 路径 | 用途 |
| --- | --- |
| `desktop.py`、`frontend/src/` | 桌面桥接和 React 界面，峰面积表筛选及分页在 `DesktopApi.table` |
| `engine.py`、`inputs.py`、`templates.py` | 任务编排、SkylineCmd、采集预设解析和方法匹配 |
| `assets/oxt-ms1.sky`、`assets/oxt-ms2.sky`、`oxt.py` | OXT 的 Skyline 模板和定量汇总 |
| `integration_algorithms.py`、`peak_rules.py` | 算法注册、XIC 对齐、选峰和边界稳定性检查 |
| `selected_projects.py`、`integration_updates.py`、`ratio_plot.py` | 入选离子工程、手调报告版本和比值图 |
| `data/templates/`、`data/config.json` | 本机模板和 SkylineCmd 配置。`config.json` 在保存配置后生成 |
| `data/runs/`、`data/run-locations/` | 默认结果目录和自定义输出路径索引 |
| `data/selected-results/` | Skyline 查看副本、色谱缓存和已保存工程的关联。副本可能含手调边界 |

OXT 单次任务的 `run.json` 记录输入路径、算法、离子数、Skyline 版本和命令退出状态。`ms1/`、`ms2/` 各有 Skyline 工程，自定义积分另外保存 XIC、参数、边界和筛查记录。初次报告为 `quantification.csv`、`fragments.csv` 和 `light-heavy-ratios.png`。手调后生成的报告与对照位于 `integration-updates/`。

迁移时一并保存代码、数据目录、外部结果目录和关联的 `.sky` 文件。运行索引以及部分 Skyline 工程引用绝对路径，换盘或换机时要核对这些路径。需要回看色谱时要一起保留 `.sky` 和 `.skyd`，再核对原始 `.d` 的位置。应用内 **删除结果…** 用于回收单条已结束的任务及其查看副本。`D:\skyline` 里的 `OXT_20261012_*` 目录存放早期分析工程和试验结果，可用来追溯算法和数据来源。

## 验收基准

- 启动检查需成功读取 Skyline 版本并报告 `FigureCanvasAgg`。
- 用 2026-10-12 的 6 针 OXT、采集预设、自定义积分1、MS1 前 1 对和 MS2 前 2 对重跑。核对 `run.json` 的 6/6 导入和命令退出状态、双路报告、共同边界和比值图。
- 这批 6 针的 MS1 第一名均为 M。工作台峰面积表应显示 12 条 MS1 定量明细。`mut 231094` 的 MS1 L/H 约为 0.39883，当前规则的复核理由为「轻重比对边界敏感」。
- 先用单一路线修改一个样品的边界并保存，再在工作台更新积分。核对 `comparison.csv` 的样品、路线和变化值以及更新后的比值图。
