"""Self-contained offline V12 client HTML report generator.

Faithfully matches the visual design, layout, responsive styles, lightbox dialog,
and embedded base64 ZIP + DecompressionStream per-file downloader of V12.
"""

from __future__ import annotations

import base64
import math
import json
from report_delivery import ICON, ReportFiles, folder_guide
from excel_export import enrichment_rows
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from html import escape
from pathlib import Path
from typing import Any

from analysis_engine import AnalysisConfig, ComparisonResult, FilteredProteinTable
from report_dataset import ReportDataset
from spectronaut_version import REPORT_TEMPLATE


V12_CSS = r"""*{box-sizing:border-box}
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
.panel,figure{background:var(--paper);border:1px solid var(--line);border-radius:13px;padding:20px 22px;min-width:0}
.up{color:var(--up)}
.down{color:var(--down)}
.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px}
section>.grid,section>.panel+.panel,section>.fold{margin-top:14px}
.muted{color:var(--muted);font-size:13px}
h3+.muted{margin-top:4px}
.inline summary,.fold summary{font-weight:640;color:#155887}
.inline{padding:10px 0 0;margin-top:10px;border-top:1px solid var(--line)}
.inline p{margin-top:8px;font-size:13px;color:var(--muted)}
.inline ul{margin:8px 0 0;padding-left:18px;font-size:13px;color:var(--muted)}
.inline li+li{margin-top:4px}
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
@media(max-width:1100px){.layout{grid-template-columns:160px minmax(0,1fr)}.sidebar{padding-inline:12px}.hero-text{padding-left:24px}.overview{gap:14px}}
@media(max-width:900px){#workflow .workflow-grid,.ppi-grid{grid-template-columns:1fr}}
@media(max-width:840px){html{scroll-padding-top:92px}.layout{display:block}.sidebar{height:auto;z-index:5;flex-direction:column;padding:8px 12px 5px;border-right:0;border-bottom:1px solid var(--line)}.brand{padding:0;display:flex;gap:9px;align-items:center}.brand>b{font-size:18px}.brand small{margin:0;font-size:10px}.sidebar-foot{display:none}nav{margin-top:3px;flex-direction:row;flex-wrap:wrap;gap:2px}nav a{font-size:12px;padding:6px 8px}main{padding:13px 15px 25px}#differences>.grid{grid-template-columns:1fr}}
@media(max-width:580px){body{font-size:14px}h2{font-size:23px}.hero{min-height:204px;grid-template-columns:65% 35%;border-radius:13px}.hero-text{padding:17px 0 17px 13px}h1{font-size:clamp(22px,6.5vw,32px);margin:9px 0}.hero-break{display:inline}.overview{grid-template-columns:1fr}.overview-facts,.grid,.all-files{grid-template-columns:1fr}.flow{grid-template-columns:repeat(2,1fr)}}
.hero{display:block;min-height:0;padding:0}
.hero-text{padding:clamp(22px,4vw,42px)}
.hero-groups{margin:10px 0 4px;font-size:19px;font-weight:650;overflow-wrap:anywhere}
main{padding-inline:clamp(15px,2.6vw,42px)}
.batch-summary{margin-top:16px}
.batch-summary th[scope=row]{background:transparent}
.batch-summary .table-scroll{margin-bottom:10px}
.detection-grid,.enrich-grid{align-items:start}
figure .figure-image img{height:auto;max-height:none;margin-inline:auto}
.qc-grid{grid-template-columns:repeat(3,minmax(0,1fr))}
.qc-grid figure{padding:14px 14px 16px}
.qc-grid figure .figure-image img{height:clamp(175px,19vw,300px);object-fit:contain}
.signal-boxplot{max-width:1020px}
.signal-boxplot .figure-image img{max-height:400px;object-fit:contain}
.subsection{margin:17px 0 22px}
.subsection>h3{margin-bottom:10px}
.comparison-section .paired-differential .figure-image{width:100%;max-width:632px;margin-inline:auto}
.comparison-section .paired-differential p{margin-top:0}
.comparison-section .paired-differential p+p{margin-top:7px}
.enrich-grid.single{grid-template-columns:minmax(0,670px)}
.ppi-grid{grid-template-columns:minmax(0,1fr) minmax(0,1fr)}
.ppi-grid .figure-image img{max-height:460px;object-fit:contain}
.hub-grid{margin-top:14px}
.download-tables .links{margin:6px 0 12px}
@media(max-width:1020px){.qc-grid{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:840px){html{scroll-padding-top:102px}nav{flex-wrap:nowrap;max-width:100%;overflow:auto;padding-bottom:2px}}
@media(max-width:680px){.grid,.ppi-grid{grid-template-columns:minmax(0,1fr)}.attachment-header{flex-wrap:wrap}}
:root{--bg:#f5f8fb;--ink:#142f47;--muted:#475f73}
.layout{max-width:1570px}
main{padding-top:16px}
.utility{margin-bottom:12px}
.hero{background:linear-gradient(110deg,#0a3454,#095575);border-radius:12px}
.hero-text{padding:23px 30px}
.hero-text h1{font-size:clamp(24px,2.6vw,38px);line-height:1.3;letter-spacing:0;margin:6px 0 9px}
.hero-groups,.hero-groups+.hero-species{display:inline-block;margin:0 20px 0 0;font-size:15px}
nav{margin-top:24px}
nav a{padding-block:8px}
h2{font-size:22px;letter-spacing:0}
main section>h2,.subsection>h3{border-left:4px solid #128387;padding-left:10px}
main section>h2{margin-bottom:12px}
.panel,figure{border-radius:10px;padding:17px 20px}
.batch-summary{margin-top:12px}
.batch-summary h2{font-size:18px}
.batch-summary td,.batch-summary th{text-align:center;font-size:14px}
.batch-summary td.number{font-weight:650;text-align:center;font-size:20px}
.batch-summary td:nth-child(3),.batch-summary td:nth-child(5){color:#b23429}
.batch-summary td:nth-child(4),.batch-summary td:nth-child(6){color:#1b579d}
.batch-summary p+p{margin-top:3px}
section+section,.qc-pair,#boxplots{margin-top:28px}
.qc-pair{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}
.qc-pair section{margin:0;min-width:0}
.qc-pair .qc-grid{display:block;margin-top:0}
.qc-grid figure .figure-image img{height:clamp(265px,26vw,410px)}
.qc-grid figure p{min-height:3.3em}
.detection-grid{align-items:stretch}
.signal-boxplot{max-width:none}
.signal-boxplot img{object-fit:contain}
.subsection{margin:20px 0 30px;scroll-margin-top:20px}
.subsection>h3{font-size:18px}
.enrich-grid{grid-template-columns:1.13fr 1fr}
.ppi-grid{align-items:start}
.direction{min-width:0;background:white;border:1px solid var(--line);border-radius:12px}
.direction figure,.direction .panel{border:none}
.direction .panel{padding-top:0}
.direction .panel h3{font-size:15px}
.ppi-grid img{max-width:520px}
figure p,.muted{font-size:14px;line-height:1.7}
@media(max-width:1000px){.qc-pair h2{font-size:18px}.direction td,.direction th{padding:6px 5px}}
@media(max-width:840px){.subsection{scroll-margin-top:105px}.hero-text{padding:18px}}
@media(max-width:740px){.qc-pair,.enrich-grid,.ppi-grid,.paired-differential,.detection-grid{grid-template-columns:minmax(0,1fr)}.qc-grid figure p{min-height:0}.qc-grid figure .figure-image img{height:auto}.panel,figure{padding:14px}.hero-groups,.hero-groups+.hero-species{font-size:13px}.batch-summary td.number{font-size:16px}}

.fighead,.tracehead,.dlrow,.getpdf,.store #all,.bucket summary{display:flex;align-items:center;gap:9px}
.fighead,.tracehead{justify-content:space-between}
.getpdf{flex-shrink:0;color:#086290;font-size:13px;padding:4px 10px;border-radius:7px;font-weight:600}
.getpdf svg,.asset svg,#all svg{flex-shrink:0}
.tracehead{padding:3px 0 16px;flex-wrap:wrap}
.tracehead strong{font-size:18px}
.tracehead p,.trail article p,.bucket small,#hits{font-size:14px;color:#506478;margin:3px 0 0;line-height:1.65}
.trail article{display:grid;grid-template-columns:34px 1fr;gap:12px;padding:17px 0 14px;border-top:1px solid #e2ebf1}
.trail article>span{background:#e4f4f3;color:#116962;font-weight:700;padding:5px;border-radius:9px;align-self:start;text-align:center;font-size:14px}
.dlrow{margin-top:10px;flex-wrap:wrap}
.samplelist{margin:0 0 15px 46px;color:#195677;font-size:14px}
#findfile{width:100%;outline-offset:1px;padding:10px 13px;background:#f7fafc;font-size:14px;margin-bottom:6px}
#hits:empty{display:none}
.bucket{border-top:1px solid #dfe9ef;margin-top:6px}
.bucket summary{padding:13px 4px;cursor:pointer;list-style:none}
.bucket summary::-webkit-details-marker{display:none}
.bucket summary::after{content:'+';font:22px Arial;color:#086290}
.bucket[open] summary::after{content:'−'}
.bucket summary span{flex:1}
.bucket small{display:block;font-size:13px}
.bucket em{font-style:normal;font-size:13px;color:#4e6375}
.asset{width:100%;display:grid;grid-template-columns:54px 1fr auto 17px;gap:10px;align-items:center;text-align:left;font-size:14px;border:0;border-radius:5px;padding:9px 5px;overflow-wrap:anywhere}
.asset[hidden],.bucket[hidden]{display:none}
.asset:nth-child(even){background:#f6f9fc}
.asset:hover{background:#e9f5fa}
.asset svg{color:#086290}
.ext{color:#24587e;background:#e1edf7;font-size:11px;border-radius:4px;padding:3px;text-align:center;font-weight:700}
.ext.PDF{color:#9f312c;background:#fce9e5}
.ext.XLSX,.ext.CSV,.ext.TSV{color:#196b52;background:#daf2e9}
.sidebar{overflow-y:auto}
@media(max-width:680px){.asset{grid-template-columns:42px 1fr 16px;font-size:13px}.asset small{display:none}.samplelist{margin-left:0}.fighead h3{font-size:15px}.trail article{gap:7px}.bucket small{font-size:12px}.store #all{width:100%;justify-content:center}}

.qc-pair .qc-grid{display:grid;grid-template-columns:minmax(0,1fr)}
.enrich-grid.single{grid-template-columns:minmax(0,670px)}
.direction:only-child{grid-column:1/-1;max-width:780px;width:100%;margin:auto}
@media(max-width:740px){.enrich-grid.single{grid-template-columns:minmax(0,1fr)}}
"""

