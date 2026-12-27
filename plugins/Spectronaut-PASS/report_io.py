"""Report PASS input selection. Each reader returns the same protein-table contract."""
from pathlib import Path

import pyarrow.parquet as pq

from diann_io import load_diann, is_pg_header
from spectronaut_io import load_spectronaut_source


def load_report_source(path, progress=lambda *_: None):
    p = Path(path).expanduser().resolve()
    if not p.exists():
        raise FileNotFoundError(p)
    if p.is_dir():
        if p.suffix.lower() == ".d":
            raise ValueError("这是质谱原始目录。请选择搜库后的 global、search 或 Spectronaut 导出目录。")
        for folder in [p, p / "search", p / "global" / "search"]:
            if not folder.is_dir():
                continue
            tables = sorted(folder.glob("*.pg_matrix.tsv"))
            if (folder / "report.pg_matrix.tsv").is_file():
                return load_diann(folder / "report.pg_matrix.tsv", progress)
            if len(tables) > 1:
                raise ValueError("发现多张蛋白矩阵，请直接选择要分析的 .pg_matrix.tsv。")
            if tables:
                return load_diann(tables[0], progress)
            if (folder / "report.parquet").is_file():
                names = pq.ParquetFile(folder / "report.parquet").schema_arrow.names
                if {"Run", "Protein.Group"}.issubset(names):
                    return load_diann(folder / "report.parquet", progress)
    elif p.suffix.lower() == ".parquet":
        names = pq.ParquetFile(p).schema_arrow.names
        if {"Run", "Protein.Group"}.issubset(names):
            return load_diann(p, progress)
    elif p.suffix.lower() in (".tsv", ".txt"):
        with p.open(encoding="utf-8-sig", errors="replace") as f:
            header = f.readline().rstrip("\r\n").split("\t")
        if "Protein.Group" in header and ("Precursor.Id" in header or "Stripped.Sequence" in header):
            raise ValueError("请选择 DIA-NN 的蛋白矩阵 report.pg_matrix.tsv 或 report.parquet，不能用前体矩阵代替。")
        if is_pg_header(header) or p.name.lower().endswith(".pg_matrix.tsv"):
            return load_diann(p, progress)
    ds = load_spectronaut_source(p, progress=progress)
    ds.upstream_audit["engine"] = "Spectronaut"
    ds.upstream_audit["engine_version"] = ds.upstream_audit.get("spectronaut_version", "")
    return ds
