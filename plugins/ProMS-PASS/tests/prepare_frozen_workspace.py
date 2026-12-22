"""Copy synthetic fixtures without changing bytes; request a frozen offline server."""
import argparse,hashlib,json,shutil
from pathlib import Path

def prepare(source,target):
    source=Path(source).resolve();target=Path(target).resolve();target.mkdir(parents=True,exist_ok=False)
    connection=json.loads((source/'connection.json').read_text(encoding='utf-8'))
    for name in ('inputs','extra-inputs','prerequisite-results'):shutil.copytree(source/name,target/name)
    def relocate(value):
        if isinstance(value,str):return value.replace(str(source),str(target))
        if isinstance(value,list):return [relocate(v) for v in value]
        if isinstance(value,dict):return {k:relocate(v) for k,v in value.items()}
        return value
    for name in ('input-sha256-before.json','extra-input-sha256-before.json'):
        hashes={relocate(k):v for k,v in json.loads((source/name).read_text(encoding='utf-8')).items()}
        for filename,expected in hashes.items():assert hashlib.sha256(Path(filename).read_bytes()).hexdigest()==expected,filename
        (target/name).write_text(json.dumps(hashes,ensure_ascii=False,indent=2),encoding='utf-8')
    responses=json.loads((source/'offline-david-responses.json').read_text(encoding='utf-8'))
    request={'synthetic_only':True,'workspace_acceptance':True,'output':str(target),'fixtures':relocate(connection['fixtures']),'offline_david_responses':responses}
    path=target/'frozen-request.json';path.write_text(json.dumps(request,ensure_ascii=False,indent=2),encoding='utf-8')
    print(path)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--source',required=True);p.add_argument('--output',required=True);a=p.parse_args();prepare(a.source,a.output)
