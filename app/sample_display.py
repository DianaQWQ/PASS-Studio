"""Optional display labels for canonical ACE inputs, independent of numeric calculations."""
from __future__ import annotations
import csv,hashlib
from pathlib import Path
from app.proteomics import PipelineError

def display_mapping(source):
    path=Path(source.run_dir)/"sample-display.csv"
    if not path.is_file(): return {},{},{}
    data=path.read_bytes()
    with path.open("r",encoding="utf-8-sig",newline="") as h:
        reader=csv.DictReader(h)
        if reader.fieldnames!=["canonical","sample","group"]: raise PipelineError("样本显示映射格式错误")
        rows=list(reader)
    if len({r["canonical"] for r in rows})!=len(rows) or len({r["sample"] for r in rows})!=len(rows):
        raise PipelineError("样本显示映射包含重复名称")
    sample={r["canonical"]:r["sample"] for r in rows}
    group={}
    for r in rows:
        # Only canonical six-sample ACE names imply an internal group role.
        key="SCRaV" if r["canonical"] in ("SCRaV_1","SCRaV_2","SCRaV_3") else "Con" if r["canonical"] in ("Con_1","Con_2","Con_3") else r["group"]
        if key in group and group[key]!=r["group"]: raise PipelineError("样本显示映射的分组冲突")
        group[key]=r["group"]
    return sample,group,{"sample_display_sha256":hashlib.sha256(data).hexdigest()}
