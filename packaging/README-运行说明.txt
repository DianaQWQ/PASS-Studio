ProMS PASS Windows x64 便携版

1. 将 ZIP 完整解压到本机当前用户有权限的目录，可包含中文和空格。
2. 双击 ProMS PASS.exe。默认打开最新 React 界面。
3. 左侧“批处理”进入新版独立批处理页；也可使用“启动批处理.cmd”。
4. “自定义数据分析”仅提供通用绘图；DAVID、GO/KEGG 和组学专项图位于“组学数据分析 → 文件与专项绘图”。本版不提供旧工作台入口。

必须保留 EXE 与整个 _internal 文件夹。无需自行安装 Python、R、Node.js、.NET 或 WebView2；首次启动不下载依赖，不需要管理员权限。
支持 Windows 10 22H2 / Windows 11 的 x64 本地磁盘路径；不支持网络共享/UNC 路径。其他版本的兼容性见 RELEASE.json 验证记录。
配置、缓存、邮箱偏好、用户预设和默认结果保存至 %LOCALAPPDATA%\ProMS PASS Portable；可在界面修改结果位置。不会写入安装目录中的程序资源。
本包不含个人邮箱、认证信息、用户预设、实验数据或历史结果。示例模板不是实验数据。
DAVID 在线功能仍需网络和用户自己的注册信息；本机分析和绘图可离线运行。
启动失败日志位于 %LOCALAPPDATA%\ProMS PASS Portable\logs。
固定 WebView2 和 .NET 环境随包更新，不会自动替换为开发机或系统安装版本。

运行环境与本次验证见 RELEASE.json；第三方许可见 THIRD-PARTY-NOTICES.txt、third-party-licenses 和各运行环境许可。R 和附加包对应源码见 third-party-sources。
日常操作见 README.md；计算方法见 docs/METHODS.md；构建和验证见 docs/DEVELOPMENT.md。
