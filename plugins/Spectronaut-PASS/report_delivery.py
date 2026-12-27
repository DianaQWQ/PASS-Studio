"""Offline report files shared by analysis front ends. Only explicit outputs are packed."""
from __future__ import annotations

import base64
import csv
import hashlib
import io
import re
import zipfile
from html import escape
from pathlib import Path

from PIL import Image

CATEGORIES = (
    ("分析记录与校验", "样本分组、分析参数与 SHA-256 校验清单"),
    ("定量输入", "纳入分析的样本与过滤前的蛋白定量矩阵"),
    ("样本质控", "检出数量、PCC、PCA 与信号分布"),
    ("差异分析", "蛋白定量、组间比较、火山图和热图"),
    ("GO 与 KEGG 富集", "候选名单、背景、富集结果与图件"),
    ("蛋白互作网络", "互作名单、节点、边与绘图结果"),
)
ICON = '<svg width="15" height="15" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" stroke-width="1.7" aria-hidden="true"><path d="M10 2v10m-4-4 4 4 4-4M3 12v5h14v-5"/></svg>'


def file_size(n):
    return f"{n/1048576:.1f} MB" if n >= 1048576 else f"{max(1, round(n/1024))} KB"


def safe_label(name):
    return re.sub(r'[\\/:*?"<>|\x00-\x1f]+', '_', str(name)).strip(' .')[:90] or 'comparison'


def csv_bytes(rows):
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    for row in rows:
        writer.writerow(["'" + v if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@")) else v for v in row])
    return buf.getvalue().encode("utf-8-sig")


class ReportFiles:
    def __init__(self):
        self.stream = io.BytesIO()
        self.archive = zipfile.ZipFile(self.stream, 'w', compression=zipfile.ZIP_DEFLATED)
        self.entries = []
        self.hashes = []
        self.paths = {}

    def add(self, category, name, data):
        label = Path(name).name
        path = f"{category:02d}_{CATEGORIES[category][0]}/{label}"
        if path in self.archive.NameToInfo:
            raise ValueError(f"附件重名 {path}")
        if Path(label).suffix.lower() not in {'.csv', '.tsv', '.txt', '.pdf', '.xlsx', '.cys', '.json'}:
            raise ValueError(f"不支持的附件格式 {label}")
        index = len(self.entries)
        self.entries.append((category, label, len(data)))
        self.hashes.append((path, len(data), hashlib.sha256(data).hexdigest()))
        self.archive.writestr(path, data)
        return index

    def output(self, category, path, prefix):
        path = Path(path)
        if path not in self.paths:
            self.paths[path] = self.add(category, prefix + path.name, path.read_bytes())
        return self.paths[path]

    def figures(self, records, prefix=""):
        for key, rec in records.items():
            if not rec:
                continue
            if key.startswith("ppi_"):
                cat = 5
            elif key.endswith(("_go", "_kegg")):
                cat = 4
            elif key in ("volcano", "all_heatmap"):
                cat = 3
            else:
                cat = 2
            if rec.get("png"):
                path = rec.get("pdf")
                if path and Path(path).is_file():
                    idx = self.output(cat, path, prefix)
                else:
                    # Some Cytoscape installations do not export PDF.
                    png = Path(rec["png"])
                    buf = io.BytesIO()
                    with Image.open(png) as image:
                        image.convert("RGB").save(buf, format="PDF", resolution=300)
                    idx = self.add(cat, prefix + png.stem + ".pdf", buf.getvalue())
                records[key] = dict(rec, pdf_index=idx)
            for field in ("csv", "all_csv", "nodes_csv", "edges_csv", "cys"):
                if rec.get(field) and Path(rec[field]).is_file():
                    self.output(cat, rec[field], prefix)

    def finish(self):
        self.add(0, "文件校验清单.csv", csv_bytes([("附件路径", "字节数", "SHA-256"), *self.hashes]))
        self.archive.close()
        raw = self.stream.getvalue()
        meta = []
        for item in self.archive.infolist():
            pos = item.header_offset
            start = pos + 30 + sum(int.from_bytes(raw[pos+i:pos+i+2], "little") for i in (26, 28))
            meta.append([item.filename, start, item.compress_size])
        return base64.b64encode(raw).decode("ascii"), meta, self.center(len(raw))

    def center(self, size):
        groups = []
        for category in (2, 3, 4, 5, 1, 0):
            title, desc = CATEGORIES[category]
            rows = []
            for idx, (cat, name, length) in enumerate(self.entries):
                if category != cat:
                    continue
                ext = Path(name).suffix[1:].upper()
                rows.append(
                    f'<button type="button" class="asset" data-file="{idx}"><span class="ext {ext}">{ext}</span>'
                    f'<span>{escape(name)}</span><small>{file_size(length)}</small>{ICON}</button>'
                )
            if rows:
                groups.append(
                    f'<details class="bucket" data-cat="{title}"><summary><span><b>{title}</b><small>{desc}</small>'
                    f'</span><em>{len(rows)} 项</em></summary>{"".join(rows)}</details>'
                )
        return f"""<section id="downloads"><h2>附件中心</h2><div class="panel store">
<div class="tracehead"><div><strong>{len(groups)} 个分类 · {len(self.entries)} 个文件</strong>
<p>附件均可离线下载。图件仅提供 PDF 格式。不含 .d 原始数据。</p></div>
<button class="primary" type="button" id="all">{ICON}下载全部 ZIP · {file_size(size)}</button></div>
<input type="search" id="findfile" placeholder="搜索文件名、分类或格式，例如 PCC、互作、PDF" aria-label="搜索附件">
<p id="hits" aria-live="polite"></p>{''.join(groups)}</div>"""
