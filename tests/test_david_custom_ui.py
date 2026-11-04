"""Visible independent mode, explicit column selection and custom result labels."""
import copy,json,tempfile,threading,tkinter as tk,unittest
from pathlib import Path
from unittest.mock import patch
from openpyxl import Workbook
from app.david_ui import DavidPanel
from app.david_custom_ui import CustomSetEditor
from app.proteomics import RunResult
from app.result_figures import describe_metrics

class CustomListUITests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.folder=Path(self.temp.name)
        self.root=tk.Tk();self.root.withdraw();self.addCleanup(self.root.destroy)
        self.root.running=False;self.root.close_after_cancel=False;self.root.cancel_event=threading.Event()
        for name in ('preprocess_dir_var','acetyl_preprocess_dir_var','site_dir_var'):
            setattr(self.root,name,tk.StringVar(self.root,''))
    def panel(self):return DavidPanel(self.root,self.root)
    def test_custom_mode_hides_preprocessed_requirements_and_uses_default_background(self):
        panel=self.panel();panel.pack();self.root.update()
        panel.analysis_mode_var.set('自定义基因集分析');panel._mode_changed();self.root.update()
        self.assertFalse(panel.source_box.winfo_manager());self.assertEqual(panel.custom_box.winfo_manager(),'grid')
        self.assertEqual(panel.background_mode_var.get(),'DAVID 默认背景')
        self.assertEqual(str(panel.resume_button['state']),'disabled')
        self.assertFalse(panel.resume_button.winfo_manager());self.assertIn('无需预处理结果',panel.status_var.get())
    def test_editor_reads_nonfirst_sheet_and_selected_column_and_preview_does_not_network(self):
        file=self.folder/'list.xlsx';b=Workbook();b.active.title='说明';b.active.append(['read me'])
        s=b.create_sheet('集合表');s.append(['类别','甲','乙']);s.append(['Mid_Down',7157,1956]);b.save(file)
        config={'set_name':'Mid_Down','foreground':{'path':str(file),'sheet':'集合表','column':2},'background_mode':'david'}
        saved=[];editor=CustomSetEditor(self.root,config,'ENTREZ_GENE_ID','Homo sapiens',saved.append)
        with patch('app.david_analysis.DavidSOAPClient',side_effect=AssertionError('no upload')):
            preview=editor.preview();self.assertEqual(preview['foreground']['identifiers'],['1956']);self.assertEqual(editor.editors['foreground'].column.get(),'3: 乙')
            editor.accept()
        self.assertEqual(saved[0]['foreground']['column'],2)
    def test_edits_after_preview_require_new_preview_before_accept(self):
        saved=[];config={'set_name':'条件筛选一','foreground':{'text':'7157 1956'},'background_mode':'david'}
        editor=CustomSetEditor(self.root,config,'ENTREZ_GENE_ID','Homo sapiens',saved.append)
        editor.preview();editor.name.set('条件筛选二');editor.accept();self.assertEqual(saved,[])
        editor.accept();self.assertEqual(saved[0]['set_name'],'条件筛选二')
    def test_custom_names_are_preserved_in_graph_metadata(self):
        for name in ('Mid_Down','两组交集','Up'):
            item=describe_metrics({'dataset':'自定义基因集','kind':'go','direction':name})
            self.assertEqual(item['direction'],name);self.assertIn(name,item['title'])
