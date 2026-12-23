# PASS Studio v0.6.1

v0.6.1 将 DIA-NN PASS v0.4.1 纳入内置组件，支持统一安装、启动、更新及完整便携打包。

v0.6.0 合并本地 AI 工作台、资料问答、模型管理和确认式原生分析工作流，同时统一 PRM PASS v1.7.0 的峰形分块显示、积分修订与报告导出。AI 模型使用本机 Strata 服务，模型权重及个人配置由本机管理。

蛋白质组学统一桌面工具箱（Cage-Style Omics Desktop Toolbox）——便携单目录收纳所有自研插件与统一共享 Python 3.12 运行时，**工作站只需拷入单个 `PASS Studio.exe` 即可按需一键安装、SHA-256 校验、版本回滚与独立窗口启动**。

## 统一源码仓库

从此仓库克隆一次即可获取 Studio 本体、五个内置组件。组件是普通 Git 目录，原始提交历史、分支和标签均保留。

```text
PASS-Studio/
├── studio.py                     # Studio 入口
├── core/、frontend/、assets/      # Studio 公共服务与界面
├── plugins/
│   ├── ProSearch-PASS/
│   ├── PrmWorkbench/
│   ├── ProMS-PASS/
│   ├── ParquetConverter/
│   └── DIA-NN-PASS/
└── scripts/release_tool.py       # 统一 Windows 打包与发布
```

```powershell
git clone https://github.com/DianaQWQ/PASS-Studio.git
cd PASS-Studio
git lfs pull
python studio.py
```

各组件开发环境和专用依赖请见其目录下的 README：[ProSearch PASS](plugins/ProSearch-PASS/README.md)、[PRM PASS](plugins/PrmWorkbench/README.md)、[ProMS PASS](plugins/ProMS-PASS/README.md)、[Parquet 转换器](plugins/ParquetConverter/README.md)。五个内置组件的源码开发目录自动相对于仓库根目录定位。

[DIA-NN PASS](plugins/DIA-NN-PASS/README.md) 提供 FASTA 预测建库、常规蛋白组与五类 PTM 并行搜库。可在 Studio 内置工具列表安装和更新，也可从 [独立版本发布页](https://github.com/DianaQWQ/PASS-Studio/releases/tag/DIA-NN-PASS/v0.4.1) 下载便携包。需另备 DIA-NN 命令行程序及 FASTA。

统一 GitHub Release 使用独立版本标签：Studio 为 `vX.Y.Z`，组件分别为 `ProSearch-PASS/vX.Y.Z`、`PrmWorkbench/vX.Y.Z`、`ProMS-PASS/vX.Y.Z`、`ParquetConverter/vX.Y.Z` 和 `DIA-NN-PASS/vX.Y.Z`。历史组件版本保留原始标签对应的提交；旧 release 可继续作为兼容下载来源。新的组件发布不占用 Studio 的最新版本。

统一打包入口示例：

```powershell
python scripts/release_tool.py pass-studio v0.6.1
python scripts/release_tool.py prosearch-pass v0.4.9
python scripts/release_tool.py dia-nn-pass v0.4.1 --diann-python-dir <嵌入式Python目录> --diann-deps <依赖目录>
python scripts/release_tool.py prm-pass v1.6.7
python scripts/release_tool.py parquet-converter v1.0.1
python scripts/release_tool.py proms-pass v2026.11.27.2 --proms-package <已验证的便携包目录>
```

本体、搜库组件使用指定 Python 环境中的 PyInstaller（可通过 `--python` 指定）；ProMS PASS 继续使用其锁定的独立 Windows 构建流程。添加 `--publish` 将制品与 SHA-256 上传到统一仓库。

完整便携套装可使用 `scripts/bundle_suite.py` 将已构建的 Studio、五个组件发布资产与共享 Python 3.12 目录打包为单一 ZIP。运行 `python scripts/bundle_suite.py --help` 查看所需输入。解压后即可通过 Studio 入口启动已安装的各组件。

## 工作站极简部署（便携单目录模式）

1. 在工作站新建任意目录，例如 `D:\PASS\`，仅拷入一个 [PASS Studio v0.6.0.exe](https://github.com/DianaQWQ/PASS-Studio/releases/latest) 并双击运行。
2. PASS Studio 会自动启用**便携单目录模式**，所有文件全部收敛在同级目录下，绝不散落到 C 盘或系统目录：
   ```text
   D:\PASS\
   ├── PASS Studio v0.6.0.exe    # 唯一入口程序
   ├── config\                   # toolbox.json / appearance.json / DPAPI 加密 Token / 图标缓存
   ├── runtime\python312\        # 统一共享便携 Python 3.12（含 matplotlib，一键自动部署）
   └── plugins\                  # 按需下载的独立插件与历史版本（自带 pass-plugin.json）
       ├── prosearch-pass\
       ├── prm-pass\
       ├── proms-pass\
       └── parquet-converter\
   ```
3. 在「设置 → GitHub 更新认证」填入一次只读 GitHub PAT（Windows DPAPI 加密保存，私有仓库无需公开）。
4. 回到主页直接点击任意未安装的 PASS 工具卡片即可一键下载安装（需 Python 的插件会自动部署 `runtime\python312\`），安装完毕再次点击即开独立窗口。

## 核心能力

- **统一共享便携 Python 3.12 运行时**：`PRM PASS` 与 `Parquet 转换器` 共用 `runtime\python312\pythonw.exe`（自动配置 `matplotlib/numpy/pillow`），工作站无需安装系统 Python，且支持运行态绿灯、窗口前置唤醒与进程日志。
- **插件化架构与版本回滚**：每个插件包独立安装并生成 `pass-plugin.json`，支持多版本保留与一键回滚。
- **共享引擎与全局外观联动**：一次配置 `FragPipe`、`MaxQuant`、`SkylineCmd`、`FASTA`、`Rscript` 与 Cage 14 套 WCAG 主题，启动子工具时自动注入 `PASS_*` 环境变量与 `PASS_APPEARANCE_FILE`。
- **工具箱自更新 + 拖拽排序 + 隐藏恢复 + 真实 `.exe` 图标提取**。
- **统一发版脚本**：内置 [scripts/release_tool.py](scripts/release_tool.py)，一条命令完成全套件打包、`.sha256` 生成与 GitHub Release 发布。

## 致谢

前端视觉设计令牌、WCAG 14 主题引擎与 Windows DWM 标题栏同步架构参考自 [Claude Cage](https://github.com/d0k3/cage)（MIT License）。
