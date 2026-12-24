"""Zero-extract streaming ingestion & upstream audit for Bruker ProteoScape / Spectronaut exports.

Supports:
1. Bruker ProteoScape ``artifact-export*.zip`` (random-access streaming of STORED entries,
   reading only the lightweight protein PG Parquet + metadata files without extracting GB-scale .sne/.tsv).
2. Extracted Bruker ProteoScape export folders.
3. Standalone Spectronaut Parquet files (e.g. ``summary-results.proteinpgquantity.parquet``).
4. Standalone wide protein tables (.tsv / .csv / .xlsx).
"""

from __future__ import annotations

import csv
import io
import math
import os
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow.parquet as pq


SPECIES_CATALOG: dict[str, dict[str, Any]] = {
    "Mus musculus": {"cn": "小鼠", "taxid": 10090, "gprofiler": "mmusculus", "uniprot_suffix": "MOUSE"},
    "Homo sapiens": {"cn": "人", "taxid": 9606, "gprofiler": "hsapiens", "uniprot_suffix": "HUMAN"},
    "Rattus norvegicus": {"cn": "大鼠", "taxid": 10116, "gprofiler": "rnorvegicus", "uniprot_suffix": "RAT"},
    "Danio rerio": {"cn": "斑马鱼", "taxid": 7955, "gprofiler": "drerio", "uniprot_suffix": "DANRE"},
    "Siniperca chuatsi": {"cn": "鳜鱼", "taxid": 119488, "gprofiler": "", "uniprot_suffix": "SINCH"},
    "Sus scrofa": {"cn": "猪", "taxid": 9823, "gprofiler": "sscrofa", "uniprot_suffix": "PIG"},
    "Bos taurus": {"cn": "牛", "taxid": 9913, "gprofiler": "btaurus", "uniprot_suffix": "BOVIN"},
    "Canis lupus familiaris": {"cn": "犬", "taxid": 9615, "gprofiler": "clfamiliaris", "uniprot_suffix": "CANLF"},
    "Gallus gallus": {"cn": "鸡", "taxid": 9031, "gprofiler": "ggallus", "uniprot_suffix": "CHICK"},
    "Arabidopsis thaliana": {"cn": "拟南芥", "taxid": 3702, "gprofiler": "athaliana", "uniprot_suffix": "ARATH"},
    "Drosophila melanogaster": {"cn": "果蝇", "taxid": 7227, "gprofiler": "dmelanogaster", "uniprot_suffix": "DROME"},
    "Caenorhabditis elegans": {"cn": "秀丽隐杆线虫", "taxid": 6239, "gprofiler": "celegans", "uniprot_suffix": "CAEEL"},
    "Saccharomyces cerevisiae": {"cn": "酿酒酵母", "taxid": 559292, "gprofiler": "scerevisiae", "uniprot_suffix": "YEAST"},
    "Escherichia coli": {"cn": "大肠杆菌", "taxid": 511145, "gprofiler": "ecoli", "uniprot_suffix": "ECOLI"},
}
SUFFIX_TO_SPECIES = {v["uniprot_suffix"]: k for k, v in SPECIES_CATALOG.items()}

CONTAM_PREFIXES = ("con_", "con__", "contaminant_", "crap_")
IRT_PATTERNS = ("irt-kit", "irt_kit", "biognosys_irt", "irt-fusion", "irt_wr_fusion")
DECOY_PREFIXES = ("rev_", "rev__", "decoy_", "decoy__")


class _SharedSubFile(io.RawIOBase):
    """Seekable view over a STORED member inside an open ZIP file handle."""

    def __init__(self, handle: io.BufferedReader, offset: int, size: int):
        self._handle = handle
        self._offset = offset
        self._size = size
        self._pos = 0

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def read(self, n: int = -1) -> bytes:
        rem = self._size - self._pos
        if rem <= 0:
            return b""
        if n is None or n < 0 or n > rem:
            n = rem
        self._handle.seek(self._offset + self._pos)
        chunk = self._handle.read(n)
        self._pos += len(chunk)
        return chunk

    def readinto(self, b: bytearray | memoryview) -> int:
        data = self.read(len(b))
        count = len(data)
        b[:count] = data
        return count

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        if whence == io.SEEK_SET:
            target = offset
        elif whence == io.SEEK_CUR:
            target = self._pos + offset
        elif whence == io.SEEK_END:
            target = self._size + offset
        else:
            raise ValueError(f"Invalid whence: {whence}")
        self._pos = max(0, min(self._size, target))
        return self._pos

    def tell(self) -> int:
        return self._pos


def _stored_data_offset(handle: io.BufferedReader, info: zipfile.ZipInfo) -> int:
    handle.seek(info.header_offset)
    hdr = handle.read(30)
    if len(hdr) < 30 or hdr[:4] != b"PK\x03\x04":
        raise ValueError(f"ZIP 局部文件头损坏：{info.filename}")
    name_len = int.from_bytes(hdr[26:28], "little")
    extra_len = int.from_bytes(hdr[28:30], "little")
    return info.header_offset + 30 + name_len + extra_len


def _read_zip_member_bytes(
    raw_handle: io.BufferedReader, zf: zipfile.ZipFile, info: zipfile.ZipInfo
) -> bytes:
    if info.compress_type == zipfile.ZIP_STORED:
        off = _stored_data_offset(raw_handle, info)
        raw_handle.seek(off)
        return raw_handle.read(info.file_size)
    return zf.read(info)


def _open_nested_zip(
    raw_handle: io.BufferedReader, zf: zipfile.ZipFile, info: zipfile.ZipInfo
) -> zipfile.ZipFile:
    if info.compress_type == zipfile.ZIP_STORED:
        off = _stored_data_offset(raw_handle, info)
        sub = io.BufferedReader(_SharedSubFile(raw_handle, off, info.file_size), buffer_size=128 * 1024)
        return zipfile.ZipFile(sub, "r")
    return zipfile.ZipFile(io.BytesIO(zf.read(info)), "r")


