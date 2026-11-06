"""Calculate RSD boxplot data from a verified preprocessing run in Python.

This follows the former ``gm_rsd`` calculation: use the six raw abundance
columns, require a complete positive triplicate within each group, and divide
the sample standard deviation by the triplicate mean.  Each group is filtered
independently, so a feature can contribute to one group but not the other.
"""

from __future__ import annotations

import csv
import hashlib
import math
import re
from pathlib import Path

import numpy as np
from app.xlsx_reader import load_workbook

from app.proteomics import PipelineError, RunResult, read_settings


_SAMPLES = ("SCRaV_1", "SCRaV_2", "SCRaV_3", "Con_1", "Con_2", "Con_3")
_MISSING = frozenset(("", "NA", "N/A"))


def _md5(path: Path) -> str:
    digest = hashlib.md5()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _check_hash(path: Path, expected: str, description: str) -> str:
    if not path.is_file():
        raise PipelineError(f"RSD 来源缺少{description}：{path}")
    if not re.fullmatch(r"[0-9a-fA-F]{32}", expected or ""):
        raise PipelineError(f"RSD 来源缺少有效的{description}校验值。")
    actual = _md5(path)
    if actual.lower() != expected.lower():
        raise PipelineError(f"RSD 来源{description}已发生变化：{path}")
    return actual


def _protein_design(
    source: RunResult,
) -> tuple[list[str], list[str], str, str, dict[str, str]]:
    root = source.run_dir
    manifest = source.metrics
    analysis_path = root / "analysis.csv"
    design_path = root / "sample-design.csv"
    hashes = {
        "source_analysis_md5": _check_hash(
            analysis_path, manifest.get("analysis_copy_md5", ""), "分析配置"
        ),
        "source_design_md5": _check_hash(
            design_path, manifest.get("design_md5", ""), "样本设计"
        ),
    }
    analysis = read_settings(analysis_path)
    case = analysis.get("case_group", "")
    control = analysis.get("control_group", "")
    if not case or not control or case == control:
        raise PipelineError("RSD 样本设计需要两个不同且非空的实验组。")
    with design_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames != ["column", "group"]:
            raise PipelineError("RSD 样本设计需要 column,group 两列。")
        design = list(reader)
    columns = [row["column"] for row in design]
    groups = [row["group"] for row in design]
    if (
        len(columns) != 6
        or len(set(columns)) != 6
        or any(not column for column in columns)
        or groups.count(case) != 3
        or groups.count(control) != 3
        or any(group not in (case, control) for group in groups)
    ):
        raise PipelineError("RSD 需要恰好六个不同样本，每组各三个。")
    return columns, groups, case, control, hashes


def _parse_abundance(value: object, column: str, excel_row: int) -> float:
    if value is None:
        return math.nan
    if isinstance(value, str):
        item = value.strip()
        if item in _MISSING:
            return math.nan
        try:
            number = float(item)
        except ValueError as exc:
            raise PipelineError(
                f"RSD 来源 {column} 第 {excel_row} 行不是数值。"
            ) from exc
    elif type(value) in (int, float):
        number = float(value)
    else:
        raise PipelineError(f"RSD 来源 {column} 第 {excel_row} 行不是数值。")
    if not math.isfinite(number) or number < 0:
        raise PipelineError(f"RSD 来源 {column} 第 {excel_row} 行需要有限非负数值。")
    return number


from app.david_timing import timed_step

