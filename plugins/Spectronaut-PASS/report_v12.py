"""Self-contained offline V12 client HTML report generator.

Faithfully matches the visual design, layout, responsive styles, lightbox dialog,
and embedded base64 ZIP + DecompressionStream per-file downloader of V12.
"""

from __future__ import annotations

import base64
import io
import json
import re
import zipfile
from datetime import datetime
from html import escape
from pathlib import Path
from typing import Any

from analysis_engine import AnalysisConfig, ComparisonResult, FilteredProteinTable
from spectronaut_io import SpectronautDataset
from spectronaut_version import REPORT_TEMPLATE, VERSION


ASSETS_DIR = Path(__file__).resolve().parent / "assets"

V12_CSS = """*{box-sizing:border-box}
:root{--ink:#142d48;--muted:#50667c;--blue:#005b9f;--light:#ecf6ff;--line:#dce7f0;--up:#a73755;--down:#075f9e;--bg:#f4f8fc;--paper:#fff}
html{scroll-padding-top:18px}
body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.65 "Segoe UI","Microsoft YaHei UI","Microsoft YaHei",sans-serif;font-variant-numeric:tabular-nums}
h1,h2,h3,p,figure{margin:0}
h2{font-size:26px;line-height:1.36;letter-spacing:-.025em}
h3{font-size:17px;line-height:1.5}
p+p{margin-top:7px}
a{color:var(--blue);text-decoration:none}
button,select,input,.btn{font:inherit;color:var(--ink);background:var(--paper);border:1px solid #c9dbea;border-radius:8px;padding:7px 12px}
button,select,.btn,summary{cursor:pointer}
button:hover,.btn:hover{border-color:#70a5cf;background:#f0f7fd}
button:disabled{opacity:.48;cursor:default}
:focus-visible{outline:3px solid #297abd;outline-offset:3px}
.primary{background:#07578f;color:white;border-color:#07578f;font-weight:650}
.primary:hover{background:#064676;color:white}
.layout{max-width:1600px;margin:0 auto;display:grid;grid-template-columns:202px minmax(0,1fr)}
.sidebar{height:100dvh;position:sticky;top:0;background:var(--paper);padding:30px 18px 24px;border-right:1px solid var(--line);display:flex;flex-direction:column}
.brand{display:block;padding-left:10px;color:#10314d}
.brand>b{font-size:23px;letter-spacing:-.045em;line-height:1.25}
.brand>b span{color:#0070ae;margin-left:4px}
.brand small{display:block;color:var(--muted);font-size:12px;letter-spacing:.08em;margin-top:5px}
nav{display:flex;flex-direction:column;gap:5px;margin-top:40px}
nav a{display:block;white-space:nowrap;color:var(--muted);padding:10px 12px;border-radius:8px;font-weight:630}
nav a:hover,nav a[aria-current="location"]{background:#e9f4ff;color:#005795}
.sidebar-foot{margin-top:auto;padding:0 10px;color:var(--muted);font-size:12px}
.sidebar-foot span,.sidebar-foot b{display:block}
.sidebar-foot b{color:var(--ink);letter-spacing:.06em;margin-bottom:3px;word-break:break-all}
main{min-width:0;padding:24px clamp(24px,3.45vw,58px) 40px}
.utility{display:flex;justify-content:space-between;align-items:center;margin-bottom:15px;font-size:13px;color:var(--muted);gap:10px}
.utility span{margin-inline:5px;color:#6885a0}
.utility .btn{font-weight:650;color:var(--blue)}
section+section{margin-top:39px}
section>h2{margin-bottom:14px}
.hero{display:grid;grid-template-columns:62% 38%;min-height:274px;border-radius:19px;overflow:hidden;background:linear-gradient(111deg,#05345c,#07558a 72%,#0575ae);color:#fff}
.hero-text{padding:31px 12px 29px 36px;align-self:center}
.hero-species{color:#cce7fa;font-size:13px;letter-spacing:.035em}
.hero-species span{margin-inline:7px}
h1{font-size:clamp(30px,3.5vw,52px);line-height:1.15;letter-spacing:-.05em;margin:10px 0 14px}
.hero-break{display:none}
.comparison{display:flex;flex-wrap:wrap;align-items:center;gap:11px;font-size:23px;line-height:1.35}
.comparison>span{font-size:.7em;color:#badcf7}
.comparison .n{font-size:13px;color:#f0f8ff;border-left:1px solid #76a7c9;padding-left:12px}
.hero-samples{color:#d6eafa;font-size:13px;margin-top:8px}
.device{position:relative;background:linear-gradient(139deg,#80c0e6,#e8f6ff 68%,#cde8fb);clip-path:polygon(22% 0,100% 0,100% 100%,0 100%);display:flex;align-items:center;justify-content:center;padding:15px 27px 30px 36px}
.device img{height:210px;max-width:88%;object-fit:contain;filter:drop-shadow(7px 8px 6px #244e7333)}
.device-label{position:absolute;bottom:13px;right:18px;color:#0f4f78;font-size:12px;letter-spacing:.045em}
.panel,figure{background:var(--paper);border:1px solid var(--line);border-radius:13px;padding:20px 22px;min-width:0}
.overview{display:grid;grid-template-columns:.63fr 1fr;gap:18px 24px;margin-top:16px;padding:23px 24px 20px}
.overview-copy{align-self:center}
.overview-copy h2{font-size:clamp(22px,2.1vw,32px);margin-bottom:5px}
.overview-copy h2+p{color:var(--muted)}
.metrics{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));align-self:center}
.metrics>div{border-left:1px solid var(--line);padding:0 7px 2px 15px}
.metrics b{display:block;font-size:clamp(25px,3.05vw,47px);line-height:1.13;letter-spacing:-.055em}
.metrics span{display:block;font-size:13px;color:var(--muted);margin-top:5px}
.metrics small{display:block;font-size:12px;color:var(--muted);margin-top:2px}
.up{color:var(--up)}
.down{color:var(--down)}
.overview-facts{grid-column:1/-1;display:grid;grid-template-columns:1.35fr 1fr;gap:12px;border-top:1px solid var(--line);padding-top:13px;font-size:13px}
.overview-facts p{color:var(--muted);margin-top:4px}
.overview-facts strong{color:var(--ink)}
.flow{margin:13px 0 0;padding:0;list-style:none;display:grid;grid-template-columns:repeat(4,1fr);gap:7px}
.flow li{position:relative;text-align:center;border:1px solid #d1e5f5;background:#eaf4fc;color:#174c73;font-size:13px;font-weight:650;border-radius:7px;padding:9px 7px}
.flow li:not(:last-child)::after{content:"›";position:absolute;font-size:17px;right:-8px;top:50%;transform:translateY(-50%);z-index:1;background:var(--bg);line-height:12px}
.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px}
section>.grid,section>.panel+.panel,section>.fold{margin-top:14px}
.muted{color:var(--muted);font-size:13px}
h3+.muted{margin-top:4px}
.inline summary,.fold summary{font-weight:640;color:#155887}
.inline{padding:10px 0 0;margin-top:10px;border-top:1px solid var(--line)}
.inline p{margin-top:8px;font-size:13px;color:var(--muted)}
.inline ul{margin:8px 0 0;padding-left:18px;font-size:13px;color:var(--muted)}
.inline li+li{margin-top:4px}
.fold{background:#edf5fc;border:1px solid var(--line);border-radius:10px;padding:10px 14px}
.fold>.grid{margin-top:12px}
figure{display:flex;flex-direction:column;gap:8px}
figure img{display:block;width:100%;height:clamp(170px,24vw,330px);object-fit:contain;cursor:zoom-in}
figure p{font-size:13px;color:var(--muted);margin-top:auto}
.links{display:flex;gap:6px;flex-wrap:wrap}
.links button,.links a.btn{font-size:12px;padding:4px 9px;color:var(--blue)}
.table-scroll{overflow:auto;margin-top:10px}
table{width:100%;border-collapse:collapse;text-align:left;font-size:13px}
th,td{padding:6px 9px;border-bottom:1px solid #e4edf5;white-space:nowrap}
th{background:#f0f6fc;color:#405b74;font-weight:650}
td.number,th.number{text-align:right}
#enrich-visuals{margin-top:8px}
.enrich-grid{margin-top:12px;align-items:start}
.enrich-original{padding:15px 17px}
.enrich-original img{height:auto}
.attachment-header{display:flex;justify-content:space-between;align-items:center;gap:10px;margin:12px 0}
.all-files{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:5px;margin-top:10px}
.all-files button{overflow-wrap:anywhere;text-align:left;font-size:12px;padding:5px 8px}
footer{color:var(--muted);padding:15px 2px;font-size:12px;display:flex;justify-content:space-between}
dialog{width:min(1160px,calc(100% - 20px));max-height:calc(100dvh - 24px);padding:0;color:var(--ink);border:1px solid #b7cfe3;border-radius:15px;box-shadow:0 14px 55px #0a2a4860;overflow:auto}
dialog::backdrop{background:#15355570}
.dialog-bar{display:flex;align-items:center;justify-content:space-between;gap:10px;padding:12px 17px;border-bottom:1px solid var(--line);background:#f4f9fe;position:sticky;top:0;z-index:1}
.dialog-bar h2{font-size:20px;overflow-wrap:anywhere}
.dialog-bar button{white-space:nowrap;flex:none}
.viewer{overflow:auto;text-align:center;padding:12px}
.viewer img{max-width:100%;max-height:calc(100dvh - 120px);object-fit:contain;vertical-align:middle}
.viewer img.big{max-width:none;max-height:none}
.ppi-status p{margin:.35rem 0 0}
.ppi-grid{grid-template-columns:minmax(0,1.25fr) minmax(0,1fr);align-items:start}
.ppi-grid figure img{height:auto;max-height:460px}
#workflow .workflow-grid{grid-template-columns:minmax(0,1.65fr) minmax(0,1fr);align-items:stretch}
#workflow figure.workflow-card{display:flex;flex-direction:column}
#workflow figure.workflow-card img{height:auto;max-height:none;margin:auto 0;display:block}
#workflow figure.detection-counts img{width:100%;max-width:none;height:clamp(220px,24vw,340px);object-fit:contain;margin:6px auto 6px}
#quality .grid figure:last-child:nth-child(odd){grid-column:1 / -1}
#differences>.grid{grid-template-columns:repeat(2,minmax(0,1fr));align-items:stretch}
#differences>.grid figure img{width:100%;height:clamp(280px,30vw,420px);object-fit:contain;display:block}
#differences .heatmap-criteria{margin-top:6px}
.audit-pills{display:flex;flex-wrap:wrap;gap:6px;margin-top:8px}
.audit-pill{display:inline-block;padding:3px 9px;border-radius:999px;background:#e8f3fc;border:1px solid #cce1f4;color:#114a75;font-size:12px;font-weight:600}
@media(max-width:1100px){.layout{grid-template-columns:160px minmax(0,1fr)}.sidebar{padding-inline:12px}.hero-text{padding-left:24px}.overview{gap:14px}}
@media(max-width:900px){#workflow .workflow-grid,.ppi-grid{grid-template-columns:1fr}}
@media(max-width:840px){html{scroll-padding-top:92px}.layout{display:block}.sidebar{height:auto;z-index:5;flex-direction:column;padding:8px 12px 5px;border-right:0;border-bottom:1px solid var(--line)}.brand{padding:0;display:flex;gap:9px;align-items:center}.brand>b{font-size:18px}.brand small{margin:0;font-size:10px}.sidebar-foot{display:none}nav{margin-top:3px;flex-direction:row;flex-wrap:wrap;gap:2px}nav a{font-size:12px;padding:6px 8px}main{padding:13px 15px 25px}#differences>.grid{grid-template-columns:1fr}}
@media(max-width:580px){body{font-size:14px}h2{font-size:23px}.hero{min-height:204px;grid-template-columns:65% 35%;border-radius:13px}.hero-text{padding:17px 0 17px 13px}h1{font-size:clamp(22px,6.5vw,32px);margin:9px 0}.hero-break{display:inline}.overview{grid-template-columns:1fr}.overview-facts,.grid,.all-files{grid-template-columns:1fr}.flow{grid-template-columns:repeat(2,1fr)}}"""

