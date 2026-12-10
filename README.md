# PASS Studio v0.3.0

蛋白质组学统一桌面工具箱（Cage-Style Omics Desktop Toolbox）——将你所有的自研与常用组学桌面软件收进一个清爽的工具箱，**点击图标即可直接打开各工具的独立窗口**，同时统一管理 GitHub Releases 更新、工作台自更新、历史版本回滚与共享引擎路径。

## 核心能力

- **图标网格工具箱（点击即开独立窗口）**：
  - **PASS 自研套件**：`ProSearch PASS`、`PRM PASS`、`ProMS PASS`、`Parquet 转换器`
  - **常用外部组学软件**：`FragPipe`、`MaxQuant`、`Skyline`、`GraphPad Prism`、`RStudio`
  - **自定义工具与真实图标提取**：随时添加本机任意 `.exe` / `.lnk` / `.bat` / `.cmd`，自动提取 Windows 应用真实图标缓存显示；也可在管理弹窗手动更换 `.png` / `.ico` 图标。
  - **拖拽排序与隐藏恢复**：直接拖拽同组卡片调整顺序；在任意工具 `⚙` 弹窗可隐藏本机不用的软件，并在「工具箱布局」一键恢复显示或重置排序。
  - 已打开的窗口再次点击图标会自动前置唤醒（支持 PyInstaller `--onefile` 进程树识别），卡片亮起绿色运行状态指示灯。
- **GitHub 更新中心与工作台自更新**：
  - 支持 **PASS Studio 自身一键升级**（下载 Release + 自动校验 `.sha256` + 备份旧版 + 重启替换）
  - 统一检查 `ProSearch-PASS`、`PrmWorkbench`、`ProMS-PASS`、`ParquetConverter` 的公开/私有仓库 Release（复用 `gh auth` 或 Windows DPAPI 加密 PAT）
  - 支持每 12 小时启动后后台静默检查更新（可在「工具箱布局」开关）
- **统一发布脚本**：内置 [scripts/release_tool.py](scripts/release_tool.py)，一条命令为全套件构建成品、生成 `.sha256` 并发布到 GitHub Releases。
- **共享引擎与基础库**：
  - 一次配置 `FragPipe`、`MaxQuant`、`SkylineCmd`、`FASTA`、`Rscript`，启动任意工具窗口时自动注入 `PASS_*` 环境变量。
- **Cage 极简桌面外观**：
  - 14 套 WCAG 对比度校验预设（浅/深色独立挑选）、可拖拽折叠侧栏、Windows 11 DWM 原生标题栏联动。

## 运行与一键发布

开发运行（复用本地 Python 3.12 + pywebview 环境）：

```powershell
D:\ProSearch-PASS\.work\ui-env\Scripts\python.exe D:\PASS-Studio\studio.py
```

使用统一发布脚本构建单文件 Windows 程序并生成 `.sha256`：

```powershell
D:\ProSearch-PASS\.work\ui-env\Scripts\python.exe D:\PASS-Studio\scripts\release_tool.py pass-studio v0.3.0
# 加上 --publish 可直接发布到 GitHub Releases
```

同样支持打包发布其他套件：

```powershell
D:\ProSearch-PASS\.work\ui-env\Scripts\python.exe D:\PASS-Studio\scripts\release_tool.py prm-pass v1.6.6 --publish
D:\ProSearch-PASS\.work\ui-env\Scripts\python.exe D:\PASS-Studio\scripts\release_tool.py parquet-converter v1.0.0 --publish
```

## 致谢

前端视觉设计令牌、WCAG 14 主题引擎与 Windows DWM 标题栏同步架构参考自 [Claude Cage](https://github.com/d0k3/cage)（MIT License）。
