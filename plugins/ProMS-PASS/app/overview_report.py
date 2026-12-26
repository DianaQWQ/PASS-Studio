"""Render the offline result overview from a registered task."""
from datetime import datetime
from html import escape
from pathlib import Path

from app.result_figures import DATASETS
from app.results_library import _component, native_path


TEMPLATE_META = '<meta name="proms-report-template-version" content="6">'

STYLES = """
:root{color-scheme:light;--ink:#152b30;--muted:#475e63;--accent:#145849;
  --line:#d6e2de;--canvas:#f3f6f4;--surface:white}
*{box-sizing:border-box}
html{scroll-padding-top:76px}
body{margin:0;color:var(--ink);background:var(--canvas);
  font:15px/1.65 "Aptos","Microsoft YaHei UI","Segoe UI",sans-serif}
a{color:var(--accent);text-underline-offset:.22em}
a:focus-visible,summary:focus-visible,.table-scroll:focus-visible{outline:2px solid #217962;outline-offset:3px}
h1,h2,h3,h4,p,figure,dl,dd{margin:0}
h1,h2,h3,h4{line-height:1.28;overflow-wrap:anywhere}
h1{font-size:clamp(1.65rem,3.4vw,2.55rem)}
h2{font-size:1.5rem}h3{font-size:1.13rem}h4{font-size:1rem}
.muted{color:var(--muted);font-size:.89rem}
.layout{max-width:1440px;margin:auto;padding:24px clamp(14px,3.4vw,48px) 56px}
.view-nav{position:sticky;top:0;z-index:2;display:flex;gap:7px;align-items:center;
  background:var(--canvas);padding:10px 0;border-bottom:1px solid var(--line)}
.view-nav a{padding:7px clamp(9px,2vw,17px);border-radius:7px;color:var(--ink);text-decoration:none;font-weight:650}
.view-nav a:hover{background:#e7f2ec}
.view-nav a[aria-current=page]{background:var(--accent);color:white}
.section-nav{display:flex;flex-wrap:wrap;gap:3px 18px;margin-block:14px 0;font-size:.93rem}
main{min-width:0}
.hero{display:grid;grid-template-columns:minmax(0,1fr) minmax(150px,27%);
  gap:14px;align-items:stretch;padding:clamp(16px,2.6vw,29px);
  border-radius:12px;color:white;background:#123a34}
.hero-eyebrow{color:#c7e5d8;font-weight:690;margin-bottom:4px}
.hero-meta{color:#e1efe9;margin-top:6px;overflow-wrap:anywhere}
.hero-data{display:grid;align-content:center;gap:5px;padding-left:20px;border-left:1px solid #56736b}
.hero-data div{display:flex;justify-content:space-between;align-items:baseline;gap:9px}
.hero-data dt{color:#d2e8df;font-size:.87rem}
.hero-data dd{font-size:1.24rem;font-weight:680;font-variant-numeric:tabular-nums}
section,.view-heading{margin-top:24px}
section h2,section h3{margin-bottom:10px}
.panel{min-width:0;background:var(--surface);border:1px solid var(--line);border-radius:11px}
.file-list{overflow:hidden;margin-block:10px}
.file{display:flex;justify-content:space-between;align-items:center;gap:8px;padding:10px 12px}
.file+.file,.data-row+.data-row{border-top:1px solid var(--line)}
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
.plot header{display:flex;align-items:flex-start;justify-content:space-between;gap:10px;flex-wrap:wrap;padding:13px 14px 0}
.plot header h3{margin:0}
.plot header p{margin-top:3px}
.jump{font-size:.85rem;white-space:nowrap}
.plot-image{display:block;text-align:center;padding:9px 14px}
.plot-image img{display:block;max-width:100%;height:auto;max-height:670px;object-fit:contain;margin:auto}
figcaption{padding:10px 14px;border-top:1px solid var(--line);margin-top:auto}
figcaption p{margin-bottom:6px}
.links{display:flex;flex-wrap:wrap;gap:4px 14px;font-size:.88rem}
.image-files .links{padding-top:5px}
.data-group{margin:17px 0}
.data-group h4{margin:0 0 7px}
.data-row{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr) auto;gap:12px;align-items:center;padding:10px 12px}
.data-row strong,.data-row a{overflow-wrap:anywhere}
.data-row:target,.plot:target{outline:2px solid #217962;outline-offset:-2px}
.data-row p{margin-top:2px}
.status{padding:12px 15px;margin-top:15px}
.status ul{margin:5px 0;padding-left:20px}
.status li,pre,code{overflow-wrap:anywhere;white-space:pre-wrap}
details>summary{cursor:pointer;color:var(--accent);font-weight:650}
.record{padding:12px 15px}
.record>div{padding:8px 0 1px}
@media(max-width:700px){.hero,.grid,.data-row{grid-template-columns:1fr}
 .data-row{gap:5px}
 .hero-data{grid-template-columns:repeat(2,minmax(0,1fr));border-left:0;border-top:1px solid #56736b;padding:9px 0 0}
 .hero-data div{flex-direction:column-reverse;gap:1px}}
"""