V12_JS = """const $ = id => document.getElementById(id);
const {meta, zipName} = JSON.parse($('data').textContent);
const make = (tag,text,className) => {
  const node=document.createElement(tag);
  if(text!=null) node.textContent=text;
  if(className) node.className=className;
  return node;
};
const figureDialog=$('figure-dialog');
const figurePic=figureDialog.querySelector('img');
for(const el of document.querySelectorAll('figure img')){
  el.onclick=()=>{
    figurePic.src=el.src;
    figurePic.className='';
    $('figure-title').textContent=el.previousElementSibling ? el.previousElementSibling.textContent : '原图预览';
    $('zoom').textContent='原始尺寸';
    figureDialog.showModal();
  };
  el.onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();el.click()}};
}
$('zoom').onclick=()=>{$('zoom').textContent=figurePic.classList.toggle('big')?'适应窗口':'原始尺寸';};
for(const el of document.querySelectorAll('[data-close]')) el.onclick=()=>el.closest('dialog').close();

let archive;
function zip(){
  if(archive) return archive;
  const b64=$('payload').textContent;
  if(Uint8Array.fromBase64) return archive=Uint8Array.fromBase64(b64);
  const bytes=atob(b64);
  archive=new Uint8Array(bytes.length);
  for(let i=0;i<bytes.length;i++) archive[i]=bytes.charCodeAt(i);
  return archive;
}
function save(data,name){
  const url=URL.createObjectURL(data);
  const link=make('a');
  link.href=url;
  link.download=name;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(()=>URL.revokeObjectURL(url),60000);
}
$('all').onclick=()=>save(new Blob([zip()],{type:'application/zip'}), zipName);
async function file(index){
  const [name,start,len]=meta[index];
  try{
    const stream=new Blob([zip().subarray(start,start+len)]).stream().pipeThrough(new DecompressionStream('deflate-raw'));
    save(await new Response(stream).blob(),name);
  }catch{
    alert('当前浏览器未能单独解压，请点击「下载全部」获取完整 ZIP 附件包。');
  }
}
for(const [i,[name]] of meta.entries()){
  const btn=make('button',name+' ↓');
  btn.dataset.file=i;
  $('file-list').append(btn);
}
document.addEventListener('click',e=>{
  const b=e.target.closest('button');
  if(!b) return;
  if(b.dataset.file!=null) file(Number(b.dataset.file));
});
const nav=[...document.querySelectorAll('nav a')];
function mark(){
  let selected=nav[0];
  const offset=document.querySelector('.sidebar').getBoundingClientRect().height;
  const threshold=offset<150?offset+48:115;
  for(const link of nav){
    const target=$(link.hash.slice(1));
    if(target && target.getBoundingClientRect().top<threshold) selected=link;
    link.removeAttribute('aria-current');
  }
  if(location.hash==='#downloads'&&innerHeight+scrollY>=document.documentElement.scrollHeight-3) selected=nav.at(-1);
  selected.setAttribute('aria-current','location');
}
window.addEventListener('scroll',mark,{passive:true});
window.addEventListener('resize',mark);
mark();"""


