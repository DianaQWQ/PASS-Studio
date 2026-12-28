"""DIA-NN protein matrices and long-format reports, without precursor summation."""
import csv
import math
import re
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq

from report_dataset import ReportDataset
from spectronaut_io import (
    _build_upstream_audit, _classify_row_flags, _first_token,
    _infer_species, clean_sample_names, suggest_sample_groups,
)

META = {"Protein.Group", "Protein.Ids", "Protein.Names", "Genes", "First.Protein.Description",
        "N.Sequences", "N.Proteotypic.Sequences", "Protein.Description", "Organism", "Proteotypic"}
PRECURSOR_META = META | {"Stripped.Sequence", "Modified.Sequence", "Precursor.Charge", "Precursor.Id"}


def is_pg_header(header):
    return "Protein.Group" in header and "Protein.Names" in header and (
        "N.Sequences" in header or "First.Protein.Description" in header
    ) and not any(x.lower().endswith("_pg_quantity") for x in header)


def _number(text):
    if text is None or str(text).strip().lower() in {"", "na", "nan", "n/a", "null"}:
        return math.nan
    value = float(text)
    if not math.isfinite(value) or value < 0:
        raise ValueError("定量值应为非负的线性强度。")
    return value


def _base(name):
    return re.sub(r"\.(d|raw|mzml|wiff)$", "", re.split(r"[/\\]", name)[-1], flags=re.I)


def _matrix(path):
    annotations, values = {}, []
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f, delimiter="\t")
        header = reader.fieldnames or []
        samples = [c for c in header if c not in META]
        if "Protein.Group" not in header or not samples or len(set(header)) != len(header) or "" in header:
            raise ValueError("DIA-NN 蛋白矩阵需要 Protein.Group 和不重复的样本列。")
        for row in reader:
            key = (row["Protein.Group"] or "").strip()
            if not key or key in annotations or None in row or any(row[c] is None for c in samples):
                raise ValueError(f"蛋白矩阵第 {reader.line_num} 行存在空编号、重复蛋白组或列数错误。")
            annotations[key] = (row.get("Protein.Names", ""), row.get("Genes", ""),
                                row.get("First.Protein.Description") or row.get("Protein.Description", ""))
            try:
                values.append([_number(row[c]) for c in samples])
            except ValueError as exc:
                raise ValueError(f"第 {reader.line_num} 行含非数值样本列，请检查蛋白矩阵表头。") from exc
    return samples, annotations, np.asarray(values, dtype=float), "PG matrix", "沿用 DIA-NN 蛋白矩阵的筛选结果"


def _long(path, progress):
    parquet = pq.ParquetFile(path)
    names = parquet.schema_arrow.names
    quantity = next((k for k in ("PG.MaxLFQ", "PG.Quantity") if k in names), None)
    if not quantity:
        raise ValueError("长表缺少 PG.MaxLFQ 或 PG.Quantity。请导入 report.pg_matrix.tsv。")
    filters = []
    for key in ("Q.Value", "PG.Q.Value"):
        if "Global." + key in names:
            filters.append("Global." + key)
        elif key in names:
            filters.append(key)
    columns = ["Run", "Protein.Group", quantity, *filters] + [
        c for c in ("Decoy", "Protein.Names", "Genes", "First.Protein.Description", "Channel") if c in names]
    runs, annotations, entries, channels = {}, {}, {}, set()
    seen = 0
    for batch in parquet.iter_batches(batch_size=65536, columns=columns):
        data = batch.to_pydict()
        seen += batch.num_rows
        progress("loading", f"DIA-NN · 已读取 {seen:,} 条记录，按蛋白组和样本去重…")
        for i in range(batch.num_rows):
            run = str(data["Run"][i] or "").strip()
            key = str(data["Protein.Group"][i] or "").strip()
            if not run or not key:
                continue
            if "Channel" in data:
                channels.add(str(data["Channel"][i] or ""))
                if len(channels) > 1:
                    raise ValueError("检测到多通道定量，请导入已按通道拆分的蛋白组矩阵。")
            runs.setdefault(run, len(runs))
            if "Decoy" in data and data["Decoy"][i] in (True, 1, "1", "True"):
                continue
            if any(data[c][i] is None or not 0 <= float(data[c][i]) <= .01 + 1e-9 for c in filters):
                continue
            value = _number(data[quantity][i])
            if not value > 0:
                continue
            pair = key, run
            if pair in entries and not math.isclose(value, entries[pair], rel_tol=1e-6):
                raise ValueError(f"{key} 在 {run} 中存在不同的 {quantity} 值，请使用蛋白矩阵。")
            entries[pair] = value
            if key not in annotations:
                annotations[key] = tuple((data[c][i] or "") if c in data else ""
                                         for c in ("Protein.Names", "Genes", "First.Protein.Description"))
    idx = {key: i for i, key in enumerate(annotations)}
    mat = np.full((len(idx), len(runs)), np.nan)
    for (key, run), v in entries.items():
        mat[idx[key], runs[run]] = v
    rule = "、".join(filters) + " ≤ 0.01" if filters else "未提供 q 值，未额外过滤"
    return list(runs), annotations, mat, quantity, rule