V12_CSS += """
.folder-guide>p{margin:0 0 4px;color:var(--muted)}
.folder-guide dl{margin:0}.folder-guide dl>div{display:grid;grid-template-columns:minmax(156px,200px) minmax(0,1fr);gap:16px;padding:13px 0;border-bottom:1px solid #e3eaf2}
.folder-guide dl>div:last-child{border-bottom:0;padding-bottom:0}.folder-guide dt{font-weight:700}.folder-guide dd{margin:0;color:var(--muted)}
.section-nav{min-width:0}.section-nav summary{cursor:pointer;list-style:none;display:flex;justify-content:space-between;align-items:center;gap:7px;padding:8px 11px;border-radius:7px}
.section-nav summary::-webkit-details-marker{display:none}.section-nav summary::after{content:"";width:6px;height:6px;border-right:1px solid currentColor;border-bottom:1px solid currentColor;transform:rotate(45deg);flex-shrink:0}
.section-nav[open] summary::after{transform:rotate(225deg)}.section-nav summary:hover,.section-nav summary:focus-visible,.section-nav.active-section>summary{background:#e6f0f8}
.section-nav-links{display:grid;gap:2px;margin:2px 0 3px 12px}.section-nav-links a{font-size:13px}
.search-detection{margin-top:12px}.quant-grid{display:grid;grid-template-columns:minmax(0,1fr);gap:18px}
.quant-grid .subsection{margin:0;min-width:0}.quant-grid .subsection>h3,.search-detection>h3{margin:0 0 10px}
.quant-grid .qc-grid{grid-template-columns:repeat(2,minmax(0,1fr));align-items:start}
.quant-grid .signal-boxplot{max-width:900px}.quant-grid figure{margin:0}.quant-grid #boxplots{margin-top:0}
@media(max-width:860px){.quant-grid .qc-grid{grid-template-columns:minmax(0,1fr)}}
@media(max-width:640px){.folder-guide dl>div{grid-template-columns:1fr;gap:4px}}
"""

