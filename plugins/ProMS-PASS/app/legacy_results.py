"""Read-only compatibility for historical annotation results; no annotation runner."""
from pathlib import Path
import hashlib
from app.proteomics import PipelineError, RunResult, _read_manifest

def _sha(path):
    with Path(path).open('rb') as handle:
        return hashlib.file_digest(handle, 'sha256').hexdigest()

def load_legacy_annotation_result(path: str | Path) -> RunResult:
    from app.result_sources import resolve_result_dir
    folder = resolve_result_dir(path, ("gene-annotation",))
    if not (folder / "run_info.tsv").is_file():
        raise PipelineError("基因注释目录缺少运行记录。")
    metrics = _read_manifest(folder / "run_info.tsv")
    if metrics.get("stage") != "gene-annotation" or metrics.get("status") != "complete":
        raise PipelineError("该目录不是已完成的基因注释结果。")
    files = {"注释结果 Excel": folder / "annotated_results.xlsx", "映射明细 CSV": folder / "annotation_audit.csv", "注释参考": folder / "reference.csv"}
    for label, key in (("注释结果 Excel", "annotated_workbook_sha256"), ("映射明细 CSV", "audit_sha256"), ("注释参考", "reference_sha256")):
        if not files[label].is_file() or _sha(files[label]) != metrics.get(key):
            raise PipelineError(f"基因注释文件校验失败：{label}")
    snapshot = (folder / metrics.get("source_snapshot", "")).resolve()
    if not snapshot.is_relative_to(folder) or not snapshot.is_file() or _sha(snapshot) != metrics.get("source_sha256"):
        raise PipelineError("基因注释的原始快照校验失败。")
    original = Path(metrics["source_workbook"])
    if original.is_file() and _sha(original) != metrics.get("source_sha256"):
        raise PipelineError("原始输入已变化；请选择与当前数据一致的新注释结果。")
    return RunResult(folder, metrics, files, "已核验基因注释结果。")