@timed_step('读取RSD丰度矩阵')
def _read_matrix(
    workbook: Path,
    sheet_name: str,
    intensity: list[str],
    required: list[str],
    identifier: str,
) -> tuple[np.ndarray, list[str], list[str]]:
    try:
        book = load_workbook(workbook, read_only=True, data_only=True)
    except Exception as exc:
        raise PipelineError(f"无法读取 RSD 来源工作簿：{workbook}: {exc}") from exc
    try:
        if sheet_name not in book:
            raise PipelineError(f"RSD 来源缺少工作表：{sheet_name}")
        rows = book[sheet_name].iter_rows(values_only=True)
        try:
            header = next(rows)
        except StopIteration as exc:
            raise PipelineError("RSD 来源工作表没有表头。") from exc
        names = [str(value) if value is not None else "" for value in header]
        if len(set(names)) != len(names):
            raise PipelineError("RSD 来源工作表存在重复列名。")
        missing = [name for name in required if name not in names]
        if missing:
            raise PipelineError("RSD 来源工作表缺少列：" + "、".join(missing))
        id_index = names.index(identifier)
        gene_index = names.index("Gene name")
        indices = [names.index(column) for column in intensity]
        matrix: list[list[float]] = []
        feature_ids: list[str] = []
        genes: list[str] = []
        for excel_row, row in enumerate(rows, start=2):
            # Dimensionless XLSX rows can omit trailing empty cells. Preserve
            # them as missing observations instead of indexing past the row.
            if len(row) < len(names):
                row = tuple(row) + (None,) * (len(names) - len(row))
            if not any(value is not None for value in row):
                continue
            feature_id = row[id_index]
            if feature_id is None or not str(feature_id).strip():
                raise PipelineError(f"RSD 来源第 {excel_row} 行缺少特征编号。")
            feature_id = str(feature_id).strip()
            gene = row[gene_index]
            feature_ids.append(feature_id)
            genes.append(str(gene).strip() if gene is not None and str(gene).strip()
                         else feature_id)
            matrix.append([
                _parse_abundance(row[index], column, excel_row)
                for column, index in zip(intensity, indices)
            ])
        if not matrix:
            raise PipelineError("RSD 来源工作表没有数据行。")
        return np.asarray(matrix, dtype=np.float64), feature_ids, genes
    finally:
        book.close()


