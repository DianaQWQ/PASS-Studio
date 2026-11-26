"""Render the offline result overview from a registered task."""
from datetime import datetime
from html import escape
from pathlib import Path

from app.results_library import native_path


STYLES = """
:root{color-scheme:light;--ink:#152b30;--muted:#475e63;--accent:#145849;
  --line:#d6e2de;--canvas:#f3f6f4;--surface:white}
*{box-sizing:border-box}
html{scroll-padding-top:22px}
body{margin:0;color:var(--ink);background:var(--canvas);
  font:15px/1.65 "Aptos","Microsoft YaHei UI","Segoe UI",sans-serif}
a{color:var(--accent);text-underline-offset:.22em}
a:focus-visible,summary:focus-visible,.table-scroll:focus-visible{outline:2px solid #217962;outline-offset:3px}
h1,h2,h3,p,figure,dl,dd{margin:0}
h1,h2,h3{line-height:1.28;letter-spacing:-.02em}
h1{font-size:clamp(1.8rem,4vw,3rem);overflow-wrap:anywhere}
h2{font-size:1.65rem}h3{font-size:1.08rem;overflow-wrap:anywhere}
.muted{color:var(--muted);font-size:.89rem}
.layout{display:grid;grid-template-columns:174px minmax(0,1fr);gap:28px;
  max-width:1450px;margin:auto;padding:32px clamp(14px,3.4vw,50px) 62px}
aside{position:sticky;top:30px;align-self:start;border-right:1px solid var(--line);padding:10px 12px 10px 0}
nav{display:grid;gap:3px}
nav a{display:block;padding:7px 9px;border-radius:6px;color:var(--ink);text-decoration:none;font-weight:620;white-space:nowrap}
nav a:hover,nav a:focus-visible{background:#e7f2ec}
main{min-width:0}
.hero{display:grid;grid-template-columns:minmax(0,1fr) minmax(150px,27%);
  gap:20px;align-items:stretch;padding:clamp(20px,4.1vw,40px);
  border-radius:15px;color:white;background:#123a34}
.hero-eyebrow{color:#c7e5d8;font-weight:690;margin-bottom:7px}
.hero-meta{color:#e1efe9;margin-top:10px;overflow-wrap:anywhere}
.hero-data{display:grid;align-content:center;gap:7px;padding-left:20px;border-left:1px solid #56736b}
.hero-data div{display:flex;justify-content:space-between;align-items:baseline;gap:9px}
.hero-data dt{color:#d2e8df;font-size:.87rem}
.hero-data dd{font-size:1.24rem;font-weight:680;font-variant-numeric:tabular-nums}
section{margin-top:28px}
section h2{margin-bottom:12px}
.panel{min-width:0;background:var(--surface);border:1px solid var(--line);border-radius:11px}
.file-list{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;margin-block:10px}
.file{display:flex;justify-content:space-between;align-items:center;gap:8px;padding:10px 12px}
.file a{font-weight:650;overflow-wrap:anywhere}
.file span{font-size:.8rem;color:var(--muted);flex-shrink:0}
.table-scroll{overflow-x:auto;margin-bottom:9px}
table{width:100%;min-width:590px;border-collapse:collapse;text-align:left;font-variant-numeric:tabular-nums}
th,td{padding:8px 12px}
thead th{background:#eaf3ee;color:#36534c}
tbody th{font-weight:650}
tr+tr>*{border-top:1px solid var(--line)}
.num{text-align:right;white-space:nowrap}.up{color:#963a43}.down{color:#285b87}
.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:13px}
#heatmaps .grid{grid-template-columns:1fr}
.plot{display:flex;flex-direction:column}
.plot header{padding:13px 14px 0}
.plot header p{margin-top:3px}
.plot-image{display:block;text-align:center;padding:9px 14px}
.plot-image img{display:block;max-width:100%;height:auto;max-height:670px;object-fit:contain;margin:auto}
figcaption{padding:10px 14px;border-top:1px solid var(--line);margin-top:auto}
figcaption p{margin-bottom:6px}
.links{display:flex;flex-wrap:wrap;gap:4px 14px;font-size:.88rem}
.status{padding:12px 15px;margin-top:15px}
.status ul{margin:5px 0;padding-left:20px}
.status li,pre,code{overflow-wrap:anywhere;white-space:pre-wrap}
details>summary{cursor:pointer;color:var(--accent);font-weight:650}
.record{padding:12px 15px}
.record>div{padding:8px 0 1px}
@media(max-width:820px){html{scroll-padding-top:62px}.layout{display:block;padding:0 14px 45px}
  aside{top:0;z-index:3;margin:0 -14px 13px;padding:5px 14px;overflow:auto;
    background:#f8fbf9;border-right:0;border-bottom:1px solid var(--line)}
  nav{display:flex;width:max-content}}
@media(max-width:595px){.hero,.grid,.file-list{grid-template-columns:1fr}
 .hero-data{grid-template-columns:repeat(3,minmax(0,1fr));border-left:0;border-top:1px solid #56736b;padding:9px 0 0}
 .hero-data div{flex-direction:column-reverse;gap:1px}}
"""

