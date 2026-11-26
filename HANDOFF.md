# prm-PASEF 定量工作台交接

本文对应工作台 `v1.4.0`。本机工作目录为 `D:\skyline\PrmWorkbench`。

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
2. 在 **采集预设 CSV** 选择 `prmPasefTargets.csv`。已有采集列保留，`External ID` 记录蛋白名称，`Description` 记录轻重标，`Peptide` 记录肽段序列。OXT 按 Q1 m/z 和电荷匹配并核对靶标。文件中的 `RT [s]` 和总窗宽 `RT Range [s]` 按秒读取。该批预设的一价轻标和重标 RT 分别为 22.4 和 22.5 min，一价共用采集窗口为 20.0–24.9 min。留空时用模板中的预期 RT 22.6 min。
3. 在 **定量设置** 分别选择 MS1 和 MS2 的积分边界算法和色谱提取，并检查全离子对共同积分（Integrate All）、提取 RT 范围、离子淌度过滤、定量离子及质控阈值。MS1 需要只用 M 时选 **固定 M**。按重标面积排名时，先确定该路线的边界，再按 Skyline 实测重标净面积锁定每针的轻重标配对离子。
4. 选择结果输出目录并开始分析。工作台并行运行 MS1 和 MS2，分别显示进度，全部完成后汇总结果。**轻/重比值** 展示两路 L/H、rdotp 和质控。**离子峰面积** 显示实际入选的轻重标离子，完整诊断峰面积可查 `fragments.csv`。在 **比值图 → 复核数据…** 逐针查看净面积、背景面积和积分图。
5. 手调时从对应路线点 **查看入选离子**，在 Skyline 保存边界后回工作台点 **更新积分**。在 Skyline 另存时，用 **选择 .sky…** 关联另存文件。若不同样本的入选离子组合不同，分别选择对应样品组。更新沿用已选离子，生成调整前后对照、报告和新比值图。

## 积分和质控口径

| 算法 | 积分边界 |
| --- | --- |
| Skyline 自动积分 | 由 Skyline 选峰 |
| 自定义算法1（MS1） | 轻、重标各自在峰脚确定边界，由 Skyline 分别积分 |
| 自定义算法1（MS2） | 轻、重标分别沿碎片合成色谱确定边界，由 Skyline 分别积分 |

两种算法使用同一套定量配置。模板默认 MS1 为 Centroided 10 ppm，使用 M、M+1。MS1 提取可单独设为 TOF 30,000。MS2 为 Centroided 10 ppm，默认使用 y3⁺ 和 b6⁺。如按重标面积排名，`run.json` 会保存各针最终锁定的离子组合供复核及手调使用。

自定义算法的参数在 `assets/custom1-ms1.json` 和 `integration_algorithms.py`。两路均在预期重标 RT ±18 s 内定位重标峰顶。MS1 在重标峰顶前后 5 s 内找轻标 M 的峰顶。MS2 分别合计轻标和重标的配对碎片色谱，各自按半高峰宽和峰脚信号选窗，每个窗至少保留 8 个采样点。若孤立低点后的回升只持续一个采样点，且随后连续两点回到低信号，使用第二个确认点。边界净信号超过 MS1 的 12% 或 MS2 的 20% 峰高阈值，以及移动边界一个采样点后 L/H 的最大相对变化超过 20%，都会标记待复核。

自定义积分1初次积分时，MS1 固定 M 或按排名选一对均跳过 M+1 共洗脱检查。选择多对时用 M+1 作为伴随峰检查，其峰顶与主峰的偏差上限为 1.1 个扫描周期，并要求信号高于局部基线。Skyline 自动积分或手调后的 MS1 汇总可触发 idotp 低于 0.90 的独立提示。

L/H 是入选轻标峰面积之和除以入选重标峰面积之和。按排名定量时，任一入选对缺少正面积会使 L/H 留空。自定义积分的 **通过筛查** 要求找到候选窗口、有可计算的比值且无质控标记。**待复核** 仍可能给出试算值。**无候选窗口** 表示算法没有选出可用的积分边界。历史任务中的旧规则提示来自任务生成时的报告，重新分析会按当前规则生成独立结果。

## 文件和维护入口

| 路径 | 用途 |
| --- | --- |
| `desktop.py`、`frontend/src/` | 桌面桥接和 React 界面，峰面积表筛选及分页在 `DesktopApi.table`，比值图交互视图在 `RatioPlot` |
| `engine.py`、`inputs.py`、`templates.py` | 任务编排、SkylineCmd、采集预设解析和方法匹配（失败调用栈同时写入 `skyline.log` 与 `run.json`） |
| `quantitation_settings.py` | MS1/MS2 提取、离子淌度过滤、Integrate All、提取 RT 范围及质控阈值的校验与 Skyline XML 写入 |
| `assets/oxt-ms1.sky`、`assets/oxt-ms2.sky`、`oxt.py` | OXT 的 Skyline 模板（默认固定 0.1 1/K0 淌度过滤）和定量汇总 |
| `integration_algorithms.py`、`ms1_boundaries.py`、`peak_rules.py` | 算法注册、MS1 独立边界、MS2 共同边界和边界稳定性检查 |
| `selected_projects.py`、`integration_updates.py`、`ratio_plot.py` | 入选离子工程、手调报告版本和比值图 |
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
