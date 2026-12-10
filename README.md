# PASS Studio v0.4.0

蛋白质组学统一桌面工具箱（Cage-Style Omics Desktop Toolbox）——便携单目录收纳所有自研插件与统一共享 Python 3.12 运行时，**工作站只需拷入单个 `PASS Studio.exe` 即可按需一键安装、SHA-256 校验、版本回滚与独立窗口启动**。

## 工作站极简部署（便携单目录模式）

1. 在工作站新建任意目录，例如 `D:\PASS\`，仅拷入一个 [PASS Studio v0.4.0.exe](https://github.com/DianaQWQ/PASS-Studio/releases/latest) 并双击运行。
2. PASS Studio 会自动启用**便携单目录模式**，所有文件全部收敛在同级目录下，绝不散落到 C 盘或系统目录：
   ```text
   D:\PASS\
   ├── PASS Studio v0.4.0.exe    # 唯一入口程序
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
