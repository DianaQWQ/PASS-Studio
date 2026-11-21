# CSF OXT 双路定量示例与批次说明

本文记录工作台随附的 **CSF OXT · 40 min** 与 **OXT 标准品 · 20 min** 预设、相关 Skyline 模板资产及对应试验批次的定量口径。工作台本身的通用操作见 [README.md](../README.md)，技术架构与维护说明见 [HANDOFF.md](../HANDOFF.md)。

## 内置 OXT 模板资产

- 配置文件：
  - [assets/builtin-templates.json](../assets/builtin-templates.json)：内置预设的默认元数据（含 `CSF OXT · 40 min` 与 `OXT 标准品 · 20 min`）。
  - [assets/oxt-profile.json](../assets/oxt-profile.json)：OXT 肽段序列（`CYIQNCPLG`）、二硫键与酰胺化修饰标识、默认定量离子及绘图标题配置。
  - [assets/custom1-ms1.json](../assets/custom1-ms1.json)：自定义积分 1 的窗口搜索与质控参数。
  - [assets/oxt-ms1.sky](../assets/oxt-ms1.sky)、[assets/oxt-ms2.sky](../assets/oxt-ms2.sky)：内置一价轻重标定量（含二价诊断前体）的 Skyline 模板工程。
- **CSF OXT · 40 min** 修饰与默认提取：
  - 包含 Cys1–Cys6 二硫键、C 端酰胺和重标修饰。
  - 模板默认双路均为 Centroided 10 ppm；MS1 默认使用一价轻重标的 `M` 和 `M+1`，MS2 默认使用一价轻重标的 `y3⁺` 和 `b6⁺`（二价前体色谱仅作诊断）。
  - MS1 提取可在定量设置中切换为 TOF 30,000，MS2 Centroided 容差可调整；定量离子也可选择固定 `M`，或按重标净面积排名前 1–3 对同位素峰 / 前 1–5 对碎片。

## 2026-10-12 CSF OXT 批次流程与验收基准

1. 在 **新建任务 → 载入预设** 选择 **CSF OXT · 40 min**，选中同一采集方法的 Bruker `.d` 文件夹。
2. 在 **采集预设 CSV（预期 RT）** 选择 `prmPasefTargets.csv`（其中 `RT [s]` 与 `RT Range [s]` 按秒读取，按 Q1 m/z 和电荷匹配）。该批预设的一价轻标、重标 RT 分别为 22.4 与 22.5 min，一价共用采集窗口为 20.0–24.9 min；留空时使用模板中的预期 RT 22.6 min。
3. **比值图与手调复核**：任务生成 `light-heavy-ratios.png`。从对应路线点 **查看入选离子**，在 Skyline 调整边界并保存后，回工作台点击 **更新积分**（或用 **选择 .sky…** 关联另存文件），即可生成 `integration-updates/` 对照报告与更新后的比值图。
4. **验收核对项**：
   - 使用 2026-10-12 的 6 针 OXT 与采集预设，在相同 MS1 提取、MS1 前 1 对、MS2 前 2 对设置下分别运行两种边界算法，核对 `run.json` 的 6/6 导入、命令退出状态与每针入选离子。
   - 用单一路线修改一个样品的边界并保存，在工作台更新积分后核对 `comparison.csv` 的样品、路线、变化值与更新后的比值图。
   - 注：原实验室工作站中的 `D:\skyline` 目录下的 `OXT_20261012_*` 子目录保存了早期试验工程，仅用于原工作站本地溯源。
