"""Stream MaxQuant evidence into traceable peptide detail worksheets.

Evidence rows remain observations; intensities are never distributed among
candidate proteins. Missing scores remain missing, not zero or confident hits.
"""
from __future__ import annotations

import csv
import math
import re
import time
import sys
from collections import Counter
from functools import lru_cache
from pathlib import Path

from openpyxl.cell import WriteOnlyCell
from openpyxl.cell.cell import ERROR_CODES
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from app.proteomics import PipelineError
from app.maxquant_flags import is_decoy

MAX_DATA_ROWS = 1_048_575  # Excel row limit minus the header.
HEADERS = (
    "ID", "Sequence", "Length", "Modifications", "Modified sequence",
    "Protein accession", "Protein description", "Gene name (reference)",
    "Charge", "m/z", "Mass error [ppm]", "PEP", "Score", "Experiment",
    "Intensity", "Unique (Groups)", "Unique (Proteins)", "All protein accessions",
    "Leading proteins", "Leading razor protein", "Protein group IDs", "Peptide ID",
    "Raw file", "Source experiment", "Acetyl (K)", "Acetyl (K) Probabilities",
    "Source row", "Protein accession source",
    "Type", "鉴定方式", "修饰序列空缺原因",
)
REQUIRED_EVIDENCE = {
    "id", "Sequence", "Length", "Proteins", "Charge", "m/z", "Mass error [ppm]",
    "PEP", "Score", "Experiment", "Intensity",
}
REQUIRED_PEPTIDES = {"id", "Sequence", "Unique (Groups)", "Unique (Proteins)"}
_FONT = Font(name="Arial", bold=True, color="FFFFFF")
_FILL = PatternFill("solid", fgColor="284A72")
_ILLEGAL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _cancel(event):
    if event is not None and event.is_set():
        raise PipelineError("MaxQuant 肽段明细整理已取消。")


def literal_cell(sheet, value, *, header=False):
    if isinstance(value, str):
        if len(value) > 32767 or _ILLEGAL.search(value):
            raise PipelineError("工作表文本超过 Excel 单元格长度限制或包含非法控制字符；未截断原始信息。")
    cell = WriteOnlyCell(sheet, value=value)
    if isinstance(value, str):
        cell.data_type = "s"
    if header:
        cell.font = _FONT
        cell.fill = _FILL
    return cell


def _stream_value(sheet, value):
    # Let write-only append bind ordinary scalars once instead of passing a Cell
    # through its exception-based Cell conversion. Never reuse coordinate cells.
    if isinstance(value, str):
        if len(value) > 32767 or _ILLEGAL.search(value):
            raise PipelineError("工作表文本超过 Excel 单元格长度限制或包含非法控制字符；未截断原始信息。")
        if value.startswith('=') or value in ERROR_CODES:
            return literal_cell(sheet, value)
    elif value is None:
        # Preserve explicit blank cells, including their numeric type in OOXML.
        return literal_cell(sheet, value)
    return value


def _read(path, required, event):
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, delimiter="\t")
        fields = reader.fieldnames or []
        if not fields or len(fields) != len(set(fields)) or any(not x for x in fields):
            raise PipelineError(f"{Path(path).name} 表头为空或重复。")
        missing = required - set(fields)
        if missing:
            raise PipelineError(f"{Path(path).name} 缺少肽段明细必要列：" + "、".join(sorted(missing)))
        for number, row in enumerate(reader, 2):
            _cancel(event)
            if None in row or any(v is None for v in row.values()):
                raise PipelineError(f"{Path(path).name} 第{number}行列数与表头不同。")
            if any(row.values()):
                yield number, row