V12_JS = r"""const $ = id => document.getElementById(id);
const {meta} = JSON.parse($('data').textContent);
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
    $('figure-title').textContent=el.alt;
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
async function file(index){
  const [name,start,len]=meta[index];
  try{
    const stream=new Blob([zip().subarray(start,start+len)]).stream().pipeThrough(new DecompressionStream('deflate-raw'));
    save(await new Response(stream,{headers:{'Content-Type':name.endsWith('.pdf')?'application/pdf':'application/octet-stream'}}).blob(),name.split('/').pop());
  }catch{
    alert('当前浏览器未能下载此图。可在交付文件夹中查看对应的 PDF。');
  }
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
  for (const menu of document.querySelectorAll('.section-nav')) {
    menu.classList.toggle('active-section',menu.contains(selected));
  }
}
window.addEventListener('scroll',mark,{passive:true});
window.addEventListener('resize',mark);
function revealSection() {
  const link = nav.find(item => item.hash === location.hash);
  const menu = link?.closest('details');
  if (menu) menu.open = true;
  mark();
}
for (const menu of document.querySelectorAll('.section-nav')) menu.addEventListener('toggle',mark);
window.addEventListener('hashchange',revealSection);
revealSection();"""


def _png_data_uri(path: Path) -> str:
    raw = path.read_bytes()
    return "data:image/png;base64," + base64.b64encode(raw).decode("ascii")


