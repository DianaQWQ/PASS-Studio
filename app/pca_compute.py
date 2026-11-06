"""Calculate PCA scores from a verified preprocessing run using Python only.

The numerical steps follow the former ``gm_pca`` implementation.  Each feature
needs two detected replicates in either group; nonpositive values are absent,
the remaining values are log2 transformed, absent cells receive their feature
mean, and sample PCA uses feature-wise centering and sample-SD scaling.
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


def _check_hash(path: Path, expected: str, name: str) -> str:
    if not path.is_file():
        raise PipelineError(f"PCA 来源缺少{name}：{path}")
    if not re.fullmatch(r"[0-9a-fA-F]{32}", expected or ""):
        raise PipelineError(f"PCA 来源缺少有效的{name}校验值。")
    actual = _md5(path)
    if actual.lower() != expected.lower():
        raise PipelineError(f"PCA 来源{name}已发生变化：{path}")
    return actual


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
                f"PCA 来源 {column} 第 {excel_row} 行不是数值。"
            ) from exc
    elif type(value) in (int, float):
        number = float(value)
    else:
        raise PipelineError(f"PCA 来源 {column} 第 {excel_row} 行不是数值。")
    if not math.isfinite(number) or number < 0:
        raise PipelineError(f"PCA 来源 {column} 第 {excel_row} 行需要有限非负数值。")
    return number


def _protein_columns(
    source: RunResult,
) -> tuple[list[str], list[str], list[str], str, str]:
    root = source.run_dir
    manifest = source.metrics
    analysis_path = root / "analysis.csv"
    design_path = root / "sample-design.csv"
    _check_hash(analysis_path, manifest.get("analysis_copy_md5", ""), "分析配置")
    _check_hash(design_path, manifest.get("design_md5", ""), "样本设计")
    analysis = read_settings(analysis_path)
    case = analysis.get("case_group", "")
    control = analysis.get("control_group", "")
    if not case or not control or case == control:
        raise PipelineError("PCA 样本设计需要两个不同且非空的实验组。")
    with design_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames != ["column", "group"]:
            raise PipelineError("PCA 样本设计需要 column,group 两列。")
        design = list(reader)
    columns = [row["column"] for row in design]
    groups = [row["group"] for row in design]
    if (len(columns) != 6 or len(set(columns)) != 6 or
            any(not column for column in columns) or
            groups.count(case) != 3 or groups.count(control) != 3 or
            any(group not in (case, control) for group in groups)):
        raise PipelineError("PCA 需要恰好六个不同样本，每组各三个。")
    samples = [re.sub(r"^LFQ intensity\s+", "", name,
                      flags=re.IGNORECASE) for name in columns]
    return columns, samples, groups, case, control


from app.david_timing import timed_step

@timed_step('读取PCA丰度矩阵')
def _load_abundances(
    workbook: Path,
    sheet_name: str,
    columns: list[str],
    required: list[str],
    identifier: str,
) -> tuple[np.ndarray, int]:
    try:
        book = load_workbook(workbook, read_only=True, data_only=True)
    except Exception as exc:
        raise PipelineError(f"无法读取 PCA 来源工作簿：{workbook}: {exc}") from exc
    try:
        if sheet_name not in book:
            raise PipelineError(f"PCA 来源缺少工作表：{sheet_name}")
        rows = book[sheet_name].iter_rows(values_only=True)
        try:
            header = next(rows)
        except StopIteration as exc:
            raise PipelineError("PCA 来源工作表没有表头。") from exc
        names = [str(value) if value is not None else "" for value in header]
        if len(set(names)) != len(names):
            raise PipelineError("PCA 来源工作表存在重复列名。")
        missing = [name for name in required if name not in names]
        if missing:
            raise PipelineError("PCA 来源工作表缺少列：" + "、".join(missing))
        indices = [names.index(name) for name in columns]
        id_index = names.index(identifier)
        abundance: list[list[float]] = []
        for excel_row, row in enumerate(rows, start=2):
            # Dimensionless XLSX rows can omit trailing empty cells. Preserve
            # them as missing observations instead of indexing past the row.
            if len(row) < len(names):
                row = tuple(row) + (None,) * (len(names) - len(row))
            if not any(value is not None for value in row):
                continue
            feature_id = row[id_index]
            if feature_id is None or not str(feature_id).strip():
                raise PipelineError(f"PCA 来源第 {excel_row} 行缺少特征编号。")
            abundance.append([
                _parse_abundance(row[index], column, excel_row)
                for column, index in zip(columns, indices)
            ])
        if not abundance:
            raise PipelineError("PCA 来源工作表没有数据行。")
        return np.asarray(abundance, dtype=np.float64), len(abundance)
    finally:
        book.close()


@timed_step('PCA计算及数据导出')
def compute_pca_scores(
    source: RunResult,
    dataset: str,
    output_dir: Path,
) -> tuple[Path, dict[str, str]]:
    """Write ``plot_data.csv`` exclusively and return source/calculation metadata.

    ``source`` must be loaded with ``load_preprocess_result`` or
    ``load_acetyl_preprocess_result`` before this function is called.
    ``output_dir`` must already exist and be a newly allocated PCA run folder.
    """
    if dataset not in ("protein", "acetyl"):
        raise PipelineError(f"不支持的 PCA 数据类型：{dataset}")
    run_dir = Path(output_dir)
    if not run_dir.is_dir():
        raise PipelineError(f"PCA 输出目录不存在：{run_dir}")
    from app.matrix_input import CustomMatrix
    custom = isinstance(source, CustomMatrix)
    if custom:
        source.verify()
        source_dir = source.run_dir; workbook = source.file; sheet = source.sheet
        manifest_path = source.file; manifest_hash = source.md5
        samples = source.samples; groups = source.groups; case = source.case; control = source.control
        source_hash = workbook_hash = source.md5
        matrix = source.matrix.copy(); source_rows = len(matrix)
        columns = source.columns; plot_columns = []
    else:
        source_dir = Path(source.run_dir)
        if run_dir.resolve().is_relative_to(source_dir.resolve()):
            raise PipelineError("PCA 输出目录不能位于预处理结果目录内。")
        if source.metrics.get("status") != "complete" or source.metrics.get(
            "stage"
        ) != ("preprocess" if dataset == "protein" else "acetyl"):
            raise PipelineError("请选择已完成的数据预处理结果。")
        manifest_path = source_dir / "run_info.tsv"
        if not manifest_path.is_file():
            raise PipelineError("PCA 来源缺少 run_info.tsv。")
        manifest_hash = _md5(manifest_path)

        if dataset == "protein":
            if source.metrics.get("module") != "preprocess":
                raise PipelineError("请选择蛋白组预处理结果。")
            columns, samples, groups, case, control = _protein_columns(source)
            from app.analysis_data import table_for
            workbook, sheet = table_for(source, dataset, "matrix")
            expected_hash = source.metrics.get("pro_centered_md5", "")
            identifier = "Protein accession"
            needed = ([identifier, "Gene name"] + columns +
                      ["Normalized " + sample for sample in samples] +
                      [f"FC ({case}/{control})", "P-value"])
            plot_columns = ["Normalized " + sample for sample in samples]
        else:
            if source.metrics.get("module") != "acetylation":
                raise PipelineError("请选择乙酰化组预处理结果。")
            samples = list(_SAMPLES)
            columns = [sample + "_sum" for sample in samples]
            plot_columns = ["Corrected_" + sample for sample in samples]
            groups = ["SCRaV"] * 3 + ["Con"] * 3
            case, control = "SCRaV", "Con"
            from app.analysis_data import table_for
            workbook, sheet = table_for(source, dataset, "matrix")
            expected_hash = source.metrics.get("workbook_md5", "")
            identifier = "ACE protein accession"
            needed = ([identifier, "Gene name"] + columns + plot_columns +
                      ["FC (Corrected)", "P-value (Corrected)"])

        source_hash = _check_hash(workbook, expected_hash, "工作簿")
        matrix, source_rows = _load_abundances(
            workbook, sheet, columns, needed, identifier
        )
    # Use the original group membership, including arbitrary sample ordering.
    case_idx = [index for index, group in enumerate(groups) if group == case]
    control_idx = [index for index, group in enumerate(groups) if group == control]
    retained = ((matrix[:, case_idx] > 0).sum(axis=1) >= 2) | (
        (matrix[:, control_idx] > 0).sum(axis=1) >= 2
    )
    selected = matrix[retained]
    if len(selected) < 2:
        raise PipelineError("PCA 中至少需要两个含两个以上非零重复的特征。")
    with np.errstate(divide="ignore", invalid="ignore"):
        logged = np.where(selected > 0, np.log2(selected), np.nan)
        row_mean = np.nanmean(logged, axis=1)
    finite_mean = np.isfinite(row_mean)
    logged = logged[finite_mean]
    row_mean = row_mean[finite_mean]
    if not len(logged):
        raise PipelineError("PCA 没有有限的 log2 丰度值。")
    missing_rows, missing_columns = np.where(np.isnan(logged))
    logged[missing_rows, missing_columns] = row_mean[missing_rows]
    row_sd = logged.std(axis=1, ddof=1)
    variable = np.isfinite(row_sd) & (row_sd > 0)
    logged = logged[variable]
    row_sd = row_sd[variable]
    if len(logged) < 2:
        raise PipelineError("PCA 中至少需要两个有变化的特征。")
    standardized = ((logged - logged.mean(axis=1, keepdims=True)) /
                    row_sd[:, None]).T
    try:
        vectors, singular_values, _ = np.linalg.svd(
            standardized, full_matrices=False
        )
    except np.linalg.LinAlgError as exc:
        raise PipelineError(f"PCA 奇异值分解失败：{exc}") from exc
    scores = vectors[:, :2] * singular_values[:2]
    # Principal-component signs are mathematically arbitrary.  Keep the case
    # cluster on the same side as prior score tables; its display orientation
    # remains configurable in the renderer.
    if scores[case_idx, 0].mean() > 0:
        scores[:, 0] *= -1
    if scores[0, 1] < 0:
        scores[:, 1] *= -1
    explained = singular_values ** 2
    explained = explained[:2] / explained.sum() * 100
    if not np.all(np.isfinite(explained)):
        raise PipelineError("PCA 无法计算解释方差。")

    # Recheck the immutable source before writing results into the fresh run.
    if _md5(manifest_path) != manifest_hash or _md5(workbook) != source_hash:
        raise PipelineError("PCA 来源在计算过程中发生变化。")
    from app.sample_display import display_mapping
    sample_names, group_names, display_metadata = ({}, {}, {}) if custom else display_mapping(source)
    samples = [sample_names.get(sample, sample) for sample in samples]
    groups = [group_names.get(group, group) for group in groups]
    case, control = group_names.get(case, case), group_names.get(control, control)
    destination = run_dir / "plot_data.csv"
    with destination.open("x", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(("sample", "group", "PC1", "PC2",
                         "variance_pc1_percent", "variance_pc2_percent",
                         "features_used"))
        writer.writerows((
            samples[index], groups[index], repr(float(scores[index, 0])),
            repr(float(scores[index, 1])), repr(float(explained[0])),
            repr(float(explained[1])), len(logged)
        ) for index in range(len(samples)))
    metadata = {
        **display_metadata,
        "case_group": case,
        "control_group": control,
        "features_used": str(len(logged)),
        "features_dropped_after_selection": str(int(retained.sum()) - len(logged)),
        "plotted_rows": str(len(samples)),
        "source_workbook": str(workbook),
        "source_sheet": sheet,
        "source_rows": str(source_rows),
        "source_sample_columns": "|".join(columns),
        "plot_sample_columns": "|".join(columns),
        "required_derived_columns": "|".join(plot_columns),
        "source_manifest_md5": "" if custom else manifest_hash,
        "source_workbook_md5": source_hash,
    }
    return destination, metadata
