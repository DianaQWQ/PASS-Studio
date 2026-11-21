# prm-PASEF 定量工作台交接

本文记录版本 `1.1.1` 的部署构建、积分质控口径、模块结构与维护入口。内置 CSF OXT 批次示例及试验验收细则另见 [docs/oxt-study.md](docs/oxt-study.md)。

## 启动和构建

双击 `启动工作台.cmd`。运行需要 Windows、64 位 Python 3.12、Edge WebView2 和 SkylineCmd。当前工作台直接调用 SkylineCmd 完成提取和积分，已构建的前端入口为 `frontend/dist/index.html`。

从全新源码部署时，在项目目录使用以下命令。已有 `runtime` 和 `frontend/node_modules` 时，可直接从前端构建命令开始。运行时所需 Python 依赖见 `requirements.txt`（开发基线：Python 3.12.10、Node.js 24.20.0、Skyline 26.1.0.266）。

```powershell
python -m pip install -r requirements.txt --target runtime
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run build
& '.\启动工作台.cmd' --check
python -m unittest discover -s tests
```

`--check` 验证前端入口、SkylineCmd 能否执行及 Matplotlib 绘图后端；`unittest` 验证不依赖 SkylineCmd 的核心算法、输入解析与任务调度逻辑。若需指定 SkylineCmd，在 **参数模板 → 本机 Skyline** 配置。更换本地源码或前端构建后，关闭工作台再重新启动，以载入新版代码。

## 积分和质控口径

| 项目 | Skyline 自动积分 | 自定义积分 1 |
| --- | --- | --- |
| 积分边界 | 由 Skyline 选峰 | 工作台从 XIC 计算共同边界，回导 Skyline 并读取其实际净面积 |

配对工作流的双路（MS1 / MS2）使用同一套定量配置，内置模板与规则分别由 `assets/builtin-templates.json`、`assets/oxt-profile.json` 与 `assets/custom1-ms1.json` 维护。

自定义积分 1 的主要规则：
- 在预期重标 RT ±18 s 内定位重标峰顶，按峰宽与峰边信号选轻重标共同窗口：至少 8 个采样点，窗宽落在 2.65–4.8 倍重标峰半高宽之间。
- 边界净信号高于各自主峰净峰高的 20%，或同一组离子在边界前后各移动 1 个扫描点时 L/H 最大相对变化超过 20%，均标记为待复核。
- 初次积分时，MS1 固定 `M` 或按重标面积排名仅选 1 对时跳过 `M+1` 共洗脱检查；选择多对时将 `M+1` 作为伴随峰检查，峰顶偏差上限为 1.1 个扫描周期且要求信号高于局部基线。
- Skyline 自动积分或手调后的 MS1 汇总可触发 `idotp < 0.90` 的独立提示。
- L/H 为入选轻标峰面积之和除以入选重标峰面积之和。按排名定量时，任一入选对缺少正面积会使 L/H 留空。**通过筛查**要求找到候选窗口、有可计算的比值且无质控标记；**待复核**仍可能给出试算值；**无候选窗口**表示算法未能选出可用积分边界。

## 文件和维护入口

| 路径 | 用途 |
| --- | --- |
| `desktop.py`、`frontend/src/` | 桌面桥接与 React 界面（`App.jsx`、`constants.js` 与 `components/`），峰面积表筛选及分页在 `DesktopApi.table` |
| `engine.py`、`inputs.py`、`templates.py` | 任务编排、SkylineCmd 调用、采集预设解析与方法匹配 |
| `assets/`、`oxt.py` | 内置模板/数据集配置 JSON、Skyline 模板工程与配对定量汇总 |
| `integration_algorithms.py`、`peak_rules.py` | 算法注册、XIC 对齐、选峰和边界稳定性检查 |
| `selected_projects.py`、`integration_updates.py`、`ratio_plot.py` | 入选离子工程、手调报告版本对比和比值图 |
| `tests/`、`pyproject.toml` | 单元测试套件与 Ruff / Pytest 配置 |
| `data/templates/`、`data/config.json` | 本机模板与 SkylineCmd 配置（保存配置后生成） |
| `data/runs/`、`data/run-locations/` | 默认结果目录和自定义输出路径索引 |
| `data/selected-results/` | Skyline 查看副本、色谱缓存与已保存工程绑定记录（可能含手调边界） |

单次任务的 `run.json` 记录输入路径、算法、定量设置、Skyline 版本和命令退出状态（若任务异常失败，`skyline.log` 与 `run.json` 均会保留完整调用栈 `traceback`）。初次报告为 `quantification.csv`、`fragments.csv`（配对工作流另含 `light-heavy-ratios.png`）；手调更新后的报告与对照位于 `integration-updates/`。

迁移时一并保存代码、`data/`、外部结果目录以及关联的 `.sky` / `.skyd` 文件。运行索引和部分 Skyline 工程包含绝对路径，换机或换盘后需核对这些路径与原始 `.d` 文件位置。应用内 **删除结果…** 可将单条已结束的任务及查看副本移入回收站。

## 验收基准

- 启动检查需成功读取 Skyline 版本并报告 `FigureCanvasAgg`。
- 运行 `python -m unittest discover -s tests` 全部通过。
- 内置 CSF OXT 示例批次的端到端验收核对项见 [docs/oxt-study.md](docs/oxt-study.md)。
