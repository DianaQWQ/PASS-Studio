"""Versioned project sessions and checked portable bundles; raw files stay immutable."""
from __future__ import annotations
import csv, hashlib, json, os, shutil, stat, tempfile, uuid
from pathlib import Path, PurePosixPath
from zipfile import ZipFile, ZIP_DEFLATED
from datetime import datetime, timezone
from app.proteomics import PipelineError

SCHEMA=1
MAX_BYTES=8*1024**3
MAX_FILES=100000

def _hash(file):
    with Path(file).open("rb") as h: return hashlib.file_digest(h,"sha256").hexdigest()

def scrub(value):
    if isinstance(value,dict):
        return {str(k):scrub(v) for k,v in value.items() if "email" not in str(k).lower() and "password" not in str(k).lower()}
    if isinstance(value,(list,tuple)): return [scrub(v) for v in value]
    if isinstance(value,Path): return str(value)
    return value

def validate_session(data):
    if not isinstance(data,dict) or data.get("schema_version")!=SCHEMA or not isinstance(data.get("state"),dict):
        raise PipelineError("项目文件版本或结构不受支持")
    return data

def save_session(path: Path,state: dict) -> Path:
    path=Path(path).expanduser()
    path.parent.mkdir(parents=True,exist_ok=True)
    payload={"schema_version":SCHEMA,"saved_at":datetime.now(timezone.utc).isoformat(),"state":scrub(state)}
    validate_session(payload)
    temporary=path.with_name("."+path.name+"."+uuid.uuid4().hex+".tmp")
    try:
        temporary.write_text(json.dumps(payload,ensure_ascii=False,indent=2),encoding="utf-8")
        if path.exists():
            validate_session(json.loads(path.read_text(encoding="utf-8")))
            backup=path.parent/".proms-project-history"
            backup.mkdir(exist_ok=True)
            shutil.copy2(path,backup/(path.stem+"-"+uuid.uuid4().hex[:12]+".json"))
        os.replace(temporary,path)
    finally:
        if temporary.exists(): temporary.unlink()
    return path

def load_session(path: Path) -> dict:
    if Path(path).stat().st_size > 16*1024**2: raise PipelineError("项目状态文件超过16MiB上限")
    return validate_session(json.loads(Path(path).read_text(encoding="utf-8-sig")))

def _strings(value):
    if isinstance(value,str): yield value
    elif isinstance(value,dict):
        for key,item in value.items():
            if key in {'gene_set_inputs','matrix_files','graph_inputs'} and isinstance(item,str):
                try:yield from _strings(json.loads(item))
                except ValueError:pass
            elif "email" not in key.lower(): yield from _strings(item)
    elif isinstance(value,(list,tuple)):
        for item in value: yield from _strings(item)

from app.output_paths import output_session

