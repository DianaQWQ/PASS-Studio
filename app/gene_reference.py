"""Species-scoped public reference readers for conservative gene annotation.

The online request contains only a public taxonomy identifier. Experimental
gene names and protein accessions are never sent to a remote service.
"""

from __future__ import annotations

import csv
import json
import re
import threading
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path

from app.proteomics import PipelineError


REFERENCE_FIELDS = (
    "tax_id", "gene_id", "symbol", "synonyms", "description",
    "protein_accession", "source",
)
NCBI_DATASETS = "https://api.ncbi.nlm.nih.gov/datasets/v2/gene/taxon/{taxid}/dataset_report"
REFSEQ_PATTERN = re.compile(r"(?<![A-Za-z0-9])(?:AP|NP|XP|YP|WP|ZP)_\d+(?:\.\d+)?(?![A-Za-z0-9.])")


@dataclass(frozen=True)
class GeneReference:
    tax_id: str
    gene_id: str
    symbol: str
    synonyms: tuple[str, ...] = ()
    description: str = ""
    protein_accession: tuple[str, ...] = ()
    source: str = ""


def check_cancelled(event: threading.Event | None) -> None:
    if event is not None and event.is_set():
        raise PipelineError("基因注释已取消；未完成的输出不能用于后续分析。")


def _text(value: object) -> str:
    return "" if value is None else str(value).strip()


def _multiple(value: object) -> tuple[str, ...]:
    if isinstance(value, (list, tuple)):
        return tuple(dict.fromkeys(_text(item) for item in value if _text(item)))
    return tuple(dict.fromkeys(part.strip() for part in re.split(r"[;|]", _text(value)) if part.strip()))


def _field(value: dict, snake: str, camel: str) -> object:
    return value.get(snake, value.get(camel, ""))


def _json_records(value: object, source: str) -> list[GeneReference]:
    if not isinstance(value, dict):
        return []
    if isinstance(value.get("reports"), list):
        return [record for report in value["reports"] for record in _json_records(report, source)]
    gene = value.get("gene", value)
    if not isinstance(gene, dict):
        return []
    gene_id = _text(_field(gene, "gene_id", "geneId"))
    tax_id = _text(_field(gene, "tax_id", "taxId"))
    if not gene_id.isdigit() or not tax_id.isdigit():
        return []
    # Protein accessions must come from explicit transcript/protein metadata.
    accessions: list[str] = []
    for transcript in gene.get("transcripts", []):
        if not isinstance(transcript, dict):
            continue
        protein = transcript.get("protein", {})
        proteins = protein if isinstance(protein, list) else [protein]
        for item in proteins:
            if isinstance(item, dict):
                accession = _text(_field(item, "accession_version", "accessionVersion"))
                if accession:
                    accessions.append(accession)
    accessions.extend(_multiple(_field(gene, "protein_accession", "proteinAccession")))
    return [GeneReference(
        tax_id, gene_id, _text(gene.get("symbol")),
        _multiple(gene.get("synonyms")), _text(gene.get("description")),
        tuple(dict.fromkeys(accessions)), source,
    )]


def _parse_json_text(raw: str, source: str) -> list[GeneReference]:
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        records: list[GeneReference] = []
        for number, line in enumerate(raw.splitlines(), 1):
            if not line.strip():
                continue
            try:
                records.extend(_json_records(json.loads(line), source))
            except json.JSONDecodeError as exc:
                raise PipelineError(f"参考 JSONL 第 {number} 行不是有效 JSON。") from exc
        return records
    if isinstance(value, list):
        return [item for record in value for item in _json_records(record, source)]
    return _json_records(value, source)


