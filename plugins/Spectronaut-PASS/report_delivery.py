"""Write the customer deliverables and embed only the PDFs used by the webpage."""
from __future__ import annotations

import base64
import csv
import io
import math
import re
import zipfile
from html import escape
from pathlib import Path

import pyarrow.parquet as pq
from PIL import Image


FOLDERS = (
    ("01_原始数据", "蛋白定量矩阵、可用的肽段定量矩阵，以及本次分析实际使用的样本分组表。"),
    ("02_样本质控", "蛋白与肽段检出数量、样本信号强度、PCC 及 PCA 图件（PDF）。"),
    ("03_差异分析", "各比较的火山图、热图（PDF）和差异分析明细 Excel。"),
    ("04_GO与KEGG富集", "富集图（PDF）及显著富集结果、筛选前条目的汇总 Excel。"),
    ("05_蛋白互作网络", "上下调的互作网络图（PDF），以及包含蛋白节点和互作边的明细 Excel。"),
)
RAW, QC, DE, ENRICHMENT, PPI = (name for name, _ in FOLDERS)
ICON = '<svg width="15" height="15" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" stroke-width="1.7" aria-hidden="true"><path d="M10 2v10m-4-4 4 4 4-4M3 12v5h14v-5"/></svg>'
FIGURES = {
    "id_protein": (QC, "01_蛋白检出数量"),
    "id_peptide": (QC, "02_肽段检出数量"),
    "pcc": (QC, "03_样本相关性 PCC"),
    "pca": (QC, "04_主成分分析 PCA"),
    "intensity": (QC, "05_样本信号强度"),
    "volcano": (DE, "06_差异蛋白火山图"),
    "all_heatmap": (DE, "07_差异蛋白热图"),
    "up_go": (ENRICHMENT, "08_上调 GO 富集"),
    "down_go": (ENRICHMENT, "09_下调 GO 富集"),
    "up_kegg": (ENRICHMENT, "12_上调 KEGG 富集"),
    "down_kegg": (ENRICHMENT, "13_下调 KEGG 富集"),
    "ppi_up": (PPI, "10_上调蛋白互作网络"),
    "ppi_down": (PPI, "11_下调蛋白互作网络"),
}


def safe_label(name):
    return re.sub(r'[\\/:*?"<>|\x00-\x1f]+', '_', str(name)).strip(' .')[:90] or 'project'


def folder_guide(peptides_available):
    note = "" if peptides_available else '<p>本次输入未提供可匹配的肽段定量数据。</p>'
    rows = "".join(f'<div><dt>{escape(name)}</dt><dd>{escape(description)}</dd></div>'
                   for name, description in FOLDERS)
    return (f'<section id="downloads"><h2>附件中心</h2><div class="panel folder-guide">'
            f'<p>交付文件夹包含以下内容。</p>{note}<dl>{rows}</dl></div>')


def _project_delimited(source, target, sample_map, selected, delimiter="\t"):
    with source.open(encoding="utf-8-sig", newline="") as stream, \
         target.open("w", encoding="utf-8", newline="") as out:
        reader = csv.reader(stream, delimiter=delimiter)
        header = next(reader)
        sample_cols = set(sample_map.values())
        metadata = [i for i, column in enumerate(header) if column not in sample_cols]
        columns = [header.index(sample_map[col]) for col in selected]
        writer = csv.writer(out, delimiter="\t", lineterminator="\n")
        positions = metadata + columns
        writer.writerow([header[i] for i in positions])
        writer.writerows([row[i] if i < len(row) else "" for i in positions] for row in reader if row)


def _spectronaut_tables(ds, kind):
    """Yield the original parquet, opening only the selected ZIP member if applicable."""
    path = Path(ds.source_path)
    marker = "proteinpgquantity" if kind == "protein" else "peptideprecursorquantity"
    if path.suffix.lower() == ".zip":
        from spectronaut_io import _stored_data_offset, _SharedSubFile
        with path.open("rb") as raw, zipfile.ZipFile(raw) as archive:
            members = [x for x in archive.infolist() if x.filename.lower().endswith(".parquet")]
            member = next((x for x in members if marker in Path(x.filename).name.lower()), None)
            if member is None and kind == "protein":
                member = next((x for x in members if "protein" in x.filename.lower()), None)
            if member and member.compress_type == zipfile.ZIP_STORED:
                with io.BufferedReader(_SharedSubFile(raw, _stored_data_offset(raw, member), member.file_size)) as stream:
                    yield pq.ParquetFile(stream)
            elif member:
                # SpooledTemporaryFile keeps large compressed reports out of RAM.
                from tempfile import SpooledTemporaryFile
                from shutil import copyfileobj
                with archive.open(member) as stream, SpooledTemporaryFile(max_size=16 * 1024**2) as seekable:
                    copyfileobj(stream, seekable)
                    seekable.seek(0)
                    yield pq.ParquetFile(seekable)
    elif kind == "protein" and path.suffix.lower() == ".parquet":
        yield pq.ParquetFile(path)
    else:
        candidates = sorted(path.rglob("*.parquet")) if path.is_dir() else sorted(path.parent.glob("*.parquet"))
        table = next((x for x in candidates if marker in x.name.lower()), None)
        if not table and path.is_dir() and kind == "protein" and candidates:
            table = next((x for x in candidates if "protein" in x.name.lower()), candidates[0])
        if table:
            yield pq.ParquetFile(table)


