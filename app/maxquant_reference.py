"""Read search FASTA headers and matching NCBI annotations, entirely locally.

Previous experimental pro/ace tables are not accepted as annotation sources.
"""
from __future__ import annotations
import csv
import gzip
import hashlib
import json
import re
from pathlib import Path, PureWindowsPath
from urllib.parse import unquote
from app.proteomics import CONFIG_DIR, PipelineError


def _open(path):
    return gzip.open(path,"rt",encoding="utf-8-sig") if str(path).lower().endswith(".gz") else Path(path).open(encoding="utf-8-sig")


def _check(event):
    if event is not None and event.is_set():raise PipelineError("MaxQuant 整理已取消。")


def search_reference(txt_dir):
    from app.resume_store import input_digest
    txt=Path(txt_dir)
    project=txt.parent.parent.parent if txt.parent.name=="combined" and txt.parent.parent.name=="results" else txt.parent.parent if txt.parent.name=="combined" else txt
    info={"fasta_file":"","reference_file":"","assembly":"","annotation_release":"","fasta_sha256":"","reference_match":""}
    manifest=project/"reference/source_manifest.json"
    if manifest.is_file():
        try:
            data=json.loads(manifest.read_text(encoding="utf-8-sig"))
            for key in ("combined_fasta","reference_fasta"):
                value=str(data.get(key,""));name=PureWindowsPath(value).name
                candidate=project/"reference"/name
                if candidate.is_file() and not info["fasta_file"]:info["fasta_file"]=str(candidate)
            name=str(data.get("reference_fasta",""))
            assembly=re.search(r"GCF_\d+\.\d+",name)
            release=re.search(r"(?:AR|release[_ -]?)(\d+)",name,re.I)
            if assembly:info["assembly"]=assembly.group()
            if release:info["annotation_release"]=release.group(1)
        except (ValueError,OSError):pass
    if not info["fasta_file"]:
        candidates=[p for p in (project/"reference").glob("*") if p.is_file() and p.suffix.lower() in (".fasta",".faa",".fa")]
        if len(candidates)==1:info["fasta_file"]=str(candidates[0])
    if info["fasta_file"]:
        info["fasta_sha256"]=input_digest(info["fasta_file"])
    bundled=CONFIG_DIR/"maxquant-reference"
    metadata=bundled/"reference.json"
    if metadata.is_file():
        record=json.loads(metadata.read_text(encoding="utf-8-sig"))
        compatible=record.get("compatible_fasta_sha256",[])
        verified=bool(info["fasta_sha256"]) and isinstance(compatible,list) and info["fasta_sha256"] in compatible
        if verified:
            for key in ("assembly","annotation_release"):
                if info[key] and info[key]!=record[key]:
                    raise PipelineError("搜索来源清单与已验证 FASTA 的参考版本不符，请核对搜索数据库。")
                info[key]=record[key]
        candidate=bundled/record["filename"]
        if candidate.is_file() and (info["assembly"],info["annotation_release"])==(record["assembly"],record["annotation_release"]):
            if input_digest(candidate)!=record["sha256"]:raise PipelineError("内置同版 NCBI 注释校验失败，请重新安装完整软件包。")
            info["reference_file"]=str(candidate)
            info["reference_match"]="verified_fasta_sha256" if verified else "source_manifest"
            if verified:
                info["reference_notice"]=f"已按搜索蛋白库内容校验，建议配对同版基因注释（{info['assembly']} / AR{info['annotation_release']}）；可展开更多设置核对。"
    return info


def fasta_annotations(path,event=None):
    """Return explicit header fields, not names guessed from protein products."""
    records={}
    if not path:return records
    with _open(path) as stream:
        for line in stream:
            _check(event)
            if not line.startswith(">"):continue
            header=line[1:].strip();token,_,description=header.partition(" ")
            if not token:raise PipelineError("FASTA 存在无 accession 的表头。")
            gene=""
            match=re.search(r"(?:\bGN=|\[gene=)([^\s\];]+)",description)
            if match:gene=match.group(1)
            else:
                loci=set(re.findall(r"\bLOC\d+\b",description))
                if len(loci)==1:gene=next(iter(loci))
            aliases=(token,token.split("|")[1]) if token.startswith(("sp|","tr|")) and len(token.split("|"))>=3 else (token,)
            for accession in aliases:
                value=(gene,description,header)
                if accession in records and records[accession]!=value:raise PipelineError("FASTA accession 重复且注释不一致："+accession)
                records[accession]=value
    if not records:raise PipelineError("FASTA 内没有有效蛋白表头。")
    return records


