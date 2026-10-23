"""Resolve imported project references without changing original manifests or hashes."""
from __future__ import annotations
import csv, os
from pathlib import Path

def path_map() -> list[tuple[str,str]]:
    file=os.environ.get("PROMS_PASS_PATH_MAP","")
    if not file or not Path(file).is_file(): return []
    with Path(file).open("r",encoding="utf-8-sig",newline="") as handle:
        reader=csv.DictReader(handle)
        if reader.fieldnames!=["original","current"]: return []
        return sorted(((row["original"],row["current"]) for row in reader),key=lambda x:-len(x[0]))

def resolve_reference(value: str) -> str:
    normal=value.replace("\\","/").rstrip("/")
    for original,current in path_map():
        original=original.replace("\\","/").rstrip("/")
        if normal.casefold()==original.casefold(): return current
        if normal.casefold().startswith(original.casefold()+"/"):
            return str(Path(current)/normal[len(original)+1:])
    return value

def relocate_values(value):
    if isinstance(value,str): return resolve_reference(value)
    if isinstance(value,list): return [relocate_values(x) for x in value]
    if isinstance(value,tuple): return tuple(relocate_values(x) for x in value)
    if isinstance(value,dict): return {key:relocate_values(x) for key,x in value.items()}
    return value
