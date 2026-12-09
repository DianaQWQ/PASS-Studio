# PASS Studio v0.2.0

蛋白质组学统一桌面工具箱（Cage-Style Omics Desktop Toolbox）——将你所有的自研与常用组学桌面软件收进一个清爽的工具箱，**点击图标即可直接打开各工具的独立窗口**，同时统一管理 GitHub Releases 更新、历史版本回滚与共享引擎路径。

## 核心能力

- **图标网格工具箱（点击即开独立窗口）**：
  - **PASS 自研套件**：`ProSearch PASS`、`PRM PASS`、`ProMS PASS`、`Parquet 转换器`
  - **常用外部组学软件**：`FragPipe`、`MaxQuant`、`Skyline`、`GraphPad Prism`、`RStudio`
  - **自定义工具**：随时添加本机任意 `.exe` / `.lnk` / `.bat` / `.cmd` 到工具箱
  - 已打开的窗口再次点击图标会自动前置唤醒（支持 PyInstaller `--onefile` 进程树识别），瓷砖上显示绿色运行状态指示灯。
- **独立工具管理弹窗（右键或点 ⚙）**：
  - 自由切换 `GitHub 托管版` / `本机已有目录` / `本地开发源码` 三种运行来源
  - 一键切换或回滚历史版本（支持 `ProMS PASS` 的 `releases/` 多版本与托管版本）
  - 支持「再开一个窗口」、停止进程、查看实时输出日志、打开所在目录
- **GitHub 更新与版本中心**：
  - 统一检查 `ProSearch-PASS`、`PrmWorkbench`、`ProMS-PASS`、`ParquetConverter` 的 GitHub Releases
  - 自动复用本机 `gh auth` 登录凭证（支持私有仓库），也支持 Windows DPAPI 加密保存 PAT
  - 下载自动校验 `.sha256` sidecar，原子切换版本
- **共享引擎与基础库**：
  - 一次配置 `FragPipe`、`MaxQuant`、`SkylineCmd`、`FASTA`、`Rscript`，启动任意工具窗口时自动注入 `PASS_*` 环境变量
- **Cage 极简桌面外观**：
  - 14 套 WCAG 对比度校验预设（浅/深色独立挑选）、可拖拽折叠侧栏、Windows 11 DWM 原生标题栏联动

## 运行与打包

开发运行（复用本地 Python 3.12 + pywebview 环境）：

```powershell
D:\ProSearch-PASS\.work\ui-env\Scripts\python.exe D:\PASS-Studio\studio.py
```

单文件 Windows 打包：

```powershell
D:\ProSearch-PASS\.work\ui-env\Scripts\python.exe -m PyInstaller `
  --noconfirm --onefile --windowed `
  --name "PASS Studio v0.2.0" `
  --icon "D:\PASS-Studio\assets\pass-studio.ico" `
  --add-data "D:\PASS-Studio\frontend;frontend" `
  --distpath "D:\PASS-Studio\dist" `
  --workpath "D:\PASS-Studio\.work\build" `
  --specpath "D:\PASS-Studio\.work" `
  "D:\PASS-Studio\studio.py"
```

## 致谢

前端视觉设计令牌、WCAG 14 主题引擎与 Windows DWM 标题栏同步架构参考自 [Claude Cage](https://github.com/d0k3/cage)（MIT License）。