def _numeric(raw, field, row, *, integer=False, signed=False, positive=False, probability=False):
    text = str(raw if raw is not None else "").strip()
    if text.upper() in ("", "NA", "N/A") or (field in ("PEP", "Score", "Mass error [ppm]") and text.upper() == "NAN"):
        return None
    try:
        value = float(text)
    except (ValueError, TypeError) as exc:
        raise PipelineError(f"evidence 第{row}行 {field} 不是数字。") from exc
    if (not math.isfinite(value) or (not signed and value < 0)
            or (integer and not value.is_integer()) or (positive and value <= 0)
            or (probability and value > 1)):
        raise PipelineError(f"evidence 第{row}行 {field} 超出允许范围或不是有限数字。")
    return int(value) if integer else value


def _unique(raw, row, field):
    value = str(raw or "").strip().casefold()
    if value in ("", "na", "n/a"):
        return None
    if value in ("yes", "+", "true", "1"):
        return "yes"
    if value in ("no", "-", "false", "0"):
        return "no"
    raise PipelineError(f"peptides 第{row}行 {field} 不是有效的唯一性标志。")


def _split(text):
    return tuple(dict.fromkeys(x.strip() for x in str(text or "").split(";") if x.strip()))


def _sequence_provenance(row, counts):
    """Explain source blanks without reconstructing a PTM position or sequence."""
    raw_type = row.get("Type") or None
    kind = str(raw_type or "").strip().upper()
    if kind == "MATCH" or kind.endswith("-MATCH"):
        category, label = "match", "匹配转移（MATCH）"
    elif kind in ("MSMS", "SECPEP") or kind.endswith(("-MSMS", "-SECPEP")):
        category, label = "msms", "MS/MS直接鉴定"
    elif kind:
        category, label = "unknown", "其他鉴定类型（见Type）"
    else:
        category, label = "unknown", "源表未提供鉴定类型"
    counts["identification_" + category] += 1
    missing_reason = None
    if not str(row.get("Modified sequence") or "").strip():
        counts["missing_modified_sequence"] += 1
        counts["missing_modified_sequence_" + category] += 1
        if "Modified sequence" not in row:
            counts["missing_modified_sequence_column"] += 1
            missing_reason = "源表缺少 Modified sequence 列；未推断或补写修饰序列"
        elif category == "match":
            missing_reason = "匹配转移记录的原始修饰序列为空；空白不代表未修饰"
        elif category == "msms":
            missing_reason = "MS/MS鉴定记录的原始修饰序列为空，需回查原始结果"
        else:
            missing_reason = "原始修饰序列为空，鉴定类型未明确；空白不代表未修饰"
    return raw_type, label, missing_reason


