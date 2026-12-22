# ProSearch PASS

ProSearch PASS 是独立的 Windows 质谱搜库工作台。此版本提供 FragPipe 入口，基于 FragPipe 24.0 的命令行约定。

## 启动与运行

1. 双击 `dist/ProSearch PASS v0.4.8.exe`。进入左侧「运行设置」选择已配置的 FragPipe 安装目录及需要指定的组件路径。
2. 在「搜库流程」选择「多肽组学（DDA）」或自定义预设，再核对蛋白 FASTA。可在 FASTA 下方输入或浏览结果目录，也可在左侧「最近任务」旁选择，两处使用同一个目录。「自选 FragPipe 工作流」可直接选 `.workflow`，并使用它自带的 FASTA 路径。
3. 点「添加样品」导入 FragPipe `.fp-manifest` 样本清单、添加质谱文件或添加 Bruker `.d`。手动添加时采用预设的默认采集类型，导入清单时沿用清单中的标注。
4. 首页「运行资源」可填写 CPU 线程数和内存上限。修改会保存到本机设置，下次启动时沿用。
5. 点击「预检工作流」运行 FragPipe `--dry-run`，或点击「运行 FragPipe」执行正式任务。预检退出和正式搜库完成分别显示。

结果目录及其上级路径不能包含中文。每次任务使用新的 `fragpipe-<日期>-<编号>` 目录。`inputs/` 保存实际工作流和样本清单，`output/` 保存 FragPipe 原生结果，`fragpipe.log` 保存进程输出，`job.json` 记录实际命令、参数、退出码和识别到的报告。

左侧「最近任务」和独立的「结果报告」页均显示所选结果目录下的全部历史任务。「结果报告」页可打开报告、任务目录或查看运行日志。已结束的本软件任务可通过「删除结果…」将该任务目录移入 Windows 回收站。

FragPipe 和 MSFragger 按用户自己的安装及许可运行。[FragPipe 24.0 安装包](https://github.com/Nesvilab/FragPipe/releases/tag/24.0) · [官方组件下载](https://msfragger-upgrader.nesvilab.org/upgrader/) · [FragPipe 命令行说明](https://fragpipe.nesvilab.org/docs/tutorial_headless.html)

从 PASS Studio 启动时，ProSearch 可读取共享的 FragPipe 安装目录和 FASTA 浏览位置，并跟随 Studio 外观。可以在「外观与主题」启用 ProSearch 独立外观。Studio 以便携模式运行时，ProSearch 配置保存在 Studio 的 `config/prosearch-pass` 下。

「多肽组学（DDA）」内置流程来自用户提供的 `fragpipe.workflow`，保留非特异性搜库、IM-MS、候选肽长度 7–45、原修饰设置、Percolator、IonQuant 等参数。左侧「预设库」可导入工作流、新增、编辑和删除预设，也可恢复内置预设。预设保存在本机，可指定默认 FASTA 和采集类型。软件保存导入工作流的副本。流程名称、源文件 SHA256 和实际运行工作流 SHA256 记录在 `job.json`。

## PRM 靶向

打开左侧「PRM 靶向」，选择靶肽清单和已完成的 `combined_ion.tsv`。靶肽清单接受 XLSX（第一个工作表）、TSV 或 CSV，至少包含「多肽序列」或 `Peptide Sequence`。序列可内嵌修饰质量，例如 `M(+15.99)`，也可使用 `Modified Sequence` 列。有 `Charge` 或「电荷」时按指定电荷匹配，留空时保留该序列和修饰状态的各个已检出电荷。

在「离子报告」旁点「选分析批次…」可直接读取已完成 FragPipe 批次的 `combined_ion.tsv`。靶肽清单由用户单独导入。选择「导出完整 CSV」可保留全部列，「导出质谱输入 CSV」会省略 `Gene` 列。两种导出使用同一份筛选结果。

点击「筛选并计算」可查看结果、未匹配及已过滤的条目。导出范围为电荷 2+、3+ 或 4+、至少 7 个氨基酸的离子，允许未修饰肽及仅含 M 甲基化（约 +14.02 Da）或 M 氧化（约 +15.99 Da）的肽。对每个离子的非零 `Apex Retention Time` 和 `Apex Ion Mobility` 分别取平均。导出的 RT 保留一位小数，IM 窗口两端由未舍入的 IM 均值减、加 0.05 得到，并保留四位小数。CSV 沿用模板的隔离窗 3 m/z、RT 范围 300 秒，CE 留空。

## 源码运行与构建

使用 Windows Python 和 Microsoft Edge WebView2。界面使用 pywebview 6.1 和 pythonnet 3.0.5，读取 XLSX 依赖 openpyxl，打包使用 PyInstaller。

```powershell
python desktop.py
python desktop.py run --help
$frontend = (Resolve-Path -LiteralPath '.\frontend').Path + ':frontend'
$workflows = (Resolve-Path -LiteralPath '.\workflows').Path + ':workflows'
$icon = (Resolve-Path -LiteralPath '.\assets\prosearch-pass.ico').Path
python -m PyInstaller --onefile --windowed --name 'ProSearch PASS v0.4.8' --icon $icon --add-data $frontend --add-data $workflows --distpath '.\dist' --workpath '.\.work\build-ui' --specpath '.\.work' '.\desktop.py'
```

MaxQuant 是下一阶段的独立接入项。
