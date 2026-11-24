# Parquet 转换器

在 Windows 上双击 **启动转换器.cmd**。本机运行需要 64 位 Python 3.12 和 Microsoft Edge WebView2。

1. 添加一个或多个 Parquet 文件。也可以拖入文件或添加文件夹，软件会查找文件夹及其子文件夹中的 Parquet。
2. 点击文件名，预览列名、字段类型和前 30 行。
3. 选择输出文件夹，点击 **开始转换**。每个源文件生成一个同名 .xlsx，重名时自动添加编号。

工作表最多写入 1,048,575 条数据记录，另有一行表头。行数超过上限时按源行序在同一个工作簿内分表。较大的工作簿在 Excel 中打开可能需要较长时间和较多内存。

空值以空白单元格保存。列表、结构和映射写成 JSON 文本。日期时间写为 ISO 格式文本。大整数、高精度小数和 Excel 无法表示的浮点值以文本保存，避免静默改动数值。

## 从源码安装

在项目目录运行以下命令，以便单独构建和启动转换器。

```powershell
python -m pip install --target runtime -r requirements.txt
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run build
& '.\启动转换器.cmd' --check
```

转换也可以直接从命令行执行。输出文件夹需已存在。

```powershell
python cli.py inspect 'D:\data\report.parquet'
python cli.py export --output 'D:\exports' 'D:\data\report.parquet'
```