STATUS = {
    "complete": "完成", "completed": "完成", "partial": "部分完成",
    "failed": "失败", "cancelled": "已取消", "empty": "无符合条件条目",
    "missing": "缺少结果文件", "running": "运行中",
}

PRIMARY_FILES = {
    "batch_results.csv": ("results", "批次执行汇总"),
    "pro_de.xlsx": ("results", "蛋白组差异结果"),
    "pro_centered.xlsx": ("results", "蛋白组标准化和统计数据"),
    "ace_pro_merged.xlsx": ("results", "乙酰化组差异结果"),
    "acetyl_results.csv": ("results", "乙酰化组差异结果"),
    "site_counts.csv": ("results", "乙酰化位点数量统计"),
    "pro.xlsx": ("results", "蛋白组整理结果"),
    "ace.xlsx": ("results", "乙酰化组整理结果"),
    "david_results.xlsx": ("enrichment", "DAVID 富集条目与成员基因"),
    "go_chart.csv": ("enrichment", "GO 富集条目"),
    "kegg_chart.csv": ("enrichment", "KEGG 富集条目"),
}

ARTIFACTS = (
    ("results", "结果表"),
    ("differential", "差异图与统计"),
    ("heatmaps", "差异热图"),
    ("enrichment", "通路富集"),
    ("quality", "样本质控"),
    ("figures", "其他结果图"),
)

QUALITY = {"pca", "pearson", "rsd", "generic_pca", "generic_pearson", "generic_rsd"}
HEATMAP = {"heatmap_six", "heatmap_mean", "generic_heatmap", "generic_mean_heatmap"}
DIFFERENTIAL = {"volcano", "generic_volcano", "summary_bar", "site_volcano"}
DIFFERENTIAL_HEATMAP = {"heatmap_six", "heatmap_mean"}


def text(value):
    return escape(str(value), quote=True)


def link(label, url):
    return f'<a href="{text(url)}">{text(label)}</a>'


def present(value, folder, preview_folder):
    """Map a registered final path to its actual location during publication."""
    path = native_path(value)
    if path.is_relative_to(folder):
        path = preview_folder / path.relative_to(folder)
    return path.is_file()


def comparison(metrics):
    if metrics.get("case_group") and metrics.get("control_group"):
        return f'{metrics["case_group"]} vs {metrics["control_group"]}'
    return metrics.get("comparison", "")


def label_context(record):
    metrics = record.get("metrics", {})
    direction = metrics.get("direction")
    wording = {"up": "上调", "down": "下调", "both": "上下调"}.get(str(direction).lower(), "")
    case = str(comparison(metrics) or "").strip()
    return " · ".join(filter(None, (case, wording)))