@output_session
def export_project(path: Path,state: dict,*,include_inputs=True,cancel_event=None) -> dict:
    from app.path_relocation import resolve_reference
    path=Path(path)
    if path.exists(): raise PipelineError("项目包已存在，请使用新名称")
    from app.output_paths import record_run_dir
    record_run_dir("项目导出记录")
    state=scrub(state)
    files={}; roots={}; queue=[]; scanned=set(); warnings=[]; total_bytes=0
    def check_cancel():
        if cancel_event is not None and cancel_event.is_set(): raise PipelineError("项目导出已取消")
    def add(file,relative,*,scan=True):
        nonlocal total_bytes
        file=Path(file).resolve()
        if file==path.resolve() or not file.is_file(): return
        if file.is_symlink(): raise PipelineError("项目包含文件链接，导出前请使用实际文件："+str(file))
        key=str(file)
        if key in files: return
        files[key]={"archive":relative,"sha256":_hash(file),"bytes":file.stat().st_size}
        total_bytes += files[key]["bytes"]
        if scan and file.suffix.lower() in (".json",".tsv",".csv"): queue.append(file)
        if len(files)>MAX_FILES or total_bytes>MAX_BYTES: raise PipelineError("项目包超过8GiB或100000文件上限")
    def add_folder(folder,rel):
        folder=Path(folder).resolve()
        if str(folder) in roots: return
        roots[str(folder)]=rel
        for child in folder.rglob("*"):
            check_cancel()
            if child.is_symlink() or (hasattr(child,"is_junction") and child.is_junction()):
                raise PipelineError("项目目录含链接，请导出实际项目结果目录："+str(child))
            if any(part in (".git",".venv","__pycache__",".work","_internal") for part in child.relative_to(folder).parts):
                continue
            if child.is_file():
                if not include_inputs and any(part in ("source","sources","raw","input","inputs","source_snapshot") for part in child.relative_to(folder).parts):
                    continue
                add(child,rel+"/"+child.relative_to(folder).as_posix())
    def reference(text):
        check_cancel()
        text=resolve_reference(text)
        try:
            file=Path(text)
            if not file.is_absolute() or not file.exists(): return
            file=file.resolve()
        except (OSError,ValueError): return
        if str(file) in files or str(file) in roots: return
        for folder,relative in list(roots.items()):
            try: sub=file.relative_to(folder)
            except ValueError: continue
            if file.is_file(): add(file,relative+"/"+sub.as_posix())
            return
        if file.is_dir():
            if (file/"run_info.tsv").is_file() or (file/"mapping.json").is_file() or (file/"task.json").is_file():
                add_folder(file,"runs/"+uuid.uuid4().hex[:12])
            return
        if file.suffix.lower() in (".py",".r",".exe",".dll",".lnk"): return
        parent=file.parent
        if any((parent/name).is_file() for name in ("run_info.tsv","mapping.json")):
            add_folder(parent,"runs/"+uuid.uuid4().hex[:12]); return
        if not include_inputs and file.suffix.lower() in (".xlsx",".xls",".jsonl",".zip"):
            warnings.append("未包含原始输入："+str(file)); return
        add(file,"inputs/"+uuid.uuid4().hex[:12]+"/"+file.name)
    # Export only this project from its results library, never other projects.
    library=state.get("results_root","")
    if library:
        from app.results_library import ResultsLibrary
        folder=ResultsLibrary(Path(library)).project_folder(state.get("project_name","默认项目"))
        if folder.is_dir():
            roots[str(Path(library).resolve())]="library"
            # Explicitly enumerate only the selected project's folder.
            for child in folder.rglob("*"):
                if child.is_symlink() or (hasattr(child,"is_junction") and child.is_junction()):
                    raise PipelineError("成果库包含链接，请先选择实际文件目录")
                if child.is_file(): add(child,"library/"+child.relative_to(Path(library)).as_posix())
    for value in _strings({k:v for k,v in state.items() if k not in ("results_root","project_file")}): reference(value)
    while queue:
        item=queue.pop()
        if item in scanned: continue
        scanned.add(item)
        if item.stat().st_size>16*1024**2: continue
        try:
            if item.suffix.lower()==".json":
                data=json.loads(item.read_text(encoding="utf-8-sig"))
                for text in _strings(data): reference(text)
            else:
                with item.open("r",encoding="utf-8-sig",newline="") as h:
                    for row in csv.reader(h,delimiter="\t" if item.suffix.lower()==".tsv" else ","):
                        for cell in row: reference(cell)
        except (UnicodeError,json.JSONDecodeError,csv.Error): pass
    from app.path_relocation import path_map
    aliases={}
    for old,current in path_map():
        current=str(Path(current).resolve())
        if current in files: aliases[old]=files[current]["archive"]
        else:
            for base,relative in sorted(roots.items(),key=lambda x:-len(x[0])):
                try: tail=Path(current).relative_to(base)
                except ValueError: continue
                candidate=relative+("/"+tail.as_posix() if tail.parts else "")
                if any(item["archive"]==candidate or item["archive"].startswith(candidate+"/") for item in files.values()):
                    aliases[old]=candidate
                break
    roots.update(aliases)
    manifest={"schema_version":SCHEMA,"state":state,"include_inputs":bool(include_inputs),"roots":roots,
              "files":files,"warnings":sorted(set(warnings)),
              "created_at":datetime.now(timezone.utc).isoformat()}
    path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_name("."+path.name+"."+uuid.uuid4().hex+".tmp")
    try:
        with ZipFile(temp,"x",ZIP_DEFLATED,compresslevel=6) as output:
            output.writestr("project.json",json.dumps(manifest,ensure_ascii=False,indent=2))
            for original,item in files.items():
                check_cancel()
                if _hash(original)!=item["sha256"]: raise PipelineError("文件在导出期间发生变化："+original)
                output.write(original,item["archive"])
        with ZipFile(temp) as check:
            if check.testzip() is not None: raise PipelineError("项目包完整性校验失败")
        os.replace(temp,path)
    finally:
        if temp.exists(): temp.unlink()
    return {"file":str(path),"files":len(files),"bytes":path.stat().st_size,"warnings":manifest["warnings"]}