def _feature_rows(path, expected_assembly, required, event=None):
    with _open(path) as stream:
        header = [field.lstrip("# ") for field in next(csv.reader(stream, delimiter="\t"), [])]
        if not required <= set(header):
            raise PipelineError("NCBI feature table 缺少必要列：" + ", ".join(sorted(required - set(header))))
        for row in csv.DictReader(stream, fieldnames=header, delimiter="\t"):
            _check(event)
            if expected_assembly and row.get("assembly") and row["assembly"] != expected_assembly:
                raise PipelineError("注释表 assembly 与本次搜索来源不符：" + row["assembly"])
            yield row


def ncbi_gene_symbols(path, expected_assembly=""):
    """Yield explicit GeneID/symbol pairs, including genes without protein products."""
    for row in _feature_rows(path, expected_assembly, {"GeneID", "symbol"}):
        geneid = (row["GeneID"] or "").strip()
        symbol = (row["symbol"] or "").strip()
        if geneid and symbol:
            yield geneid, symbol


def ncbi_annotations(path,event=None,expected_assembly="", *, include_geneid=False):
    """Yield accession, official symbol, description from feature table/GFF3."""
    if not path:return
    path=Path(path)
    if not path.is_file():raise PipelineError("NCBI 同版注释文件不存在。")
    lower=path.name.lower()
    if lower.endswith((".xlsx",".xls",".csv")):
        raise PipelineError("请使用本次 FASTA 对应的 NCBI feature table 或 GFF3；不能复用旧 pro/ace 表。")
    if lower.endswith((".gff",".gff3",".gff.gz",".gff3.gz")):
        yield from _gff(path,event,expected_assembly,include_geneid);return
    required={"feature","product_accession","symbol"}
    emitted=0
    for row in _feature_rows(path,expected_assembly,required,event):
        if row.get("feature")!="CDS":continue
        accession=(row.get("product_accession") or "").strip()
        if not accession:continue
        emitted+=1
        record=(accession,(row.get("symbol") or "").strip(),(row.get("name") or "").strip())
        yield (*record,(row.get("GeneID") or "").strip()) if include_geneid else record
    if not emitted:raise PipelineError("NCBI feature table 没有带蛋白编号的 CDS。")


def _gff(path,event,assembly,include_geneid=False):
    nodes={};proteins=[]
    with _open(path) as stream:
        for number,line in enumerate(stream,1):
            _check(event)
            if line.startswith("##FASTA"):break
            if line.startswith("#"):
                if assembly and "genome-build-accession" in line and assembly not in line:raise PipelineError("GFF assembly 与本次搜索不符。")
                continue
            fields=line.rstrip("\r\n").split("\t")
            if not line.strip():continue
            if len(fields)!=9:raise PipelineError(f"GFF 第{number}行不是9列。")
            if fields[2] not in ("gene","pseudogene","mRNA","transcript","CDS"):continue
            attributes={k:unquote(v) for part in fields[8].split(";") if "=" in part for k,_,v in (part.partition("="),)}
            gene=attributes.get("gene") or attributes.get("gene_name") or (attributes.get("Name","") if fields[2] in ("gene","pseudogene") else "")
            parents=tuple(attributes.get("Parent","").split(","))
            geneids=tuple(re.findall(r"(?:^|,)GeneID:([^,]+)",attributes.get("Dbxref","")))
            if attributes.get("ID"):nodes[attributes["ID"]]=(gene,parents,geneids)
            if fields[2]=="CDS":
                accession=attributes.get("protein_id","")
                if not accession and re.fullmatch(r"(?:[A-Z]{2}_\d+(?:\.\d+)?)",attributes.get("Name","")):accession=attributes["Name"]
                if accession:proteins.append((accession,gene,parents,attributes.get("product",""),geneids))
    if not proteins:raise PipelineError("GFF 没有可识别的 protein_id。")
    for accession,gene,parents,description,geneids in proteins:
        # GeneID is read only from explicit Dbxref links, never from LOC/Name.
        pending=list(parents);seen=set();ids=set(geneids)
        while pending:
            parent=pending.pop()
            if parent in seen:continue
            seen.add(parent);_,up,values=nodes.get(parent,("",(),()))
            ids.update(values);pending.extend(up)
        if gene:
            for value in sorted(ids) or [""]:
                yield (accession,gene,description,value) if include_geneid else (accession,gene,description)
                if not include_geneid:break
            continue
        pending=list(parents);seen=set();symbols=set()
        while pending:
            parent=pending.pop()
            if parent in seen:continue
            seen.add(parent);symbol,up,_=nodes.get(parent,("",(),()))
            if symbol:symbols.add(symbol)
            else:pending.extend(up)
        for symbol in sorted(symbols) or [""]:
            for value in sorted(ids) or [""]:
                yield (accession,symbol,description,value) if include_geneid else (accession,symbol,description)
                if not include_geneid:break
