# PASS Studio v0.7.5

Report PASS（原 Spectronaut PASS）支持 DIA-NN 和 Spectronaut，统一输出 V12 离线报告和配套 Excel。完整便携套装包含 ProSearch PASS、DIA-NN PASS、PRM PASS、ProMS PASS 与 Report PASS。

原有本地 AI 工作台、资料问答、模型管理和确认式原生分析工作流，同时统一 PRM PASS v1.7.0 的峰形分块显示、积分修订与报告导出。AI 模型使用本机 Strata 服务，模型权重及个人配置由本机管理。

蛋白质组学统一桌面工具箱（Cage-Style Omics Desktop Toolbox）——便携单目录收纳所有自研插件与统一共享 Python 3.12 运行时，**工作站只需拷入单个 `PASS Studio.exe` 即可按需一键安装、SHA-256 校验、单版本升级与独立窗口启动**。

## 统一源码仓库

从此仓库克隆一次即可获取 Studio 本体、五个内置组件。组件是普通 Git 目录，原始提交历史、分支和标签均保留。

```text
PASS-Studio/
├── studio.py                     # Studio 入口
├── core/、frontend/、assets/      # Studio 公共服务与界面
├── plugins/
│   ├── ProSearch-PASS/
│   ├── DIA-NN-PASS/
│   ├── PrmWorkbench/
│   ├── ProMS-PASS/
│   └── Spectronaut-PASS/
└── scripts/release_tool.py       # 统一 Windows 打包与发布
```

```powershell
git clone https://github.com/DianaQWQ/PASS-Studio.git
cd PASS-Studio
git lfs pull
python studio.py
```

统一 GitHub Release 使用独立版本标签：Studio 为 `vX.Y.Z`，组件使用 `ProSearch-PASS/`、`DIA-NN-PASS/`、`PrmWorkbench/`、`ProMS-PASS/` 和 `Spectronaut-PASS/` 前缀。组件发布不占用 Studio 的最新版本。

统一打包入口示例：

```powershell
python scripts/release_tool.py pass-studio v0.7.5
python scripts/release_tool.py prosearch-pass v0.4.8
python scripts/release_tool.py dia-nn-pass v0.4.16 --diann-python-dir <嵌入式Python目录> --diann-deps <依赖目录>
python scripts/release_tool.py prm-pass v1.7.0
python scripts/release_tool.py spectronaut-pass v2.1.1 --cytoscape-dir <Cytoscape便携目录>
python scripts/release_tool.py proms-pass v2026.12.03.1 --proms-package <已验证的便携包目录>
```

### 开发与正式发布

1. 新任务先运行 `git fetch origin main`，从最新 `origin/main` 建分支或工作树。已有工作先保留，合并到主线并完成测试后再发布。以上命令默认只在本地打包。
2. 正式发布使用已登录的 GitHub CLI。加 `--check` 只做发布资格检查。加 `--publish` 才会构建并上传。GitHub Actions 的发布入口也调用同一脚本。构建前及上传前均需工作区干净、本地 main 和 GitHub main 指向同一提交、版本与源码一致且高于该组件最新正式版、标签未被占用。标签指向构建提交。检查失败时保留现场，先同步或修正版本，避免直接手动上传。
3. ProMS 仍走独立 Windows 构建。正式包的 `RELEASE.json` 需记录相同版本和当前提交 `source_commit`。历史包可用于本地测试和已发布套装，不能重新标记为新版本。

### 整套便携包

```powershell
python scripts/bundle_suite.py --plan
python scripts/bundle_suite.py --python-runtime D:\PASS\runtime\python312 --output .work\PASS-Studio-Full.zip
```

默认按版本号选择 Studio 和五个组件各自最新的 GitHub 正式版，跳过草稿和预发布。可指定已有文件复用，缺少的文件自动下载，全部核对 GitHub SHA-256。打包期间若有更新则停止并提示重试。未发布的源码不会进入套装。仅本地试装时可用 `--offline` 并显式传入全部六个文件，此模式不校验正式版。输出 ZIP 须使用新路径。

## 工作站极简部署（便携单目录模式）