def _parse_kv_tsv(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in text.splitlines():
        if "\t" not in line:
            continue
        k, v = line.split("\t", 1)
        k, v = k.strip(), v.strip()
        if k and k.lower() != "parameter":
            out[k] = v
    return out


def _parse_int_prefix(value: str | None) -> int | None:
    if not value:
        return None
    m = re.search(r"([\d,]+)", str(value))
    if not m:
        return None
    try:
        return int(m.group(1).replace(",", ""))
    except ValueError:
        return None


def _parse_experiment_setup(text: str) -> dict[str, Any]:
    """Parse Spectronaut ExperimentSetupOverview_*.txt for upstream processing audit."""
    info: dict[str, Any] = {}
    lines = text.splitlines()
    if lines:
        m = re.match(r"Spectronaut\s+([0-9.]+)", lines[0].strip(), re.I)
        if m:
            info["spectronaut_version"] = m.group(1)
    for line in lines[:220]:
        s = line.strip()
        if s.startswith("Analysis Date:"):
            info["analysis_date"] = s.split(":", 1)[1].strip()
        elif s.startswith("Settings Used:"):
            info["settings_used"] = s.split(":", 1)[1].strip()
        elif ":" in s:
            # Strip tree drawing characters
            cleaned = re.sub(r"^[│├└─\s]+", "", s)
            if ":" not in cleaned:
                continue
            key, val = cleaned.split(":", 1)
            key, val = key.strip(), val.strip()
            wanted = {
                "Precursor Qvalue Cutoff": "precursor_qvalue_cutoff",
                "Precursor Qvalue Cutoff (Experiment)": "precursor_qvalue_experiment",
                "Precursor PEP Cutoff": "precursor_pep_cutoff",
                "Protein Qvalue Cutoff (Experiment)": "protein_qvalue_experiment",
                "Protein Qvalue Cutoff (Run)": "protein_qvalue_run",
                "Protein PEP Cutoff": "protein_pep_cutoff",
                "Single Hit Protein Rule": "single_hit_rule",
                "Inference Algorithm": "inference_algorithm",
                "Imputation Strategy": "imputation_strategy",
                "Protein LFQ Method": "protein_lfq_method",
                "Quantity MS Level": "quantity_ms_level",
                "Quantity Type": "quantity_type",
                "Cross-Run Normalization": "cross_run_normalization",
                "Normalization Strategy": "normalization_strategy",
                "Interference Correction": "interference_correction",
                "Perform background noise removal": "background_noise_removal",
                "Major Group Quantity": "major_group_quantity",
                "Differential Abundance Testing": "spectronaut_default_test",
                "Assume Equal Variance": "spectronaut_equal_var",
                "Original File": "fasta_file",
                "Protein Entries": "fasta_entries",
                "Parsing Rule": "fasta_parsing_rule",
            }
            if key in wanted and wanted[key] not in info:
                info[wanted[key]] = val
    return info


def _parse_analysis_log(text: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if "Performing Local Normalization" in text:
        out["executed_normalization"] = "Local Normalization (跨运行局部归一化)"
    elif "Performing Global Normalization" in text:
        out["executed_normalization"] = "Global Normalization (跨运行全局归一化)"
    if "Calculating MaxLFQ Protein Quantities" in text:
        out["executed_lfq"] = "MaxLFQ"
    if "Resetting existing imputation" in text:
        out["imputation_reset"] = True
    return out


def _parse_params(text: str) -> dict[str, Any]:
    out: dict[str, Any] = {"filters": []}
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("Number of rows:"):
            out["report_rows"] = _parse_int_prefix(s.split(":", 1)[1])
        elif re.match(r"^\d+\.\s+", s):
            out["filters"].append(re.sub(r"^\d+\.\s+", "", s))
    return out


def _parse_tsv_rows(text: str) -> list[dict[str, str]]:
    reader = csv.DictReader(io.StringIO(text), delimiter="\t")
    return [dict(row) for row in reader]


def _classify_row_flags(accession: str, protein_name: str, gene_id: str, description: str) -> tuple[bool, bool, bool]:
    """Return (is_contaminant, is_irt, is_decoy)."""
    parts = [p.strip() for p in re.split(r"[;,]", accession or "") if p.strip()]
    low_acc = (accession or "").strip().lower()
    low_name = (protein_name or "").strip().lower()
    low_desc = (description or "").strip().lower()

    is_irt = any(pat in low_acc or pat in low_name for pat in IRT_PATTERNS)
    is_decoy = bool(parts) and all(p.lower().startswith(DECOY_PREFIXES) for p in parts)
    if not is_decoy and low_acc.startswith(DECOY_PREFIXES):
        is_decoy = True
    # Contaminant if leading accession or all accessions start with con_/CON__
    is_contam = False
    if parts:
        first_low = parts[0].lower()
        if first_low.startswith(CONTAM_PREFIXES) or all(p.lower().startswith(CONTAM_PREFIXES) for p in parts):
            is_contam = True
    elif low_acc.startswith(CONTAM_PREFIXES):
        is_contam = True
    if not is_contam and "keratin" in low_acc and low_acc.startswith("con"):
        is_contam = True
    return is_contam, is_irt, is_decoy


def _infer_species(protein_names: list[str], organisms: list[str] | None = None) -> dict[str, Any]:
    counts: dict[str, int] = {}
    if organisms:
        for org in organisms:
            if not org:
                continue
            first = org.split(";")[0].strip()
            if first in SPECIES_CATALOG:
                counts[first] = counts.get(first, 0) + 1
    if not counts:
        for pname in protein_names:
            if not pname:
                continue
            for token in pname.split(";"):
                m = re.search(r"_([A-Z0-9]{3,6})$", token.strip())
                if m and m.group(1) in SUFFIX_TO_SPECIES:
                    sp = SUFFIX_TO_SPECIES[m.group(1)]
                    counts[sp] = counts.get(sp, 0) + 1
                    break
    if counts:
        top = max(counts, key=lambda k: counts[k])
        meta = SPECIES_CATALOG[top]
        return {"latin": top, "cn": meta["cn"], "taxid": meta["taxid"], "gprofiler": meta["gprofiler"]}
    return {"latin": "Homo sapiens", "cn": "未自动识别（默认人源，可修改）", "taxid": 9606, "gprofiler": "hsapiens", "inferred": False}


def clean_sample_names(raw_columns: list[str]) -> list[str]:
    """Generate concise, unique display names from Spectronaut sample columns."""
    stripped = []
    for col in raw_columns:
        s = re.sub(r"_pg_quantity$", "", col, flags=re.I)
        s = re.sub(r"_precursor_quantity$", "", s, flags=re.I)
        s = re.sub(r"\.(d|raw|mzML|wiff)$", "", s, flags=re.I)
        # Remove Bruker slot/injection suffix like _Slot2-20_1_1969
        s = re.sub(r"_Slot\d+-\d+_\d+_\d+$", "", s, flags=re.I)
        stripped.append(s)

    if len(stripped) > 1:
        # Remove common prefix up to underscore boundary
        prefix = os.path.commonprefix(stripped)
        if "_" in prefix:
            prefix = prefix[: prefix.rfind("_") + 1]
        else:
            prefix = ""
        # Remove common suffix from underscore boundary
        rev = [x[::-1] for x in stripped]
        rsuf = os.path.commonprefix(rev)[::-1]
        if "_" in rsuf:
            rsuf = rsuf[rsuf.find("_") :]
        else:
            rsuf = ""
        cleaned = []
        for s in stripped:
            c = s[len(prefix) :] if prefix and len(s) > len(prefix) else s
            if rsuf and len(c) > len(rsuf) and c.endswith(rsuf):
                c = c[: -len(rsuf)]
            c = c.strip("_- ")
            cleaned.append(c or s)
        # Further clean leading date + injection volume if mixed dates exist (e.g. 20260811_1ul_SS_30min_DIA_mouse_11)
        simplified = []
        for c in cleaned:
            m = re.search(r"DIA[_-](.+)$", c, flags=re.I)
            if m and len(m.group(1)) >= 2:
                simplified.append(m.group(1).strip("_- "))
            else:
                simplified.append(c)
        if len(set(simplified)) == len(simplified):
            cleaned = simplified
    else:
        cleaned = stripped

    # Ensure uniqueness
    seen: dict[str, int] = {}
    unique_names: list[str] = []
    for name in cleaned:
        count = seen.get(name, 0)
        seen[name] = count + 1
        unique_names.append(name if count == 0 else f"{name}_{count + 1}")
    return unique_names


def suggest_sample_groups(
    sample_names: list[str],
    raw_columns: list[str],
    condition_map: dict[str, str] | None = None,
) -> list[str]:
    """Suggest initial group labels from ConditionSetup or naming patterns."""
    # 1. Trust explicit Spectronaut ConditionSetup if defined
    if condition_map:
        mapped = []
        defined = 0
        for raw in raw_columns:
            base = re.sub(r"_pg_quantity$", "", raw, flags=re.I)
            cond = (condition_map.get(base) or condition_map.get(base + ".d") or "").strip()
            if cond and cond.lower() not in {"not defined", "na", "none", "default"}:
                mapped.append(cond)
                defined += 1
            else:
                mapped.append("")
        if defined >= 2 and len(set(x for x in mapped if x)) >= 2:
            return mapped

    # 2. Try stripping trailing replicate digits (e.g. Con1..Con4, A1..A4, SCRaV_1..SCRaV_3)
    candidates = []
    for name in sample_names:
        m = re.match(r"^(.+?)[_-]?(\d+)$", name.strip())
        if m and len(m.group(1).strip("_- ")) >= 1:
            candidates.append(m.group(1).strip("_- "))
        else:
            candidates.append(name.strip())
    unique_groups = list(dict.fromkeys(candidates))
    # Only accept auto-grouping if it forms >=2 groups with at least 2 samples in >=2 groups
    if 2 <= len(unique_groups) <= max(2, len(sample_names) // 2):
        counts = {g: candidates.count(g) for g in unique_groups}
        if sum(1 for c in counts.values() if c >= 2) >= 2:
            return candidates

    # 3. Otherwise leave unassigned so user explicitly assigns groups
    return ["" for _ in sample_names]


@dataclass
class SpectronautDataset:
    source_path: str
    source_kind: str  # "bps_zip" | "bps_dir" | "parquet" | "table"
    project_name: str
    run_uuid: str
    workflow_name: str
    species: dict[str, Any]
    protein_group_ids: list[str]
    accessions: list[str]
    primary_accessions: list[str]
    protein_names: list[str]
    gene_ids: list[str]
    primary_genes: list[str]
    descriptions: list[str]
    is_contaminant: list[bool]
    is_irt: list[bool]
    is_decoy: list[bool]
    raw_sample_columns: list[str]
    sample_names: list[str]
    suggested_groups: list[str]
    matrix: np.ndarray  # shape (n_proteins, n_samples), float64, NaN for missing
    analysis_overview: dict[str, str] = field(default_factory=dict)
    experiment_setup: dict[str, Any] = field(default_factory=dict)
    analysis_log_info: dict[str, Any] = field(default_factory=dict)
    export_params: dict[str, Any] = field(default_factory=dict)
    run_identifications: list[dict[str, str]] = field(default_factory=list)
    condition_setup: list[dict[str, str]] = field(default_factory=list)
    upstream_audit: dict[str, Any] = field(default_factory=dict)
    parquet_inventory: list[dict[str, Any]] = field(default_factory=list)


def _first_token(value: str | None) -> str:
    if not value:
        return ""
    for part in str(value).split(";"):
        t = part.strip()
        if t:
            return t
    return ""


def _build_upstream_audit(ds: SpectronautDataset) -> dict[str, Any]:
    mat = ds.matrix
    pos = np.isfinite(mat) & (mat > 0)
    n_rows, n_samples = mat.shape
    total_cells = mat.size
    pos_cells = int(pos.sum())
    nan_cells = int(np.isnan(mat).sum())
    zero_cells = int((mat == 0).sum())

    per_sample: list[dict[str, Any]] = []
    medians = []
    det_counts = []
    for j in range(n_samples):
        col = mat[:, j]
        p = col[np.isfinite(col) & (col > 0)]
        det = int(len(p))
        miss = int(n_rows - det)
        med = float(np.median(p)) if det else 0.0
        total_sum = float(np.sum(p)) if det else 0.0
        log2_med = float(np.median(np.log2(p))) if det else 0.0
        medians.append(med)
        det_counts.append(det)
        per_sample.append({
            "column": ds.raw_sample_columns[j],
            "sample": ds.sample_names[j],
            "detected": det,
            "missing": miss,
            "completeness_pct": round(100.0 * det / max(1, n_rows), 2),
            "median": round(med, 2),
            "log2_median": round(log2_med, 3),
            "total_sum": round(total_sum, 1),
        })

    med_arr = np.asarray([m for m in medians if m > 0], dtype=np.float64)
    det_arr = np.asarray(det_counts, dtype=np.float64)
    med_cv = float(np.std(med_arr, ddof=1) / np.mean(med_arr) * 100.0) if len(med_arr) >= 2 else 0.0
    cohort_med = float(np.median(med_arr)) if len(med_arr) else 0.0
    cohort_det_med = float(np.median(det_arr)) if len(det_arr) else 0.0

    warnings_list: list[str] = []
    for item in per_sample:
        flags = []
        if cohort_det_med > 0 and item["detected"] < cohort_det_med * 0.94:
            flags.append(f"检出偏低 ({item['detected']:,} vs 中位 {int(cohort_det_med):,})")
        if cohort_med > 0 and abs(item["median"] - cohort_med) / cohort_med > 0.15:
            flags.append(f"中位强度偏移 ({item['median']:.1f} vs 中位 {cohort_med:.1f})")
        item["warnings"] = flags
        if flags:
            warnings_list.append(f"{item['sample']}：" + "；".join(flags))

    n_contam = sum(ds.is_contaminant)
    n_irt = sum(ds.is_irt)
    n_decoy = sum(ds.is_decoy)
    setup = ds.experiment_setup
    ov = ds.analysis_overview
    log_info = ds.analysis_log_info

    # Extract key peptide/protein summary counts from AnalysisOverview
    peptides_quant = _parse_int_prefix(ov.get("Quantified - Peptides") or ov.get("Sparse Profiles - Peptides"))
    precursors_quant = _parse_int_prefix(ov.get("Quantified - Precursor") or ov.get("Sparse Profiles - Precursor"))
    pg_quant = _parse_int_prefix(ov.get("Quantified - Protein Groups")) or n_rows
    lfq_method = ov.get("LFQ Method") or log_info.get("executed_lfq") or setup.get("protein_lfq_method") or "MaxLFQ"
    cross_norm = setup.get("cross_run_normalization", "")
    norm_desc = log_info.get("executed_normalization") or (
        f"{setup.get('normalization_strategy', 'Automatic')} (跨运行归一化已开启)"
        if str(cross_norm).lower() == "true"
        else ("未知 / 外部矩阵" if not cross_norm else "未启用")
    )
    imputation = setup.get("imputation_strategy") or ("None (无填补，保留缺失值)" if nan_cells > 0 else "未知")

    done_steps = []
    if setup.get("spectronaut_version"):
        done_steps.append(f"Spectronaut {setup['spectronaut_version']}（{setup.get('settings_used', 'BGS Factory Settings')}）搜库与合并")
    if setup.get("precursor_qvalue_experiment") or setup.get("protein_qvalue_experiment"):
        done_steps.append(
            f"FDR 质控：前体 Qvalue ≤ {setup.get('precursor_qvalue_experiment', '0.01')}，"
            f"蛋白组实验级 Qvalue ≤ {setup.get('protein_qvalue_experiment', '0.01')}（单针 ≤ {setup.get('protein_qvalue_run', '0.05')}）"
        )
    if "decoyFilter" in ds.export_params.get("filters", []) or n_decoy == 0:
        done_steps.append(f"诱饵库（Decoy）已过滤（当前矩阵中 Decoy 条目 = {n_decoy}）")
    if str(cross_norm).lower() == "true" or log_info.get("executed_normalization"):
        done_steps.append(f"跨样本归一化已完成：{norm_desc}（跨样本中位数 CV = {med_cv:.2f}%）")
    done_steps.append(f"蛋白定量方法：{lfq_method}（{setup.get('quantity_ms_level', 'MS2')} {setup.get('quantity_type', 'Area')}，干扰校正={setup.get('interference_correction', 'True')}）")
    done_steps.append(f"缺失值填补：{imputation}（当前矩阵缺失率 {100.0 * nan_cells / max(1, total_cells):.2f}%，零值 {zero_cells} 个）")

    pending_steps = []
    if n_contam > 0 or n_irt > 0:
        pending_steps.append(
            f"上游未自动剔除污染物与内标：检测到 {n_contam} 条常见污染蛋白（con_*）及 {n_irt} 条 iRT 内标，建议保持默认勾选自动剔除"
        )
    else:
        pending_steps.append("矩阵中未检测到常见 con_* 污染物或 iRT 内标")
    if all(not g for g in ds.suggested_groups):
        pending_steps.append("ConditionSetup 中未设置实验分组（Condition = Not Defined），需在下方指定各样本分组与比较对")
    pending_steps.append("未执行下游差异表达统计检验、组特异检出判定与 GO/KEGG/PPI 功能分析（将由本分析器按 ProMS PASS 流程完成）")

    return {
        "spectronaut_version": setup.get("spectronaut_version", "Spectronaut 20"),
        "workflow_name": ds.workflow_name or "dia-PASEF-LFQ Spectronaut Quant",
        "analysis_date": setup.get("analysis_date", ""),
        "fasta_file": setup.get("fasta_file", ""),
        "fasta_entries": _parse_int_prefix(setup.get("fasta_entries")),
        "lfq_method": lfq_method,
        "normalization": norm_desc,
        "imputation": imputation,
        "cross_run_normalized": str(cross_norm).lower() == "true" or bool(log_info.get("executed_normalization")),
        "data_completeness_overview": ov.get("Data Completeness", f"{100.0 * pos_cells / max(1, total_cells):.1f}%"),
        "recovery_overview": ov.get("Recovery", ""),
        "median_cv_overview": ov.get("Median CVs", ""),
        "missed_cleavages": ov.get("AVG Nr. of Missed Cleavages", ""),
        "peak_capacity": ov.get("Peak Capacity", ""),
        "xic_width": ov.get("Median XIC Width", ""),
        "points_per_peak": ov.get("Average Data Points per Peak", ""),
        "peptides_quantified": peptides_quant,
        "precursors_quantified": precursors_quant,
        "protein_groups_quantified": pg_quant,
        "matrix_rows": n_rows,
        "matrix_samples": n_samples,
        "matrix_positive_pct": round(100.0 * pos_cells / max(1, total_cells), 2),
        "matrix_missing_pct": round(100.0 * nan_cells / max(1, total_cells), 2),
        "matrix_zero_cells": zero_cells,
        "sample_median_cv_pct": round(med_cv, 2),
        "contaminant_count": n_contam,
        "irt_count": n_irt,
        "decoy_count": n_decoy,
        "done_steps": done_steps,
        "pending_steps": pending_steps,
        "sample_warnings": warnings_list,
        "per_sample": per_sample,
    }


def _extract_from_parquet_table(
    table,
    *,
    source_path: str,
    source_kind: str,
    project_name: str,
    run_uuid: str,
    workflow_name: str,
    analysis_overview: dict[str, str],
    experiment_setup: dict[str, Any],
    analysis_log_info: dict[str, Any],
    export_params: dict[str, Any],
    run_identifications: list[dict[str, str]],
    condition_setup: list[dict[str, str]],
    parquet_inventory: list[dict[str, Any]],
) -> SpectronautDataset:
    cols = list(table.column_names)
    col_low = {c.lower(): c for c in cols}

    def pick_col(*candidates: str) -> str | None:
        for cand in candidates:
            if cand.lower() in col_low:
                return col_low[cand.lower()]
        return None

    id_col = pick_col("protein_group_id", "PG.ProteinGroups", "id")
    acc_col = pick_col("protein_accession", "PG.ProteinAccessions", "protein_group_name", "Protein accession", "Majority protein IDs")
    name_col = pick_col("protein_name", "PG.ProteinNames")
    gene_col = pick_col("gene_id", "PG.Genes", "Gene name", "Genes", "gene_symbol")
    desc_col = pick_col("protein_description", "PG.ProteinDescriptions", "Protein description")
    org_col = pick_col("organisms", "PG.Organisms")

    if not acc_col:
        raise ValueError("未在 Parquet 表中找到蛋白编号列（如 protein_accession / PG.ProteinAccessions）。")

    # Detect sample quantity columns
    sample_cols = [c for c in cols if c.lower().endswith("_pg_quantity")]
    if not sample_cols:
        sample_cols = [c for c in cols if "pg.quantity" in c.lower() or "quantity" in c.lower() or c.lower().startswith("lfq intensity")]
    if not sample_cols:
        meta_set = {x for x in (id_col, acc_col, name_col, gene_col, desc_col, org_col, "protein_group_name", "index") if x}
        # Fallback: numeric columns not in meta_set
        for field_obj in table.schema:
            if field_obj.name in meta_set:
                continue
            t_str = str(field_obj.type).lower()
            if any(k in t_str for k in ("float", "double", "int")):
                sample_cols.append(field_obj.name)

    if len(sample_cols) < 2:
        raise ValueError(f"仅识别到 {len(sample_cols)} 个样本定量列，无法执行蛋白组比较分析。")

    n_rows = table.num_rows
    pg_ids = [str(v) if v is not None else str(i + 1) for i, v in enumerate(table[id_col].to_pylist())] if id_col else [str(i + 1) for i in range(n_rows)]
    accessions = [str(v).strip() if v is not None else "" for v in table[acc_col].to_pylist()]
    protein_names = [str(v).strip() if v is not None else "" for v in table[name_col].to_pylist()] if name_col else [""] * n_rows
    gene_ids = [str(v).strip() if v is not None else "" for v in table[gene_col].to_pylist()] if gene_col else [""] * n_rows
    descriptions = [str(v).strip() if v is not None else "" for v in table[desc_col].to_pylist()] if desc_col else [""] * n_rows
    organisms = [str(v).strip() if v is not None else "" for v in table[org_col].to_pylist()] if org_col else None

    primary_accessions = [_first_token(a) or f"PG_{i + 1}" for i, a in enumerate(accessions)]
    primary_genes = [_first_token(g) or primary_accessions[i] for i, g in enumerate(gene_ids)]

    is_contam: list[bool] = []
    is_irt: list[bool] = []
    is_decoy: list[bool] = []
    for a, pn, g, d in zip(accessions, protein_names, gene_ids, descriptions):
        c_flag, i_flag, d_flag = _classify_row_flags(a, pn, g, d)
        is_contam.append(c_flag)
        is_irt.append(i_flag)
        is_decoy.append(d_flag)

    mat_cols = []
    for col in sample_cols:
        arr = np.array(
            [np.nan if v is None else float(v) for v in table[col].to_pylist()],
            dtype=np.float64,
        )
        arr[~np.isfinite(arr)] = np.nan
        mat_cols.append(arr)
    matrix = np.column_stack(mat_cols)

    sample_names = clean_sample_names(sample_cols)
    cond_map = {}
    for row in condition_setup:
        fn = (row.get("File Name") or row.get("Run Label") or "").strip()
        cond = (row.get("Condition") or "").strip()
        if fn:
            cond_map[fn] = cond
            cond_map[re.sub(r"\.d$", "", fn, flags=re.I)] = cond
    suggested_groups = suggest_sample_groups(sample_names, sample_cols, cond_map)
    species = _infer_species(protein_names, organisms)

    ds = SpectronautDataset(
        source_path=source_path,
        source_kind=source_kind,
        project_name=project_name,
        run_uuid=run_uuid,
        workflow_name=workflow_name,
        species=species,
        protein_group_ids=pg_ids,
        accessions=accessions,
        primary_accessions=primary_accessions,
        protein_names=protein_names,
        gene_ids=gene_ids,
        primary_genes=primary_genes,
        descriptions=descriptions,
        is_contaminant=is_contam,
        is_irt=is_irt,
        is_decoy=is_decoy,
        raw_sample_columns=sample_cols,
        sample_names=sample_names,
        suggested_groups=suggested_groups,
        matrix=matrix,
        analysis_overview=analysis_overview,
        experiment_setup=experiment_setup,
        analysis_log_info=analysis_log_info,
        export_params=export_params,
        run_identifications=run_identifications,
        condition_setup=condition_setup,
        parquet_inventory=parquet_inventory,
    )
    ds.upstream_audit = _build_upstream_audit(ds)
    return ds


def _load_from_bps_zip(zip_path: Path, progress=lambda *_: None) -> SpectronautDataset:
    progress("reading", "正在打开 Spectronaut 导出压缩包（按需流式读取，无需解压大文件）…")
    metadata: dict[str, str] = {}
    analysis_overview: dict[str, str] = {}
    experiment_setup: dict[str, Any] = {}
    analysis_log_info: dict[str, Any] = {}
    export_params: dict[str, Any] = {}
    run_identifications: list[dict[str, str]] = []
    condition_setup: list[dict[str, str]] = []
    parquet_inventory: list[dict[str, Any]] = []
    pg_table = None

    with open(zip_path, "rb", buffering=256 * 1024) as raw_f:
        with zipfile.ZipFile(raw_f, "r") as zf:
            infos = zf.infolist()
            pg_info = None
            report_zip_info = None
            meta_info = None

            for info in infos:
                if info.is_dir():
                    continue
                low = Path(info.filename).name.lower()
                if low == "metadata.csv":
                    meta_info = info
                elif low.endswith(".parquet"):
                    parquet_inventory.append({
                        "name": Path(info.filename).name,
                        "path": info.filename,
                        "bytes": info.file_size,
                    })
                    if "proteinpgquantity" in low:
                        pg_info = info
                elif low == "spectronaut-combine.spectronautreports.zip" or (
                    low.endswith("spectronautreports.zip") and "archive-merge" not in low
                ):
                    report_zip_info = info

            if pg_info is None:
                # Fallback: any protein parquet
                for info in infos:
                    if not info.is_dir() and info.filename.lower().endswith(".parquet") and "protein" in info.filename.lower():
                        pg_info = info
                        break

            if pg_info is None:
                raise ValueError("压缩包中未找到 Spectronaut 蛋白定量 Parquet（如 summary-results.proteinpgquantity.parquet）。")

            if meta_info is not None:
                text = _read_zip_member_bytes(raw_f, zf, meta_info).decode("utf-8-sig", errors="replace")
                rows = list(csv.DictReader(io.StringIO(text)))
                if rows:
                    metadata = dict(rows[0])

            progress("reading", f"正在读取蛋白定量矩阵：{Path(pg_info.filename).name}（{pg_info.file_size / 1048576:.2f} MB）…")
            pg_bytes = _read_zip_member_bytes(raw_f, zf, pg_info)
            pg_table = pq.read_table(io.BytesIO(pg_bytes))

            if report_zip_info is not None:
                progress("reading", "正在解析 Spectronaut 搜库参数与鉴定统计元数据…")
                try:
                    with _open_nested_zip(raw_f, zf, report_zip_info) as nzf:
                        for ninfo in nzf.infolist():
                            if ninfo.is_dir() or ninfo.file_size > 2_000_000:
                                continue
                            nname = Path(ninfo.filename).name
                            if "AnalysisOverview.txt" in nname:
                                analysis_overview = _parse_kv_tsv(nzf.read(ninfo).decode("utf-8-sig", errors="replace"))
                            elif "RunIdentifications.tsv" in nname:
                                run_identifications = _parse_tsv_rows(nzf.read(ninfo).decode("utf-8-sig", errors="replace"))
                            elif "ConditionSetup.tsv" in nname:
                                condition_setup = _parse_tsv_rows(nzf.read(ninfo).decode("utf-8-sig", errors="replace"))
                            elif "ExperimentSetupOverview" in nname and nname.endswith(".txt"):
                                experiment_setup = _parse_experiment_setup(nzf.read(ninfo).decode("utf-8-sig", errors="replace"))
                            elif "AnalysisLog.txt" in nname:
                                analysis_log_info = _parse_analysis_log(nzf.read(ninfo).decode("utf-8-sig", errors="replace"))
                            elif nname.endswith(".params"):
                                export_params = _parse_params(nzf.read(ninfo).decode("utf-8-sig", errors="replace"))
                except Exception:
                    # Non-fatal if nested report zip is missing or truncated; matrix still loads
                    pass

    project_name = (metadata.get("name") or zip_path.stem).strip()
    run_uuid = (metadata.get("processing_run_uuid") or "").strip()
    workflow_name = (metadata.get("workflow_template_name") or "dia-PASEF-LFQ Spectronaut Quant").strip()

    return _extract_from_parquet_table(
        pg_table,
        source_path=str(zip_path),
        source_kind="bps_zip",
        project_name=project_name,
        run_uuid=run_uuid,
        workflow_name=workflow_name,
        analysis_overview=analysis_overview,
        experiment_setup=experiment_setup,
        analysis_log_info=analysis_log_info,
        export_params=export_params,
        run_identifications=run_identifications,
        condition_setup=condition_setup,
        parquet_inventory=parquet_inventory,
    )


def _load_from_bps_dir(folder: Path, progress=lambda *_: None) -> SpectronautDataset:
    progress("reading", f"正在扫描 Spectronaut 目录：{folder.name}…")
    metadata: dict[str, str] = {}
    analysis_overview: dict[str, str] = {}
    experiment_setup: dict[str, Any] = {}
    analysis_log_info: dict[str, Any] = {}
    export_params: dict[str, Any] = {}
    run_identifications: list[dict[str, str]] = []
    condition_setup: list[dict[str, str]] = []
    parquet_inventory: list[dict[str, Any]] = []

    meta_file = folder / "metadata.csv"
    if meta_file.is_file():
        rows = list(csv.DictReader(io.StringIO(meta_file.read_text(encoding="utf-8-sig", errors="replace"))))
        if rows:
            metadata = dict(rows[0])

    parquets = sorted(folder.rglob("*.parquet"))
    for p in parquets:
        parquet_inventory.append({"name": p.name, "path": str(p.relative_to(folder)), "bytes": p.stat().st_size})
    pg_path = next((p for p in parquets if "proteinpgquantity" in p.name.lower()), None)
    if pg_path is None:
        pg_path = next((p for p in parquets if "protein" in p.name.lower()), None)
    if pg_path is None and parquets:
        pg_path = parquets[0]
    if pg_path is None:
        raise ValueError(f"目录 {folder} 中未找到 Spectronaut 蛋白定量 .parquet 文件。")

    progress("reading", f"正在读取蛋白定量矩阵：{pg_path.name}…")
    pg_table = pq.read_table(pg_path)

    # Read metadata from extracted text files or nested spectronautreports.zip
    for txt in folder.rglob("*"):
        if not txt.is_file() or txt.stat().st_size > 2_000_000:
            continue
        name = txt.name
        if "AnalysisOverview.txt" in name:
            analysis_overview = _parse_kv_tsv(txt.read_text(encoding="utf-8-sig", errors="replace"))
        elif "RunIdentifications.tsv" in name:
            run_identifications = _parse_tsv_rows(txt.read_text(encoding="utf-8-sig", errors="replace"))
        elif "ConditionSetup.tsv" in name:
            condition_setup = _parse_tsv_rows(txt.read_text(encoding="utf-8-sig", errors="replace"))
        elif "ExperimentSetupOverview" in name and name.endswith(".txt"):
            experiment_setup = _parse_experiment_setup(txt.read_text(encoding="utf-8-sig", errors="replace"))
        elif "AnalysisLog.txt" in name:
            analysis_log_info = _parse_analysis_log(txt.read_text(encoding="utf-8-sig", errors="replace"))
        elif name.endswith(".params"):
            export_params = _parse_params(txt.read_text(encoding="utf-8-sig", errors="replace"))

    if not analysis_overview:
        report_zips = [p for p in folder.rglob("*spectronautreports.zip") if "archive-merge" not in p.name.lower()]
        if report_zips:
            try:
                with zipfile.ZipFile(report_zips[0], "r") as nzf:
                    for ninfo in nzf.infolist():
                        if ninfo.is_dir() or ninfo.file_size > 2_000_000:
                            continue
                        nname = Path(ninfo.filename).name
                        if "AnalysisOverview.txt" in nname:
                            analysis_overview = _parse_kv_tsv(nzf.read(ninfo).decode("utf-8-sig", errors="replace"))
                        elif "RunIdentifications.tsv" in nname:
                            run_identifications = _parse_tsv_rows(nzf.read(ninfo).decode("utf-8-sig", errors="replace"))
                        elif "ConditionSetup.tsv" in nname:
                            condition_setup = _parse_tsv_rows(nzf.read(ninfo).decode("utf-8-sig", errors="replace"))
                        elif "ExperimentSetupOverview" in nname and nname.endswith(".txt"):
                            experiment_setup = _parse_experiment_setup(nzf.read(ninfo).decode("utf-8-sig", errors="replace"))
                        elif "AnalysisLog.txt" in nname:
                            analysis_log_info = _parse_analysis_log(nzf.read(ninfo).decode("utf-8-sig", errors="replace"))
                        elif nname.endswith(".params"):
                            export_params = _parse_params(nzf.read(ninfo).decode("utf-8-sig", errors="replace"))
            except Exception:
                pass

    project_name = (metadata.get("name") or folder.name).strip()
    run_uuid = (metadata.get("processing_run_uuid") or "").strip()
    workflow_name = (metadata.get("workflow_template_name") or "dia-PASEF-LFQ Spectronaut Quant").strip()

    return _extract_from_parquet_table(
        pg_table,
        source_path=str(folder),
        source_kind="bps_dir",
        project_name=project_name,
        run_uuid=run_uuid,
        workflow_name=workflow_name,
        analysis_overview=analysis_overview,
        experiment_setup=experiment_setup,
        analysis_log_info=analysis_log_info,
        export_params=export_params,
        run_identifications=run_identifications,
        condition_setup=condition_setup,
        parquet_inventory=parquet_inventory,
    )


def _load_from_standalone_parquet(pq_path: Path, progress=lambda *_: None) -> SpectronautDataset:
    progress("reading", f"正在读取 Parquet 文件：{pq_path.name}…")
    table = pq.read_table(pq_path)
    # Check if sibling folder has Spectronaut metadata
    analysis_overview: dict[str, str] = {}
    experiment_setup: dict[str, Any] = {}
    analysis_log_info: dict[str, Any] = {}
    export_params: dict[str, Any] = {}
    run_identifications: list[dict[str, str]] = []
    condition_setup: list[dict[str, str]] = []
    metadata: dict[str, str] = {}

    for parent in (pq_path.parent, pq_path.parent.parent):
        meta_file = parent / "metadata.csv"
        if meta_file.is_file():
            rows = list(csv.DictReader(io.StringIO(meta_file.read_text(encoding="utf-8-sig", errors="replace"))))
            if rows:
                metadata = dict(rows[0])
            break
    for txt in pq_path.parent.glob("*"):
        if not txt.is_file() or txt.stat().st_size > 2_000_000:
            continue
        if "AnalysisOverview.txt" in txt.name:
            analysis_overview = _parse_kv_tsv(txt.read_text(encoding="utf-8-sig", errors="replace"))
        elif "RunIdentifications.tsv" in txt.name:
            run_identifications = _parse_tsv_rows(txt.read_text(encoding="utf-8-sig", errors="replace"))
        elif "ConditionSetup.tsv" in txt.name:
            condition_setup = _parse_tsv_rows(txt.read_text(encoding="utf-8-sig", errors="replace"))
        elif "ExperimentSetupOverview" in txt.name and txt.name.endswith(".txt"):
            experiment_setup = _parse_experiment_setup(txt.read_text(encoding="utf-8-sig", errors="replace"))
        elif "AnalysisLog.txt" in txt.name:
            analysis_log_info = _parse_analysis_log(txt.read_text(encoding="utf-8-sig", errors="replace"))
        elif txt.name.endswith(".params"):
            export_params = _parse_params(txt.read_text(encoding="utf-8-sig", errors="replace"))

    return _extract_from_parquet_table(
        table,
        source_path=str(pq_path),
        source_kind="parquet",
        project_name=(metadata.get("name") or pq_path.stem).strip(),
        run_uuid=(metadata.get("processing_run_uuid") or "").strip(),
        workflow_name=(metadata.get("workflow_template_name") or "Spectronaut Parquet Quant").strip(),
        analysis_overview=analysis_overview,
        experiment_setup=experiment_setup,
        analysis_log_info=analysis_log_info,
        export_params=export_params,
        run_identifications=run_identifications,
        condition_setup=condition_setup,
        parquet_inventory=[{"name": pq_path.name, "path": pq_path.name, "bytes": pq_path.stat().st_size}],
    )


def _load_from_delimited_table(path: Path, progress=lambda *_: None) -> SpectronautDataset:
    progress("reading", f"正在读取宽表矩阵：{path.name}…")
    delimiter = "\t" if path.suffix.lower() in {".tsv", ".txt"} else ","
    with path.open("r", encoding="utf-8-sig", errors="replace", newline="") as handle:
        reader = csv.reader(handle, delimiter=delimiter)
        header = next(reader, None)
        if not header:
            raise ValueError("表格为空，缺少表头。")
        rows = list(reader)

    import pyarrow as pa

    cols_data: dict[str, list[Any]] = {h: [] for h in header}
    for row in rows:
        padded = row + [""] * max(0, len(header) - len(row))
        for idx, h in enumerate(header):
            cols_data[h].append(padded[idx])

    arrays = {}
    for h, vals in cols_data.items():
        # Try numeric conversion for quantity columns
        nums = []
        numeric_ok = True
        non_empty = 0
        for v in vals:
            s = v.strip()
            if not s or s.upper() in {"NA", "N/A", "NAN", "NULL", "FILTERED"}:
                nums.append(None)
                continue
            non_empty += 1
            try:
                f = float(s)
                nums.append(f if math.isfinite(f) else None)
            except ValueError:
                numeric_ok = False
                break
        if numeric_ok and non_empty > 0 and not any(k in h.lower() for k in ("accession", "gene", "name", "description", "id", "organism")):
            arrays[h] = pa.array(nums, type=pa.float64())
        else:
            arrays[h] = pa.array(vals, type=pa.string())

    table = pa.table(arrays)
    return _extract_from_parquet_table(
        table,
        source_path=str(path),
        source_kind="table",
        project_name=path.stem,
        run_uuid="",
        workflow_name="Spectronaut Wide Table",
        analysis_overview={},
        experiment_setup={},
        analysis_log_info={},
        export_params={},
        run_identifications=[],
        condition_setup=[],
        parquet_inventory=[{"name": path.name, "path": path.name, "bytes": path.stat().st_size}],
    )


def load_spectronaut_source(path: str | Path, progress=lambda *_: None) -> SpectronautDataset:
    """Load any supported Spectronaut export (BPS .zip, extracted dir, .parquet, .tsv/.csv)."""
    p = Path(path).expanduser().resolve()
    if not p.exists():
        raise FileNotFoundError(f"输入路径不存在：{p}")
    if p.is_dir():
        return _load_from_bps_dir(p, progress=progress)
    ext = p.suffix.lower()
    if ext == ".zip":
        return _load_from_bps_zip(p, progress=progress)
    if ext == ".parquet":
        return _load_from_standalone_parquet(p, progress=progress)
    if ext in {".tsv", ".csv", ".txt"}:
        return _load_from_delimited_table(p, progress=progress)
    raise ValueError(f"不支持的文件类型：{p.suffix}。请选择 Bruker Spectronaut 导出 .zip、文件夹、.parquet 或 .tsv/.csv。")


def dataset_summary_payload(ds: SpectronautDataset, preview_rows: int = 25) -> dict[str, Any]:
    """Serialize lightweight UI inspection payload (samples, audit, preview rows)."""
    n_prev = min(preview_rows, len(ds.accessions))
    preview = []
    for i in range(n_prev):
        row = {
            "id": ds.protein_group_ids[i],
            "accession": ds.primary_accessions[i],
            "gene": ds.primary_genes[i],
            "description": ds.descriptions[i],
            "flag": "污染物" if ds.is_contaminant[i] else ("iRT内标" if ds.is_irt[i] else ("诱饵" if ds.is_decoy[i] else "正常")),
            "detected": int(np.sum(np.isfinite(ds.matrix[i]) & (ds.matrix[i] > 0))),
            "values": [
                None if not np.isfinite(ds.matrix[i, j]) else round(float(ds.matrix[i, j]), 2)
                for j in range(min(8, ds.matrix.shape[1]))
            ],
        }
        preview.append(row)

    samples = []
    per_sample = ds.upstream_audit.get("per_sample", [])
    for idx, col in enumerate(ds.raw_sample_columns):
        stats = per_sample[idx] if idx < len(per_sample) else {}
        samples.append({
            "index": idx,
            "column": col,
            "name": ds.sample_names[idx],
            "group": ds.suggested_groups[idx],
            "included": True,
            "detected": stats.get("detected", 0),
            "missing": stats.get("missing", 0),
            "completeness_pct": stats.get("completeness_pct", 0.0),
            "median": stats.get("median", 0.0),
            "warnings": stats.get("warnings", []),
        })

    return {
        "source_path": ds.source_path,
        "source_kind": ds.source_kind,
        "project_name": ds.project_name,
        "run_uuid": ds.run_uuid,
        "workflow_name": ds.workflow_name,
        "species": ds.species,
        "species_options": [
            {"latin": k, "cn": v["cn"], "taxid": v["taxid"]}
            for k, v in SPECIES_CATALOG.items()
        ],
        "total_proteins": len(ds.accessions),
        "total_samples": len(ds.raw_sample_columns),
        "samples": samples,
        "upstream_audit": ds.upstream_audit,
        "parquet_inventory": ds.parquet_inventory,
        "preview": preview,
        "preview_sample_names": ds.sample_names[:8],
    }