def _esc(val: Any) -> str:
    return escape(str(val if val is not None else ""), quote=True)


@dataclass(frozen=True)
class ReportComparison:
    comparison: ComparisonResult
    figures: dict[str, dict[str, Any]]
    pdf_suffix: str = ""


def _grid(cards: list[str], css_class: str = "") -> str:
    content = "".join(cards)
    return f'<div class="grid {css_class}">{content}</div>' if content else ""


def _notice(message: str) -> str:
    return f'<div class="panel muted">{_esc(message)}</div>'


def _figure(
    record: dict[str, Any] | None, title: str, caption: str = "", *,
    css_class: str = "", width_percent: float = 100, description: str = "",
) -> str:
    png = (record or {}).get("png")
    if not png:
        return ""
    index = record["pdf_index"]
    return (
        f'<figure class="{css_class}"><div class="fighead"><h3>{_esc(title)}</h3>'
        f'<button type="button" class="getpdf" data-file="{index}" title="下载 {_esc(description or title)} PDF">{ICON}PDF</button></div>'
        f'<div class="figure-image"><img alt="{_esc(description or title)}" '
        f'loading="lazy" role="button" tabindex="0" style="width:{width_percent:.8f}%" '
        f'src="{_png_data_uri(png)}"/></div>{caption}</figure>'
    )


def _section(anchor: str, title: str, body: str, css_class: str = "") -> str:
    return f'<section id="{anchor}" class="{css_class}"><h2>{_esc(title)}</h2>{body}</section>'


def _qc_card(item: ReportComparison, key: str) -> str:
    comp = item.comparison
    if key == "pcc":
        info = comp.pearson
        low, high = info.get("within_min"), info.get("within_max")
        span = f"同组样本间 log₂ Pearson 相关系数为 {low:.3f} 至 {high:.3f}。" if low is not None and high is not None else ""
        caption = f"{span}以成对共同检出蛋白的 log₂ 定量强度计算相关系数。"
    else:
        info = comp.pca
        caption = (
            f"纳入 {info.get('features_used', 0):,} 个蛋白条目，PC1 解释 "
            f"{info.get('pc1_percent', 0):.1f}%，PC2 解释 {info.get('pc2_percent', 0):.1f}% 变异。"
        )
    return _figure(item.figures.get(key), f"{key.upper()} · {comp.label}", f"<p>{caption}</p>", description=f"{comp.label} · {key.upper()}") or _notice(
        f"{comp.label} 的 {key.upper()} 图因有效数据不足而无法生成。"
    )