def import_project(archive: Path,parent: Path,cancel_event=None) -> tuple[Path,dict]:
    parent=Path(parent).expanduser().resolve(); parent.mkdir(parents=True,exist_ok=True)
    staging=parent/(".proms-import-"+uuid.uuid4().hex)
    final=parent/("ProMS-project-"+uuid.uuid4().hex[:12])
    staging.mkdir()
    try:
        with ZipFile(archive) as source:
            members=source.infolist()
            if len(members)>MAX_FILES+1 or sum(x.file_size for x in members)>MAX_BYTES: raise PipelineError("项目包超过安全大小上限")
            seen=set()
            for info in members:
                pure=PurePosixPath(info.filename)
                if (pure.is_absolute() or not pure.parts or ".." in pure.parts or
                    "\\" in info.filename or ":" in info.filename or info.filename.casefold() in seen or
                    stat.S_ISLNK(info.external_attr>>16)):
                    raise PipelineError("项目包路径不合法或重复")
                seen.add(info.filename.casefold())
            if source.getinfo("project.json").file_size > 64*1024**2: raise PipelineError("项目清单超过64MiB上限")
            manifest=json.loads(source.read("project.json"))
            if manifest.get("schema_version")!=SCHEMA or not isinstance(manifest.get("files"),dict): raise PipelineError("不支持此项目包版本")
            expected={entry["archive"] for entry in manifest["files"].values()}|{"project.json"}
            if {x.filename for x in members if not x.is_dir()}!=expected: raise PipelineError("项目包文件清单不一致")
            if len(expected)!=len(manifest["files"])+1: raise PipelineError("项目包中存在重复映射")
            for original,entry in manifest["files"].items():
                if cancel_event is not None and cancel_event.is_set(): raise PipelineError("项目导入已取消")
                target=staging/entry["archive"]
                if not target.resolve().is_relative_to(staging.resolve()): raise PipelineError("项目包路径越界")
                target.parent.mkdir(parents=True,exist_ok=True)
                with source.open(entry["archive"]) as a,target.open("xb") as b: shutil.copyfileobj(a,b)
                if target.stat().st_size!=entry["bytes"] or _hash(target)!=entry["sha256"]: raise PipelineError("项目文件校验失败："+entry["archive"])
        # Keep original statistical manifests byte-for-byte; relocate references
        # in memory and in child R processes through a separate checked map.
        rows=[]
        for old,relative in manifest.get("roots",{}).items():
            pure=PurePosixPath(relative)
            if not isinstance(old,str) or pure.is_absolute() or ".." in pure.parts or "\\" in relative or ":" in relative:
                raise PipelineError("项目根路径映射不合法")
            if not (staging/relative).resolve().is_relative_to(staging.resolve()):raise PipelineError("项目根路径越界")
            if not any(item["archive"]==relative or item["archive"].startswith(relative.rstrip("/")+"/") for item in manifest["files"].values()):
                raise PipelineError("项目根路径映射没有对应归档文件")
            rows.append((old,str(final/relative)))
        for old,entry in manifest["files"].items(): rows.append((old,str(final/entry["archive"])))
        map_file=staging/"relocation.csv"
        with map_file.open("x",encoding="utf-8-sig",newline="") as h:
            writer=csv.writer(h); writer.writerow(("original","current")); writer.writerows(rows)
        state=manifest["state"]
        def relocate(value):
            if isinstance(value,str):
                norm=value.replace("\\","/").rstrip("/")
                for old,current in sorted(rows,key=lambda x:-len(x[0])):
                    old=old.replace("\\","/").rstrip("/")
                    if norm.casefold()==old.casefold(): return current
                    if norm.casefold().startswith(old.casefold()+"/"): return str(Path(current)/norm[len(old)+1:])
                return value
            if isinstance(value,dict):
                return {k:json.dumps(relocate(json.loads(v)),ensure_ascii=False,sort_keys=True)
                        if k in {'matrix_files','graph_inputs','gene_set_inputs'} and isinstance(v,str) and v else relocate(v) for k,v in value.items()}
            if isinstance(value,list): return [relocate(v) for v in value]
            return value
        state=relocate(state)
        state["relocation_map"]=str(final/"relocation.csv")
        state["project_file"]=str(final/"project.proms.json")
        state["migration_warnings"]=manifest.get("warnings",[])
        # If the original library was empty, use a fresh local library.
        if state.get("results_root")==manifest["state"].get("results_root"):
            state["results_root"]=str(final/"library")
        save_session(staging/"project.proms.json",state)
        (staging/"import-manifest.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding="utf-8")
        staging.rename(final)
        return final/"project.proms.json",state
    except BaseException:
        # Only this function's fresh staging directory is eligible for cleanup.
        if staging.exists() and staging.parent==parent and staging.name.startswith(".proms-import-"):
            shutil.rmtree(staging)
        raise