def _png_data_uri(path: Path) -> str:
    raw = path.read_bytes()
    return "data:image/png;base64," + base64.b64encode(raw).decode("ascii")


def _build_embedded_zip(attachments: list[tuple[str, Path]]) -> tuple[str, list[list[Any]]]:
    """Pack all deliverable files into an in-memory DEFLATE zip & compute exact raw stream byte offsets."""
    buf = io.BytesIO()
    seen_names: set[str] = set()
    ordered: list[tuple[str, Path]] = []
    for arcname, path in attachments:
        if not path or not path.is_file():
            continue
        clean = arcname
        idx = 2
        while clean in seen_names:
            stem = Path(arcname).stem
            suf = Path(arcname).suffix
            clean = f"{stem}_{idx}{suf}"
            idx += 1
        seen_names.add(clean)
        ordered.append((clean, path))

    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for clean, path in ordered:
            zf.write(path, arcname=clean)

    raw_zip = buf.getvalue()
    meta: list[list[Any]] = []
    with zipfile.ZipFile(io.BytesIO(raw_zip), "r") as zf:
        for info in zf.infolist():
            off = info.header_offset
            nlen = int.from_bytes(raw_zip[off + 26 : off + 28], "little")
            elen = int.from_bytes(raw_zip[off + 28 : off + 30], "little")
            data_start = off + 30 + nlen + elen
            meta.append([info.filename, data_start, info.compress_size])

    b64_payload = base64.b64encode(raw_zip).decode("ascii")
    return b64_payload, meta