def primary_files(task, folder, preview_folder, href):
    files = {"results": [], "enrichment": []}
    seen = set()
    for record in task.get("records", []):
        entries = [(item, Path(item.get("source") or item["path"]).name.lower())
                   for item in record.get("files", []) if item.get("path")]
        ready = [(item, name) for item, name in entries
                 if name in PRIMARY_FILES and present(item["path"], folder, preview_folder)]
        formats = {name for _, name in ready}
        for item, name in ready:
            if "david_results.xlsx" in formats and name in {"go_chart.csv", "kegg_chart.csv"}:
                continue
            if "ace_pro_merged.xlsx" in formats and name == "acetyl_results.csv":
                continue
            url = href(item["path"])
            if url in seen:
                continue
            seen.add(url)
            section, label = PRIMARY_FILES[name]
            context = label_context(record)
            label = f"{context} · {label}" if context else label
            if url.startswith("file:") and not task.get("legacy"):
                label += "（引用原任务）"
            kind = Path(name).suffix[1:].upper()
            action = link(f"下载{label}", url)
            files[section].append(f'<div class="file panel">{action}<span>{kind}</span></div>')
    return {
        section: f'<div class="file-list">{"".join(items)}</div>' if items else ""
        for section, items in files.items()
    }


def counts_table(records):
    rows = []
    for record in records:
        metrics = record.get("metrics", {})
        if metrics.get("stage") not in {"preprocess", "acetyl"}:
            continue
        try:
            kept, up, down = (int(metrics[key]) for key in ("kept_rows", "up_rows", "down_rows"))
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        if min(kept, up, down) < 0 or up + down > kept:
            continue
        dataset = "蛋白组" if metrics["stage"] == "preprocess" else "乙酰化组"
        name = comparison(metrics) or record.get("label", "")
        threshold = "，".join(f"{operator}{metrics[key]}" for key, operator in (
            ("up_fc", "上调 FC ≥ "), ("down_fc", "下调 FC ≤ "), ("p_threshold", "P < ")
        ) if metrics.get(key) not in (None, ""))
        rows.append(f'<tr><th scope="row">{text(name)}<br><span class="muted">{dataset}</span></th><td class="num">{kept:,}</td>'
                    f'<td class="num up">{up:,}</td><td class="num down">{down:,}</td>'
                    f'<td>{text(threshold or "—")}</td></tr>')
    if not rows:
        return ""
    return (
        '<div class="table-scroll panel" role="region" aria-label="差异分析统计" tabindex="0">'
        '<table><thead><tr><th scope="col">组别</th><th scope="col" class="num">纳入筛选</th>'
        '<th scope="col" class="num">上调</th><th scope="col" class="num">下调</th>'
        '<th scope="col">本次阈值</th></tr></thead>'
        f'<tbody>{"".join(rows)}</tbody></table></div>'
    )


def figure_section(figure):
    kind = figure.get("kind")
    if kind in QUALITY:
        return "quality"
    if kind in HEATMAP:
        return "heatmaps"
    if kind in DIFFERENTIAL:
        return "differential"
    if kind in {"go_bubble", "kegg_bubble"}:
        return "enrichment"
    return "figures"


def figure_contexts(records):
    contexts = {}
    for record in records:
        context = label_context(record)
        if not context:
            continue
        for file in record.get("files", []):
            for key in ("path", "source"):
                value = file.get(key)
                if value and Path(value).suffix.lower() in {".png", ".pdf", ".svg"}:
                    contexts[native_path(value)] = context
    return contexts


def figure_card(figure, files, context, href, folder, preview_folder):
    title = text(figure.get("display_title", figure["title"]))
    context = f'<p class="muted">{text(context)}</p>' if context else ""
    controls = [link(action, href(files[key])) for key, action in (
        (".png", "查看 PNG 原图"), (".pdf", "下载 PDF"), (".svg", "下载 SVG")
    ) if key in files]
    gene_list = figure.get("gene_list")
    if gene_list and present(gene_list, folder, preview_folder):
        controls.append(link("下载九象限基因列表 Excel", href(gene_list)))
    preview = ""
    image = files.get(".png", files.get(".svg"))
    if image:
        url = text(href(image))
        preview = (f'<a class="plot-image" href="{url}" aria-label="查看{title}原图">'
                   f'<img loading="lazy" decoding="async" src="{url}" alt="{title}"></a>')
    external = any(not native_path(path).is_relative_to(folder) for path in files.values())
    description = str(figure.get("description", ""))
    if external:
        description = " ".join(filter(None, (description, "图件引用自原任务位置。")))
    explanation = text(description)
    return (
        f'<figure class="plot panel"><header><h3>{title}</h3>{context}</header>{preview}'
        f'<figcaption><p class="muted">{explanation}</p><div class="links">{"".join(controls)}</div></figcaption>'
        '</figure>'
    )


