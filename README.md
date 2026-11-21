# prm-PASEF 定量工作台 v1.1.1

双击 **启动工作台.cmd**。本机启动需要 64 位 Python 3.12、Microsoft Edge WebView2 和可运行的 SkylineCmd。React 界面已构建，pywebview 运行库已放在 `runtime`，日常使用可离线。模板和配置保存在 `data`。

在命令行运行 `启动工作台.cmd --check` 可以检查当前界面、SkylineCmd 和绘图依赖。

维护、复现和迁移说明见 [交接文档](HANDOFF.md)；随软件附带的 CSF OXT 配对定量示例说明见 [CSF OXT 示例说明](docs/oxt-study.md)。

## 日常操作

1. 打开 **新建任务 → 载入预设**，选择本机模板，或点击 **从文件导入…** 载入已保存的定量预设 JSON。选择同一批次的 Bruker `.d` 文件夹，工作台会检查 `analysis.tdf` 和 `analysis.tdf_bin` 是否完整，并读取采集方法信息。
2. 如需使用采集调度表，可在 **采集预设 CSV（预期 RT）** 选择 Bruker 的 `prmPasefTargets.csv`。工作台按前体 m/z 和电荷匹配靶标，在预览中显示每个前体的 RT 和采集窗口（`RT [s]` 换算成分钟，`RT Range [s]` 是总窗宽）。通用模板可直接载入公共靶标 CSV，或在下方 **目标肽段** 为单针指定目标。
3. 在 **结果输出文件夹** 浏览选择目录，或粘贴完整路径；留空默认使用 `data/runs`。点击 **开始批量定量** 后，工作台为本次任务建立独立子文件夹，并调用 SkylineCmd 提取色谱、积分与导出报告。
4. 在 **结果** 页可查看定量汇总表、碎片/离子峰面积明细、运行日志及导出的报告包。若使用轻重标配对工作流，可切换 **轻/重比值**、**离子峰面积**、**比值图** 标签，支持单独导出 PNG 比值图或在 Skyline 中手调峰边界后回传 **更新积分**。
5. 在 **结果 → 历史任务** 选中已结束的运行，点击 **删除结果…** 可将结果目录及对应的 Skyline 查看副本移入 Windows 回收站。

Skyline 路径可在 **参数模板 → 本机 Skyline** 设置，指向与 `Skyline.exe` 同目录的 `SkylineCmd.exe`。

## 定量设置与预设

- **定量设置** 默认收起，展开后可调整积分边界算法及（适用于配对模板的）MS1 提取模式、MS2 容差和定量离子选取规则。点击 **另存为预设…** 可导出 JSON，在其他任务中通过 **从文件导入…** 复用（需本机启用了对应的模板 ID）。
- 以后可在 `integration_algorithms.py` 的 `ALGORITHMS` 注册新的积分算法。任务目录保留参数快照、回导边界与复核记录。

## 模板与定量口径

- **新建与管理模板**：在 **参数模板** 页可从现有无外部依赖的 `.sky` 导入设置，创建新版本、复制参数、启用/停用或归档删除（归档至 `data/templates/.deleted/`）。模板按仪器型号、prm-PASEF 模式、采集 m/z 范围以及样品读取到的 LC/MS 方法名进行匹配。
- **按样品指定目标肽段**（通用 MS2 模板）：在 **新建任务 → 目标肽段** 选择样品后逐行输入。仅填序列时会在公共靶标 CSV 或本针 Bruker 采集记录中匹配前体；无记录时可输入四列，例如 `PEPTIDE,2,12.5,0.95`（序列、电荷、RT 分钟、1/K0），修饰用方括号质量差表示（如 `C[+57.021464]`）。留空表示沿用公共靶标表；全部样品均已指定时可省略公共表。报告包中的 `sample-targets.json` 记录逐针分配。
- **靶标与离子对来源**：支持 Bruker 的 `External ID,Description,Mass [m/z],Charge,RT(min),IM[1/K0]` 及 `Modified Sequence`；含 C 未标明 CAM 的肽段会按 Q1 自动补注核对。模板可附加已验证离子对 CSV（增加 `Product Name`、`Product m/z`、`Product Charge`）；靶标表也可直接提供离子对；仅提供 Q1 时，生成模板范围内的理论 b/y 碎片并标记 **离子对待复核**。
- **面积与质控**：通用流程下前体定量为 Skyline 积分的 MS2 碎片正峰面积之和（无正峰留空），碎片表保留 Skyline 返回的 0 并留空缺失值；部分碎片无正峰、峰截断、RT 超窗及理论候选离子均会列入质控。内置配对模板 **CSF OXT · 40 min** 与 **OXT 标准品 · 20 min** 的详细参数见 [docs/oxt-study.md](docs/oxt-study.md)。

## 从 GitHub 源码启动与测试

在 Windows 安装 64 位 Python 3.12 和 Node.js 24，并在项目目录运行以下命令。构建完成后双击 **启动工作台.cmd**。

```powershell
python -m pip install -r requirements.txt --target runtime
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run build
```

运行不依赖 Skyline 与真实 `.d` 文件的单元测试（原生支持 `unittest` 与 `pytest`）：

```powershell
python -m unittest discover -s tests
```