def export_parquet_precursors(source, runs, target):
    """Pivot real precursor quantities when no companion precursor matrix was supplied."""
    parquet = pq.ParquetFile(source)
    names = parquet.schema_arrow.names
    quantity = next((c for c in ("Precursor.Quantity", "Precursor.Normalised", "Precursor.Normalized")
                     if c in names), None)
    if not quantity or not {"Run", "Precursor.Id"}.issubset(names):
        return
    annotation = [c for c in ("Protein.Group", "Protein.Ids", "Protein.Names", "Genes",
                              "First.Protein.Description", "Proteotypic", "Stripped.Sequence",
                              "Modified.Sequence", "Precursor.Charge", "Precursor.Id") if c in names]
    filters = [next((c for c in (f"Global.{key}", key) if c in names), "")
               for key in ("Q.Value", "PG.Q.Value")]
    filters = [c for c in filters if c]
    columns = ["Run", *annotation, *filters, quantity] + (["Decoy"] if "Decoy" in names else [])
    run_idx = {name: idx for idx, name in enumerate(runs)}
    precursors = {}
    for batch in parquet.iter_batches(batch_size=65536, columns=columns):
        data = batch.to_pydict()
        for i, run in enumerate(data["Run"]):
            column = run_idx.get(str(run or "").strip())
            ident = data["Precursor.Id"][i]
            if column is None or not ident:
                continue
            if "Decoy" in data and data["Decoy"][i] in (True, 1, "1", "True"):
                continue
            if any(data[c][i] is None or not 0 <= float(data[c][i]) <= .01 + 1e-9 for c in filters):
                continue
            value = _number(data[quantity][i])
            if not value > 0:
                continue
            metadata = tuple(data[field][i] for field in annotation)
            values = precursors.setdefault(metadata, [None] * len(runs))
            if values[column] is not None and not math.isclose(values[column], value, rel_tol=1e-6):
                raise ValueError("DIA-NN 长表存在重复前体定量值，请提供上游前体矩阵。")
            values[column] = value
    if precursors:
        with target.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
            writer.writerow([*annotation, *runs])
            writer.writerows([*metadata, *values] for metadata, values in precursors.items())


def _peptides(path, samples):
    by_run = [set() for _ in samples]
    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = csv.reader(f, delimiter="\t")
        header = next(rows, [])
        if "Stripped.Sequence" not in header:
            raise ValueError("前体矩阵缺少 Stripped.Sequence")
        seq_col = header.index("Stripped.Sequence")
        cols = [header.index(s) for s in samples]
        for row in rows:
            if not row or not row[seq_col]:
                continue
            for j, col in enumerate(cols):
                if _number(row[col]) > 0:
                    by_run[j].add(row[seq_col])
    return by_run