def _esc(val: Any) -> str:
    return escape(str(val if val is not None else ""), quote=True)


def generate_v12_report(
    output_html: Path,
    ds: SpectronautDataset,
    table: FilteredProteinTable,
    comp: ComparisonResult,
    cfg: AnalysisConfig,
    figure_paths: dict[str, dict[str, Any]],
    excel_paths: dict[str, Path],
) -> Path:
    """Render a standalone offline V12 client HTML report with embedded ZIP downloads."""
    s = comp.summary
    audit = ds.upstream_audit
    today_str = datetime.now().strftime("%Y.%m.%d")
    batch_id = (ds.run_uuid[:8].upper() if ds.run_uuid else ds.project_name[:12]) or "SN20"
    species_latin = cfg.species_latin or ds.species.get("latin", "Mus musculus")
    species_cn = cfg.species_cn or ds.species.get("cn", "")
    raw_title = (cfg.project_title or f"{species_cn + ' ' if species_cn and '未自动' not in species_cn else ''}DIA 蛋白组分析报告").strip()
    report_title = re.sub(r"\s*[（(][^（）()]*[）)]\s*", "", raw_title).strip() or raw_title

    # Register attachments in deterministic order and map keys -> meta index
    attachments: list[tuple[str, Path]] = []
    idx_map: dict[str, int] = {}

    def add_file(key: str, arcname: str, path: Path | None) -> int | None:
        if not path or not path.is_file():
            return None
        idx = len(attachments)
        attachments.append((arcname, path))
        idx_map[key] = idx
        return idx

    # Primary Excel workbooks first
    add_file("excel_de", f"差异分析明细_{comp.case_group}_vs_{comp.control_group}.xlsx", excel_paths.get("de"))
    add_file("excel_centered", f"蛋白定量与标准化表_{comp.case_group}_vs_{comp.control_group}.xlsx", excel_paths.get("centered"))
    add_file("excel_enrich", f"GO与KEGG富集汇总_{comp.case_group}_vs_{comp.control_group}.xlsx", excel_paths.get("enrichment"))
    add_file("excel_ppi", f"PPI互作网络明细_{comp.case_group}_vs_{comp.control_group}.xlsx", excel_paths.get("ppi"))

    # Figures & plotting CSVs
    def register_fig(fig_key: str, prefix: str) -> dict[str, int]:
        rec = figure_paths.get(fig_key) or {}
        out: dict[str, int] = {}
        for ext_key, label_ext in (("png", ".png"), ("pdf", ".pdf"), ("svg", ".svg"), ("cys", "_Cytoscape工程.cys"), ("csv", "_绘图数据.csv"), ("all_csv", "_筛选前条目.csv"), ("coverage_csv", "_覆盖统计.csv"), ("nodes_csv", "_Hub节点.csv"), ("edges_csv", "_互作边.csv")):
            p = rec.get(ext_key)
            if isinstance(p, Path) and p.is_file():
                i = add_file(f"{fig_key}_{ext_key}", f"{prefix}{label_ext}", p)
                if i is not None:
                    out[ext_key] = i
        return out

    register_fig("id_protein", "00a_蛋白组检出数量")
    register_fig("id_peptide", "00b_肽段检出数量")
    register_fig("pcc", "01_样本间相关性_PCC")
    register_fig("pca", "02_样本分布_PCA")
    register_fig("intensity", "03_样本信号强度箱线图")
    register_fig("rsd", "04_组内波动_RSD")
    register_fig("detection", "05_每份样本的检出量")
    register_fig("de_bar", "06_差异蛋白上下调数量")
    register_fig("volcano", "07_差异蛋白火山图")
    register_fig("all_heatmap", "08_差异蛋白热图")
    register_fig("top_heatmap", "09_Top差异蛋白热图")
    register_fig("up_go", "10_上调候选_GO富集气泡图")
    register_fig("down_go", "11_下调候选_GO富集气泡图")
    register_fig("up_kegg", "12_上调候选_KEGG富集气泡图")
    register_fig("down_kegg", "13_下调候选_KEGG富集气泡图")
    register_fig("ppi_up", "14_上调蛋白互作网络_PPI")
    register_fig("ppi_down", "15_下调蛋白互作网络_PPI")

    b64_zip, meta = _build_embedded_zip(attachments)
    total_files = len(meta)

    # Hero device & workflow static assets
    hero_device_img = ASSETS_DIR / "timstof_ht.png"
    workflow_img = ASSETS_DIR / "workflow_generic.png"
    hero_device_uri = _png_data_uri(hero_device_img) if hero_device_img.is_file() else ""
    workflow_uri = _png_data_uri(workflow_img) if workflow_img.is_file() else ""

    # Detection summaries per group
    gs = comp.sample_qc.get("group_summary", {})
    case_gs = gs.get(comp.case_group, {})
    ctrl_gs = gs.get(comp.control_group, {})
    det_fact_html = (
        f"{_esc(comp.case_group)} 中位数 <strong>{case_gs.get('median', 0):,}</strong>（{case_gs.get('min', 0):,}–{case_gs.get('max', 0):,}）<br/>"
        f"{_esc(comp.control_group)} 中位数 <strong>{ctrl_gs.get('median', 0):,}</strong>（{ctrl_gs.get('min', 0):,}–{ctrl_gs.get('max', 0):,}）"
    )

    sig_desc = f"BH-FDR &lt; {cfg.p_threshold}" if cfg.significance_metric == "bh_fdr" else f"原始 <i>P</i> &lt; {cfg.p_threshold}（同步提供 BH-FDR）"
    ttest_desc = "Welch 异方差 t 检验" if cfg.ttest_method == "welch" else "双侧等方差 t 检验"
    n_label = (
        f"每组 {len(comp.case_samples)} 份样本"
        if len(comp.case_samples) == len(comp.control_samples)
        else f"{comp.case_group} {len(comp.case_samples)} 份 · {comp.control_group} {len(comp.control_samples)} 份"
    )

    # Workflow section figures: workflow diagram + TWO identification bar charts (Protein & Peptide, Total + per group)
    id_prot_png = (figure_paths.get("id_protein") or {}).get("png")
    id_pep_png = (figure_paths.get("id_peptide") or {}).get("png")
    id_bars_meta = comp.sample_qc.get("id_bars") or {}
    prot_series = id_bars_meta.get("protein") or []
    pep_series = id_bars_meta.get("peptide") or []
    prot_summary_txt = "；".join(f"{g} {v:,}" for g, v in prot_series) if prot_series else f"保留 {len(table.accessions):,} 个蛋白组"
    pep_summary_txt = "；".join(f"{g} {v:,}" for g, v in pep_series) if pep_series else ""
    id_prot_caption = f"首位 Total 为本比较去重检出蛋白组总和，其后依次展示每个单样本的检出蛋白组数（按分组着色）；已剔除 {len(table.removed_audit)} 条污染物/iRT 内标。"
    id_pep_caption = "首位 Total 为本批全局去重定量肽段总数，其后依次展示每个单样本的检出肽段数（按分组着色）。" if pep_series else ""

    id_bar_cards = []
    if id_prot_png and id_prot_png.is_file():
        id_bar_cards.append(
            f'<figure class="identification detection-counts"><h3>蛋白组检出数量（Total 与各样本）</h3>'
            f'<img alt="蛋白组检出数量柱状图，点击放大" loading="lazy" role="button" src="{_png_data_uri(id_prot_png)}" tabindex="0"/>'
            f'<p class="muted">{_esc(id_prot_caption)}</p></figure>'
        )
    if id_pep_png and id_pep_png.is_file():
        id_bar_cards.append(
            f'<figure class="identification detection-counts"><h3>肽段检出数量（Total 与各样本）</h3>'
            f'<img alt="肽段检出数量柱状图，点击放大" loading="lazy" role="button" src="{_png_data_uri(id_pep_png)}" tabindex="0"/>'
            f'<p class="muted">{_esc(id_pep_caption)}</p></figure>'
        )
    id_bars_grid_html = f'<div class="grid" style="margin-top:14px">{"".join(id_bar_cards)}</div>' if id_bar_cards else ""

    # Quality cards
    quality_cards = []
    if (figure_paths.get("pcc") or {}).get("png"):
        wmin = comp.pearson.get("within_min")
        wmax = comp.pearson.get("within_max")
        pcc_note = f"同组样本两两 log₂ Pearson 相关系数为 {wmin:.3f} 至 {wmax:.3f}。" if (wmin is not None and wmax is not None) else "两两样本定量强度 Pearson 相关系数矩阵。"
        quality_cards.append(
            f'<figure><h3>Pearson 相关系数热图（PCC）</h3>'
            f'<img alt="放大查看 Pearson 相关系数热图" loading="lazy" role="button" src="{_png_data_uri(figure_paths["pcc"]["png"])}" tabindex="0"/>'
            f'<p>{_esc(pcc_note)}基于两两共同检出蛋白的 log₂ 定量强度计算，越接近 1 说明生物学重复一致性越高。</p>'
            f'</figure>'
        )
    if (figure_paths.get("pca") or {}).get("png"):
        quality_cards.append(
            f'<figure><h3>PCA 主成分分析图</h3>'
            f'<img alt="放大查看 PCA 主成分分析图" loading="lazy" role="button" src="{_png_data_uri(figure_paths["pca"]["png"])}" tabindex="0"/>'
            f'<p>纳入 {comp.pca.get("features_used", 0):,} 个变化蛋白条目，PC1 解释 {comp.pca.get("pc1_percent", 0):.1f}% 变异，PC2 解释 {comp.pca.get("pc2_percent", 0):.1f}% 变异，椭圆表示各组 1.5 倍标准差散布范围。</p>'
            f'</figure>'
        )
    if (figure_paths.get("intensity") or {}).get("png"):
        quality_cards.append(
            f'<figure><h3>样本信号强度箱线图</h3>'
            f'<img alt="放大查看样本信号强度箱线图" loading="lazy" role="button" src="{_png_data_uri(figure_paths["intensity"]["png"])}" tabindex="0"/>'
            f'<p>箱体中线代表各样本 log₁₀ MaxLFQ 正值强度的中位数，可用于核查跨样本归一化后批次一致性。</p>'
            f'</figure>'
        )

    extra_qc_fold = ""

    # Differences section
    diff_cards = []
    if (figure_paths.get("volcano") or {}).get("png"):
        diff_cards.append(
            f'<figure><h3>差异蛋白火山图</h3>'
            f'<img alt="放大查看差异蛋白火山图" loading="lazy" role="button" src="{_png_data_uri(figure_paths["volcano"]["png"])}" tabindex="0"/>'
            f'<p>横轴为 log₂(FC)，纵轴为 -log₁₀({"BH-FDR" if cfg.significance_metric == "bh_fdr" else "P-value"})。红色代表 {_esc(comp.case_group)} 显著上调（{s["up_rows"]:,}），蓝色代表显著下调（{s["down_rows"]:,}）。</p>'
            f'</figure>'
        )
    if (figure_paths.get("all_heatmap") or {}).get("png"):
        de_total = s["up_rows"] + s["down_rows"]
        diff_cards.append(
            f'<figure class="all-heatmap"><h3>差异蛋白热图</h3>'
            f'<img alt="{de_total:,} 个显著差异蛋白组热图，点击放大" loading="lazy" role="button" src="{_png_data_uri(figure_paths["all_heatmap"]["png"])}" tabindex="0"/>'
            f'<p>仅展示满足显著差异阈值的蛋白组（每行一个蛋白组，每列一份样本）。每个蛋白的 log₂ 定量值在所比较样本间单独做行 Z-score 标准化，红色表示相对较高，蓝色表示相对较低，灰色表示缺失。</p>'
            f'<p class="muted heatmap-criteria">共 {de_total:,} 个显著差异蛋白条目，包含 {s["up_rows"]:,} 个上调与 {s["down_rows"]:,} 个下调条目，按上调 / 下调分段且段内按 |log₂ FC| 从大到小排列。色标范围 −2 至 2。</p>'
            f'</figure>'
        )

    extra_diff_fold = ""

    # Functions (GO / KEGG) section
    enrich_panels = []
    enrich_specs = [
        ("up_go", "上调候选 · GO 富集", (comp.enrichment.get("up") or {}).get("message", "")),
        ("down_go", "下调候选 · GO 富集", (comp.enrichment.get("down") or {}).get("message", "")),
        ("up_kegg", "上调候选 · KEGG 富集", (comp.enrichment.get("up") or {}).get("message", "")),
        ("down_kegg", "下调候选 · KEGG 富集", (comp.enrichment.get("down") or {}).get("message", "")),
    ]
    for fkey, panel_title, msg in enrich_specs:
        png = (figure_paths.get(fkey) or {}).get("png")
        if png and png.is_file():
            enrich_panels.append(
                f'<figure class="enrich-original"><h3>{_esc(panel_title)}</h3>'
                f'<img alt="放大查看{_esc(panel_title)}" loading="lazy" role="button" src="{_png_data_uri(png)}" tabindex="0"/>'
                f'</figure>'
            )
    if enrich_panels:
        up_eng = (comp.enrichment.get("up") or {}).get("engine") or (comp.enrichment.get("down") or {}).get("engine") or "STRING"
        functions_html = (
            f'<div id="enrich-visuals"><h3>GO / KEGG 富集气泡图</h3>'
            f'<p class="muted">富集引擎：{_esc(up_eng)}（物种：<i>{_esc(species_latin)}</i>）。单击气泡图可放大查看，原始矢量图件与绘图数据可在文末「方法与附件」统一下载。</p>'
            f'<div class="grid enrich-grid">{"".join(enrich_panels)}</div></div>'
        )
    else:
        reason = (
            (comp.enrichment.get("up") or {}).get("message")
            or (comp.enrichment.get("down") or {}).get("message")
            or "本次未检出满足条件的显著 GO / KEGG 富集条目，或已关闭在线富集。"
        )
        functions_html = f'<div class="panel ppi-status"><b>本批未生成 GO / KEGG 富集图</b><p>{_esc(reason)}</p></div>'

    # PPI section (TWO dedicated PPI networks: Up PPI & Down PPI)
    ppi_up_data = comp.ppi.get("up") if isinstance(comp.ppi, dict) and "up" in comp.ppi else comp.ppi
    ppi_dn_data = comp.ppi.get("down") if isinstance(comp.ppi, dict) and "down" in comp.ppi else {}
    ppi_cards = []
    ppi_hub_panels = []

    for fkey, pdata, title_txt, hub_title, badge_cls in (
        ("ppi_up", ppi_up_data, "上调蛋白互作网络（Up PPI）", "上调核心 Hub 蛋白 Top", "up"),
        ("ppi_down", ppi_dn_data, "下调蛋白互作网络（Down PPI）", "下调核心 Hub 蛋白 Top", "down"),
    ):
        png = (figure_paths.get(fkey) or {}).get("png")
        nodes_list = (pdata or {}).get("nodes") or []
        if png and png.is_file() and nodes_list:
            renderer_lbl = str(pdata.get("renderer") or "")
            if "Cytoscape" in renderer_lbl:
                r_nodes = int(pdata.get("rendered_node_count") or pdata.get("node_count", 0))
                r_edges = int(pdata.get("rendered_edge_count") or pdata.get("edge_count", 0))
                t_nodes = int(pdata.get("node_count", r_nodes))
                t_edges = int(pdata.get("edge_count", r_edges))
                dropped = int(pdata.get("dropped_node_count") or max(0, t_nodes - r_nodes))
                drop_note = f"（完整网络共 {t_nodes} 节点 · {t_edges} 条边，已过滤 {dropped} 个未连接离散节点）" if dropped > 0 else ""
                ppi_cap = (
                    f"基于 {_esc(pdata.get('database', 'STRING v12.5'))} 构建，由内置 {_esc(renderer_lbl)} 绘制最大主连通网络："
                    f"<b>{r_nodes} 个节点 · {r_edges} 条边</b>{_esc(drop_note)}（置信度 ≥ {pdata.get('score_threshold', 0.7):.2f}）；"
                    f"所有节点圆圈等大，基因名居中置于圈内，颜色深浅反映连接度（Degree）。"
                )
            else:
                ppi_cap = (
                    f"基于 {_esc(pdata.get('database', 'STRING v12.5'))} 构建，共 {pdata.get('node_count', 0)} 个互作节点、"
                    f"{pdata.get('edge_count', 0)} 条互作边（置信度 ≥ {pdata.get('score_threshold', 0.7):.2f}），节点面积按连接度（Degree）缩放。"
                )
            ppi_cards.append(
                f'<figure><h3>{_esc(title_txt)}</h3>'
                f'<img alt="放大查看{_esc(title_txt)}" loading="lazy" role="button" src="{_png_data_uri(png)}" tabindex="0"/>'
                f'<p>{ppi_cap}</p>'
                f'</figure>'
            )
            top_hubs = nodes_list[:10]
            hub_rows = "".join(
                f'<tr><td><b>{_esc(n["gene"])}</b></td>'
                f'<td class="number">{n["degree"]}</td>'
                f'<td class="{badge_cls}">{_esc(n["direction"])}</td>'
                f'<td class="number">{_esc(n["log2_fc"])}</td></tr>'
                for n in top_hubs
            )
            ppi_hub_panels.append(
                f'<div class="panel"><h3>{_esc(hub_title)} {len(top_hubs)}</h3>'
                f'<p class="muted">按网络互作连接度（Degree）降序排列，完整节点与边表可在文末附件下载。</p>'
                f'<div class="table-scroll"><table><thead><tr><th>Gene</th><th class="number">Degree</th><th>方向</th><th class="number">log₂FC</th></tr></thead>'
                f'<tbody>{hub_rows}</tbody></table></div></div>'
            )

    if ppi_cards:
        ppi_html = f'<div class="grid">{"".join(ppi_cards)}</div><div class="grid" style="margin-top:14px">{"".join(ppi_hub_panels)}</div>'
    else:
        ppi_reason = (ppi_up_data or {}).get("message") or (ppi_dn_data or {}).get("message") or "当前未启用在线 STRING 互作查询，或上下调差异蛋白互作边为空。"
        ppi_html = f'<div class="panel ppi-status"><b>本批未生成蛋白互作网络图</b><p>{_esc(ppi_reason)}</p></div>'

    # Primary quick-download buttons in #downloads
    primary_dl_btns = "".join(
        f'<button data-file="{idx_map[k]}">{lbl}</button>'
        for k, lbl in (
            ("excel_de", "差异分析明细.xlsx ↓"),
            ("excel_centered", "蛋白定量与标准化表.xlsx ↓"),
            ("excel_enrich", "GO与KEGG富集汇总.xlsx ↓"),
            ("excel_ppi", "PPI互作网络明细.xlsx ↓"),
        )
        if k in idx_map
    )

    n_excel = sum(1 for k in ("excel_de", "excel_centered", "excel_enrich", "excel_ppi") if k in idx_map)
    n_png = sum(1 for a, _ in attachments if a.lower().endswith(".png"))
    n_csv = sum(1 for a, _ in attachments if a.lower().endswith(".csv"))

    spec_up_sub = f"<small>另含 {comp.case_group} 特异 {s['case_specific_rows']:,}</small>" if s["case_specific_rows"] > 0 else ""
    spec_dn_sub = f"<small>另含 {comp.control_group} 特异 {s['control_specific_rows']:,}</small>" if s["control_specific_rows"] > 0 else ""

    zip_download_name = f"{ds.project_name}_{comp.case_group}_vs_{comp.control_group}_分析附件.zip"
    data_json = json.dumps({"meta": meta, "zipName": zip_download_name}, ensure_ascii=False)

    html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8"/>
