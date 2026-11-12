"""Synthetic React acceptance server. All DAVID calls use an offline fixture.

Run with --output pointing to a NEW directory and explicit R environment.
The browser check reads connection.json from that directory. No real inputs or
personal settings are read; no Tk window or public DAVID connection is opened.
"""
from pathlib import Path
import argparse
import csv
import hashlib
import json
import os
import shutil
import sys
import threading

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from openpyxl import Workbook,load_workbook
from app.desktop_api import DesktopState, DesktopServer
from app.release_verify import synthetic_inputs, tree_hashes
from app.proteomics import run_preprocess, CONFIG_DIR, read_settings
from app.acetylation import run_acetyl_preprocess
from app.graph_site import run_site_count
from app.output_paths import scoped_run_root
from tests.test_desktop_custom import matrix_fixture
from tests.test_david_custom import Service
from app import david_analysis


def fixtures(root):
    inputs=root/'inputs';inputs.mkdir()
    matrix,rules=matrix_fixture(inputs)
    protein,acetyl=synthetic_inputs(inputs/'omics')
    # Explicit synthetic identifiers allow DAVID result-source previews; all
    # service responses remain offline fixtures, never biological validation.
    for path,header in ((protein,1),(acetyl,2)):
        book=load_workbook(path);sheet=book.active;column=sheet.max_column+1
        sheet.cell(header,column,'NCBI GeneID')
        for row in range(header+1,sheet.max_row+1):
            number=int(str(sheet.cell(row,1).value).rsplit('_',1)[-1])
            sheet.cell(row,1,f'XP_{number:06d}')
            sheet.cell(row,column,('7157','1956','5290')[(number//3)%3])
        book.save(path);book.close()
    # Counts vary across replicates so the original site-count statistics have
    # finite test cases. This is a distinct synthetic input, never experimental.
    sites=inputs/'位点合成.xlsx';book=Workbook();sheet=book.active
    sheet.append(['SYNTHETIC ONLY']);sheet.append(['Protein accession','Position','Amino acid','Protein description','Gene name','Modified sequence',*[f'Intensity {g}_{i}' for g in ('SCRaV','Con') for i in (1,2,3)]])
    for n in range(1,25):
        for site in range(1,5):
            counts=[4,3,4,2,3,2] if n%2 else [2,3,2,4,3,4]
            sheet.append([f'XP_SYNTH_{n:04d}',site*10,'K','SYNTHETIC ONLY',f'Gene{n}','_K_',*[100+n+site if site<=count else 0 for count in counts]])
    book.save(sites)
    chart=inputs/'富集合成.xlsx';book=Workbook();book.remove(book.active)
    for direction in ('Up','Down'):
        sheet=book.create_sheet(direction);sheet.append(['SYNTHETIC ONLY'])
        sheet.append(['Category','Term','Count','P-Value','Benjamini','Fold Enrichment'])
        for i,category in enumerate(('GOTERM_BP_DIRECT','GOTERM_CC_DIRECT','GOTERM_MF_DIRECT','KEGG_PATHWAY'),1):
            term=f'GO:{i:07d}~Synthetic {i}' if i<4 else 'hsa04110:Synthetic cell cycle'
            sheet.append([category,term,3+i,.001*i,.01*i,2+i])
    book.save(chart)
    venn=[]
    for i in range(2):
        p=inputs/f'鉴定表{i+1}.xlsx';book=Workbook();book.active.title='说明';book.active.append(['SYNTHETIC ONLY'])
        sheet=book.create_sheet('实际编号');sheet.append(['SYNTHETIC ONLY']);sheet.append(['Identifier','Label'])
        for n in range(1+i*5,21+i*5):sheet.append([f'XP_{n:04d}',f'G{n}'])
        book.save(p);venn.append(str(p))
    coverage=inputs/'酶覆盖.csv';coverage.write_text('class,family,detected\nWriter,A,3\nWriter,B,5\nEraser,C,2\n',encoding='utf-8-sig')
    enzyme=inputs/'酶散点.xlsx';book=Workbook();sheet=book.active
    sheet.append(['figure','level','source_file','source_sheet','fc_source','p_source','family','gene_id','gene_name','accession','fc','log2fc_source','p_value','color_group','point_color','highlight'])
    for figure in ('fig2_protein_scatter.png','fig3_acetyl_scatter.png'):
        for i in range(1,21):sheet.append([figure,'SYNTHETIC','','','','','A',str(i),f'G{i}',f'XP_{i}',2 if i%2 else .4,0,.01 if i%2 else .2,'A','#70AD47' if i%2 else '#BDBDBD','true'])
    book.save(enzyme)
    lists=inputs/'编号合成.xlsx';book=Workbook();book.active.title='说明';book.active.append(['SYNTHETIC ONLY'])
    sheet=book.create_sheet('编号');sheet.append(['SYNTHETIC ONLY']);sheet.append(['GeneID','Description'])
    for identifier in ('7157','1956','5290'):sheet.append([identifier,'SYNTHETIC'])
    book.save(lists)
    from tests.test_generic_plots import fixtures as general_fixtures
    general=general_fixtures(inputs/'general')
    duplicate=inputs/'重复列大表.csv';duplicate.write_text('ID,Value,Value\n'+''.join(f'item-{i},{i+1},{2*i+3}\n' for i in range(125)),encoding='utf-8')
    with scoped_run_root(root/'prerequisite-results'):
        pro=run_preprocess(protein,CONFIG_DIR/'sample-design.csv',read_settings(CONFIG_DIR/'analysis-defaults.csv'))
        ace=run_acetyl_preprocess(acetyl,pro.files['中心化结果表'])
        site=run_site_count(sites)
    shutil.copy2(acetyl,ace.run_dir/'ace.xlsx')
    return {'general':general,'duplicate':str(duplicate),'matrix':str(matrix),'rules':rules,'protein':str(protein),'acetyl':str(acetyl),'sites':str(sites),'chart':str(chart),'venn':venn,'coverage':str(coverage),'enzyme':str(enzyme),'lists':str(lists),'joint_protein':str(pro.run_dir),'joint_acetyl':str(ace.run_dir),'site_dir':str(site.run_dir)}


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',required=True);parser.add_argument('--reuse',action='store_true');options=parser.parse_args()
    root=Path(options.output).resolve()
    if not options.reuse: root.mkdir(parents=True,exist_ok=False)
    elif not (root/'connection.json').is_file(): raise RuntimeError('Reuse only supports an existing synthetic acceptance directory')
    (root/'tmp').mkdir(exist_ok=options.reuse);os.environ['TEMP']=os.environ['TMP']=str(root/'tmp')
    import tempfile
    tempfile.tempdir=str(root/'tmp')
    if options.reuse:
        source=json.loads((root/'connection.json').read_text(encoding='utf-8'))['fixtures']
        assert tree_hashes(root/'inputs')==json.loads((root/'input-sha256-before.json').read_text(encoding='utf-8'))
    else:
        source=fixtures(root)
        (root/'input-sha256-before.json').write_text(json.dumps(tree_hashes(root/'inputs'),ensure_ascii=False,indent=2),encoding='utf-8')
    services=[]
    def offline_service(*args,**kwargs):
        service=Service();services.append(service);original=service.call
        def call(method,*args):
            tree,raw=original(method,*args)
            if method=='getChartReport':
                import xml.etree.ElementTree as ET
                node=next(n for n in tree.iter() if n.tag=='return');kegg=ET.fromstring(ET.tostring(node))
                kegg.find('categoryName').text='KEGG_PATHWAY';kegg.find('termName').text='hsa04151:Synthetic pathway'
                tree.find('getChartReportResponse').append(kegg);raw=ET.tostring(tree)
            return tree,raw
        service.call=call;return service
    david_analysis.DavidSOAPClient=offline_service
    state=DesktopState(root/'preferences.json')
    state.settings={'project':'自定义迁移合成验收','results_root':str(root/'results'),'rscript':os.environ.get('PROMS_PASS_RSCRIPT','')}
    state.open_legacy=lambda: (_ for _ in ()).throw(AssertionError('Legacy window forbidden during acceptance'))
    server=DesktopServer(state)
    connection={'url':server.url,'output':str(root),'fixtures':source,'scope':'synthetic local React/Python/R; DAVID offline injected interface fixture','version':state.bootstrap()['version']}
    (root/'connection.json').write_text(json.dumps(connection,ensure_ascii=False,indent=2),encoding='utf-8')
    # Test-only local control keeps fault injection outside application APIs.
    from app import presets
    presets.PRESETS_DIR=root/'presets'
    from app import david_email_settings
    david_email_settings.load_email=lambda:''
    original=presets.STAGES['protein_pca'];failure=root/'fail-next-pca.flag'
    def controlled_failure(context):
        if failure.is_file():failure.unlink();raise RuntimeError('SYNTHETIC controlled PCA failure')
        while (root/'hold-pca.flag').is_file() and not context.cancel_event.is_set():threading.Event().wait(.05)
        return original.executor(context)
    from dataclasses import replace
    presets.STAGES['protein_pca']=replace(original,executor=controlled_failure)
    generic=presets.STAGES['generic_pca']
    def controlled_generic(context):
        if (root/'fail-next-generic.flag').is_file():(root/'fail-next-generic.flag').unlink();raise RuntimeError('SYNTHETIC controlled generic failure')
        while (root/'hold-generic.flag').is_file() and not context.cancel_event.is_set():threading.Event().wait(.05)
        return generic.executor(context)
    presets.STAGES['generic_pca']=replace(generic,executor=controlled_generic)
    def save_fixture_report():
        while not (root/'finish.flag').exists():threading.Event().wait(.5)
        report={'scope':'offline injected DAVID interface fixture; not real online validation','sessions':[[method for method,args in s.calls] for s in services], 'inputs_unchanged':tree_hashes(root/'inputs')==json.loads((root/'input-sha256-before.json').read_text(encoding='utf-8'))}
        (root/'server-verification.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    threading.Thread(target=save_fixture_report,daemon=True).start()
    print(server.url,flush=True);server.serve_forever()


if __name__=='__main__':main()