def read_reference(path: str | Path, cancel_event: threading.Event | None = None) -> list[GeneReference]:
    """Read an NCBI dataset JSONL/ZIP or the documented normalized CSV."""
    check_cancelled(cancel_event)
    reference = Path(path).expanduser().resolve()
    if not reference.is_file():
        raise PipelineError("注释参考文件不存在。")
    try:
        if reference.suffix.lower() == ".csv":
            with reference.open(encoding="utf-8-sig", newline="") as handle:
                reader = csv.DictReader(handle)
                missing = set(REFERENCE_FIELDS[:-1]) - set(reader.fieldnames or ())
                if missing:
                    raise PipelineError("参考 CSV 缺少列：" + ", ".join(sorted(missing)))
                records = []
                for number, row in enumerate(reader, 2):
                    check_cancelled(cancel_event)
                    tax_id, gene_id = _text(row.get("tax_id")), _text(row.get("gene_id"))
                    if not tax_id.isdigit() or not gene_id.isdigit():
                        raise PipelineError(f"参考 CSV 第 {number} 行的 tax_id/gene_id 必须为整数。")
                    records.append(GeneReference(
                        tax_id, gene_id, _text(row.get("symbol")),
                        _multiple(row.get("synonyms")), _text(row.get("description")),
                        _multiple(row.get("protein_accession")),
                        _text(row.get("source")) or f"local-reference:{reference.name}",
                    ))
        elif reference.suffix.lower() == ".zip":
            with zipfile.ZipFile(reference) as archive:
                names = [name for name in archive.namelist() if Path(name).name in {"data_report.jsonl", "gene_data.jsonl"}]
                if not names:
                    raise PipelineError("参考 ZIP 内没有 NCBI gene_data.jsonl 或 data_report.jsonl。")
                records = []
                for name in names:
                    check_cancelled(cancel_event)
                    if archive.getinfo(name).file_size > 512 * 1024 * 1024:
                        raise PipelineError("参考 JSONL 超过 512 MB，请先导出规范 CSV。")
                    records.extend(_parse_json_text(archive.read(name).decode("utf-8-sig"), "NCBI Datasets:" + reference.name))
        elif reference.suffix.lower() in {".json", ".jsonl"}:
            records = _parse_json_text(reference.read_text(encoding="utf-8-sig"), "NCBI Datasets:" + reference.name)
        else:
            raise PipelineError("参考文件支持规范 CSV、NCBI JSON/JSONL 或 Datasets ZIP。")
    except (OSError, UnicodeError, zipfile.BadZipFile) as exc:
        raise PipelineError(f"无法读取注释参考：{exc}") from exc
    if not records:
        raise PipelineError("参考文件没有包含有效 TaxID 和 GeneID 的基因记录。")
    return records


def download_species_reference(
    taxonomy_id: str,
    cancel_event: threading.Event | None = None,
) -> list[GeneReference]:
    """Download full species metadata using a public TaxID only, with pagination."""
    if not taxonomy_id.isdigit() or int(taxonomy_id) <= 0:
        raise PipelineError("NCBI Taxonomy ID 必须是正整数。")
    records: list[GeneReference] = []
    token = ""
    seen_tokens: set[str] = set()
    expected_total: int | None = None
    while True:
        check_cancelled(cancel_event)
        query = {"page_size": "1000"}
        if token:
            query["page_token"] = token
        url = NCBI_DATASETS.format(taxid=taxonomy_id) + "?" + urllib.parse.urlencode(query)
        request = urllib.request.Request(url, headers={
            "Accept": "application/json", "User-Agent": "ProMS-PASS/gene-reference",
        })
        try:
            with urllib.request.urlopen(request, timeout=45) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise PipelineError("无法下载 NCBI 整物种参考；请稍后重试，或选择本地参考 CSV/JSONL。实验数据未上传。") from exc
        check_cancelled(cancel_event)
        if not isinstance(payload, dict) or not isinstance(payload.get("reports", []), list):
            raise PipelineError("NCBI 参考返回格式不正确。")
        if expected_total is None:
            try:
                expected_total = int(payload.get("total_count", 0))
            except (ValueError, TypeError) as exc:
                raise PipelineError("NCBI 参考总数无法解析。") from exc
        reports = payload.get("reports", [])
        parsed = _json_records(payload, "NCBI Datasets v2; TaxID=" + taxonomy_id)
        if len(parsed) != len(reports):
            raise PipelineError("NCBI 部分参考缺少 TaxID/GeneID，无法完成严格核验。")
        records.extend(parsed)
        token = _text(payload.get("next_page_token"))
        if not token:
            break
        if token in seen_tokens or not reports:
            raise PipelineError("NCBI 参考分页异常；未生成完成结果。")
        seen_tokens.add(token)
    if not records or (expected_total and len(records) != expected_total):
        raise PipelineError("NCBI 整物种参考为空或下载数量不完整。")
    if any(item.tax_id != taxonomy_id for item in records):
        raise PipelineError("NCBI 返回了不同 TaxID 的记录；未生成完成结果。")
    return records


def write_reference(path: Path, records: list[GeneReference]) -> None:
    with path.open("x", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=REFERENCE_FIELDS)
        writer.writeheader()
        for record in records:
            writer.writerow({
                "tax_id": record.tax_id, "gene_id": record.gene_id,
                "symbol": record.symbol, "synonyms": ";".join(record.synonyms),
                "description": record.description,
                "protein_accession": ";".join(record.protein_accession),
                "source": record.source,
            })
