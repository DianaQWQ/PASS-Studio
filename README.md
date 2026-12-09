# ProSearch PASS

ProSearch PASS 是独立的 Windows 质谱搜库工作台。此版本提供 FragPipe 入口，基于 FragPipe 24.0 的命令行约定。

## 启动与运行

1. 双击 `dist/ProSearch PASS v0.4.0.exe`。界面采用 Cage 风格工作台与 14 套 WCAG 动态主题引擎。进入左侧「运行设置」选择已配置的 FragPipe 安装目录。
2. 在「搜库流程」选择「多肽组学」，填入本次蛋白 FASTA。使用其他分析设置时选「自选 FragPipe 工作流」，再导入 `.workflow`。自选工作流可使用自身的 FASTA 路径。每次运行都会保存实际使用的工作流副本。
3. 导入 FragPipe `.fp-manifest` 样本清单，或添加质谱文件与 Bruker `.d` 样本。手工添加的样本默认是 DDA，并以文件名作为实验名称。按实验设计编辑名称、重复和采集类型。
4. 设置结果保存位置。需要显式指定 MSFragger 等组件时，打开「工具设置…」选择组件目录；可在同处设置 Python、DIA-NN、线程数及内存。
5. 点击「预检工作流」运行 FragPipe `--dry-run`，或点击「运行 FragPipe」执行正式任务。预检退出和正式搜库完成分别显示。

每次任务使用新的 `fragpipe-<日期>-<编号>` 目录。`inputs/` 保存实际工作流和样本清单，`output/` 保存 FragPipe 原生结果，`fragpipe.log` 保存进程输出，`job.json` 记录实际命令、参数、退出码和识别到的报告。可从窗口打开任务目录。

FragPipe 和 MSFragger 按用户自己的安装及许可运行。[FragPipe 24.0 安装包](https://github.com/Nesvilab/FragPipe/releases/tag/24.0) · [官方组件下载](https://msfragger-upgrader.nesvilab.org/upgrader/) · [FragPipe 命令行说明](https://fragpipe.nesvilab.org/docs/tutorial_headless.html)

「多肽组学」内置流程来自用户提供的 `fragpipe.workflow`，保留非特异性搜库、IM-MS、候选肽长度 7–45、原修饰设置、Percolator、IonQuant 等参数。FASTA、程序路径、结果目录和计算资源由本机任务提供。流程名称、源文件 SHA256 和实际运行工作流 SHA256 记录在 `job.json`。

## 源码运行与构建

使用 Windows Python 3.12 和 Microsoft Edge WebView2。界面依赖 pywebview 6.1，打包使用 PyInstaller。

```powershell
python desktop.py
python desktop.py run --help
$frontend = (Resolve-Path -LiteralPath '.\frontend').Path + ':frontend'
$workflows = (Resolve-Path -LiteralPath '.\workflows').Path + ':workflows'
$icon = (Resolve-Path -LiteralPath '.\assets\prosearch-pass.ico').Path
python -m PyInstaller --onefile --windowed --name 'ProSearch PASS v0.4.0' --icon $icon --add-data $frontend --add-data $workflows --distpath '.\dist' --workpath '.\.work\build-ui' --specpath '.\.work' '.\desktop.py'
```

MaxQuant 是下一阶段的独立接入项。