@timed_step('RSD计算及数据导出')
def compute_rsd_data(
    source: RunResult,
    dataset: str,
    output_dir: Path,
) -> tuple[Path, dict[str, str]]:
    """Exclusively write ``plot_data.csv`` and return calculation provenance.

    The caller supplies a completed protein or acetyl preprocessing result and
    a newly created run directory. Source files are hash checked before and
    after calculation; no source file is written.
    """
    if dataset not in ("protein", "acetyl"):
        raise PipelineError(f"不支持的 RSD 数据类型：{dataset}")
    run_dir = Path(output_dir)
    if not run_dir.is_dir():
        raise PipelineError(f"RSD 输出目录不存在：{run_dir}")
    from app.matrix_input import CustomMatrix
    custom = isinstance(source, CustomMatrix)
    if custom:
        source.verify()
        source_dir = source.run_dir; workbook = source.file; sheet = source.sheet
        manifest_path = source.file; manifest_hash = source.md5
        samples = source.samples; groups = source.groups; case = source.case; control = source.control
        source_hash = workbook_hash = source.md5
        matrix = source.matrix.copy(); feature_ids = source.ids; genes = source.genes
        intensity = source.columns; normalized = []; extra_hashes = {}
    else:
        source_dir = Path(source.run_dir)
        if run_dir.resolve().is_relative_to(source_dir.resolve()):
            raise PipelineError("RSD 输出目录不能位于预处理结果目录内。")
        if (
            source.metrics.get("status") != "complete"
            or source.metrics.get("stage") != ("preprocess" if dataset == "protein" else "acetyl")
            or source.metrics.get("module") != ("preprocess" if dataset == "protein" else "acetylation")
        ):
            raise PipelineError("请选择已完成的相应数据预处理结果。")
        manifest_path = source_dir / "run_info.tsv"
        if not manifest_path.is_file():
            raise PipelineError("RSD 来源缺少 run_info.tsv。")
        manifest_hash = _md5(manifest_path)

        if dataset == "protein":
            intensity, groups, case, control, extra_hashes = _protein_design(source)
            samples = [re.sub(r"^LFQ intensity\s+", "", column, flags=re.IGNORECASE)
                       for column in intensity]
            from app.analysis_data import table_for
            workbook, sheet = table_for(source, dataset, "qc")
            expected_hash = source.metrics.get("pro_centered_md5", "")
            identifier = "Protein accession"
            normalized = ["Normalized " + sample for sample in samples]
            required = ([identifier, "Gene name"] + intensity + normalized +
                        [f"FC ({case}/{control})", "P-value"])
        else:
            samples = list(_SAMPLES)
            intensity = [sample + "_sum" for sample in samples]
            groups = ["SCRaV"] * 3 + ["Con"] * 3
            case, control = "SCRaV", "Con"
            from app.analysis_data import table_for
            workbook, sheet = table_for(source, dataset, "qc")
            expected_hash = source.metrics.get("workbook_md5", "")
            identifier = "ACE protein accession"
            normalized = ["Corrected_" + sample for sample in samples]
            required = ([identifier, "Gene name"] + intensity + normalized +
                        ["FC (Corrected)", "P-value (Corrected)"])
            extra_hashes = {}

        workbook_hash = _check_hash(workbook, expected_hash, "工作簿")
        matrix, feature_ids, genes = _read_matrix(
            workbook, sheet, intensity, required, identifier
        )
    rows: list[tuple[str, str, str, float]] = []
    for group in (case, control):
        indices = [index for index, membership in enumerate(groups)
                   if membership == group]
        three = matrix[:, indices]
        valid = np.all(np.isfinite(three) & (three > 0), axis=1)
        selected = three[valid]
        if not len(selected):
            continue
        with np.errstate(over="ignore", invalid="ignore", divide="ignore"):
            rsd = np.std(selected, axis=1, ddof=1) / np.mean(selected, axis=1) * 100
        rows.extend((feature_ids[index], genes[index], group, float(value))
                    for index, value in zip(np.flatnonzero(valid), rsd)
                    if np.isfinite(value))
    if not rows or not all(any(row[2] == group for row in rows)
                           for group in (case, control)):
        raise PipelineError("RSD 两组都需要至少一个完整的正值三重复特征。")

    # Detect changes to every verified input before writing the new result.
    if _md5(manifest_path) != manifest_hash or _md5(workbook) != workbook_hash:
        raise PipelineError("RSD 来源在计算过程中发生变化。")
    if dataset == "protein" and not custom:
        if (_md5(source_dir / "analysis.csv") != extra_hashes["source_analysis_md5"]
                or _md5(source_dir / "sample-design.csv") != extra_hashes["source_design_md5"]):
            raise PipelineError("RSD 来源样本设计或分析配置在计算过程中发生变化。")
    from app.sample_display import display_mapping
    _, group_names, display_metadata = ({}, {}, {}) if custom else display_mapping(source)
    rows = [(feature, gene, group_names.get(group, group), value) for feature, gene, group, value in rows]
    case, control = group_names.get(case, case), group_names.get(control, control)
    destination = run_dir / "plot_data.csv"
    with destination.open("x", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(("feature_id", "gene", "group", "RSD_percent"))
        writer.writerows((feature_id, gene, group, repr(value))
                         for feature_id, gene, group, value in rows)
    metadata = {
        **display_metadata,
        "case_group": case,
        "control_group": control,
        "source_workbook": str(workbook),
        "source_sheet": sheet,
        "source_rows": str(len(matrix)),
        "source_sample_columns": "|".join(intensity),
        "plot_sample_columns": "|".join(intensity),
        "required_derived_columns": "|".join(normalized),
        "source_manifest_md5": "" if custom else manifest_hash,
        "source_workbook_md5": workbook_hash,
        **extra_hashes,
        "plotted_rows": str(len(rows)),
        "features_used": str(len({row[0] for row in rows})),
        "features_dropped_after_selection": str(len(matrix) * 2 - len(rows)),
        "case_rows": str(sum(row[2] == case for row in rows)),
        "control_rows": str(sum(row[2] == control for row in rows)),
    }
    return destination, metadata
