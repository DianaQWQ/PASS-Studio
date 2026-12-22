"""Native preprocessing GeneID input regression; all DAVID responses are simulated."""
import csv
import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from openpyxl import Workbook
from app import david_analysis as d
from app.david_inputs import select_table
from app.output_paths import scoped_run_root
from app.proteomics import PipelineError
from app.xlsx_reader import load_workbook
from test_david_background import PopulationClient


class NativeGeneIDTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.scope=scoped_run_root(self.root/'runs');self.scope.__enter__()
        self.addCleanup(self.scope.__exit__,None,None,None)

    def source(self,dataset,*,missing_column=False,empty=False):
        folder=self.root/(dataset+str(len(list(self.root.iterdir()))));folder.mkdir()
        rows=[('XP_1.1','g1','101'),('XP_2.1','g2','101'),
              ('XP_3.1','g3','202'),('XP_4.1','g4',''),
              ('XP_5.1','g5','999.0'),('XP_6.1','LOC999','303'),
              ('XP_7.1','nonsignificant','404')]
        title={'protein':('pro_DE.xlsx','All','Up','Down'),
               'acetyl':('ace_pro_merged.xlsx','All_Filtered','Up (FC>=1.5 & P<0.05)','Down (FC<=0.667 & P<0.05)')}[dataset]
        path=folder/title[0];book=Workbook();book.remove(book.active)
        for name,selected in ((title[1],rows),(title[2],rows[:2]),(title[3],rows[2:6])):
            sheet=book.create_sheet(name)
            headers=['Protein accession' if dataset=='protein' else 'ACE protein accession','Protein description','Gene name']
            if not missing_column:headers.append('NCBI GeneID')
            sheet.append(headers)
            for accession,gene,identifier in selected:
                row=[accession,'protein [Siniperca chuatsi]',gene]
                if not missing_column:row.append('' if empty else identifier)
                sheet.append(row)
        book.save(path)
        values={'status':'complete','stage':'preprocess' if dataset=='protein' else 'acetyl'}
        if dataset=='protein':
            (folder/'pro_centered.xlsx').write_bytes(b'fixture')
            values['pro_DE_md5']=hashlib.md5(path.read_bytes()).hexdigest()
        else:
            data=folder/'acetyl_results.csv';data.write_text('fixture',encoding='utf-8')
            values.update(module='acetylation',workbook_md5=hashlib.md5(path.read_bytes()).hexdigest(),csv_md5=hashlib.md5(data.read_bytes()).hexdigest())
        self.manifest(folder,values)
        return folder,path,title

    def manifest(self,folder,values):
        with (folder/'run_info.tsv').open('w',encoding='utf-8-sig',newline='') as handle:
            writer=csv.writer(handle,delimiter='\t');writer.writerow(['key','value']);writer.writerows(values.items())

    def test_both_omics_directions_and_all_comparable_background(self):
        for dataset in ('protein','acetyl'):
            folder,path,title=self.source(dataset);before=path.read_bytes()
            for direction,expected in (('up',('101',)),('down',('202','303'))):
                with self.subTest(dataset=dataset,direction=direction):
                    selection=select_table(folder,dataset,direction,'ENTREZ_GENE_ID')
                    self.assertEqual(selection.genes,expected);self.assertEqual(selection.gene_column,'NCBI GeneID')
                    background=select_table(folder,dataset,direction,'ENTREZ_GENE_ID',background=True)
                    self.assertEqual(background.genes,('101','202','303','404'))
                    self.assertEqual(background.sheet,title[1]);self.assertEqual(selection.source_species,'Siniperca chuatsi')
            down=select_table(folder,dataset,'down','ENTREZ_GENE_ID')
            self.assertEqual([r['decision'] for r in down.audit],['included','missing','invalid_gene_id','included'])
            self.assertEqual(select_table(folder,dataset,'up','ENTREZ_GENE_ID').audit[1]['decision'],'duplicate')
            self.assertEqual(select_table(folder,dataset,'down','ENTREZ_GENE_ID',loc_policy='exclude').genes,('202',))
            self.assertEqual(path.read_bytes(),before)

    def test_controlled_service_single_and_both_directions_export_excel(self):
        for dataset in ('protein','acetyl'):
            folder,_,_=self.source(dataset)
            for direction in ('up','down','both'):
                with self.subTest(dataset=dataset,direction=direction):
                    clients=[]
                    def create():
                        client=PopulationClient();clients.append(client);return client
                    with patch.object(d,'DavidSOAPClient',side_effect=create):
                        result=d.run_david_analysis(folder,dataset,direction,'Siniperca chuatsi','test@example.invalid',id_type='ENTREZ_GENE_ID',background_mode='source')
                    self.assertEqual(result.metrics['status'],'complete')
                    expected=['101','202,303'] if direction=='both' else ['101' if direction=='up' else '202,303']
                    self.assertEqual([[a[0] for m,a in c.calls if m=='addList' and a[-1]==0][0] for c in clients],expected)
                    for client in clients:
                        self.assertEqual([a[:2] for m,a in client.calls if m=='addList' and a[-1]==1],[('101,202,303,404','ENTREZ_GENE_ID')])
                    workbook=next(p for p in result.files.values() if Path(p).name=='DAVID_results.xlsx')
                    book=load_workbook(workbook,read_only=True)
                    try:
                        self.assertEqual(book.sheetnames,['Up','Down'] if direction=='both' else ['Up' if direction=='up' else 'Down'])
                        for sheet in book:
                            self.assertIn('成员基因名',next(sheet.values));self.assertGreater(sheet.max_row or len(list(sheet.values)),1)
                    finally:book.close()

    def test_missing_column_and_all_missing_stop_before_network(self):
        for dataset in ('protein','acetyl'):
            for kw,message in (({'missing_column':True},'NCBI GeneID'),({'empty':True},'没有可提交的有效编号')):
                folder,_,_=self.source(dataset,**kw)
                with patch.object(d,'DavidSOAPClient') as client:
                    with self.assertRaisesRegex(PipelineError,message):
                        d.run_david_analysis(folder,dataset,'up','Siniperca chuatsi','',id_type='ENTREZ_GENE_ID',background_mode='source',prepare_only=True)
                    client.assert_not_called()

    def test_integrity_species_and_background_checks_remain(self):
        for dataset in ('protein','acetyl'):
            folder,path,_=self.source(dataset)
            with patch.object(d,'DavidSOAPClient') as client:
                with self.assertRaisesRegex(PipelineError,'物种'):
                    d.run_david_analysis(folder,dataset,'up','Danio rerio','test@example.invalid',id_type='ENTREZ_GENE_ID',background_mode='source')
                client.assert_not_called()
            path.write_bytes(path.read_bytes()+b'changed')
            with self.assertRaises(PipelineError):select_table(folder,dataset,'up','ENTREZ_GENE_ID')
            self.manifest(folder,{'stage':'preprocess' if dataset=='protein' else 'acetyl','status':'failed'})
            with self.assertRaises(PipelineError):select_table(folder,dataset,'up','ENTREZ_GENE_ID')
        folder,_,_=self.source('protein');bg=self.root/'background.txt';bg.write_text('101\n',encoding='utf-8')
        with patch.object(d,'DavidSOAPClient') as client:
            with self.assertRaisesRegex(PipelineError,'不在背景内'):
                d.run_david_analysis(folder,'protein','down','Siniperca chuatsi','test@example.invalid',id_type='ENTREZ_GENE_ID',background_mode='file',background_file=str(bg))
            client.assert_not_called()

    def test_old_refseq_results_work_without_geneid(self):
        for dataset in ('protein','acetyl'):
            folder,_,_=self.source(dataset,missing_column=True)
            self.assertEqual(select_table(folder,dataset,'up','REFSEQ_PROTEIN').genes,('XP_1','XP_2'))
            self.assertEqual(select_table(folder,dataset,'down','REFSEQ_PROTEIN').genes,('XP_3','XP_4','XP_5','XP_6'))
            self.assertEqual(len(select_table(folder,dataset,'up','REFSEQ_PROTEIN',background=True).genes),7)

    def test_missing_background_column_does_not_use_differential_union(self):
        for dataset in ('protein','acetyl'):
            folder,path,title=self.source(dataset)
            from openpyxl import load_workbook as edit_workbook
            book=edit_workbook(path);book[title[1]].cell(1,4,'Unavailable');book.save(path);book.close()
            with (folder/'run_info.tsv').open(encoding='utf-8-sig') as handle:
                values=dict(list(csv.reader(handle,delimiter='\t'))[1:])
            values['pro_DE_md5' if dataset=='protein' else 'workbook_md5']=hashlib.md5(path.read_bytes()).hexdigest()
            self.manifest(folder,values)
            self.assertEqual(select_table(folder,dataset,'up','ENTREZ_GENE_ID').genes,('101',))
            with self.assertRaisesRegex(PipelineError,'NCBI GeneID') as error:
                select_table(folder,dataset,'up','ENTREZ_GENE_ID',background=True)
            self.assertIn(str(path),str(error.exception));self.assertIn(title[1],str(error.exception))

    def test_historical_annotation_status_rule_is_preserved(self):
        folder,path,_=self.source('protein')
        from openpyxl import load_workbook as edit_workbook
        from app.proteomics import RunResult
        book=edit_workbook(path);sheet=book['Up'];sheet.cell(1,5,'Annotation status')
        sheet.cell(2,5,'confirmed');sheet.cell(3,5,'ambiguous');book.save(path);book.close()
        result=RunResult(folder,{'stage':'gene-annotation','species':'Siniperca chuatsi'},{},'')
        with patch.object(d,'_source',return_value=(result,path,'Up')):
            selection=select_table(folder,'protein','up','ENTREZ_GENE_ID')
        self.assertEqual(selection.genes,('101',));self.assertEqual(selection.audit[1]['decision'],'unverified_annotation')