1. 在工作站新建任意目录，例如 `D:\PASS\`，仅拷入一个 [PASS Studio v0.7.5.exe](https://github.com/DianaQWQ/PASS-Studio/releases/latest) 并双击运行。
2. PASS Studio 会自动启用**便携单目录模式**，所有文件全部收敛在同级目录下，绝不散落到 C 盘或系统目录：
   ```text
   D:\PASS\
   ├── PASS Studio v0.7.5.exe    # 唯一入口程序
   ├── config\                   # toolbox.json / appearance.json / DPAPI 加密 Token / 图标缓存
   ├── runtime\python312\        # 统一共享便携 Python 3.12（含 matplotlib，一键自动部署）
   └── plugins\                  # 按需下载的独立插件与历史版本（自带 pass-plugin.json）
       ├── prosearch-pass\
       ├── dia-nn-pass\
       ├── prm-pass\
       ├── proms-pass\
       └── spectronaut-pass\
   ```
3. 在「设置 → GitHub 更新认证」填入一次只读 GitHub PAT（Windows DPAPI 加密保存，私有仓库无需公开）。
4. 回到主页直接点击任意未安装的 PASS 工具卡片即可一键下载安装（需 Python 的插件会自动部署 `runtime\python312\`），安装完毕再次点击即开独立窗口。

## 核心能力

- **统一共享便携 Python 3.12 运行时**：`PRM PASS` 与 `Report PASS` 共用 `runtime\python312\pythonw.exe`（自动配置 `matplotlib/numpy/pillow`），工作站无需安装系统 Python，且支持运行态绿灯、窗口前置唤醒与进程日志。
- **托管插件单版本更新**：每个插件包独立安装并生成 `pass-plugin.json`，更新成功后自动移除旧版。
- **共享引擎与全局外观联动**：一次配置 `FragPipe`、`MaxQuant`、`SkylineCmd`、`FASTA`、`Rscript` 与 Cage 14 套 WCAG 主题，启动子工具时自动注入 `PASS_*` 环境变量与 `PASS_APPEARANCE_FILE`。
- **工具箱自更新 + 拖拽排序 + 隐藏恢复 + 真实 `.exe` 图标提取**。
- **统一发版脚本**：内置 [scripts/release_tool.py](scripts/release_tool.py)，一条命令完成全套件打包、`.sha256` 生成与 GitHub Release 发布。

## 致谢

前端视觉设计令牌、WCAG 14 主题引擎与 Windows DWM 标题栏同步架构参考自 [Claude Cage](https://github.com/d0k3/cage)（MIT License）。

### v0.7.5 AI 助手响应与对话管理

- 简单问候和常见概念问答可跳过任务检索，减少等待。
- 显示检索和生成阶段、耗时及字符生成速度，支持停止当前回复。
- 在「最近对话」中可逐条删除本地对话。删除前需要确认，分析任务和结果文件会保留。

### v0.7.4 统一 AI 助手

工作台 AI 助手新增 ProSearch PASS、DIA-NN PASS、PRM PASS 和 Report PASS 任务入口。可以用简短中文指令预填部分参数，也可以直接选择模块。执行前请核对样本、数据库和参数。

- ProSearch PASS 支持 FragPipe 搜库和 PRM 靶标表导出，默认只预演。
- DIA-NN PASS 支持常规蛋白组与五类修饰预设。搜库完成后可将有效蛋白矩阵交给 Report PASS。
- PRM PASS 支持模板和历史定量参数，返回质控摘要。
- Report PASS 支持分组核对、差异分析和报告生成，联网富集和 PPI 默认关闭。

本次更新仅包含工作台。请按需安装对应插件、共享环境和外部引擎。任务面板可独立使用，自由对话需要连接本地模型。

### v0.7.3 更新中心

更新与版本中心改为紧凑列表，集中展示组件、当前版本和更新状态。展开详情可查看更新说明及校验信息。

已是最新版的组件不再显示重复安装按钮。托管插件可在管理窗口确认重新安装。检查完成且没有可用更新时，一键更新按钮自动置灰。

### v0.7.2 HTTPS 修复

修复部分 Windows 构建缺少证书拒绝列表导致的 HTTPS 初始化失败。若旧版检查更新时报 `[Errno 2]`，请退出工作台，手动替换主程序并更新快捷方式，保留 config、plugins 和 runtime 目录。

一键更新按共享运行环境、已安装的托管插件、工作台的顺序执行。已打开的插件会提示关闭，其他独立项目可继续。工作台下载后点击重启完成切换。手动检查可选包含 GitHub 标记的数字版本预发布包，一键更新只选正式版。每次检查共用同一份分页发布列表，缺少有效 SHA-256 的包无法安装。

PRM 和 Report 共用的 Python 3.12 通过独立通道 PASS-Runtime/ 发布。运行 python scripts/release_tool.py pass-runtime v1.0.0 可构建干净环境。发布仍需通过同一套 main、版本和标签检查。

插件发布脚本对含有独立依赖目录的 ZIP 生成 PASS-code 小包，附带逐文件 SHA-256。已安装的工作站可验证并复用原有依赖，首次安装或依赖不一致时采用完整包。单文件 EXE 仍按完整程序更新。PRM 的 data 与 DIA-NN 的 config、runs、databases、engine 随升级迁移并逐文件校验。同名文件存在内容冲突时保留原版本。请将额外的自建数据目录放在托管 releases 目录外。升级过程中临时暂存旧程序以便在切换失败时恢复，成功后清理。外部程序、开发目录与 GitHub 历史发布不参与清理。