VIEW_SCRIPT = """
const views = [...document.querySelectorAll('[data-view]')];
const switches = document.querySelectorAll('.view-nav a');
function showView() {
  const target = document.getElementById(location.hash.slice(1));
  const active = target?.closest('[data-view]') ?? views[0];
  const changed = active.hidden || views.some(view => view !== active && !view.hidden);
  for (const view of views) view.hidden = view !== active;
  for (const entry of switches) {
    if (entry.hash === '#' + active.id) entry.setAttribute('aria-current', 'page');
    else entry.removeAttribute('aria-current');
  }
  if (changed && target) {
    target.focus({preventScroll: true});
    target.scrollIntoView();
  }
}
addEventListener('hashchange', showView);
showView();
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
    "david_results.xlsx": ("enrichment", "DAVID GO/KEGG 富集结果及成员基因"),
    "go_chart.csv": ("enrichment", "GO 富集条目"),
    "kegg_chart.csv": ("enrichment", "KEGG 富集条目"),
}

ARTIFACTS = (
    ("differential", "差异图"),
    ("heatmaps", "差异热图"),
    ("enrichment", "通路富集"),
    ("quality", "样本质控"),
    ("figures", "其他结果图"),
)

QUALITY = {"pca", "pearson", "rsd", "intensity_boxplot", "sample_detection", "generic_pca", "generic_pearson", "generic_rsd"}
HEATMAP = {"heatmap_six", "heatmap_mean", "generic_heatmap", "generic_mean_heatmap"}
DIFFERENTIAL = {"volcano", "generic_volcano", "summary_bar", "site_volcano"}
DIFFERENTIAL_HEATMAP = {"heatmap_six", "heatmap_mean"}
DIRECTIONS = {"up": "上调", "down": "下调", "both": "上下调", "all": "全部"}

PLOT_TABLES = {
    "summary_bar": {"plot_data.csv": "上下调数量 · 分来源统计数据"},
    "volcano": {"volcano_data.csv": "火山图 · FC、P 值及差异分类",
                "acetyl_volcano_data.csv": "乙酰化火山图 · FC、P 值及差异分类"},
    "site_volcano": {"site_volcano_data.csv": "位点数量火山图 · 位点数和变化量"},
    "pca": {"plot_data.csv": "PCA · 样本坐标"},
    "pearson": {"plot_data.csv": "Pearson · 样本相关系数"},
    "rsd": {"plot_data.csv": "RSD · 各组重复性数值", "rsd_coverage.csv": "RSD · 检出覆盖与纳入数"},
    "intensity_boxplot": {"plot_data.csv": "样本强度 · 正值与 log10 绘图数据"},
    "sample_detection": {"plot_data.csv": "样本检出数 · 正值、零值与缺失数"},
    "heatmap_six": {"plot_data.csv": "六样本热图 · 样本值与标准化值"},
    "heatmap_mean": {"plot_data.csv": "组均值热图 · 分组均值及绘图值"},
    "generic_volcano": {"volcano_data.csv": "火山图 · FC、P 值及差异分类"},
    "generic_pca": {"pca-scores.csv": "PCA · 样本坐标"},
    "generic_pearson": {"plot-data.csv": "Pearson · 样本相关系数"},
    "generic_rsd": {"rsd-values.csv": "RSD · 各组重复性数值"},
    "generic_heatmap": {"plot-data.csv": "热图 · 绘图矩阵"},
    "generic_mean_heatmap": {"plot-data.csv": "组均值热图 · 绘图矩阵"},
    "generic_scatter": {"selected-input.csv": "散点图 · 坐标及标签"},
    "generic_venn": {"selected-input.csv": "Venn 图 · 集合成员"},
    "external_venn": {"venn_counts.csv": "Venn 图 · 交集及差集数量",
                      "venn_membership.csv": "Venn 图 · 集合成员"},
    "nine_quadrant": {"plot_data.csv": "九象限图 · 变化量及象限分类"},
    "gene_venn": {"plot_data.csv": "鉴定基因 Venn 图 · 集合数据"},
    "de_venn": {"plot_data.csv": "差异基因 Venn 图 · 集合与来源数据"},
    "composition": {"plot_data.csv": "数据组成 · 各层级数量"},
    "de_bar": {"plot_data.csv": "差异基因数量 · 分组及来源统计"},
    "enzyme_coverage": {"plot_data.csv": "酶家族覆盖 · 分组统计"},
    "enzyme_scatter_protein": {"plot_data.csv": "酶蛋白表达 · 散点数据"},
    "enzyme_scatter_acetyl": {"plot_data.csv": "酶乙酰化 · 散点数据"},
}


def text(value):
    return escape(str(value), quote=True)


def link(label, url):
    return f'<a href="{text(url)}">{text(label)}</a>'


def download_link(label, path, stem, extension, href, export_table):
    stem = stem.replace(" · ", "_").replace("GO/KEGG", "GO与KEGG")
    filename = _component(stem, limit=180) + extension
    url = export_table(path, filename)
    return f'<a data-source="{text(href(path))}" href="{text(url)}">{text(label)}</a>'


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
    wording = DIRECTIONS.get(str(metrics.get("direction", "")).lower(), "")
    case = str(comparison(metrics) or "").strip()
    return " · ".join(filter(None, (case, wording)))


def enrichment_label(task, record, name, label):
    metrics = record.get("metrics", {})
    dataset = str(metrics.get("dataset") or task.get("dataset") or "")
    direction = str(metrics.get("direction") or "")
    if name == "david_results.xlsx" and direction.lower() == "both":
        label = "DAVID GO/KEGG 富集汇总（上下调）"
        direction = ""
    return " · ".join(filter(None, (
        str(comparison(metrics) or "").strip(), DATASETS.get(dataset, dataset),
        str(metrics.get("set_name") or DIRECTIONS.get(direction.lower(), direction)), label,
    )))


def primary_files(task, folder, preview_folder, href, export_table):
    files = {"results": [], "enrichment": []}
    seen = set()
    for record in task.get("records", []):
        ready = []
        for item in record.get("files", []):
            if not item.get("path"):
                continue
            origin = Path(item.get("source") or item["path"])
            name = origin.name.lower()
            if name not in PRIMARY_FILES:
                continue
            if PRIMARY_FILES[name][0] == "enrichment" and (
                record.get("metrics", {}).get("stage") != "david-enrichment"
                or origin.parent != Path(record.get("source_dir") or origin.parent)
            ):
                continue
            if present(item["path"], folder, preview_folder):
                ready.append((item, name))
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
            if section == "enrichment":
                label = enrichment_label(task, record, name, label)
            elif context := label_context(record):
                label = f"{context} · {label}"
            download_name = label
            if not task.get("legacy") and not native_path(item["path"]).is_relative_to(folder):
                label += "（引用原任务）"
            extension = Path(name).suffix
            kind = extension[1:].upper()
            action = download_link(f"下载{label}", item["path"], download_name, extension, href, export_table)
            files[section].append(f'<div class="file">{action}<span>{kind}</span></div>')
    return {
        section: f'<div class="file-list panel">{"".join(items)}</div>' if items else ""
        for section, items in files.items()
    }


def _optional_nonnegative(metrics, key):
    raw = metrics.get(key)
    if raw in (None, ""):
        return None
    try:
        value = int(raw)
    except (TypeError, ValueError, OverflowError):
        return None
    return value if value >= 0 else None


def _pair_cell(up, down):
    return f'<span class="up">{up:,}</span> / <span class="down">{down:,}</span>'


def counts_table(records):
    summary_by_source = {}
    for record in records:
        metrics = record.get("metrics", {})
        if metrics.get("stage") == "summary_bar" and metrics.get("source_run_dir"):
            summary_by_source[str(native_path(metrics["source_run_dir"]))] = metrics

    parsed = []
    for record in records:
        metrics = record.get("metrics", {})
        stage = metrics.get("stage")
        if stage not in {"preprocess", "acetyl"}:
            continue
        try:
            kept, up, down = (int(metrics[key]) for key in ("kept_rows", "up_rows", "down_rows"))
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        if min(kept, up, down) < 0 or up + down > kept:
            continue

        sibling = {}
        if record.get("source_dir"):
            sibling = summary_by_source.get(str(native_path(record["source_dir"])), {})
        merged = {**sibling, **metrics}
        case_specific = _optional_nonnegative(merged, "case_specific_rows")
        control_specific = _optional_nonnegative(merged, "control_specific_rows")
        has_specific = case_specific is not None and control_specific is not None
        uncorrected_rows = _optional_nonnegative(merged, "uncorrected_rows") if stage == "acetyl" else None
        uncorrected_up = _optional_nonnegative(merged, "uncorrected_up_rows") if stage == "acetyl" else None
        uncorrected_down = _optional_nonnegative(merged, "uncorrected_down_rows") if stage == "acetyl" else None
        if stage == "acetyl" and uncorrected_rows == 0 and uncorrected_up is None and uncorrected_down is None:
            uncorrected_up = uncorrected_down = 0

        final_up = final_down = None
        if has_specific:
            if stage == "preprocess":
                final_up = up + case_specific
                final_down = down + control_specific
            elif uncorrected_up is not None and uncorrected_down is not None:
                final_up = up + case_specific + uncorrected_up
                final_down = down + control_specific + uncorrected_down
            elif uncorrected_rows is None:
                final_up = up + case_specific
                final_down = down + control_specific
            recorded_up = _optional_nonnegative(merged, "final_up_rows")
            recorded_down = _optional_nonnegative(merged, "final_down_rows")
            if recorded_up is not None and final_up is not None and recorded_up != final_up:
                final_up = None
            if recorded_down is not None and final_down is not None and recorded_down != final_down:
                final_down = None

        threshold = "，".join(f"{operator}{metrics[key]}" for key, operator in (
            ("up_fc", "上调 FC ≥ "), ("down_fc", "下调 FC ≤ "), ("p_threshold", "P < ")
        ) if metrics.get(key) not in (None, ""))
        if not threshold and stage == "acetyl":
            threshold = "上调 FC ≥ 1.5，下调 FC ≤ 0.667，P < 0.05"
        parsed.append({
            "stage": stage,
            "dataset": "蛋白组" if stage == "preprocess" else "乙酰化组",
            "name": comparison(metrics) or record.get("label", ""),
            "kept": kept, "up": up, "down": down,
            "has_specific": has_specific,
            "case_specific": case_specific, "control_specific": control_specific,
            "uncorrected_rows": uncorrected_rows,
            "uncorrected_up": uncorrected_up, "uncorrected_down": uncorrected_down,
            "final_up": final_up, "final_down": final_down,
            "threshold": threshold or "—",
        })
    if not parsed:
        return ""

    if not any(item["has_specific"] for item in parsed):
        rows = [
            f'<tr><th scope="row">{text(item["name"])}<br><span class="muted">{item["dataset"]}</span></th>'
            f'<td class="num">{item["kept"]:,}</td>'
            f'<td class="num up">{item["up"]:,}</td><td class="num down">{item["down"]:,}</td>'
            f'<td>{text(item["threshold"])}</td></tr>'
            for item in parsed
        ]
        return (
            '<div class="table-scroll panel" role="region" aria-label="差异分析统计" tabindex="0">'
            '<table><thead><tr><th scope="col">组别</th><th scope="col" class="num">纳入筛选</th>'
            '<th scope="col" class="num">上调</th><th scope="col" class="num">下调</th>'
            '<th scope="col">本次阈值</th></tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table></div>'
        )

    show_uncorrected = any(item["stage"] == "acetyl" and item["has_specific"] for item in parsed)
    headers = [
        '<th scope="col">组别</th>',
        '<th scope="col" class="num">常规比较</th>',
        '<th scope="col" class="num">常规差异（上 / 下）</th>',
        '<th scope="col" class="num">组特异（实验 / 对照）</th>',
    ]
    if show_uncorrected:
        headers.append('<th scope="col" class="num">未校正补充（上 / 下）</th>')
    headers.extend((
        '<th scope="col" class="num">最终上调</th>',
        '<th scope="col" class="num">最终下调</th>',
        '<th scope="col">本次阈值</th>',
    ))

    rows = []
    for item in parsed:
        specific_cell = (
            _pair_cell(item["case_specific"], item["control_specific"])
            if item["has_specific"] else "—"
        )
        cells = [
            f'<th scope="row">{text(item["name"])}<br><span class="muted">{item["dataset"]}</span></th>',
            f'<td class="num">{item["kept"]:,}</td>',
            f'<td class="num">{_pair_cell(item["up"], item["down"])}</td>',
            f'<td class="num">{specific_cell}</td>',
        ]
        if show_uncorrected:
            if item["stage"] != "acetyl" or not item["has_specific"]:
                uncorrected_cell = "—"
            elif item["uncorrected_up"] is not None and item["uncorrected_down"] is not None:
                uncorrected_cell = _pair_cell(item["uncorrected_up"], item["uncorrected_down"])
            elif item["uncorrected_rows"] is not None:
                uncorrected_cell = f'共 {item["uncorrected_rows"]:,}（见总览）'
            else:
                uncorrected_cell = "—"
            cells.append(f'<td class="num">{uncorrected_cell}</td>')
        final_up_cell = f'<strong>{item["final_up"]:,}</strong>' if item["final_up"] is not None else "—"
        final_down_cell = f'<strong>{item["final_down"]:,}</strong>' if item["final_down"] is not None else "—"
        cells.extend((
            f'<td class="num up">{final_up_cell}</td>',
            f'<td class="num down">{final_down_cell}</td>',
            f'<td>{text(item["threshold"])}</td>',
        ))
        rows.append(f'<tr>{"".join(cells)}</tr>')

    note = (
        "说明：最终合计 = 常规（或蛋白校正后）差异 + 组特异检出（实验组计入上调、对照组计入下调）+ 乙酰化未校正补充比较。"
        if show_uncorrected else
        "说明：最终合计 = 常规差异 + 组特异检出（实验组特异计入上调，对照组特异计入下调）。"
    )
    return (
        '<div class="table-scroll panel" role="region" aria-label="差异分析统计" tabindex="0">'
        f'<table><thead><tr>{"".join(headers)}</tr></thead>'
        f'<tbody>{"".join(rows)}</tbody></table></div>'
        f'<p class="muted" style="margin:6px 2px 10px">{note}</p>'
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


def recorded_images(records):
    images = {}
    for record in records:
        for file in record.get("files", []):
            path = file.get("path")
            if path and Path(path).suffix.lower() in {".png", ".pdf", ".svg"}:
                images[native_path(path)] = (record, file)
    return images


def plot_data_links(figure, registered, context, href, folder, preview_folder, export_table):
    kind = figure.get("kind")
    tables = PLOT_TABLES.get(kind, {})
    if kind in {"go_bubble", "kegg_bubble"}:
        prefix = " · ".join(filter(None, (kind.split("_")[0].upper(), figure.get("direction"))))
        tables = {"plot_data.csv": f"{prefix} · 图中条目",
                  "enrichment_all.csv": f"{prefix} · 筛选前条目"}
    by_name = {}
    if tables and registered:
        record, image = registered
        # Archived files may be renamed. Match the original parents to preserve direction.
        image_parent = Path(image.get("source") or image["path"]).parent
        for item in record.get("files", []):
            if not item.get("path"):
                continue
            origin = Path(item.get("source") or item["path"])
            name = origin.name.lower()
            if name in tables and origin.parent == image_parent and present(item["path"], folder, preview_folder):
                by_name[name] = item["path"]
    figure_title = figure.get("display_title", figure["title"])
    prefix = " · ".join(str(value) for value in (context, figure_title) if value)
    controls = [download_link(f"{label}（CSV）", by_name[name],
                              f'{prefix} · {label.rsplit(" · ", 1)[-1]}', ".csv", href, export_table)
                for name, label in tables.items() if name in by_name]
    gene_list = figure.get("gene_list") or figure.get("gene_list_source")
    if gene_list and present(gene_list, folder, preview_folder):
        controls.append(download_link("下载九象限基因列表 Excel", gene_list,
                                      f"{prefix} · 基因列表", ".xlsx", href, export_table))
    return "".join(controls)


def figure_card(figure, files, context, href, folder, chart_id, data_id):
    title = text(figure.get("display_title", figure["title"]))
    context = f'<p class="muted">{text(context)}</p>' if context else ""
    controls = [link(action, href(files[key])) for key, action in (
        (".png", "查看 PNG 原图"), (".pdf", "下载 PDF"), (".svg", "下载 SVG")
    ) if key in files]
    data_jump = f'<span class="jump">{link("查看本图数据", "#" + data_id)}</span>' if data_id else ""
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
        f'<figure class="plot panel" id="{chart_id}" tabindex="-1">'
        f'<header><div><h3>{title}</h3>{context}</div>{data_jump}</header>{preview}'
        f'<figcaption><p class="muted">{explanation}</p><details class="image-files"><summary>图件下载</summary>'
        f'<div class="links">{"".join(controls)}</div></details></figcaption>'
        '</figure>'
    )


def technical_links(preview_folder, href):
    paths = (
        ("图表清单.csv", "下载图表清单 CSV"),
        ("task.json", "查看完整文件与参数记录"),
    )
    files = [link(label, href(name)) for name, label in paths if (preview_folder / name).is_file()]
    return f'<div class="links">{"".join(files)}</div>' if files else ""


def display_time(value):
    if not value:
        return ""
    try:
        return datetime.fromisoformat(str(value)).isoformat(sep=" ", timespec="minutes")
    except ValueError:
        return str(value)


def render_overview(task, figures, destination, *, href, export_table, feedback, dataset_label):
    """Build one report for both direct outputs and tasks published by rename."""
    folder = native_path(task["folder"])
    preview_folder = native_path(destination).parent
    artifact_folder = folder if task.get("legacy") else preview_folder
    downloads = primary_files(task, folder, artifact_folder, href, export_table)
    images = recorded_images(task.get("records", []))
    figures_by_section = {section: [] for section, _ in ARTIFACTS}
    tables_by_section = {section: [] for section, _ in ARTIFACTS}
    chart_kinds = set()
    shown = 0
    for figure in figures:
        files = {ext: path for ext, path in figure["files"].items()
                 if present(path, folder, artifact_folder)}
        if not files:
            continue
        shown += 1
        chart_kinds.add(figure.get("kind"))
        key = figure_section(figure)
        registered = next((match for path in (*files.values(), *figure.get("sources", {}).values())
                           if (match := images.get(native_path(path))) is not None), None)
        context = figure.get("comparison", "")
        if registered:
            record = registered[0]
            context = (comparison(record.get("metrics", {})) if figure.get("direction")
                       else label_context(record)) or context
        data_links = plot_data_links(figure, registered, context, href, folder, artifact_folder, export_table)
        chart_id = f"chart-{shown}"
        data_id = ""
        if data_links:
            data_id = f"data-chart-{shown}"
            title = text(figure.get("display_title", figure["title"]))
            comparison_note = f'<p class="muted">{text(context)}</p>' if context else ""
            tables_by_section[key].append(
                f'<article class="data-row" id="{data_id}" tabindex="-1"><div><strong>{title}</strong>{comparison_note}</div>'
                f'<div class="links">{data_links}</div><span class="jump">{link("返回图表", "#" + chart_id)}</span></article>'
            )
        figures_by_section[key].append(figure_card(figure, files, context, href, folder, chart_id, data_id))

    counts = counts_table(task.get("records", []))
    status = STATUS.get(task.get("status"), str(task.get("status", "")))
    figure_nav, figure_sections, table_groups = [], [], []
    for key, label in ARTIFACTS:
        cards = figures_by_section[key]
        rows = tables_by_section[key]
        if key == "heatmaps" and not chart_kinds & DIFFERENTIAL_HEATMAP:
            label = "热图"
        if cards:
            figure_nav.append(link(label, "#" + key))
            figure_sections.append(f'<section id="{key}"><h2>{label}</h2><div class="grid">{"".join(cards)}</div></section>')
        if rows:
            table_groups.append(f'<div class="data-group"><h4>{label}</h4><div class="panel">{"".join(rows)}</div></div>')

    views = []
    nav = []
    if figure_sections:
        nav.append(link("图表浏览", "#charts"))
        views.append(f'<div id="charts" data-view tabindex="-1" aria-label="图表浏览">'
                     f'<nav class="section-nav" aria-label="图表分类">{"".join(figure_nav)}</nav>'
                     f'{"".join(figure_sections)}</div>')
    data_sections = []
    for key, heading, content in (
        ("results", "分析结果表", counts + downloads["results"]),
        ("enrichment-files", "DAVID 富集结果", downloads["enrichment"]),
        ("chart-data", "各图数据表", "".join(table_groups)),
    ):
        if content:
            data_sections.append(f'<section id="{key}"><h3>{heading}</h3>{content}</section>')
    if data_sections:
        nav.append(link("数据下载", "#data"))
        views.append(f'<div id="data" data-view tabindex="-1" aria-labelledby="data-title">'
                     f'<h2 class="view-heading" id="data-title">数据下载</h2>{"".join(data_sections)}</div>')

    warnings = task.get("warnings", [])
    notice = ""
    if warnings:
        items = "".join(f"<li>{text(warning)}</li>" for warning in warnings)
        notice = f'<div class="status panel"><h3>结果提示</h3><ul>{items}</ul></div>'
    if not views:
        notice += '<p class="status panel">本次没有可查阅的结果文件。</p>'

    open_details = ' open' if task.get("status") in {"failed", "partial", "cancelled", "empty"} else ""
    run_details = f'<pre>{text(feedback)}</pre>' if feedback else ""
    source_values = task.get("source_dirs", [])
    source_list = ("<ul>" + "".join(f"<li><code>{text(path)}</code></li>" for path in source_values) + "</ul>"
                   if source_values else "")
    technical_href = str if task.get("legacy") else lambda name: href(folder / name)
    technical = (
        '<section id="technical" data-view tabindex="-1"><h2>运行与留档</h2><div class="record panel">'
        f'<details{open_details}><summary>运行详情与实际筛选条件</summary>{run_details}'
        f'{technical_links(preview_folder, technical_href)}{source_list}</details></div></section>'
    )
    nav.append(link("运行与留档", "#technical"))
    context = " · ".join(str(v) for v in (task.get("project"), display_time(task.get("created_at"))) if v)
    title = text(task.get("title") or "分析结果总览")
    return (
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f'{TEMPLATE_META}'
        f'<title>{title}</title><style>{STYLES}</style></head><body><div class="layout">'
        f'<header class="hero"><div><p class="hero-eyebrow">{text(dataset_label or "分析结果")}</p>'
        f'<h1>{title}</h1><p class="hero-meta">{text(context)}</p></div><dl class="hero-data">'
        f'<div><dt>状态</dt><dd>{text(status or "—")}</dd></div>'
        f'<div><dt>结果图片</dt><dd>{shown} 张图</dd></div></dl></header>'
        f'<nav class="view-nav" aria-label="结果导航">{"".join(nav)}</nav><main>'
        f'{notice}{"".join(views)}{technical}</main></div><script>{VIEW_SCRIPT}</script></body></html>'
    )