def _comparison_charts(item: ReportComparison, cfg: AnalysisConfig) -> tuple[str, str, str, str]:
    comp, figures = item.comparison, item.figures
    s = comp.summary
    up, down = s["up_rows"], s["down_rows"]
    metric = "BH-FDR" if cfg.significance_metric == "bh_fdr" else "P-value"
    chart_pair = _grid([
        _figure(
            figures.get("volcano"), "差异蛋白火山图",
            f"<p>横轴为 log₂(FC)，纵轴为 −log₁₀({metric})。红色代表 {_esc(comp.case_group)} "
            f"显著上调（{up:,}），蓝色代表显著下调（{down:,}）。</p>",
        ),
        _figure(
            figures.get("all_heatmap"), "差异蛋白热图",
            f"<p>显著差异蛋白共 {up + down:,} 个，含 {up:,} 个上调和 {down:,} 个下调。"
            "每行一个蛋白，每列一个样本。按行对 log₂ 定量值计算 Z-score（色标 −2 至 2）。"
            "红色表示相对较高，蓝色表示相对较低，灰色表示缺失。</p>",
            width_percent=float(figures.get("volcano", {}).get("paired_heatmap_width", 100)),
        ) or _notice("没有符合差异阈值的蛋白组可生成热图。"),
    ], "paired-differential")

    significant, _ = enrichment_rows(comp.enrichment, cfg.enrichment_fdr)
    enrichment = {}
    for kind in ("go", "kegg"):
        cards = [_figure(figures.get(f"{direction}_{kind}"), f"{word}候选 · {kind.upper()} 富集")
                 for direction, word in (("up", "上调"), ("down", "下调"))]
        cards = [card for card in cards if card]
        counts = [sum(row[0] == word and (row[1] == "KEGG") == (kind == "kegg") for row in significant)
                  for word in ("上调", "下调")]
        processed = all(result.get("status") in {"complete", "empty"} for result in comp.enrichment.values())
        if cards:
            caption = (f"<p>按原始 P &lt; {cfg.enrichment_fdr:g} 筛选，上调方向有 {counts[0]} 条显著结果，"
                       f"下调方向有 {counts[1]} 条。完整条目见富集汇总表。</p>")
            enrichment[kind] = caption + _grid(cards, "enrich-grid single" if len(cards) == 1 else "enrich-grid")
        elif processed and not any(counts):
            enrichment[kind] = _notice(f"上调和下调方向均无 {kind.upper()} 条目达到原始 P < {cfg.enrichment_fdr:g}。"
                                       "筛选前条目可在汇总 Excel 中查看。")
        else:
            messages = list(dict.fromkeys(r["message"] for r in comp.enrichment.values() if r.get("message")))
            enrichment[kind] = _notice(" ".join(messages) or f"本比较未生成 {kind.upper()} 富集图。")

    networks = []
    for direction, word in (("up", "上调"), ("down", "下调")):
        data = comp.ppi.get(direction) or {}
        record = figures.get(f"ppi_{direction}")
        if not record or not record.get("png"):
            continue
        nodes = data.get("nodes") or []
        renderer = data.get("renderer", "")
        total_nodes, total_edges = int(data.get("node_count", len(nodes))), int(data.get("edge_count", 0))
        if "Cytoscape" in renderer:
            shown_nodes = int(data.get("rendered_node_count", total_nodes))
            shown_edges = int(data.get("rendered_edge_count", total_edges))
            caption = (
                f"{_esc(renderer)} 绘制网络（{shown_nodes:,} 个节点，{shown_edges:,} 条边）。"
                + (f"完整网络含 {total_nodes:,} 个节点和 {total_edges:,} 条边。" if shown_nodes < total_nodes else "")
            )
        else:
            caption = f"网络含 {total_nodes:,} 个节点和 {total_edges:,} 条边。"
        if data.get("submitted"):
            caption = f"提交 {int(data['submitted'])} 个候选基因（含组特异）。" + caption
        card = _figure(
            record, f"{word}蛋白互作网络",
            f"<p>基于 {_esc(data.get('database', 'STRING'))}，置信度阈值 ≥ {float(data.get('score_threshold', cfg.ppi_score_threshold / 1000)):.2f}。{caption}</p>",
        )
        hub = ""
        if nodes:
            hub_rows = "".join(
                f"<tr><td>{_esc(node['gene'])}</td><td>{node['degree']}</td>"
                f"<td>{_esc(node['direction'])}</td><td>{_esc(node['log2_fc'] if node['log2_fc'] != '' else '—')}</td></tr>"
                for node in nodes[:10]
            )
            hub = (
                f'<div class="panel"><h3>{word}核心 Hub 蛋白</h3><div class="table-scroll">'
                "<table><thead><tr><th>Gene</th><th>Degree</th><th>方向</th><th>log₂FC</th></tr></thead>"
                f"<tbody>{hub_rows}</tbody></table></div></div>"
            )
        networks.append(f'<div class="direction">{card}{hub}</div>')
    if networks:
        ppi_html = _grid(networks, "ppi-grid")
    else:
        messages = list(dict.fromkeys(comp.ppi[d]["message"] for d in ("up", "down") if comp.ppi.get(d, {}).get("message")))
        ppi_html = _notice(" ".join(messages) or "本比较未生成蛋白互作网络图。")

    return chart_pair, enrichment["go"], enrichment["kegg"], ppi_html