def technical_links(preview_folder):
    paths = (
        ("图表清单.csv", "下载图表清单 CSV"),
        ("task.json", "查看完整文件与参数记录"),
    )
    files = [link(label, name) for name, label in paths if (preview_folder / name).is_file()]
    return f'<div class="links">{"".join(files)}</div>' if files else ""


def display_time(value):
    if not value:
        return ""
    try:
        return datetime.fromisoformat(str(value)).isoformat(sep=" ", timespec="minutes")
    except ValueError:
        return str(value)


def render_overview(task, figures, destination, *, href, feedback, dataset_label):
    """Build one report for both direct outputs and tasks published by rename."""
    folder = native_path(task["folder"])
    preview_folder = native_path(destination).parent
    downloads = primary_files(task, folder, preview_folder, href)
    contexts = figure_contexts(task.get("records", []))
    figures_by_section = {section: [] for section, _ in ARTIFACTS}
    chart_kinds = set()
    shown = 0
    formats = 0
    for figure in figures:
        files = {ext: path for ext, path in figure["files"].items()
                 if present(path, folder, preview_folder)}
        if not files:
            continue
        shown += 1
        formats += len(files)
        chart_kinds.add(figure.get("kind"))
        key = figure_section(figure)
        provenance = figure.get("sources", files)
        context = next((contexts[native_path(path)] for path in provenance.values()
                        if native_path(path) in contexts), figure.get("comparison", ""))
        figures_by_section[key].append(figure_card(figure, files, context, href, folder, preview_folder))

    counts = counts_table(task.get("records", []))
    status = STATUS.get(task.get("status"), str(task.get("status", "")))
    nav, sections = [], []
    for key, label in ARTIFACTS:
        cards = figures_by_section[key]
        if key == "heatmaps" and not chart_kinds & DIFFERENTIAL_HEATMAP:
            label = "热图"
        content = (counts if key == "results" else "") + downloads.get(key, "")
        if cards:
            content += f'<div class="grid">{"".join(cards)}</div>'
        if content:
            nav.append(link(label, "#" + key))
            sections.append(f'<section id="{key}"><h2>{label}</h2>{content}</section>')

    warnings = task.get("warnings", [])
    notice = ""
    if warnings:
        items = "".join(f"<li>{text(warning)}</li>" for warning in warnings)
        notice = f'<div class="status panel"><h3>结果提示</h3><ul>{items}</ul></div>'
    if not sections:
        notice += '<p class="status panel">本次没有可查阅的结果文件。</p>'

    open_details = ' open' if task.get("status") in {"failed", "partial", "cancelled", "empty"} else ""
    run_details = f'<pre>{text(feedback)}</pre>' if feedback else ""
    source_values = task.get("source_dirs", [])
    source_list = ("<ul>" + "".join(f"<li><code>{text(path)}</code></li>" for path in source_values) + "</ul>"
                   if source_values else "")
    technical = (
        '<section id="technical"><h2>运行与留档</h2><div class="record panel">'
        f'<details{open_details}><summary>运行详情与实际筛选条件</summary>{run_details}'
        f'{technical_links(preview_folder)}{source_list}</details></div></section>'
    )
    nav.append(link("运行与留档", "#technical"))
    context = " · ".join(str(v) for v in (task.get("project"), display_time(task.get("created_at"))) if v)
    title = text(task.get("title") or "分析结果总览")
    return (
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<meta name="proms-report-template-version" content="1">'
        f'<title>{title}</title><style>{STYLES}</style></head><body><div class="layout">'
        f'<aside><nav aria-label="结果导航">{"".join(nav)}</nav></aside><main>'
        f'<header class="hero"><div><p class="hero-eyebrow">{text(dataset_label or "分析结果")}</p>'
        f'<h1>{title}</h1><p class="hero-meta">{text(context)}</p></div><dl class="hero-data">'
        f'<div><dt>状态</dt><dd>{text(status or "—")}</dd></div>'
        f'<div><dt>结果图片</dt><dd>{shown} 张图</dd></div>'
        f'<div><dt>图件格式</dt><dd>{formats} 个格式文件</dd></div></dl></header>'
        f'{notice}{"".join(sections)}{technical}</main></div></body></html>'
    )