def load_diann(path, progress=lambda *_: None):
    progress("loading", f"正在读取 DIA-NN · {path.name}")
    long = path.suffix.lower() == ".parquet"
    samples, info, mat, quant, rule = _long(path, progress) if long else _matrix(path)
    if not info or not samples or not np.any(mat > 0):
        raise ValueError("DIA-NN 文件没有可用的蛋白定量值，请核对定量列和筛选条件。")
    names = clean_sample_names([_base(c) for c in samples])
    if len(set(names)) != len(names):
        raise ValueError("样本名去除路径后重复，请先为样本设置唯一名称。")
    ids = list(info)
    proteins, genes, descriptions = map(list, zip(*info.values()))
    flags = [_classify_row_flags(key, *info[key]) for key in ids]
    contam = [flag[0] or bool(re.search(r"(^|[;,])\s*crap[-_]", key, re.I)) for key, flag in zip(ids, flags)]
    parent = path.parent
    project = parent.parent.parent if parent.name == "search" and parent.parent.name == "global" else parent
    ds = ReportDataset(
        source_path=str(path), source_kind="diann_parquet" if long else "diann_matrix",
        project_name=project.name or path.stem, run_uuid="", workflow_name="DIA-NN",
        species=_infer_species(proteins), protein_group_ids=ids, accessions=ids,
        primary_accessions=[_first_token(x) for x in ids], protein_names=proteins,
        gene_ids=genes, primary_genes=[_first_token(x) for x in genes], descriptions=descriptions,
        is_contaminant=contam, is_irt=[f[1] for f in flags], is_decoy=[f[2] for f in flags],
        raw_sample_columns=samples, sample_names=names, suggested_groups=suggest_sample_groups(names, samples),
        matrix=mat,
    )
    if not long:
        ds.diann_input_tables[str(path)] = {column: column for column in samples}
    audit = _build_upstream_audit(ds)
    prefix = path.name[:-len(".pg_matrix.tsv")] if path.name.lower().endswith(".pg_matrix.tsv") else path.stem
    log = parent / (prefix + ".log.txt")
    version = ""
    if log.is_file():
        with log.open(encoding="utf-8-sig", errors="replace") as f:
            match = re.search(r"DIA-NN\s+([\d.]+)", f.read(4096))
            version = match.group(1) if match else ""
    warnings = [f"识别到 {sum(contam)} 个含污染物标记的蛋白组（含混合组）。请核对样本分组与物种。"]
    audit.update(engine="DIA-NN", engine_version=version, spectronaut_version="", workflow_name="DIA-NN",
                 normalization="沿用输入定量值", imputation="上游未核实，下游不填补", lfq_method=quant,
                 done_steps=[f"定量来源为 {path.name} · {quant}", rule], pending_steps=warnings,
                 input_file=path.name, filter_rule=rule)
    pr = parent / (prefix + ".pr_matrix.tsv")
    if pr.is_file() and len(set(_base(s) for s in samples)) == len(samples):
        progress("loading", "正在统计前体矩阵的非修饰肽段序列…")
        try:
            with pr.open(encoding="utf-8-sig") as f:
                header = f.readline().rstrip("\r\n").split("\t")
            lookup = {_base(x): x for x in header}
            matched = [x if x in header else lookup[_base(x)] for x in samples]
            sets = _peptides(pr, matched)
            if len(set(header)) == len(header) and set(header) - PRECURSOR_META == set(matched):
                ds.diann_input_tables[str(pr)] = dict(zip(samples, matched))
            ds.run_identifications = [{"Run": _base(x), "Peptides": str(len(v))} for x, v in zip(samples, sets)]
            audit["peptides_quantified"] = len(set().union(*sets))
            audit["done_steps"].append("肽段按匹配前体矩阵中正值的 Stripped.Sequence 去重。")
        except (KeyError, ValueError, IndexError, OSError, csv.Error):
            warnings.append("配套前体矩阵列不匹配或内容异常，跳过肽段统计。")
    stats = parent / (prefix + ".stats.tsv")
    if stats.is_file():
        try:
            with stats.open(encoding="utf-8-sig", newline="") as f:
                records = list(csv.DictReader(f, delimiter="\t"))
            counts = {row["Run"]: row["Peptides"] for row in ds.run_identifications}
            by_run = {_base(r["File.Name"]): r for r in records}
            if len(by_run) == len(records) and all(_base(name) in by_run for name in samples):
                ds.run_identifications = [
                    dict(by_run[_base(name)], **{"File.Name": Path(name).name, "Run": _base(name),
                                                  "Peptides": counts.get(_base(name), "")})
                    for name in samples
                ]
        except (KeyError, ValueError, OSError, csv.Error, TypeError):
            warnings.append("单针统计表无法匹配，继续使用定量矩阵。")
    ds.upstream_audit = audit
    return ds
