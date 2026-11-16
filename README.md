# prm-PASEF 定量工作台 v1.0.0

双击 **启动工作台.cmd**。本机启动需要 64 位 Python 3.12、Microsoft Edge WebView2 和可运行的 SkylineCmd。React 界面已构建，pywebview 运行库已放在 `runtime`，日常使用可离线。模板、配置和结果保存在 `data`。

## 日常操作

1. 打开 **新建任务**。浏览并多选 Bruker `.d` 文件夹，或逐行粘贴路径。再选择一份 PRM 靶标 CSV。样品表会逐针检查 `analysis.tdf` 和 `analysis.tdf_bin`，并显示采集方法。靶标表可核对修饰肽序列、电荷、Q1、预期 RT 和 1/K0。
2. 同一采集方法共用一个模板。唯一匹配会自动选用。多个版本均匹配时，在该方法旁选定本批版本。找不到匹配时，可按样品读取到的采集方法新建。
3. 点击 **开始批量定量**。右栏显示已写入 Skyline 工程的针数、当前提取或导出阶段、命令日志。取消会停止当前 SkylineCmd 并保留日志。
4. 在 **结果** 中查看碎片峰面积和每针每前体定量。**导出报告** 保存包含两张 CSV 和运行记录的 ZIP。**在 Skyline 中打开** 可复核原始色谱、积分和离子对。结果目录中每种采集方法有自己的 `.sky` / `.skyd`、设置与原始 Skyline 积分表。

随软件提供 **花药 prm-PASEF · 40 min v1.0** 和 **OXT 标准品 · 20 min v1.0** 参数模板。若未找到 Skyline，在 **参数模板 → 本机 Skyline** 选择和 `Skyline.exe` 同目录的 `SkylineCmd.exe`，再点击 **检查并保存路径**。

## 模板与定量口径

- **参数模板** 可从现有 `.sky` 导入设置，新建版本、复制参数或停用旧版本的匹配。模板按仪器、prm-PASEF 模式、采集 m/z 范围，以及样品中可读取的 LC / MS 方法名匹配。对照、处理和重复按方法归组。内置花药模板以现有花药 `.sky` 为基础，使用 MS2 TOF 50,000、Q1 容差 0.055 Da、MS2 m/z 200–1250、RT 全宽 5 min、1/K0 全宽 0.30。RT 和淌度均以 CSV 的靶标值为中心。
- 支持 Bruker 的 `External ID,Description,Mass [m/z],Charge,RT（min）,RT Range [min],IM[1/K0]`。用 `Modified Sequence` 可明确提供方括号质量差，例如 `C[+57.021464]`。现有 CSV 中三个未写 CAM 的含 C 肽段根据 Q1 补注，随后与 Skyline 逐条复核。提取使用模板的统一 RT 窗宽。
- 模板可附加经过验证的离子对 CSV。用相同前体列并增加 `Product Name`、`Product m/z` 和 `Product Charge`，一个离子对一行。优先复用同一修饰序列、电荷和 Q1 的模板离子对。也可在靶标表中直接提供上述三列。只有 Q1 时，生成范围内的理论 b/y 碎片并标记 **离子对待复核**。
- 前体定量是 Skyline 积分的 MS2 碎片正峰面积之和。无正峰时前体面积留空，碎片报告保留 Skyline 实际返回的 0，并将未返回的面积留空。部分碎片无正峰、峰截断和 RT 超窗会列入质控。理论候选的面积属于待复核结果。

`data/runs` 中每次运行独立保存。其中 `run.json` 记录使用的模板版本、Skyline 版本、原始文件、各命令退出状态和实际 replicate。随附的 `verify.py` 用于复核本机两针花药的验收结果。

## 从 GitHub 源码启动

在 Windows 安装 64 位 Python 3.12 和 Node.js 24，并在项目目录运行以下命令。构建完成后双击 **启动工作台.cmd**。

```powershell
python -m pip install -r requirements.txt --target runtime
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run build
```