<meta name="report-template" content="{REPORT_TEMPLATE}"/>
<meta content="width=device-width, initial-scale=1" name="viewport"/>
<title>{_esc(report_title)} · {_esc(comp.label)}</title>
<style>{V12_CSS}</style>
</head>
<body>
<div class="layout">
<aside class="sidebar">
<a class="brand" href="#overview"><b>Spectronaut<span>PASS</span></b><small>客户分析报告</small></a>
<nav aria-label="报告目录">
<a href="#overview">数据概览</a>
<a href="#workflow">实验路线与搜库</a>
<a href="#quality">检出与质控</a>
<a href="#differences">差异分析</a>
<a href="#functions">功能通路</a>
<a href="#ppi">蛋白互作</a>
<a href="#downloads">方法与附件</a>
</nav>
<div class="sidebar-foot"><b>{_esc(batch_id)}</b><span>{_esc(today_str)} · 离线预览</span></div>
</aside>
<main>
<div class="utility"><div>交付报告 <span>/</span> DIA 蛋白质组学 · Spectronaut 专用分析</div><a class="btn" href="#downloads">查看 {total_files} 个附件 <span aria-hidden="true">↓</span></a></div>
<section aria-label="数据概览" id="overview">
<header class="hero">
<div class="hero-text">
<p class="hero-species"><i>{_esc(species_latin)}</i></p>
<h1>{_esc(report_title)}</h1>
<div class="comparison"><b>{_esc(comp.case_group)}</b><span>vs</span><b>{_esc(comp.control_group)}</b><span class="n">{_esc(n_label)}</span></div>
</div>
<div class="device">{f'<img alt="Bruker timsTOF HT 质谱仪" src="{hero_device_uri}"/>' if hero_device_uri else ''}<div class="device-label">Bruker <b>timsTOF HT</b></div></div>
</header>
<div class="overview panel">
<div class="overview-copy"><h2>数据概览</h2><p>Spectronaut MaxLFQ 蛋白组定量与 ProMS PASS 口径差异比较</p></div>
<div class="metrics">
<div><b data-stat="compared">{s["kept_rows"]:,}</b><span>进入常规比较</span></div>
<div><b class="up" data-stat="up">{s["up_rows"]:,}</b><span>上调达阈值</span>{spec_up_sub}</div>
<div><b class="down" data-stat="down">{s["down_rows"]:,}</b><span>下调达阈值</span>{spec_dn_sub}</div>
</div>
<div class="overview-facts">
<div><b>筛选条件</b><p>FC = {_esc(comp.case_group)} / {_esc(comp.control_group)}。每组至少 {cfg.min_nonzero_per_group} 个有效重复；上调 FC ≥ {cfg.up_fc}，下调 0 &lt; FC ≤ {cfg.down_fc}，且 {ttest_desc} {sig_desc}。</p></div>
<div><b>单样本检出蛋白组数</b><p>{det_fact_html}</p></div>
</div>
</div>
</section>

