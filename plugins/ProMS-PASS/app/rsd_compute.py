"""Read verified quality-control intensities and calculate groupwise RSD."""

from __future__ import annotations

import csv
import hashlib
import math
import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from app.xlsx_reader import load_workbook
from app.matrix_input import CustomMatrix, RSD_COMPLETE, RSD_COMPANY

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
    source: RunResult, *, require_triplicates: bool = True,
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
        len(set(columns)) != len(columns)
        or any(not column for column in columns)
        or set(groups) != {case, control}
    ):
        raise PipelineError("质控样本设计需要两组且样本列名唯一。")
    if require_triplicates and (groups.count(case), groups.count(control)) != (3, 3):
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
    *,
    sites: bool = False,
    unique_only: bool = False,
) -> tuple[np.ndarray, list[str], list[str]]:
    try:
        book = load_workbook(workbook, read_only=True, data_only=True)
    except Exception as exc:
        raise PipelineError(f"无法读取 RSD 来源工作簿：{workbook}: {exc}") from exc
    try:
        if sheet_name not in book:
            raise PipelineError(f"RSD 来源缺少工作表：{sheet_name}")
        header_row = 2 if sites else 1
        rows = book[sheet_name].iter_rows(min_row=header_row, values_only=True)
        try:
            header = next(rows)
        except StopIteration as exc:
            raise PipelineError("RSD 来源工作表没有表头。") from exc
        names = [str(value) if value is not None else "" for value in header]
        if len(set(filter(None, names))) != len(list(filter(None, names))):
            raise PipelineError("RSD 来源工作表存在重复列名。")
        missing = [name for name in required if name not in names]
        if missing:
            raise PipelineError("RSD 来源工作表缺少列：" + "、".join(missing))
        id_index = names.index(identifier)
        gene_index = names.index("Gene name")
        position_index = names.index("Position") if sites else None
        unique_index = names.index("Unique peptides") if unique_only else None
        indices = [names.index(column) for column in intensity]
        matrix: list[list[float]] = []
        feature_ids: list[str] = []
        genes: list[str] = []
        total_row = False
        for excel_row, row in enumerate(rows, start=header_row + 1):
            # Dimensionless XLSX rows can omit trailing empty cells. Preserve
            # them as missing observations instead of indexing past the row.
            if len(row) < len(names):
                row = tuple(row) + (None,) * (len(names) - len(row))
            if not any(value is not None for value in row):
                continue
            if total_row:
                raise PipelineError("乙酰化位点表的合计行须位于数据末尾。")
            if sites and all(value is None or not str(value).strip() for value in row[:6]):
                # The hashed ACE input already passed the R total-row check.
                total_row = True
                continue
            feature_id = row[id_index]
            if feature_id is None or not str(feature_id).strip():
                raise PipelineError(f"RSD 来源第 {excel_row} 行缺少特征编号。")
            feature_id = str(feature_id).strip()
            if unique_index is not None and not (
                _parse_abundance(row[unique_index], "Unique peptides", excel_row) >= 2
            ):
                continue
            if position_index is not None:
                feature_id = f"{feature_id}:{row[position_index]} (row {excel_row})"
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


@dataclass
class QcInput:
    matrix: np.ndarray
    ids: list
    genes: list
    samples: list
    groups: list
    case: str
    control: str
    metadata: dict
    fingerprints: dict[Path, str]

    def verify(self):
        for path, expected in self.fingerprints.items():
            if not path.is_file() or _md5(path) != expected:
                raise PipelineError(f"质控来源在计算过程中发生变化：{path}")


def find_ace_site_input(source):
    expected = source.metrics.get("ace_md5", "")
    candidates = sorted(source.run_dir.parent.glob("*/ace.xlsx"))
    if recorded := source.metrics.get("ace_input"):
        candidates.insert(0, Path(recorded))
    for path in dict.fromkeys(candidates):
        if path.is_file() and expected and _md5(path).lower() == expected.lower():
            return path.resolve()
    raise PipelineError("找不到与预处理记录校验一致的乙酰化位点表。可导入自定义位点表，或在样本图中选择基因汇总原始强度。")


