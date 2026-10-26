import csv
import copy
import hashlib
import json
import os
from pathlib import Path
import tempfile
import threading
import tkinter as tk
import unittest
import xml.etree.ElementTree as ET
from unittest.mock import patch
from openpyxl import Workbook
from app import david_analysis as d, presets
from app.xlsx_reader import load_workbook
from app.enrichment import read_david
from app.proteomics import PipelineError, RunResult
from app.output_paths import scoped_run_root
from app.david_email_settings import email_variable, load_email, save_email
from test_david_background import PopulationClient


class PairedDavidTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.source=self.root/'source';self.source.mkdir()
        self.fixture()
        self.scope=scoped_run_root(self.root/'runs');self.scope.__enter__();self.addCleanup(self.scope.__exit__,None,None,None)

    def fixture(self,empty_up=False,invalid_down=False):
        book=Workbook(write_only=True)
        rows=[('XP_'+str(i)+'.1','protein [Siniperca chuatsi]','gene'+str(i)) for i in range(1,5)]
        for name,data in (('All',rows),('Up',[] if empty_up else rows[:2]),('Down',rows[2:])):
            sheet=book.create_sheet(name)
            sheet.append(('Protein accession','Protein description','wrong' if invalid_down and name=='Down' else 'Gene name'))
            for row in data:sheet.append(row)
        path=self.source/'pro_DE.xlsx';book.save(path)
        (self.source/'pro_centered.xlsx').write_bytes(b'fixture')
        with (self.source/'run_info.tsv').open('w',encoding='utf-8-sig',newline='') as handle:
            writer=csv.writer(handle,delimiter='\t');writer.writerow(('key','value'))
            writer.writerows({'stage':'preprocess','status':'complete','pro_DE_md5':hashlib.md5(path.read_bytes()).hexdigest()}.items())

    def run_pair(self,**kwargs):
        return d.run_david_analysis(self.source,'protein','both','Siniperca chuatsi','person@example.invalid',
            id_type='REFSEQ_PROTEIN',background_mode='source',**kwargs)

    def factory(self,fail_second=False,cancel=None):
        clients=[]
        class Client(PopulationClient):
            def call(client,method,*args):
                if method=='getChartReport' and fail_second and len(clients)==2:
                    raise PipelineError('temporary failure for person@example.invalid')
                root,raw=super(Client,client).call(method,*args)
                if method=='getChartReport':
                    if cancel is not None:cancel.set()
                    for node in root.iter():
                        if node.tag.rsplit('}',1)[-1]=='termName':node.text='GO:0000001~'+('up process' if len(clients)==1 else 'down process')
                    response=next(node for node in root.iter() if node.tag.rsplit('}',1)[-1]=='getChartReportResponse')
                    term=copy.deepcopy(next(node for node in response if node.tag.rsplit('}',1)[-1]=='return'))
                    for node in term:
                        if node.tag.rsplit('}',1)[-1]=='categoryName':node.text='KEGG_PATHWAY'
                        if node.tag.rsplit('}',1)[-1]=='termName':node.text='dre00010:Test pathway'
                    response.append(term)
                    raw=ET.tostring(root)
                return root,raw
        def create():
            client=Client();clients.append(client);return client
        return clients,create

    def test_prepare_both_without_network_and_keep_separate_gene_sheets(self):
        before=(self.source/'pro_DE.xlsx').read_bytes()
        with patch.object(d,'DavidSOAPClient') as network:result=self.run_pair(prepare_only=True);network.assert_not_called()
        self.assertEqual(result.metrics['direction'],'both')
        self.assertEqual(result.metrics['up_submitted_genes'],'2')
        book=load_workbook(result.files['上下调基因列表 Excel'],read_only=True,data_only=True)
        try:
            self.assertEqual(book.sheetnames,['Up','Down'])
            self.assertEqual(list(book['Up'].values)[1:],[('XP_1',),('XP_2',)])
            self.assertEqual(list(book['Down'].values)[1:],[('XP_3',),('XP_4',)])
        finally:book.close()
        self.assertEqual((self.source/'pro_DE.xlsx').read_bytes(),before)

    def test_independent_sessions_and_chart_import_never_mix_directions(self):
        clients,create=self.factory()
        with patch.object(d,'DavidSOAPClient',side_effect=create):result=self.run_pair()
        self.assertEqual(result.metrics['status'],'complete');self.assertEqual(len(clients),2)
        foregrounds=[[a for m,a in c.calls if m=='addList' and a[-1]==0] for c in clients]
        self.assertEqual([r[0][0] for r in foregrounds],['XP_1,XP_2','XP_3,XP_4'])
        for client in clients:
            self.assertEqual([a[0] for m,a in client.calls if m=='addList' and a[-1]==1],['XP_1,XP_2,XP_3,XP_4'])
        for direction,term in (('Up','up process'),('Down','down process')):
            records,_=read_david(result.files['GO Chart'],'go',dataset='蛋白组',direction=direction,species='Siniperca chuatsi',background='自定义背景')
            self.assertEqual(len(records),1);self.assertEqual(records[0]['term_name'],term)
        with self.assertRaisesRegex(PipelineError,'分别选择'):
            read_david(result.files['GO Chart'],'go',dataset='蛋白组',direction='All',species='Siniperca chuatsi',background='自定义背景')

    def test_local_error_in_second_direction_prevents_all_uploads(self):
        self.fixture(invalid_down=True)
        with patch.object(d,'DavidSOAPClient') as network:result=self.run_pair();network.assert_not_called()
        self.assertEqual(result.metrics['status'],'failed')
        self.assertEqual(result.metrics['up_status'],'blocked')
        self.assertEqual(result.metrics['down_status'],'failed')

    def test_partial_failure_keeps_success_and_redacts_contact(self):
        clients,create=self.factory(fail_second=True)
        with patch.object(d,'DavidSOAPClient',side_effect=create):result=self.run_pair()
        self.assertEqual(result.metrics['status'],'partial')
        self.assertEqual(result.metrics['up_status'],'complete');self.assertEqual(result.metrics['down_status'],'failed')
        self.assertEqual(result.metrics['down_go_terms'],'0')
        self.assertNotIn('person@example.invalid',result.log)
        self.assertIn('[邮箱]',result.log)
        self.assertTrue(result.files['上下调富集结果 Excel'].is_file())

    def test_cancel_does_not_start_second_upload(self):
        cancel=threading.Event();clients,create=self.factory(cancel=cancel)
        with patch.object(d,'DavidSOAPClient',side_effect=create):result=self.run_pair(cancel_event=cancel)
        self.assertEqual(result.metrics['status'],'cancelled');self.assertEqual(len(clients),1)

    def test_empty_direction_is_saved_but_not_submitted(self):
        self.fixture(empty_up=True);clients,create=self.factory()
        with patch.object(d,'DavidSOAPClient',side_effect=create):result=self.run_pair()
        self.assertEqual(result.metrics['status'],'complete');self.assertEqual(len(clients),1)
        self.assertEqual(result.metrics['up_status'],'empty')
        book=load_workbook(result.files['GO Chart'],read_only=True)
        try:self.assertEqual(len(list(book['Up'].values)),1)
        finally:book.close()

    def test_custom_foreground_is_not_run_twice_as_two_directions(self):
        file=self.root/'custom.txt';file.write_text('gene1\n',encoding='utf-8')
        with patch.object(d,'DavidSOAPClient') as network:
            with self.assertRaisesRegex(PipelineError,'没有上下调分类'):self.run_pair(foreground_file=str(file))
            network.assert_not_called()

    def test_preset_plots_each_direction_individually(self):
        clients,create=self.factory();calls=[]
        def graph(key,source,values,cancel_event=None):
            calls.append((key,values['direction']))
            path=self.root/(key+'-'+values['direction']+'.png');path.write_bytes(b'fixture')
            return RunResult(path.parent,{'status':'complete'},{'图形 PNG':path},'')
        preset=presets.WorkflowPreset('paired',('david_enrichment','go_bubble','kegg_bubble'),'',{}, {},
            david_settings={'species':'Siniperca chuatsi','direction':'both','id_type':'REFSEQ_PROTEIN','background_mode':'source'})
        with patch.object(d,'DavidSOAPClient',side_effect=create),patch('app.graphs.run_graph',side_effect=graph):
            result=presets.run_batch(preset,[presets.BatchItem('one',preprocess_dir=str(self.source))],david_email='person@example.invalid')
        self.assertEqual(result.status,'complete')
        self.assertEqual(calls,[('go_bubble','Up'),('go_bubble','Down'),('kegg_bubble','Up'),('kegg_bubble','Down')])


class DavidContactTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.patch=patch.dict(os.environ,{'PROMS_PASS_USER_SETTINGS':str(self.root/'preferences.json')})
        self.patch.start();self.addCleanup(self.patch.stop)

    def test_email_persists_across_app_instances_and_invalid_edits_preserve_last_valid(self):
        root=tk.Tk();root.withdraw()
        var=email_variable(root);var.set('user@example.invalid')
        self.assertEqual(load_email(),'user@example.invalid')
        self.assertIs(email_variable(root),var)
        var.set('incomplete@');self.assertEqual(load_email(),'user@example.invalid')
        root.destroy()
        second=tk.Tk();second.withdraw()
        try:
            self.assertEqual(email_variable(second).get(),'user@example.invalid')
            email_variable(second).set('');self.assertEqual(load_email(),'')
        finally:second.destroy()

    def test_paired_result_buttons_handoff_the_selected_direction(self):
        import app.main as main
        with patch.object(main,'RUNS_DIR',self.root/'runs'):
            app=main.ProMSApp();app.withdraw()
        try:
            app._show_page('david');panel=app.david_panel
            chart=self.root/'paired.xlsx';chart.write_bytes(b'fixture')
            metrics={'status':'complete','stage':'david-enrichment','direction':'both','dataset':'protein',
                     'species':'Siniperca chuatsi','id_type':'REFSEQ_PROTEIN','background_label':'自定义背景',
                     'up_status':'complete','down_status':'complete','up_go_terms':'1','down_go_terms':'1',
                     'up_kegg_terms':'1','down_kegg_terms':'1','go_terms':'2','kegg_terms':'2'}
            result=RunResult(self.root,metrics,{'GO Chart':chart,'KEGG Chart':chart},'')
            panel._show_result(result,'online')
            buttons={button.cget('text'):button for button in panel.graph_actions.winfo_children()}
            self.assertEqual(set(buttons),{'上调 · GO','下调 · GO','上调 · KEGG','下调 · KEGG'})
            buttons['下调 · GO'].invoke()
            self.assertEqual(app.graph_panel.parameter_vars['direction'].get(),'Down')
            app.graph_panel.legacy.david_result_button.invoke()
            self.assertEqual(app.graph_panel.parameter_vars['direction'].get(),'Down')
            self.assertEqual(app.graph_panel.source_vars['enrichment_path'].get(),str(chart))
        finally:app.destroy()

    def test_david_and_presets_share_email_but_project_and_preset_export_exclude_it(self):
        import app.main as main
        with patch.object(main,'RUNS_DIR',self.root/'runs'):
            app=main.ProMSApp();app.withdraw()
        try:
            app._show_page('david');panel=app.david_panel
            self.assertEqual(panel.direction_var.get(),'上下调一起')
            panel.email_var.set('shared@example.invalid')
            app._show_page('presets');batch=app.preset_panel
            self.assertIs(panel.email_var,batch.david_email_var)
            self.assertEqual(batch.david_vars['direction'].get(),'上下调一起')
            self.assertNotIn('shared@example.invalid',json.dumps(app.capture_workspace()))
            before=app.capture_workspace();app.apply_workspace(before)
            self.assertEqual(app.preset_panel.david_email_var.get(),'shared@example.invalid')
        finally:app.destroy()


if __name__=='__main__':unittest.main()
