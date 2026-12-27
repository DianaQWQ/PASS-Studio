"""Functional enrichment (STRING / g:Profiler / DAVID SOAP / Local import) & STRING PPI.

Zero external dependencies beyond Python stdlib + NumPy; gracefully degrades when offline.
"""

from __future__ import annotations

import csv
import http.cookiejar
import json
import math
import os
import re
import ssl
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from spectronaut_io import SPECIES_CATALOG


USER_AGENT = "SpectronautPASS/2.0"
STRING_ENRICH_URL = "https://string-db.org/api/json/enrichment"
STRING_NETWORK_URL = "https://string-db.org/api/json/network"
GPROFILER_URL = "https://biit.cs.ut.ee/gprofiler/api/gost/profile/"
DAVID_SOAP_URL = (
    "https://davidbioinformatics.nih.gov/webservice/services/"
    "DAVIDWebService.DAVIDWebServiceHttpSoap11Endpoint/"
)
SOAP_NS = "http://schemas.xmlsoap.org/soap/envelope/"
DAVID_NS = "http://service.session.sample"


def _build_opener(connection_mode: str = "system") -> urllib.request.OpenerDirector:
    handlers: list[Any] = [urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())]
    if connection_mode == "direct":
        handlers.append(urllib.request.ProxyHandler({}))
    return urllib.request.build_opener(*handlers)


def load_saved_david_email() -> str:
    """Reuse saved local ProMS PASS DAVID email preference if available."""
    base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData/Local"))
    for rel in ("ProMS PASS/user-preferences.json", "Spectronaut PASS/user-preferences.json"):
        p = base / rel
        if p.is_file():
            try:
                data = json.loads(p.read_text(encoding="utf-8-sig"))
                email = str(data.get("david_email") or "").strip()
                if email:
                    return email
            except Exception:
                pass
    return ""


def _clean_genes(genes: list[str], limit: int = 2000) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for raw in genes:
        if not raw:
            continue
        token = str(raw).split(";")[0].strip()
        if not token or token.upper() in {"NA", "N/A", "NONE", "NULL"}:
            continue
        key = token.casefold()
        if key not in seen:
            seen.add(key)
            out.append(token)
            if len(out) >= limit:
                break
    return out


# ---------------------------------------------------------------------------
# Backend 1: STRING Functional Enrichment (GO BP/CC/MF + KEGG, free, no auth)
# ---------------------------------------------------------------------------

