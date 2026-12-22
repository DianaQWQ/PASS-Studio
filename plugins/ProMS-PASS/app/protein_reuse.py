"""Read-only protein result discovery and explicit sample identity alignment."""
from app.output_paths import output_session
import csv, json, re, tempfile
from pathlib import Path
from app.proteomics import PipelineError, RUNS_DIR, load_preprocess_result, _read_manifest
from app.xlsx_reader import load_workbook

def _csv(path):
    with Path(path).open(encoding="utf-8-sig", newline="") as f: return list(csv.DictReader(f))

def sample_contract(source, dataset="protein", design=None, analysis=None):
    source = Path(source)
    saved = source.parent / "sample-contract.json"
    if saved.is_file():
        value=json.loads(saved.read_text(encoding="utf-8"))
        rows=value.get("samples",[])
        if not rows or len({r.get("sample") for r in rows})!=len(rows) or len({r.get("column") for r in rows})!=len(rows) or any(r.get("role") not in ("case","control") for r in rows) or not value.get("case") or not value.get("control"):
            raise PipelineError("样本与比较方向记录无效或重复，请核对蛋白组来源。")
        return value
    native = source.parent / "sample-mapping.csv"
    if native.is_file():
        return {"source": str(source), "case": "case", "control": "control", "samples": [
            {"column": r["canonical"], "sample": r["experiment"], "role": r["group"]} for r in _csv(native) if r["group"] != "exclude"]}
    mapping = source.parent / "mapping.json"
    if mapping.is_file():
        from app.input_import import prepared_record
        record = prepared_record(source)
        plan = record.get("plan", {}) if record else {}
        if plan:
            samples = [x for group in (plan["case_group"],plan["control_group"]) for x in plan["samples"] if x["group"]==group]
            from app.input_import import CANONICAL
            return {"source": str(source), "case": plan["case_group"], "control": plan["control_group"], "samples": [
                {"column": CANONICAL[i] if dataset=="acetyl" else x["sample"], "sample": x["sample"], "role": "case" if x["group"]==plan["case_group"] else "control"} for i,x in enumerate(samples)]}
    if dataset == "protein":
        root = source.parent
        manifest = _read_manifest(root/"run_info.tsv") if (root/"run_info.tsv").is_file() else {}
        original = Path(manifest.get("input", ""))
        if original.is_file() and original.resolve()!=source.resolve() and (original.parent/"sample-mapping.csv").is_file():
            import hashlib
            expected=manifest.get("input_md5","")
            if expected and hashlib.md5(original.read_bytes()).hexdigest()!=expected:raise PipelineError("历史蛋白组原输入已改变，无法据此确认样本来源；请选择带完整样本记录的结果。")
            return sample_contract(original, dataset)
        design = Path(design) if design else root/"sample-design.csv"
        if design.is_file():
            if analysis is None:
                analysis = {r["key"]:r["value"] for r in _csv(root/"analysis.csv")} if (root/"analysis.csv").is_file() else {}
            case,control = analysis.get("case_group",""),analysis.get("control_group","")
            if case and control:
                return {"source": str(source), "case":case, "control":control, "samples":[
                    {"column":r["column"].removeprefix("LFQ intensity "), "sample":r["column"].removeprefix("LFQ intensity "), "role":"case" if r["group"]==case else "control" if r["group"]==control else "unknown"} for r in _csv(design)]}
    # Named canonical columns are an explicit legacy contract, never column order.
    if dataset == "acetyl":
        book=load_workbook(source,read_only=True,data_only=True)
        try: header=list(next(book.worksheets[0].iter_rows(min_row=2,max_row=2,values_only=True)))
        finally: book.close()
        from app.input_import import CANONICAL
        if all("Intensity "+s in header for s in CANONICAL):
            return {"source":str(source),"case":"SCRaV","control":"Con","samples":[{"column":s,"sample":s,"role":"case" if s.startswith("SCRaV_") else "control"} for s in CANONICAL]}
    raise PipelineError("来源中的样本或比较方向不明确；请选择带样本设计/映射的完整结果，或使用导入与样本设计向导。")

def protein_candidates(folder):
    root=Path(folder).expanduser().resolve()
    if not root.is_dir(): raise PipelineError("蛋白组结果文件夹不存在："+str(root))
    if (root/"pro_centered.xlsx").is_file(): return [root]
    candidates=[];queue=[(root,0)]
    ignored={"source","sources","inputs","archive",".work","_internal",".git"}
    while queue:
        folder,depth=queue.pop(0)
        if (folder/"pro_centered.xlsx").is_file() and (folder/"run_info.tsv").is_file():
            candidates.append(folder);continue
        if depth>=6:continue
        for child in sorted(folder.iterdir()):
            if child.is_dir() and child.name not in ignored and not child.is_symlink() and not child.is_junction():queue.append((child,depth+1))
    return sorted(set(candidates))

def resolve_protein_result(folder):
    candidates=protein_candidates(folder)
    if not candidates: raise PipelineError("未找到已完成的蛋白组 pro_centered.xlsx；请选择完整任务或蛋白组预处理结果文件夹。")
    if len(candidates)>1: raise PipelineError("存在多个蛋白组结果，请选择具体候选：\n"+"\n".join(map(str,candidates)))
    result=load_preprocess_result(candidates[0])
    centered=result.files["中心化结果表"]
    contract=sample_contract(centered)
    return result,contract