def _navigation_link(anchor, label):
    return f'<a href="#{anchor}">{_esc(label)}</a>'


def _navigation_menu(label, links):
    children = "".join(_navigation_link(anchor, title) for anchor, title in links)
    return (f'<details class="section-nav"><summary>{_esc(label)}</summary>'
            f'<div class="section-nav-links">{children}</div></details>')


def generate_v12_report(
    output_html: Path,
    ds: ReportDataset,
    table: FilteredProteinTable,
    cfg: AnalysisConfig,
    batch_figures: dict[str, dict[str, Any]],
    comparisons: list[ReportComparison],
    *,
    peptides_available: bool,
) -> Path:
    """Render one offline report for all selected comparisons in a run."""
    species = cfg.species_latin or ds.species.get("latin", "")
    title = "DIA 蛋白质组分析"
    batch_id = (ds.run_uuid[:8].upper() if ds.run_uuid else ds.project_name[:12]) or "SN20"
    groups = Counter(table.sample_groups)
    group_names = " · ".join(f"{_esc(group)}（{count}）" for group, count in groups.items())
    n_samples = len(table.sample_names)
    audit = ds.upstream_audit
    sig_desc = "BH-FDR" if cfg.significance_metric == "bh_fdr" else "原始 P"
    ttest_desc = "Welch 异方差 t 检验" if cfg.ttest_method == "welch" else "双侧等方差 t 检验"

    engine = audit.get("engine", "Spectronaut")
    source_label = engine + " " + str(audit.get("engine_version") or "").removeprefix(engine).strip()
    files = ReportFiles(output_html.parent)
    files.figures(batch_figures)
    for item in comparisons:
        files.figures(item.figures, item.pdf_suffix)
    b64_zip, meta = files.finish()

    stats_rows = []
    differential, go_results, kegg_results, networks = [], [], [], []
    for index, item in enumerate(comparisons, 1):
        comp = item.comparison
        anchor = f"comparison-{index}"
        s = comp.summary
        numbers = "".join(f'<td class="number">{s[k]:,}</td>' for k in (
            "kept_rows", "up_rows", "down_rows", "final_up_rows", "final_down_rows"
        ))
        stats_rows.append(f'<tr><th scope="row"><a href="#{anchor}">{_esc(comp.label)}</a></th>{numbers}</tr>')
        chart, go, kegg, ppi = _comparison_charts(item, cfg)
        label = f"<h3>{_esc(comp.label)}</h3>"
        differential.append(f'<div id="{anchor}" class="subsection">{label}{chart}</div>')
        compare_label = label if len(comparisons) > 1 else ""
        for block, body in ((go_results, go), (kegg_results, kegg), (networks, ppi)):
            block.append(f'<div class="subsection">{compare_label}{body}</div>')
    columns = ("比较", "进入常规比较", "常规上调", "常规下调", "最终上调", "最终下调")
    headers = "".join(f'<th scope="col">{name}</th>' for name in columns)
    overview = f"""<section id="overview">
<header class="hero"><div class="hero-text">
<p class="hero-species"><i>{_esc(species)}</i>　·　{_esc(source_label.strip())}</p>
<h1>{_esc(title)}</h1><p class="hero-groups">{group_names}</p>
<p class="hero-species">{n_samples} 份样本 · {len(comparisons)} 个比较</p>
</div></header>
<div class="panel batch-summary"><h2>比较概览</h2>
<div class="table-scroll"><table><thead><tr>{headers}</tr></thead><tbody>{''.join(stats_rows)}</tbody></table></div>
<p class="muted">每组至少 {cfg.min_nonzero_per_group} 个非零定量值。{ttest_desc}，{sig_desc} &lt; {cfg.p_threshold}，
上调 FC ≥ {cfg.up_fc}，下调 0 &lt; FC ≤ {cfg.down_fc}。最终计数含对应方向的组特异检出，组特异要求本组至少 {cfg.min_specific_replicates} 次检出且另一组无检出。</p>
</div></section>"""

    protein = _figure(
        batch_figures.get("id_protein"), "蛋白检出数量",
        f"<p>展示本次纳入分析的 {n_samples} 份样本。Total 为全部入选样本去重检出的蛋白数。</p>",
    )
    peptide = _figure(
        batch_figures.get("id_peptide"), "肽段检出数量",
        ("<p>按配套 DIA-NN 前体矩阵的正值去重统计未修饰序列。Total 为输入批次的并集。</p>"
         if engine == "DIA-NN" else "<p>单样本肽段数来自 Spectronaut 的鉴定记录。Total 为上游批次去重定量肽段数（有该值时显示）。</p>"),
    ) or _notice("输入未提供可用的肽段检出数量。")
    detection = _section(
        "database-search", "数据库检索",
        '<div id="detection" class="subsection search-detection"><h3>蛋白与肽段检出</h3>'
        + _grid([protein, peptide], "detection-grid") + "</div>",
    )
    qc_cards = [_qc_card(item, key) for item in comparisons for key in ("pcc", "pca")]
    repeatability = ('<div id="pcc" class="subsection"><h3>样品重复性检验</h3>'
                     + _grid(qc_cards, "qc-grid") + "</div>")
    boxplot = ('<div id="boxplots" class="subsection"><h3>强度值分布</h3>' + _figure(
        batch_figures.get("intensity"), "样本信号强度",
        f"<p>{n_samples} 份样本按组着色。箱体中线为各样本 log₁₀ 正值强度的中位数。</p>",
        css_class="signal-boxplot",
    ) + "</div>")
    quant = _section("quantification", "定量分析", f'<div class="quant-grid">{repeatability}{boxplot}</div>')
    screening = _section("screening", "差异蛋白筛选", "".join(differential), "comparison-section")
    enrichment = _section("enrichment", "差异蛋白功能富集分析",
                          '<div class="subsection" id="go"><h3>GO 富集</h3>' + "".join(go_results) + "</div>"
                          + '<div class="subsection" id="kegg"><h3>KEGG 富集</h3>' + "".join(kegg_results) + "</div>",
                          "comparison-section")
    ppi_html = _section("ppi", "蛋白互作网络（PPI）", "".join(networks))
    nav = "".join([
        _navigation_link("overview", "数据概览"), _navigation_link("database-search", "数据库检索"),
        _navigation_menu("定量分析", [("pcc", "样品重复性检验"), ("boxplots", "强度值分布")]),
        _navigation_link("screening", "差异蛋白筛选"),
        _navigation_menu("差异蛋白功能富集分析", [("go", "GO 富集"), ("kegg", "KEGG 富集")]),
        _navigation_link("ppi", "PPI 互作网络"), _navigation_link("downloads", "附件中心"),
    ])
    downloads = folder_guide(peptides_available) + f'<footer><span>Report PASS · {_esc(batch_id)}</span><a href="#overview">返回首页 ↑</a></footer></section>'
    data_json = json.dumps({"meta": meta}, ensure_ascii=False).replace("<", "\\u003c")
    output_html.write_text(f"""<!DOCTYPE html>
<html lang="zh-CN"><head>
<meta charset="utf-8"/>
<meta name="report-template" content="{REPORT_TEMPLATE}"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>{_esc(title)}</title><style>{V12_CSS}</style></head>
<body><div class="layout">
<aside class="sidebar"><a class="brand" href="#overview"><b>Report <span>PASS</span></b></a>
<nav aria-label="报告目录">{nav}</nav><div class="sidebar-foot"><b>{_esc(batch_id)}</b><span>{datetime.now():%Y.%m.%d}</span></div></aside>
<main>
{overview}{detection}{quant}{screening}{enrichment}{ppi_html}{downloads}
</main></div>
<dialog aria-labelledby="figure-title" id="figure-dialog">
<div class="dialog-bar"><h2 id="figure-title"></h2><div><button id="zoom">原始尺寸</button> <button data-close>关闭 ×</button></div></div>
<div class="viewer"><img alt="原图预览"/></div></dialog>
<script id="data" type="application/json">{data_json}</script>
<script>{V12_JS}</script>
<script id="payload" type="application/octet-stream">{b64_zip}</script></body></html>""", encoding="utf-8")
    return output_html
