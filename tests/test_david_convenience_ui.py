"""Visible diagnostic entry, responsive window and correct GO/KEGG handoff."""
import tempfile,time,threading,tkinter as tk,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from app.david_ui import DavidPanel
from app.david_connection_ui import DavidConnectionDialog
from app.david_connection import ROUTES
from app.graph_ui import GraphPanel
from app.proteomics import RunResult

class DavidConvenienceUITests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.folder=Path(self.temp.name);self.root=tk.Tk();self.root.withdraw();self.addCleanup(self.root.destroy)
        self.root.running=False;self.root.cancel_event=threading.Event();self.root.close_after_cancel=False
        for name in ('preprocess_dir_var','acetyl_preprocess_dir_var','site_dir_var'):
            setattr(self.root,name,tk.StringVar(self.root,''))
        self.root.project_name_var=tk.StringVar(self.root,'项目一')
        self.root._open_path=lambda p:None
    def result(self, **overrides):
        files={}
        for label,name in (('GO Chart','go.csv'),('KEGG Chart','kegg.csv')):
            file=self.folder/name;file.write_text('Category,Term\n',encoding='utf-8');files[label]=file
        metrics={'status':'complete','stage':'david-enrichment','dataset':'protein','direction':'down','species':'Siniperca chuatsi','background_label':'DAVID 默认背景','id_type':'REFSEQ_PROTEIN','go_terms':'2','kegg_terms':'1',**overrides}
        return RunResult(self.folder,metrics,files,'done')
    def graph(self,result):
        self.root.david_panel=SimpleNamespace(result=result,_history_project='项目一')
        p=GraphPanel(self.root,self.root);p.pack();self.root.update();return p
    def test_david_page_has_connection_button_and_opens_without_analysis_inputs(self):
        p=DavidPanel(self.root,self.root);p.email_var.set('private@example.invalid')
        with patch('app.david_connection_ui.DavidConnectionDialog') as dialog:
            p.connection_mode_var.set(ROUTES['direct'])
            p.connection_button.invoke();dialog.assert_called_once_with(p,'private@example.invalid',route='direct')
        self.assertEqual(p.source_var.get(),'');self.assertFalse(self.root.running)
    def test_go_and_kegg_each_use_their_own_chart_and_copy_metadata(self):
        result=self.result();p=self.graph(result)
        for module,label in (('go_bubble','GO Chart'),('kegg_bubble','KEGG Chart')):
            p.select_module(module);p.parameter_vars['font_size'].set('17')
            p.legacy.david_result_button.invoke()
            self.assertEqual(p.source_vars['enrichment_path'].get(),str(result.files[label]))
            self.assertEqual(p.parameter_vars['species'].get(),'Siniperca chuatsi')
            self.assertEqual(p.parameter_vars['direction'].get(),'Down')
            self.assertEqual(p.parameter_vars['background'].get(),'DAVID 默认背景')
            self.assertEqual(p.parameter_vars['font_size'].get(),'17')
    def test_missing_or_prepared_only_result_does_not_replace_manual_input(self):
        p=self.graph(None);p.select_module('go_bubble');p.source_vars['enrichment_path'].set('manual.xlsx')
        with patch('app.graph_ui.messagebox.showinfo') as info:
            p.legacy.david_result_button.invoke();self.assertTrue(info.called)
        self.assertEqual(p.source_vars['enrichment_path'].get(),'manual.xlsx')
        self.root.david_panel.result=self.result(stage='david-list-prepared')
        with patch('app.graph_ui.messagebox.showinfo') as info:
            p.legacy.david_result_button.invoke();self.assertTrue(info.called)
        self.assertEqual(p.source_vars['enrichment_path'].get(),'manual.xlsx')
    def test_missing_chart_and_other_project_are_reported(self):
        result=self.result();p=self.graph(result);p.select_module('kegg_bubble')
        result.files['KEGG Chart'].unlink()
        with patch('app.graph_ui.messagebox.showerror') as error:
            p.legacy.david_result_button.invoke();self.assertTrue(error.called)
        self.root.david_panel._history_project='另一个项目'
        with patch('app.graph_ui.messagebox.showinfo') as info:
            p.legacy.david_result_button.invoke();self.assertTrue(info.called)
    def test_diagnostic_runs_in_background_and_can_be_copied_without_email(self):
        seen=[]
        def runner(email,**kwargs):
            seen.append((email,kwargs['route']))
            return {'summary':'SOAP 接口可达','created_at':'2026-10-22','route_label':ROUTES[kwargs['route']],'proxy':'直接连接','endpoint':'https://davidbioinformatics.nih.gov/','steps':[]}
        dialog=DavidConnectionDialog(self.root,'private@example.invalid',runner=runner,auto_start=False)
        dialog.route_var.set(ROUTES['direct']);dialog.start()
        deadline=time.monotonic()+3
        while dialog.running and time.monotonic()<deadline:self.root.update();time.sleep(.01)
        self.assertFalse(dialog.running);self.assertEqual(seen,[('private@example.invalid','direct')])
        dialog.copy_report();self.assertNotIn('private@example.invalid',dialog.clipboard_get())
        dialog.close();self.assertFalse(self.root.running)

if __name__=='__main__':unittest.main()