class PeptideDetails:
    """Reopen a snapshotted source stream for each output workbook."""
    def __init__(self, evidence, peptides, mapping, options, annotation, event=None):
        self.evidence = Path(evidence) if evidence else None
        self.peptides = Path(peptides) if peptides else None
        self.mapping = dict(mapping)
        self.options = options
        self.annotation = lru_cache(maxsize=1024)(annotation)
        self._split_cached = lru_cache(maxsize=1024)(_split)
        self.export_timings = []
        self.event = event
        self.index = {}
        self.warnings = []
        self.summary = {}
        if self.evidence is None:
            self.warnings.append("未找到 evidence.txt，Peptide_quant 仅包含表头；本次不能提供肽段明细，请补齐原始输出后重新整理。")
        elif self.peptides is None:
            self.warnings.append("未找到 peptides.txt，已输出 evidence 肽段记录；两种 Unique 标志留空，不据此推断唯一归属。")
        if self.evidence is not None and self.peptides is not None:
            for number, row in _read(self.peptides, REQUIRED_PEPTIDES, event):
                identifier = row["id"].strip()
                if not identifier or identifier in self.index:
                    raise PipelineError(f"peptides 第{number}行 id 为空或重复。")
                self.index[identifier] = (
                    row["Sequence"], _unique(row["Unique (Groups)"], number, "Unique (Groups)"),
                    _unique(row["Unique (Proteins)"], number, "Unique (Proteins)"),
                )

    def _rows(self, counts):
        if self.evidence is None:
            return
        required = REQUIRED_EVIDENCE | ({"Peptide ID"} if self.peptides else set())
        for number, row in _read(self.evidence, required, self.event):
            counts["input"] += 1
            experiment = row["Experiment"].strip()
            if experiment not in self.mapping:
                counts["excluded_sample"] += 1
                continue
            reasons = []
            if self.options["remove_reverse"] == "true" and is_decoy(row):
                reasons.append("reverse")
            if self.options["remove_contaminants"] == "true" and row.get("Potential contaminant", row.get("Contaminant")) == "+":
                reasons.append("contaminant")
            if reasons:
                counts["excluded_flag"] += 1
                for reason in reasons:
                    counts["excluded_" + reason] += 1
                continue
            identifier = row["id"].strip()
            if not identifier or not row["Sequence"].strip():
                raise PipelineError(f"evidence 第{number}行 id 或 Sequence 为空。")
            proteins = self._members(row["Proteins"])
            selected, chosen_from = "", ""
            for field in ("Leading razor protein", "Leading proteins", "Proteins"):
                members = self._members(row.get(field))
                if members:
                    selected, chosen_from = members[0], field
                    break
            if not selected or selected not in proteins:
                raise PipelineError(f"evidence 第{number}行代表蛋白不在 Proteins 候选成员中。")
            peptide_id = str(row.get("Peptide ID", "")).strip()
            unique_groups, unique_proteins = None, None
            if self.peptides is not None:
                if not peptide_id or peptide_id not in self.index:
                    raise PipelineError(f"evidence 第{number}行 Peptide ID 未在 peptides.txt 的 id 中找到。")
                sequence, unique_groups, unique_proteins = self.index[peptide_id]
                if sequence != row["Sequence"]:
                    raise PipelineError(f"evidence 第{number}行与 peptides 的 Sequence 不一致。")
            gene, description = self.annotation(selected)
            quality = {field: _numeric(row.get(field), field, number,
                        integer=field in ("Length", "Charge", "Acetyl (K)"),
                        positive=field in ("Length", "Charge", "m/z"),
                        signed=field == "Mass error [ppm]", probability=field == "PEP")
                       for field in ("Length", "Charge", "m/z", "Mass error [ppm]", "PEP", "Score", "Intensity", "Acetyl (K)")}
            for field in ("PEP", "Score", "Intensity", "Mass error [ppm]"):
                if quality[field] is None:
                    counts["missing_" + field.casefold().replace(" ", "_").replace("[ppm]", "ppm")] += 1
            if unique_groups == "no":
                counts["non_unique_groups"] += 1
            if unique_proteins == "no":
                counts["non_unique_proteins"] += 1
            if len(proteins) > 1:
                counts["multiple_candidate_proteins"] += 1
            provenance = _sequence_provenance(row, counts)
            counts["output"] += 1
            values = (
                identifier, row["Sequence"], quality["Length"], row.get("Modifications") or None,
                row.get("Modified sequence") or None, selected, description or None, gene or None,
                quality["Charge"], quality["m/z"], quality["Mass error [ppm]"], quality["PEP"], quality["Score"],
                self.mapping[experiment], quality["Intensity"], unique_groups, unique_proteins,
                row["Proteins"], row.get("Leading proteins") or None,
                row.get("Leading razor protein") or None, row.get("Protein group IDs") or None,
                peptide_id or None, row.get("Raw file") or None, experiment,
                quality["Acetyl (K)"], row.get("Acetyl (K) Probabilities") or None,
                number, chosen_from, *provenance,
            )
            yield values

    def _members(self, value):
        # Limit both entry count and retained key length; unusually long source
        # lists still undergo the original parsing and Excel validation.
        if isinstance(value, str) and len(value) <= 4096:
            return self._split_cached(value)
        return _split(value)

    def append_to(self, book):
        from app.runtime_progress import emit
        from app.david_timing import span, _SESSION
        emit('流式导出肽段明细（读取与写入交错累计）', 'app.maxquant_peptides.append_to')
        counts = Counter()
        names = []
        sheet = None
        written = 0

        def create_sheet():
            name = "Peptide_quant" if not names else f"Peptide_quant_{len(names) + 1}"
            names.append(name)
            result = book.create_sheet(name)
            result.freeze_panes = "F2"
            result.row_dimensions[1].height = 30
            for column, width in (("A", 12), ("B", 32), ("D", 28), ("E", 42), ("F", 25),
                                  ("G", 48), ("H", 24), ("N", 20), ("R", 58), ("S", 38),
                                  ("T", 27), ("W", 25), ("X", 25), ("Z", 45), ("AB", 24),
                                  ("AC", 25), ("AD", 27), ("AE", 66)):
                result.column_dimensions[column].width = width
            result.append([literal_cell(result, value, header=True) for value in HEADERS])
            return result

        read_seconds = write_seconds = 0.0
        started = time.perf_counter()
        with span('步骤', '肽段明细流式读取与写入（交错累计）', location='app.maxquant_peptides.append_to'):
            try:
                tick = time.perf_counter()
                try: sheet = create_sheet()
                finally: write_seconds += time.perf_counter() - tick
                iterator = iter(self._rows(counts))
                while True:
                    tick = time.perf_counter()
                    try: values = next(iterator)
                    except StopIteration: break
                    finally: read_seconds += time.perf_counter() - tick
                    tick = time.perf_counter()
                    try:
                        _cancel(self.event)
                        if written >= MAX_DATA_ROWS:
                            sheet.auto_filter.ref = f"A1:{get_column_letter(len(HEADERS))}{written + 1}"
                            sheet = create_sheet()
                            written = 0
                        sheet.append([_stream_value(sheet, value) for value in values])
                        written += 1
                    finally: write_seconds += time.perf_counter() - tick
                    if counts['output'] % 10000 == 0:
                        emit(f"已写入 {counts['output']:,} 条肽段观测；读取处理累计 {read_seconds:.1f}秒，单元格及写入累计 {write_seconds:.1f}秒", 'app.maxquant_peptides.append_to')
            finally:
                status = 'cancelled' if self.event is not None and self.event.is_set() else 'failed' if sys.exc_info()[0] else 'complete'
                timing = dict(read_process_seconds=read_seconds, cell_write_seconds=write_seconds,
                              stream_seconds=time.perf_counter()-started, status=status)
                self.export_timings.append(timing)
                session = _SESSION.get()
                if session is not None:
                    session.write(f'肽段流式分段累计 状态={status} evidence读取及行处理={read_seconds:.6f}s 单元格构造及工作表写入={write_seconds:.6f}s；两项互斥，包含于流式步骤；不含后续工作簿压缩保存，不与父步骤相加。')
        _cancel(self.event)
        sheet.auto_filter.ref = f"A1:{get_column_letter(len(HEADERS))}{written + 1}"
        counts.setdefault("input", 0)
        counts.setdefault("output", 0)
        summary = {"schema_version": 2, "available": self.evidence is not None,
                   "unique_reference_available": self.peptides is not None and self.evidence is not None,
                   "worksheets": names, "columns": HEADERS, "counts": dict(counts),
                   "representative_policy": "first Leading razor protein; then first Leading proteins; then first Proteins; retain all candidates",
                   "unique_join": "evidence.Peptide ID equals peptides.id; Sequence must match",
                   "filter_policy": "selected experiments; evidence row Reverse/Decoy/Potential contaminant only; either Reverse or Decoy marks a decoy row; independent of main-sheet filters",
                   "intensity_policy": "raw evidence Intensity; missing remains blank; no allocation, normalization, correction or deduplication",
                   "sequence_policy": "Modified sequence is source text; never filled or reconstructed; appended Type, identification label and missing reason explain source blanks",
                   "experiment_mapping": self.mapping}
        if self.summary and self.summary != summary:
            raise PipelineError("两份工作簿的肽段明细不一致，请核对输入快照。")
        self.summary = summary
        return summary