def contract_text(contract):
    return "比较方向："+contract["case"]+" / "+contract["control"]+"；样本："+"、".join(x["sample"]+"（"+x["role"]+"）" for x in contract["samples"])

@output_session
def align_for_acetyl(ace_file, protein_file, sample_map_file=""):
    """Reorder by verified names and roles, with an optional explicit pairing CSV."""
    ace=sample_contract(ace_file,"acetyl"); pro=sample_contract(protein_file,"protein")
    left=ace["samples"]; right=pro["samples"]
    if len(left)!=6 or any(sum(x["role"]==role for x in left)!=3 for role in ("case","control")):
        raise PipelineError("乙酰化目前仅支持两组各 3 个重复。")
    mapping={x["sample"]:x["sample"] for x in left}
    if sample_map_file:
        rows=_csv(sample_map_file)
        if not rows or any(not r.get("acetyl_sample") or not r.get("protein_sample") for r in rows):raise PipelineError("样本对应 CSV 必须包含 acetyl_sample,protein_sample 两列，且名称不可为空。")
        mapping={r["acetyl_sample"]:r["protein_sample"] for r in rows}
        if len(mapping)!=len(rows) or len(set(mapping.values()))!=len(mapping): raise PipelineError("样本对应表存在重复；需要 acetyl_sample,protein_sample 两列及一对一对应。")
        if set(mapping)!={x["sample"] for x in left}:raise PipelineError("样本对应表必须恰好覆盖本次乙酰化的全部六个样本。")
    by_name={x["sample"]:x for x in right}
    pairs=[]
    for a in left:
        name=mapping.get(a["sample"],""); p=by_name.get(name)
        if p is None: raise PipelineError("蛋白组与乙酰化样本不匹配：乙酰化样本「"+a["sample"]+"」没有对应蛋白样本；请提供样本对应 CSV（acetyl_sample,protein_sample），不会按列序猜测。")
        if p["role"]!=a["role"]: raise PipelineError("比较方向不一致：样本「"+a["sample"]+"」在两个组学中属于不同的实验/对照角色。")
        pairs.append((a,p))
    from app.input_import import prepared_record, PROTEIN_META, CANONICAL
    custom = prepared_record(ace_file) is not None
    ordered=[pair for role in ("case","control") for pair in pairs if pair[0]["role"]==role]
    book=load_workbook(protein_file,read_only=True,data_only=True)
    try:
        if "Normalized_FC_Pval" not in book: raise PipelineError("蛋白中心化文件缺少 Normalized_FC_Pval。")
        rows=book["Normalized_FC_Pval"].iter_rows(values_only=True); header=list(next(rows))
        fc=[x for x in header if isinstance(x,str) and x.startswith("FC (")]
        if len(fc)!=1: raise PipelineError("蛋白中心化文件的比较方向不明确。")
        required=list(PROTEIN_META)+["LFQ intensity "+p["column"] for a,p in ordered]+["Normalized "+p["column"] for a,p in ordered]+[fc[0],"P-value"]
        extra=["NCBI GeneID"] if "NCBI GeneID" in header else []
        if any(x not in header for x in required): raise PipelineError("蛋白中心化结果缺少已识别样本的定量列。")
        from app.output_paths import new_run_dir
        folder=new_run_dir('protein-reuse',root=RUNS_DIR)
        from openpyxl import Workbook
        out=Workbook(write_only=True); sheet=out.create_sheet("Normalized_FC_Pval")
        names=[a["sample"] for a,p in ordered] if custom else CANONICAL
        comparison="FC ("+ace["case"]+"/"+ace["control"]+")" if custom else "FC (SCRaV/Con)"
        sheet.append(list(PROTEIN_META)+["LFQ intensity "+s for s in names]+["Normalized "+s for s in names]+[comparison,"P-value"]+extra)
        indices=[header.index(x) for x in required+extra]
        for row in rows: sheet.append([row[i] if i<len(row) else None for i in indices])
        target=folder/"pro_centered.xlsx";out.save(target)
        report={"acetyl":ace,"protein":pro,"matched_by":"explicit_csv" if sample_map_file else "sample_name_and_group","pairs":[{"acetyl":a["sample"],"protein":p["sample"],"role":a["role"]} for a,p in ordered]}
        (folder/"reuse.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
        with (folder/"run_info.tsv").open("x",encoding="utf-8-sig",newline="") as f:
            writer=csv.writer(f,delimiter="\t");writer.writerow(("key","value"))
            writer.writerows((("stage","protein-reuse"),("status","complete"),("source_protein",str(Path(protein_file).resolve())),("matched_by",report["matched_by"])))
        return str(target),report
    finally: book.close()

def reuse_context(original,report):
    from app.input_import import digest
    return {"source_protein":str(Path(original).resolve()),"source_protein_md5":digest(original,"md5"),"sample_alignment":report}

def attach_reuse_context(result,context):
    from app.input_import import digest
    from app.proteomics import RunResult
    if digest(context["source_protein"],"md5")!=context["source_protein_md5"]:raise PipelineError("蛋白组来源在乙酰化运行期间发生变化。")
    data={**context,"correction_protein_md5":result.metrics.get("protein_md5","")}
    path=result.run_dir/"protein-reuse.json"
    with path.open("x",encoding="utf-8") as f:json.dump(data,f,ensure_ascii=False,indent=2)
    return RunResult(result.run_dir,result.metrics,{**result.files,"蛋白组复用与样本对应":path},result.log)
