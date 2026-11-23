"""Archive the completed portable folder without bundling local run data."""

from __future__ import annotations

from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile
import argparse
import hashlib
import json


def main() -> None:
    parser=argparse.ArgumentParser()
    parser.add_argument('--package',required=True)
    parser.add_argument('--output',required=True)
    args=parser.parse_args()
    package = Path(args.package).resolve()
    archive_path = Path(args.output).resolve()
    if archive_path.is_relative_to(package): raise SystemExit('ZIP must be outside the package folder')
    if not (package / "_internal").is_dir():
        raise SystemExit(f"Package runtime missing: {package}")
    for name in ('RELEASE.json','README-运行说明.txt','THIRD-PARTY-NOTICES.txt','verification/summary.json'):
        if not (package/name).is_file():raise SystemExit('Missing distribution evidence or notice: '+name)
    entry = json.loads((package / 'RELEASE.json').read_text(encoding='utf-8'))['entry']
    if Path(entry).name != entry or Path(entry).suffix.lower() != '.exe' or not (package / entry).is_file():
        raise SystemExit(f"Package executable missing or invalid: {entry}")
    forbidden={'web-workspace-settings.json','workspace-settings.json','user-preferences.json','web-workspace-settings-analysis.json','web-workspace-settings-batch.json','web-workspace-settings-custom.json','web-workspace-settings-plotting.json','更多分析工具.cmd','Start-Legacy.cmd'}
    for path in package.rglob('*'):
        if path.is_file() and (path.name in forbidden or (path.name.startswith('web-workspace-settings') and path.suffix=='.json') or path.relative_to(package).parts[0] in {'runs','logs','presets','.work','node_modules','项目结果'}):
            raise SystemExit('Local user/build state must not be distributed: '+str(path))
    files=sorted(p for p in package.rglob('*') if p.is_file() and p.name!='FILE-MANIFEST.json')
    inventory={str(p.relative_to(package)).replace('\\','/'):{'size':p.stat().st_size,'sha256':hashlib.sha256(p.read_bytes()).hexdigest()} for p in files}
    (package/'FILE-MANIFEST.json').write_text(json.dumps(inventory,ensure_ascii=False,indent=2),encoding='utf-8')
    with ZipFile(archive_path, mode="x", compression=ZIP_DEFLATED, compresslevel=6) as archive:
        for path in sorted(package.rglob("*")):
            if not path.is_file():
                continue
            relative = path.relative_to(package)
            if relative.parts[0] in {"runs", "logs"}:
                continue
            archive.write(path, Path(package.name) / relative)
    print(f"Portable archive ready: {archive_path}")
    with ZipFile(archive_path) as archive:
        damaged=archive.testzip()
        if damaged:raise RuntimeError('ZIP CRC failure: '+damaged)
    checksum=hashlib.sha256(archive_path.read_bytes()).hexdigest()
    archive_path.with_suffix('.zip.sha256').write_text(checksum+'  '+archive_path.name+'\n',encoding='ascii')
    print(f'Size: {archive_path.stat().st_size}; SHA256: {checksum}; ZIP CRC verified')


if __name__ == "__main__":
    main()
