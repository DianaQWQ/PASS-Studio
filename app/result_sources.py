"""Find one reusable run inside a result task without changing its records."""
from __future__ import annotations
import json
from pathlib import Path


def resolve_result_dir(path: str | Path, stages: tuple[str, ...]) -> Path:
    from app.proteomics import PipelineError, _read_manifest
    folder = Path(path).expanduser().resolve()
    if not folder.is_dir():
        raise PipelineError(f"结果目录不存在：{folder}")
    # A directly selected run is validated by its existing loader. Do not
    # search underneath an incomplete or wrong-stage run and mask that error.
    if (folder / "run_info.tsv").is_file():
        return folder
    metadata = folder / "task.json"
    if not metadata.is_file() and folder.name == "完整结果":
        metadata = folder.parent / "task.json"
    if metadata.is_file():
        try:
            task = json.loads(metadata.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as exc:
            raise PipelineError("任务记录无法读取，请选择具体的已完成结果目录。") from exc
        if not isinstance(task, dict) or task.get("status") != "complete":
            raise PipelineError("该任务尚未完整完成，请选择具体的已完成结果目录。")
    ignored = {"source", "sources", "input", "inputs", "raw", "original",
               "source_snapshot", "__pycache__", ".git", ".work", "_internal"}
    queue = [(folder, 0)]
    matches = []
    while queue:
        current, depth = queue.pop(0)
        if depth and (current / "run_info.tsv").is_file():
            if _read_manifest(current / "run_info.tsv").get("stage") in stages:
                matches.append(current)
            continue
        if depth >= 3:
            continue
        for child in sorted(current.iterdir()):
            if (child.is_dir() and (child.name not in ignored or (child/'运行目录.json').is_file()) and
                not child.is_symlink() and not child.is_junction() and
                not (child / "task.json").is_file()):
                queue.append((child, depth + 1))
    if len(matches) > 1:
        raise PipelineError("此文件夹包含多个可用结果，请选择具体的一次运行目录：" +
                            "、".join(str(p.relative_to(folder)) for p in matches[:5]))
    # Preserve the established missing-manifest error if nothing matches.
    return matches[0] if matches else folder