def read_qc_input(source, dataset, *, sites=False, unique_only=False, sample_plot=False) -> QcInput:
    """Read nonnegative linear intensities and retain their source fingerprints."""
    if dataset not in ("protein", "acetyl"):
        raise PipelineError(f"不支持的质控数据类型：{dataset}")
    custom = isinstance(source, CustomMatrix)
    fingerprints = {}
    if custom:
        source.verify()
        workbook, sheet = source.file, source.sheet
        samples, groups, case, control = source.samples, source.groups, source.case, source.control
        workbook_hash = source.md5
        matrix, feature_ids, genes = source.matrix, source.ids, source.genes
        intensity, normalized, extra_hashes = source.columns, [], {}
        manifest_hash = ""
        intensity_label = f"自定义{source.rules['scale']}"
    else:
        source_dir = Path(source.run_dir)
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
        fingerprints[manifest_path] = manifest_hash

        if dataset == "protein":
            intensity, groups, case, control, extra_hashes = _protein_design(
                source, require_triplicates=not sample_plot
            )
            samples = [re.sub(r"^LFQ intensity\s+", "", column, flags=re.IGNORECASE)
                       for column in intensity]
            from app.analysis_data import table_for
            workbook, sheet = table_for(source, dataset, "qc")
            expected_hash = source.metrics.get("pro_centered_md5", "")
            identifier = "Protein accession"
            normalized = ["Normalized " + sample for sample in samples]
            required = ([identifier, "Gene name"] + intensity + normalized +
                        [f"FC ({case}/{control})", "P-value"])
            if unique_only:
                required.append("Unique peptides")
            intensity_label = "蛋白 LFQ 强度"
            fingerprints[source_dir / "analysis.csv"] = extra_hashes["source_analysis_md5"]
            fingerprints[source_dir / "sample-design.csv"] = extra_hashes["source_design_md5"]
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
            intensity_label = "乙酰化基因汇总原始强度"
            if sites:
                workbook = find_ace_site_input(source)
                book = load_workbook(workbook, read_only=True, data_only=True)
                try:
                    sheet = book.sheetnames[0]
                finally:
                    book.close()
                expected_hash = source.metrics["ace_md5"]
                identifier = "Protein accession"
                intensity = ["Intensity " + sample for sample in samples]
                normalized = []
                required = [identifier, "Gene name", "Position", *intensity]
                intensity_label = "乙酰化位点原始强度"

        workbook_hash = _check_hash(workbook, expected_hash, "工作簿")
        matrix, feature_ids, genes = _read_matrix(
            workbook, sheet, intensity, required, identifier, sites=sites, unique_only=unique_only
        )
        if sites and source.metrics.get("input_rows") and len(matrix) != int(source.metrics["input_rows"]):
            raise PipelineError("位点表行数与乙酰化预处理记录不一致。")
    fingerprints[workbook] = workbook_hash
    from app.sample_display import display_mapping
    sample_names, group_names, display_metadata = ({}, {}, {}) if custom else display_mapping(source)
    if display_metadata:
        display_file = source.run_dir / "sample-display.csv"
        fingerprints[display_file] = _md5(display_file)
    metadata = {
        **display_metadata,
        "source_workbook": str(workbook),
        "source_sheet": sheet,
        "source_rows": str(len(matrix)),
        "source_sample_columns": "|".join(intensity),
        "plot_sample_columns": "|".join(intensity),
        "required_derived_columns": "|".join(normalized),
        "source_manifest_md5": manifest_hash,
        "source_workbook_md5": workbook_hash,
        "intensity_label": intensity_label,
        **extra_hashes,
    }
    result = QcInput(matrix, feature_ids, genes,
        [sample_names.get(sample, sample) for sample in samples],
        [group_names.get(group, group) for group in groups],
        group_names.get(case, case), group_names.get(control, control), metadata, fingerprints)
    result.verify()
    return result


