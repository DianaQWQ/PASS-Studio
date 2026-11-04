"""Editable presets are separate from batch input lists and experiment results."""
import json, os, shutil
from dataclasses import asdict, replace, fields
from datetime import datetime
from pathlib import Path
from uuid import uuid4
from app.proteomics import PipelineError

def _root():
    from app.presets import PRESETS_DIR
    return PRESETS_DIR

def _path(name):
    matches=[]
    for p in _root().glob("preset-*.json"):
        if json.loads(p.read_text(encoding="utf-8-sig")).get("name")==name: matches.append(p)
    if len(matches)!=1: raise PipelineError("无法唯一定位用户预设："+name)
    return matches[0]

def _backup(path):
    folder=_root()/".history";folder.mkdir(exist_ok=True,parents=True)
    shutil.copy2(path,folder/(datetime.now().strftime("%Y%m%d-%H%M%S-")+uuid4().hex[:8]+"-"+path.name))

def _write(path,payload):
    path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_suffix("."+uuid4().hex+".tmp")
    try:
        with temp.open("x",encoding="utf-8") as f:
            json.dump(payload,f,ensure_ascii=False,indent=2); f.flush();os.fsync(f.fileno())
        os.replace(temp,path)
    finally:
        if temp.exists():temp.unlink()

def _payload(preset):
    from app.presets import _validate_preset, PRESET_SCHEMA_VERSION
    values={"schema_version":PRESET_SCHEMA_VERSION,**asdict(_validate_preset(preset))}
    def privacy(value):
        if isinstance(value,dict):
            if any(any(s in k.lower() for s in ("email","password","token","credential")) for k in value): raise PipelineError("预设不得包含邮箱或认证信息。")
            for v in value.values():privacy(v)
        elif isinstance(value,(list,tuple)):
            for v in value:privacy(v)
        elif isinstance(value,str) and "@" in value:
            import re
            if re.search(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}",value):raise PipelineError("预设不得包含认证邮箱。")
    privacy(values)
    if values.get("preparation_settings"): values["preparation_settings"]["source_dir"]=""
    return values

def update_preset(old_name,preset):
    from app.presets import load_presets,built_in_presets
    path=_path(old_name);payload=_payload(preset)
    if any(p.name.casefold()==preset.name.casefold() and p.name!=old_name for p in (*built_in_presets(),*load_presets())):
        raise PipelineError("预设名称重复："+preset.name)
    _backup(path);_write(path,payload);return path

def rename_preset(name,new_name):
    from app.presets import load_presets
    preset=next((p for p in load_presets() if p.name==name),None)
    if preset is None:raise PipelineError("只能重命名用户预设；内置模板请复制。")
    return update_preset(name,replace(preset,name=new_name))

def delete_preset(name):
    path=_path(name);_backup(path);path.unlink()  # Only the preset JSON; inputs/results never visited.

def export_preset(preset,destination):
    payload=_payload(preset)
    with Path(destination).open("x",encoding="utf-8") as f:json.dump(payload,f,ensure_ascii=False,indent=2)

def import_preset(source,new_name=None):
    from app.presets import WorkflowPreset,decode_preset,save_preset
    raw=json.loads(Path(source).read_text(encoding="utf-8-sig"))
    if raw.get("schema_version") not in (1,2,3,4,5,6,7):raise PipelineError("不支持的预设版本。")
    allowed={f.name for f in fields(WorkflowPreset)}
    if set(raw)-allowed-{"schema_version","resolved_design_file","annotation_settings"}:raise PipelineError("导入文件含未知配置或认证字段；请选择分析预设 JSON。")
    values={k:v for k,v in raw.items() if k in allowed};values["stages"]=tuple(values["stages"])
    if new_name:values["name"]=new_name
    preset=decode_preset({**raw,**values})
    _payload(preset)
    return save_preset(preset),preset

def hidden_templates():
    path=_root()/".templates-state.json"
    return set(json.loads(path.read_text(encoding="utf-8")).get("hidden",[])) if path.is_file() else set()

def hide_template(name):
    from app.presets import built_in_presets
    if name not in {p.name for p in built_in_presets()}:raise PipelineError("仅内置模板可隐藏。")
    _write(_root()/".templates-state.json",{"hidden":sorted(hidden_templates()|{name})})

def restore_templates():_write(_root()/".templates-state.json",{"hidden":[]})