def _spectronaut_export(ds, table, path, kind):
    for parquet in _spectronaut_tables(ds, kind):
        header = parquet.schema_arrow.names
        if kind == "protein":
            sample_cols = ds.raw_sample_columns
            chosen = table.raw_columns
        else:
            sample_cols = [name for name in header if name.lower().endswith("_precursor_quantity")]
            def run_key(column):
                name = re.split(r"[/\\\\]", column)[-1]
                name = re.sub(r"_(pg|precursor)_quantity$", "", name, flags=re.I)
                return re.sub(r"\.(d|raw|mzml|wiff)$", "", name, flags=re.I).casefold()

            canonical = [run_key(name) for name in sample_cols]
            if len(set(canonical)) != len(canonical):
                return False
            lookup = dict(zip(canonical, sample_cols))
            chosen = [lookup.get(run_key(name)) for name in table.raw_columns]
            if len(set(chosen)) != len(chosen):
                return False
            if not chosen or any(name is None for name in chosen):
                return False
        columns = [c for c in header if c not in sample_cols] + chosen
        with path.open("w", encoding="utf-8", newline="") as out:
            writer = csv.writer(out, delimiter="\t", lineterminator="\n")
            writer.writerow(columns)
            for batch in parquet.iter_batches(batch_size=32768, columns=columns):
                arrays = batch.to_pydict()
                writer.writerows(zip(*(arrays[c] for c in columns)))
        return True
    return False


def _export_protein_fallback(ds, table, path):
    if ds.source_kind == "diann_parquet":
        header = ["Protein.Group", "Protein.Names", "Genes", "First.Protein.Description"]
    else:
        header = ["protein_group_id", "protein_accession", "gene_id", "protein_description"]
    secondary = ds.protein_names if ds.source_kind == "diann_parquet" else ds.accessions
    selected = [ds.raw_sample_columns.index(col) for col in table.raw_columns]
    with path.open("w", encoding="utf-8", newline="") as out:
        writer = csv.writer(out, delimiter="\t", lineterminator="\n")
        writer.writerow([*header, *table.raw_columns])
        for group, name, gene, description, row in zip(ds.protein_group_ids, secondary, ds.gene_ids,
                                                       ds.descriptions, ds.matrix):
            writer.writerow([group, name, gene, description,
                             *(row[i] if math.isfinite(row[i]) else "" for i in selected)])


def export_inputs(root, ds, table):
    folder = root / RAW
    input_labels = [re.split(r"[/\\]", col)[-1] for col in table.raw_columns]
    with (folder / "样本分组.csv").open("w", encoding="utf-8-sig", newline="") as out:
        writer = csv.writer(out)
        writer.writerow(["样本", "组别", "文件名"])
        for row in zip(table.sample_names, table.sample_groups, input_labels):
            writer.writerow("'" + v if v.lstrip().startswith(("=", "+", "-", "@")) else v for v in row)
    protein = folder / "report_proteins_matrix.tsv"
    peptide = folder / "report_peptides_matrix.tsv"
    if ds.source_kind.startswith("diann"):
        for filename, lookup in ds.diann_input_tables.items():
            precursor = filename.lower().endswith(".pr_matrix.tsv")
            _project_delimited(Path(filename), peptide if precursor else protein, lookup, table.raw_columns)
        if not peptide.exists() and ds.source_kind == "diann_parquet":
            from diann_io import export_parquet_precursors
            export_parquet_precursors(Path(ds.source_path), table.raw_columns, peptide)
    else:
        source = Path(ds.source_path)
        if source.suffix.lower() in (".tsv", ".txt", ".csv"):
            _project_delimited(source, protein, {c: c for c in ds.raw_sample_columns}, table.raw_columns,
                "\t" if source.suffix.lower() in (".tsv", ".txt") else ",")
        else:
            _spectronaut_export(ds, table, protein, "protein")
        _spectronaut_export(ds, table, peptide, "peptide")
    if not protein.exists():
        _export_protein_fallback(ds, table, protein)
    return peptide.is_file()


class ReportFiles:
    """One on-disk PDF and one matching offline shortcut for each plotted figure."""

    def __init__(self, root):
        self.root = root
        self.entries = []

    def figures(self, records, suffix=""):
        for key, rec in records.items():
            if key not in FIGURES or not rec or not rec.get("png"):
                continue
            folder, name = FIGURES[key]
            relative = f"{folder}/{name}{suffix}.pdf"
            target = self.root / relative
            pdf = rec.get("pdf")
            with target.open("xb") as out:
                if pdf and Path(pdf).is_file():
                    out.write(Path(pdf).read_bytes())
                else:
                    with Image.open(rec["png"]) as image:
                        image.convert("RGB").save(out, format="PDF", resolution=300)
            records[key] = dict(rec, pdf_index=len(self.entries), pdf_name=target.name)
            self.entries.append(relative)

    def finish(self):
        with io.BytesIO() as buffer:
            with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                for relative in self.entries:
                    archive.writestr(relative, (self.root / relative).read_bytes())
            raw = buffer.getvalue()
        meta = []
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            for item in archive.infolist():
                offset = item.header_offset
                start = offset + 30 + sum(int.from_bytes(raw[offset+i:offset+i+2], "little") for i in (26, 28))
                meta.append([item.filename, start, item.compress_size])
        return base64.b64encode(raw).decode("ascii"), meta
