"""Additional synthetic UI fixtures; never reads experiments or personal settings."""
from pathlib import Path
import argparse
import hashlib
import json
import shutil
import sys
import xml.etree.ElementTree as ET
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from openpyxl import Workbook
from tests.test_maxquant_import import MaxQuantTests
from tests.test_david_custom import Service


def prepare(root):
    root=Path(root);data=json.loads((root/'connection.json').read_text(encoding='utf-8'))
    extra=root/'extra-inputs';extra.mkdir(exist_ok=False)
    case=MaxQuantTests();case.setUp()
    try:
        shutil.copytree(case.txt,extra/'MaxQuant 合成')
        shutil.copy2(case.reference,extra/'reference.txt');shutil.copy2(case.fasta,extra/'search.fasta')
    finally:case.doCleanups()
    path=extra/'名称映射.xlsx';book=Workbook();book.active.title='说明';book.active.append(['SYNTHETIC ONLY'])
    sheet=book.create_sheet('基因');sheet.append(['Synthetic only']);sheet.append(['NCBI GeneID','Gene name'])
    for identifier,name in [('7157','TP53'),('1956','EGFR'),('5290','PIK3CA')]:sheet.append([identifier,name])
    book.save(path);book.close()
    bg=extra/'背景.tsv';bg.write_text('NCBI GeneID\tGene name\n7157\tTP53\n1956\tEGFR\n5290\tPIK3CA\n1000\tLOC1000\n',encoding='utf-8')
    shutil.copy2(Path(__file__).resolve().parents[1]/'config/sample-design.csv',extra/'sample-design.csv')
    data['fixtures'].update(maxquant=str(extra/'MaxQuant 合成'),reference=str(extra/'reference.txt'),fasta=str(extra/'search.fasta'),mapped_lists=str(path),mapped_background=str(bg))
    data['fixtures']['sample_design']=str(extra/'sample-design.csv')
    (root/'connection.json').write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
    hashes={str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in extra.rglob('*') if p.is_file()}
    (root/'extra-input-sha256-before.json').write_text(json.dumps(hashes,ensure_ascii=False,indent=2),encoding='utf-8')
    methods=['authenticate','getConversionTypes','addList','getSpecies','setCurrentSpecies','getCurrentSpecies','getAllPopulationNames','getCurrentPopulation','getCurrentList','setCurrentList','setCurrentPopulation','setCategories','getChartReport']
    service=Service();responses={}
    for method in methods:
        tree,raw=service.call(method,*(['0'] if method=='setCurrentPopulation' else []));node=tree.find('.//return')
        responses[method]=''.join(ET.tostring(n,encoding='unicode') for n in node) if list(node) else node.text or ''
    (root/'offline-david-responses.json').write_text(json.dumps(responses,ensure_ascii=False,indent=2),encoding='utf-8')
    print('Synthetic-only extras prepared: '+str(extra))


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('root');prepare(parser.parse_args().root)