def _query_string_enrichment(
    genes: list[str],
    species_taxid: int,
    *,
    background_genes: list[str] | None = None,
    connection_mode: str = "system",
    timeout: int = 40,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    clean = _clean_genes(genes, limit=1800)
    if len(clean) < 2:
        return [], [], {"engine": "STRING", "submitted": len(clean), "note": "候选基因少于 2 个，跳过富集"}

    payload: dict[str, Any] = {
        "identifiers": "\r".join(clean),
        "species": str(species_taxid),
        "caller_identity": "SpectronautPASS",
    }
    bg_used = "STRING 物种全基因组背景"
    # STRING custom background requires STRING IDs or gene symbols; keep whole-genome default for reliability
    # unless explicitly small/mapped, because STRING /enrichment rejects >2000 background symbols cleanly.
    data = urllib.parse.urlencode(payload).encode("utf-8")
    req = urllib.request.Request(
        STRING_ENRICH_URL,
        data=data,
        headers={"User-Agent": USER_AGENT, "Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    opener = _build_opener(connection_mode)
    with opener.open(req, timeout=timeout) as resp:
        raw_rows = json.loads(resp.read().decode("utf-8", errors="replace"))

    cat_map = {"Process": "BP", "Component": "CC", "Function": "MF", "KEGG": "KEGG"}
    # Estimate genome background size from max(number_of_genes_in_background) or standard proteome ~20000
    bg_total = 20000
    for r in raw_rows:
        bg_hit = int(r.get("number_of_genes_in_background") or 0)
        if bg_hit > bg_total:
            bg_total = bg_hit
    list_total = len(clean)

    go_rows: list[dict[str, Any]] = []
    kegg_rows: list[dict[str, Any]] = []
    for r in raw_rows:
        cat = cat_map.get(str(r.get("category") or ""))
        if not cat:
            continue
        count = int(r.get("number_of_genes") or 0)
        pop_hits = int(r.get("number_of_genes_in_background") or 0)
        pval = float(r.get("p_value") if r.get("p_value") is not None else 1.0)
        fdr = float(r.get("fdr") if r.get("fdr") is not None else pval)
        if count <= 0:
            continue
        # Fold enrichment = (count / list_total) / (pop_hits / bg_total)
        fe = ((count / max(1, list_total)) / (pop_hits / max(1, bg_total))) if pop_hits > 0 else 1.0
        members = r.get("preferredNames") or r.get("inputGenes") or []
        if isinstance(members, list):
            member_str = "; ".join(str(x) for x in members)
        else:
            member_str = str(members)
        rec = {
            "category": cat,
            "term_id": str(r.get("term") or "").strip(),
            "term_name": str(r.get("description") or r.get("term") or "").strip(),
            "count": count,
            "list_total": list_total,
            "pop_hits": pop_hits,
            "pop_total": bg_total,
            "p_value": pval,
            "p_adjust": fdr,
            "fold_enrichment": round(fe, 4),
            "genes": member_str,
        }
        if cat == "KEGG":
            kegg_rows.append(rec)
        else:
            go_rows.append(rec)

    go_rows.sort(key=lambda x: (x["p_adjust"], x["p_value"], -x["count"]))
    kegg_rows.sort(key=lambda x: (x["p_adjust"], x["p_value"], -x["count"]))
    meta = {
        "engine": "STRING v12.5",
        "species_taxid": species_taxid,
        "submitted": list_total,
        "background": bg_used,
        "go_total": len(go_rows),
        "kegg_total": len(kegg_rows),
    }
    return go_rows, kegg_rows, meta


# ---------------------------------------------------------------------------
# Backend 2: g:Profiler REST API (free, no auth)
# ---------------------------------------------------------------------------

def _query_gprofiler_enrichment(
    genes: list[str],
    species_latin: str,
    *,
    background_genes: list[str] | None = None,
    connection_mode: str = "system",
    timeout: int = 35,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    clean = _clean_genes(genes, limit=2000)
    if len(clean) < 2:
        return [], [], {"engine": "g:Profiler", "submitted": len(clean), "note": "候选基因少于 2 个"}
    org = (SPECIES_CATALOG.get(species_latin) or {}).get("gprofiler") or "mmusculus"
    body: dict[str, Any] = {
        "organism": org,
        "query": clean,
        "sources": ["GO:BP", "GO:CC", "GO:MF", "KEGG"],
        "user_threshold": 1.0,
        "significance_threshold_method": "fdr",
        "no_evidences": False,
        "all_results": True,
    }
    bg_label = "g:Profiler 注释全基因组背景"
    if background_genes and len(background_genes) >= len(clean):
        bg_clean = _clean_genes(background_genes, limit=15000)
        body["domain_scope"] = "custom"
        body["background"] = bg_clean
        bg_label = f"本次可比较蛋白自定义背景（{len(bg_clean)} 基因）"

    req = urllib.request.Request(
        GPROFILER_URL,
        data=json.dumps(body).encode("utf-8"),
        headers={"User-Agent": USER_AGENT, "Content-Type": "application/json"},
        method="POST",
    )
    opener = _build_opener(connection_mode)
    with opener.open(req, timeout=timeout) as resp:
        payload = json.loads(resp.read().decode("utf-8", errors="replace"))

    cat_map = {"GO:BP": "BP", "GO:CC": "CC", "GO:MF": "MF", "KEGG": "KEGG"}
    go_rows: list[dict[str, Any]] = []
    kegg_rows: list[dict[str, Any]] = []
    query_names = payload.get("meta", {}).get("genes_metadata", {}).get("query", {}).get("query_1", {}).get("ensgs", [])
    for r in payload.get("result", []):
        cat = cat_map.get(str(r.get("source") or ""))
        if not cat:
            continue
        count = int(r.get("intersection_size") or 0)
        q_size = int(r.get("query_size") or len(clean))
        t_size = int(r.get("term_size") or 0)
        d_size = int(r.get("effective_domain_size") or 20000)
        pval = float(r.get("p_value") if r.get("p_value") is not None else 1.0)
        if count <= 0:
            continue
        fe = ((count / max(1, q_size)) / (t_size / max(1, d_size))) if t_size > 0 else 1.0
        intersections = r.get("intersections") or []
        members = []
        for idx, ev in enumerate(intersections):
            if ev and idx < len(clean):
                members.append(clean[idx])
        rec = {
            "category": cat,
            "term_id": str(r.get("native") or "").strip(),
            "term_name": str(r.get("name") or "").strip(),
            "count": count,
            "list_total": q_size,
            "pop_hits": t_size,
            "pop_total": d_size,
            "p_value": pval,
            "p_adjust": pval,
            "fold_enrichment": round(fe, 4),
            "genes": "; ".join(members),
        }
        if cat == "KEGG":
            kegg_rows.append(rec)
        else:
            go_rows.append(rec)

    go_rows.sort(key=lambda x: (x["p_adjust"], -x["count"]))
    kegg_rows.sort(key=lambda x: (x["p_adjust"], -x["count"]))
    return go_rows, kegg_rows, {
        "engine": "g:Profiler",
        "organism": org,
        "submitted": len(clean),
        "background": bg_label,
        "go_total": len(go_rows),
        "kegg_total": len(kegg_rows),
    }


# ---------------------------------------------------------------------------
# Backend 3: DAVID SOAP API (exact ProMS PASS protocol)
# ---------------------------------------------------------------------------

def _local_tag(elem: ET.Element) -> str:
    return elem.tag.split("}", 1)[-1] if "}" in elem.tag else elem.tag


def _david_call(opener: urllib.request.OpenerDirector, method: str, *args: Any, timeout: int = 45) -> ET.Element:
    env = ET.Element(f"{{{SOAP_NS}}}Envelope")
    body = ET.SubElement(env, f"{{{SOAP_NS}}}Body")
    op = ET.SubElement(body, f"{{{DAVID_NS}}}{method}")
    for i, val in enumerate(args):
        el = ET.SubElement(op, f"{{{DAVID_NS}}}args{i}")
        el.text = str(val)
    req = urllib.request.Request(
        DAVID_SOAP_URL,
        data=ET.tostring(env, encoding="utf-8", xml_declaration=True),
        headers={"Content-Type": "text/xml; charset=utf-8", "SOAPAction": f"urn:{method}", "User-Agent": USER_AGENT},
        method="POST",
    )
    with opener.open(req, timeout=timeout) as resp:
        root = ET.fromstring(resp.read())
    fault = next((el for el in root.iter() if _local_tag(el) == "Fault"), None)
    if fault is not None:
        detail = next((el.text for el in fault.iter() if _local_tag(el) in {"faultstring", "Reason", "Text"} and el.text), "DAVID SOAP 错误")
        raise RuntimeError(f"DAVID 服务错误：{detail}")
    return root


def _david_ret_text(root: ET.Element) -> str:
    el = next((n for n in root.iter() if _local_tag(n) == "return"), None)
    return "" if el is None else (el.text or "").strip()


def _query_david_enrichment(
    accessions: list[str],
    email: str,
    species_latin: str,
    *,
    background_accessions: list[str] | None = None,
    id_type: str = "UNIPROT_ACCESSION",
    connection_mode: str = "system",
    timeout: int = 45,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    email = email.strip()
    if not email:
        raise ValueError("使用 DAVID 接口需要提供已注册的 DAVID 邮箱。")
    clean = _clean_genes(accessions, limit=2500)
    if len(clean) < 2:
        return [], [], {"engine": "DAVID", "submitted": len(clean), "note": "候选条目少于 2 个"}

    opener = _build_opener(connection_mode)
    auth = _david_ret_text(_david_call(opener, "authenticate", email, timeout=timeout))
    if auth.lower() != "true":
        raise RuntimeError("DAVID 邮箱认证未通过，请确认邮箱已在 DAVID 官网注册。")

    added = _david_ret_text(_david_call(opener, "addList", ",".join(clean), id_type, "SpectronautPASS_FG", 0, timeout=timeout))
    try:
        frac = float(added)
    except ValueError:
        frac = 0.0
    if frac <= 0:
        raise RuntimeError(f"DAVID 未识别任何 {id_type} 编号。")

    # Match species
    sp_text = _david_ret_text(_david_call(opener, "getSpecies", timeout=timeout))
    sp_list = [x.strip() for x in sp_text.split(",") if x.strip()]
    sp_idx = 0
    for idx, label in enumerate(sp_list):
        if species_latin.lower() in label.lower():
            sp_idx = idx
            break
    _david_call(opener, "setCurrentSpecies", str(sp_idx), timeout=timeout)

    bg_label = "DAVID 默认背景"
    if background_accessions and len(background_accessions) >= len(clean):
        fg_idx = _david_ret_text(_david_call(opener, "getCurrentList", timeout=timeout))
        bg_clean = _clean_genes(background_accessions, limit=15000)
        _david_call(opener, "addList", ",".join(bg_clean), id_type, "SpectronautPASS_BG", 1, timeout=timeout)
        pops = [x.strip() for x in _david_ret_text(_david_call(opener, "getAllPopulationNames", timeout=timeout)).split(",") if x.strip()]
        bg_idx = next((i for i, p in enumerate(pops) if "SpectronautPASS_BG" in p), None)
        _david_call(opener, "setCurrentList", fg_idx, timeout=timeout)
        _david_call(opener, "setCurrentSpecies", str(sp_idx), timeout=timeout)
        if bg_idx is not None:
            _david_call(opener, "setCurrentPopulation", str(bg_idx), timeout=timeout)
            bg_label = f"本次可比较蛋白自定义背景（{len(bg_clean)} 条）"

    cats = "GOTERM_BP_DIRECT,GOTERM_CC_DIRECT,GOTERM_MF_DIRECT,KEGG_PATHWAY"
    _david_call(opener, "setCategories", cats, timeout=timeout)
    chart_root = _david_call(opener, "getChartReport", "1.0", "2", timeout=timeout)

    go_rows: list[dict[str, Any]] = []
    kegg_rows: list[dict[str, Any]] = []
    for item in chart_root.iter():
        if _local_tag(item) != "return":
            continue
        fields = {_local_tag(c): (c.text or "").strip() for c in item}
        if "categoryName" not in fields or "termName" not in fields:
            continue
        cat_raw = fields["categoryName"].upper()
        if "KEGG" in cat_raw:
            cat = "KEGG"
        elif "_BP_" in cat_raw:
            cat = "BP"
        elif "_CC_" in cat_raw:
            cat = "CC"
        elif "_MF_" in cat_raw:
            cat = "MF"
        else:
            continue
        term_full = fields.get("termName", "")
        if cat == "KEGG":
            m = re.match(r"\s*([A-Za-z]{2,8}\d{5})(?:\s*:\s*(.*))?", term_full)
        else:
            m = re.search(r"(GO:\d+)(?:\s*~\s*(.*))?", term_full, re.I)
        term_id = m.group(1) if m else ""
        term_name = (m.group(2) if m and m.group(2) else term_full).strip()
        rec = {
            "category": cat,
            "term_id": term_id,
            "term_name": term_name,
            "count": int(float(fields.get("listHits") or 0)),
            "list_total": int(float(fields.get("listTotals") or len(clean))),
            "pop_hits": int(float(fields.get("popHits") or 0)),
            "pop_total": int(float(fields.get("popTotals") or 20000)),
            "p_value": float(fields.get("ease") or 1.0),
            "p_adjust": float(fields.get("benjamini") or fields.get("ease") or 1.0),
            "fold_enrichment": round(float(fields.get("foldEnrichment") or 1.0), 4),
            "genes": fields.get("geneIds") or "",
        }
        if cat == "KEGG":
            kegg_rows.append(rec)
        else:
            go_rows.append(rec)

    go_rows.sort(key=lambda x: (x["p_adjust"], x["p_value"], -x["count"]))
    kegg_rows.sort(key=lambda x: (x["p_adjust"], x["p_value"], -x["count"]))
    return go_rows, kegg_rows, {
        "engine": "DAVID Bioinformatics",
        "id_type": id_type,
        "mapped_fraction": round(frac, 4),
        "submitted": len(clean),
        "background": bg_label,
        "go_total": len(go_rows),
        "kegg_total": len(kegg_rows),
    }


# ---------------------------------------------------------------------------
# Backend 4: Local DAVID / GO / KEGG CSV/TSV Import
# ---------------------------------------------------------------------------

def import_local_enrichment(path: str | Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Read local DAVID/STRING/generic enrichment CSV or TSV into normalized GO & KEGG rows."""
    p = Path(path).expanduser().resolve()
    if not p.is_file():
        raise FileNotFoundError(f"富集结果文件不存在：{p}")
    delim = "\t" if p.suffix.lower() in {".tsv", ".txt"} else ","
    go_rows: list[dict[str, Any]] = []
    kegg_rows: list[dict[str, Any]] = []
    with p.open("r", encoding="utf-8-sig", errors="replace", newline="") as handle:
        reader = csv.DictReader(handle, delimiter=delim)
        for row in reader:
            cat_raw = str(row.get("Category") or row.get("category") or "").upper()
            if "KEGG" in cat_raw or cat_raw == "PATHWAY":
                cat = "KEGG"
            elif "BP" in cat_raw or "PROCESS" in cat_raw:
                cat = "BP"
            elif "CC" in cat_raw or "COMPONENT" in cat_raw:
                cat = "CC"
            elif "MF" in cat_raw or "FUNCTION" in cat_raw:
                cat = "MF"
            else:
                continue
            term = str(row.get("Term") or row.get("term_name") or row.get("description") or "").strip()
            term_id = str(row.get("term_id") or "").strip()
            if not term_id:
                m = re.search(r"(GO:\d+|[A-Za-z]{2,8}\d{5})", term)
                if m:
                    term_id = m.group(1)
                    term = re.sub(r"^(?:GO:\d+\s*~\s*|[A-Za-z]{2,8}\d{5}\s*:\s*)", "", term).strip()
            try:
                cnt = int(float(row.get("Count") or row.get("count") or 0))
                pval = float(row.get("P-Value") or row.get("p_value") or 1.0)
                padj = float(row.get("Benjamini") or row.get("p_adjust") or row.get("FDR") or pval)
                fe = float(row.get("Fold Enrichment") or row.get("fold_enrichment") or 1.0)
            except ValueError:
                continue
            rec = {
                "category": cat,
                "term_id": term_id,
                "term_name": term,
                "count": cnt,
                "list_total": int(float(row.get("List Total") or row.get("list_total") or 0)),
                "pop_hits": int(float(row.get("Pop Hits") or row.get("pop_hits") or 0)),
                "pop_total": int(float(row.get("Pop Total") or row.get("pop_total") or 0)),
                "p_value": pval,
                "p_adjust": padj,
                "fold_enrichment": round(fe, 4),
                "genes": str(row.get("Genes") or row.get("User Ids") or row.get("genes") or "").strip(),
            }
            if cat == "KEGG":
                kegg_rows.append(rec)
            else:
                go_rows.append(rec)
    go_rows.sort(key=lambda x: (x["p_adjust"], x["p_value"], -x["count"]))
    kegg_rows.sort(key=lambda x: (x["p_adjust"], x["p_value"], -x["count"]))
    return go_rows, kegg_rows


def select_top_terms(
    rows: list[dict[str, Any]], kind: str, *, fdr_cutoff: float = 0.05, top_n: int = 10
) -> list[dict[str, Any]]:
    """Select top significant terms (matching ProMS PASS: up to top_n per GO category or top_n KEGG)."""
    if not rows:
        return []
    cats = ("BP", "CC", "MF") if kind == "go" else ("KEGG",)
    selected: list[dict[str, Any]] = []
    for cat in cats:
        sub = [r for r in rows if r["category"] == cat]
        sig = [r for r in sub if r["p_adjust"] <= fdr_cutoff]
        chosen = sig[:top_n] if sig else [r for r in sub if r["p_value"] <= fdr_cutoff][:top_n]
        if not chosen:
            chosen = sub[: min(5, top_n)]
        selected.extend(chosen)
    return selected


def run_enrichment_for_direction(
    direction: str,
    genes: list[str],
    accessions: list[str],
    bg_genes: list[str],
    bg_accessions: list[str],
    *,
    mode: str,
    species_latin: str,
    species_taxid: int,
    david_email: str = "",
    local_path: str = "",
    fdr_cutoff: float = 0.05,
    top_n: int = 10,
    connection_mode: str = "system",
) -> dict[str, Any]:
    """Run enrichment for one direction ('up' or 'down'), returning pre-filter & selected GO/KEGG rows."""
    if mode == "none":
        return {
            "direction": direction,
            "status": "skipped",
            "engine": "未启用",
            "message": "已关闭在线功能富集。",
            "go_all": [],
            "go_selected": [],
            "kegg_all": [],
            "kegg_selected": [],
        }

    if len(_clean_genes(genes)) < 2:
        return {
            "direction": direction,
            "status": "empty",
            "engine": mode.upper(),
            "message": f"该方向显著差异蛋白少于 2 个（当前 {len(_clean_genes(genes))} 个），不执行富集检验。",
            "go_all": [],
            "go_selected": [],
            "kegg_all": [],
            "kegg_selected": [],
        }

    errors: list[str] = []
    go_all: list[dict[str, Any]] = []
    kegg_all: list[dict[str, Any]] = []
    meta: dict[str, Any] = {}

    if mode == "local":
        try:
            go_all, kegg_all = import_local_enrichment(local_path)
            meta = {"engine": f"本地导入 ({Path(local_path).name})", "go_total": len(go_all), "kegg_total": len(kegg_all)}
        except Exception as exc:
            return {
                "direction": direction,
                "status": "failed",
                "engine": "本地导入",
                "message": f"本地富集表读取失败：{exc}",
                "go_all": [],
                "go_selected": [],
                "kegg_all": [],
                "kegg_selected": [],
            }
    elif mode == "david":
        try:
            go_all, kegg_all, meta = _query_david_enrichment(
                accessions, david_email, species_latin,
                background_accessions=bg_accessions, connection_mode=connection_mode,
            )
        except Exception as exc:
            errors.append(f"DAVID: {exc}")
    elif mode == "gprofiler":
        try:
            go_all, kegg_all, meta = _query_gprofiler_enrichment(
                genes, species_latin, background_genes=bg_genes, connection_mode=connection_mode,
            )
        except Exception as exc:
            errors.append(f"g:Profiler: {exc}")
            # Automatic graceful fallback to STRING
            try:
                go_all, kegg_all, meta = _query_string_enrichment(
                    genes, species_taxid, background_genes=bg_genes, connection_mode=connection_mode,
                )
                meta["fallback_note"] = f"g:Profiler 不可达，已自动回退至 STRING ({exc})"
            except Exception as exc2:
                errors.append(f"STRING: {exc2}")
    else:  # "string" (default, fast & reliable)
        try:
            go_all, kegg_all, meta = _query_string_enrichment(
                genes, species_taxid, background_genes=bg_genes, connection_mode=connection_mode,
            )
        except Exception as exc:
            errors.append(f"STRING: {exc}")
            try:
                go_all, kegg_all, meta = _query_gprofiler_enrichment(
                    genes, species_latin, background_genes=bg_genes, connection_mode=connection_mode,
                )
                meta["fallback_note"] = f"STRING 不可达，已自动回退至 g:Profiler ({exc})"
            except Exception as exc2:
                errors.append(f"g:Profiler: {exc2}")

    if not meta and errors:
        return {
            "direction": direction,
            "status": "failed",
            "engine": mode.upper(),
            "message": "在线富集请求失败（可能处于离线状态）：" + "；".join(errors),
            "go_all": [],
            "go_selected": [],
            "kegg_all": [],
            "kegg_selected": [],
        }

    if mode == "david":
        def raw_hits(rows, categories):
            result = []
            for category in categories:
                hits = sorted((r for r in rows if r["category"] == category and r["p_value"] < fdr_cutoff),
                              key=lambda r: (r["p_value"], -r["count"]))
                result.extend(dict(r, p_adjust=None) for r in hits[:top_n])
            return result

        go_sel = raw_hits(go_all, ("BP", "CC", "MF"))
        kegg_sel = raw_hits(kegg_all, ("KEGG",))
    else:
        go_sel = select_top_terms(go_all, "go", fdr_cutoff=fdr_cutoff, top_n=top_n)
        kegg_sel = select_top_terms(kegg_all, "kegg", fdr_cutoff=fdr_cutoff, top_n=top_n)
    return {
        "direction": direction,
        "status": "complete",
        "engine": meta.get("engine", mode),
        "meta": meta,
        "message": meta.get("fallback_note", ""),
        "go_all": go_all,
        "go_selected": go_sel,
        "kegg_all": kegg_all,
        "kegg_selected": kegg_sel,
    }


# ---------------------------------------------------------------------------
# STRING PPI Network Query
# ---------------------------------------------------------------------------

def query_string_ppi(
    gene_directions: dict[str, dict[str, Any]],
    *,
    species_taxid: int,
    score_threshold: int = 400,
    max_genes: int = 2000,
    connection_mode: str = "system",
    timeout: int = 60,
) -> dict[str, Any]:
    """Query STRING PPI network for top differential genes (sorted by |log2FC|)."""
    ranked = sorted(
        gene_directions.items(),
        key=lambda kv: abs(float(kv[1].get("log2_fc") or 0.0)),
        reverse=True,
    )
    selected = ranked[:max_genes]
    genes = _clean_genes([g for g, _ in selected], limit=max_genes)
    if len(genes) < 3:
        return {
            "status": "empty",
            "database": "STRING v12.5",
            "message": f"差异蛋白数量不足（当前 {len(genes)} 个，至少需要 3 个），未构建互作网络。",
            "nodes": [],
            "edges": [],
        }

    data = urllib.parse.urlencode({
        "identifiers": "\r".join(genes),
        "species": str(species_taxid),
        "required_score": str(score_threshold),
        "caller_identity": "SpectronautPASS",
    }).encode("utf-8")
    req = urllib.request.Request(
        STRING_NETWORK_URL,
        data=data,
        headers={"User-Agent": USER_AGENT, "Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    try:
        opener = _build_opener(connection_mode)
        with opener.open(req, timeout=timeout) as resp:
            raw_edges = json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception as exc:
        return {
            "status": "failed",
            "database": "STRING v12.5",
            "message": f"STRING PPI 接口连接失败（可能处于离线状态）：{exc}",
            "nodes": [],
            "edges": [],
        }

    # Deduplicate undirected edges and map direction/log2FC by case-insensitive gene symbol
    dir_lookup = {g.casefold(): info for g, info in selected}
    seen_pairs: set[tuple[str, str]] = set()
    edges: list[dict[str, Any]] = []
    degree: dict[str, int] = {}
    string_ids: dict[str, str] = {}

    for e in raw_edges:
        a = str(e.get("preferredName_A") or "").strip()
        b = str(e.get("preferredName_B") or "").strip()
        if not a or not b or a == b:
            continue
        pair = (a, b) if a < b else (b, a)
        if pair in seen_pairs:
            continue
        seen_pairs.add(pair)
        score = float(e.get("score") or 0.0)
        edges.append({
            "source": a,
            "target": b,
            "string_id_a": str(e.get("stringId_A") or ""),
            "string_id_b": str(e.get("stringId_B") or ""),
            "combined_score": round(score, 4),
            "experimental_score": round(float(e.get("escore") or 0.0), 4),
            "database_score": round(float(e.get("dscore") or 0.0), 4),
            "textmining_score": round(float(e.get("tscore") or 0.0), 4),
        })
        degree[a] = degree.get(a, 0) + 1
        degree[b] = degree.get(b, 0) + 1
        string_ids[a] = str(e.get("stringId_A") or "")
        string_ids[b] = str(e.get("stringId_B") or "")

    if not edges:
        return {
            "status": "empty",
            "database": "STRING v12.5",
            "score_threshold": score_threshold / 1000.0,
            "submitted": len(genes),
            "message": f"在 STRING 置信度 ≥ {score_threshold / 1000:.2f} 下，提交的 {len(genes)} 个候选蛋白之间未检出互作边。",
            "nodes": [],
            "edges": [],
        }

    nodes: list[dict[str, Any]] = []
    for name, deg in sorted(degree.items(), key=lambda kv: (-kv[1], kv[0])):
        info = dir_lookup.get(name.casefold(), {})
        nodes.append({
            "gene": name,
            "string_id": string_ids.get(name, ""),
            "degree": deg,
            "direction": info.get("direction", "DE"),
            "log2_fc": round(float(info["log2_fc"]), 4) if info.get("log2_fc") is not None else "",
            "fc": round(float(info["fc"]), 4) if info.get("fc") is not None else "",
            "p_value": info.get("p_value", ""),
            "accession": info.get("accession", ""),
            "description": info.get("description", ""),
        })

    return {
        "status": "complete",
        "database": "STRING v12.5",
        "species_taxid": species_taxid,
        "score_threshold": score_threshold / 1000.0,
        "submitted": len(genes),
        "node_count": len(nodes),
        "edge_count": len(edges),
        "nodes": nodes,
        "edges": edges,
        "message": "",
    }