@timed_step('RSD计算及数据导出')
def compute_rsd_data(
    source: RunResult, dataset: str, output_dir: Path, rule: str = RSD_COMPLETE,
) -> tuple[Path, dict[str, str]]:
    """Exclusively write RSD values and the associated detection counts."""
    run_dir = Path(output_dir)
    if not run_dir.is_dir():
        raise PipelineError(f"RSD 输出目录不存在：{run_dir}")
    custom = isinstance(source, CustomMatrix)
    if not custom and run_dir.resolve().is_relative_to(Path(source.run_dir).resolve()):
        raise PipelineError("RSD 输出目录不能位于预处理结果目录内。")
    if rule not in (RSD_COMPLETE, RSD_COMPANY):
        raise PipelineError("未知的 RSD 计算口径。")
    company = rule == RSD_COMPANY
    if company and custom and dataset == "acetyl" and source.rules["scale"] != "原始强度":
        raise PipelineError("公司报告对照须导入乙酰化位点原始强度。")
    qc = read_qc_input(source, dataset, sites=company and dataset == "acetyl",
                       unique_only=company and dataset == "protein")
    rows: list[tuple[str, str, str, float]] = []
    coverage = []
    counts_by_group = {}
    for group in (qc.case, qc.control):
        indices = [index for index, membership in enumerate(qc.groups)
                   if membership == group]
        values = qc.matrix[:, indices]
        positive = np.isfinite(values) & (values > 0)
        counts = positive.sum(axis=1)
        valid = counts >= (2 if company else len(indices))
        with np.errstate(over="ignore", invalid="ignore", divide="ignore"):
            if company:
                selected = np.where(positive[valid], values[valid], np.nan)
                rsd = np.nanstd(selected, axis=1, ddof=1) / np.nanmean(selected, axis=1) * 100
            else:
                selected = values[valid]
                rsd = np.std(selected, axis=1, ddof=1) / np.mean(selected, axis=1) * 100
        included = np.isfinite(rsd)
        if company:
            included &= rsd <= 60
        if not included.any():
            raise PipelineError(f"RSD 分组 {group} 没有符合「{rule}」的特征。")
        rows.extend((qc.ids[index], qc.genes[index], group, float(value))
                    for index, value in zip(np.flatnonzero(valid)[included], rsd[included]))
        counts_by_group[group] = np.bincount(counts, minlength=len(indices) + 1)
        included_counts = counts[valid][included]
        coverage.extend((group, k, len(indices), int(n), int((included_counts == k).sum()), len(counts))
                        for k, n in enumerate(counts_by_group[group]))
    qc.verify()
    destination = run_dir / "plot_data.csv"
    with destination.open("x", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(("feature_id", "gene", "group", "RSD_percent"))
        writer.writerows((feature_id, gene, group, repr(value))
                         for feature_id, gene, group, value in rows)
    with (run_dir / "rsd_coverage.csv").open("x", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(("group", "valid_repeats", "group_size", "features", "included_in_rsd", "source_features"))
        writer.writerows(coverage)
    metadata = {
        **qc.metadata,
        "case_group": qc.case,
        "control_group": qc.control,
        "rsd_rule": rule,
        "rsd_max_percent": "60" if company else "",
        "case_detection_counts": "|".join(map(str, counts_by_group[qc.case])),
        "control_detection_counts": "|".join(map(str, counts_by_group[qc.control])),
        "plotted_rows": str(len(rows)),
        "features_used": str(len({row[0] for row in rows})),
        "features_dropped_after_selection": str(len(qc.matrix) * 2 - len(rows)),
        "case_rows": str(sum(row[2] == qc.case for row in rows)),
        "control_rows": str(sum(row[2] == qc.control for row in rows)),
    }
    return destination, metadata