<section id="workflow">
<h2>实验路线与搜库</h2>
<figure class="workflow-card">
<h3>实验技术路线图</h3>
{f'<img alt="蛋白质组学通用技术路线：样品接收、蛋白提取、肽段制备、质谱采集、数据分析。点击放大。" loading="lazy" role="button" src="{workflow_uri}" tabindex="0"/>' if workflow_uri else ''}
</figure>
{id_bars_grid_html}
</section>

<section id="quality">
<h2>检出与质控</h2>
<div class="grid">{"".join(quality_cards)}</div>
{extra_qc_fold}
</section>

<section id="differences">
<h2>差异分析</h2>
<div class="grid">{"".join(diff_cards)}</div>
{extra_diff_fold}
</section>

<section id="functions">
<h2>功能通路</h2>
{functions_html}
</section>

<section id="ppi">
<h2>蛋白互作网络（PPI）</h2>
{ppi_html}
</section>

<section id="downloads">
<h2>方法与附件</h2>
<div class="panel">
<details class="inline" style="border-top:0;margin-top:0;padding-top:0">
<summary>数据来源与统计方法</summary>
<p>分析工具：Spectronaut PASS v{VERSION}（PASS Studio 套件，统计与可视化口径参照 ProMS PASS）。项目：{_esc(ds.project_name)}；批次 UUID：{_esc(ds.run_uuid or '本地矩阵')}；上游引擎：Spectronaut {_esc(audit.get('spectronaut_version', '20'))}（{_esc(audit.get('workflow_name', ''))}）。</p>
<p>上游已执行 1% 实验级 FDR 过滤（Decoy 已移除）、{_esc(audit.get('normalization', '跨运行局部归一化'))}与 {_esc(audit.get('lfq_method', 'MaxLFQ'))} 蛋白定量，缺失值未填补（Imputation = {_esc(audit.get('imputation', 'None'))}）。本分析器导入蛋白定量矩阵后，剔除 {len(table.removed_audit)} 条常见污染物/iRT 内标，保留 {len(table.accessions):,} 个蛋白组{"，并执行跨样本中位数再校正" if cfg.cross_run_norm == "median" else "，直接沿用 Spectronaut 跨运行局部归一化定量值"}。</p>
<p>差异分析对每个蛋白组逐行按全部非零样本均值中心化，计算 FC = Mean({_esc(comp.case_group)}) / Mean({_esc(comp.control_group)})；统计检验对两组原始正值强度取 log₂ 后执行{ttest_desc}（剔除缺失值，不做零值填补）并同步计算 Benjamini-Hochberg FDR。筛选标准：每组至少 {cfg.min_nonzero_per_group} 个有效非零值，上调 FC ≥ {cfg.up_fc}，下调 0 &lt; FC ≤ {cfg.down_fc}，{_esc('BH-FDR' if cfg.significance_metric == 'bh_fdr' else '原始 P 值')} &lt; {cfg.p_threshold}。同时单独记录组特异检出蛋白（本组 ≥ {cfg.min_specific_replicates} 次正值检出且对照组为 0）。</p>
<p>功能富集与蛋白互作采用 {_esc(species_latin)}（TaxID {cfg.species_taxid}）注释，支持 STRING / g:Profiler / DAVID GO（BP/CC/MF）与 KEGG 通路富集及 STRING 互作网络构建。所有矢量图（PDF/SVG）与原始统计表均已打包嵌入本离线 HTML 文件。</p>
</details>
<div class="attachment-header"><div><h3>原始数据与图件</h3><p class="muted">{n_excel} 份 Excel 工作簿、{n_png} 张原图（含 PNG / PDF / SVG）、{n_csv} 份绘图数据表。</p></div><button class="primary" id="all">下载全部 {total_files} 项 ↓</button></div>
<div class="links">{primary_dl_btns}</div>
<details class="inline"><summary>逐项下载 · {total_files} 个附件</summary><div class="all-files" id="file-list"></div></details>
</div>
<footer>Spectronaut PASS · {_esc(batch_id)} · 离线预览 <a href="#overview">返回首页 ↑</a></footer>
</section>
</main>
</div>
<dialog aria-labelledby="figure-title" id="figure-dialog">
<div class="dialog-bar"><h2 id="figure-title"></h2><div><button id="zoom">原始尺寸</button> <button data-close="">关闭 ×</button></div></div>
<div class="viewer"><img alt="原图预览"/></div>
</dialog>
<script id="data" type="application/json">{data_json}</script>
<script>{V12_JS}</script>
<script id="payload" type="application/octet-stream">{b64_zip}</script>
</body>
</html>"""

    output_html.parent.mkdir(parents=True, exist_ok=True)
    output_html.write_text(html, encoding="utf-8")
    return output_html
