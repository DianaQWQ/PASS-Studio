"""Custom volcano input validity, explicit columns, and source isolation."""
import csv,json,tempfile,threading,unittest
from pathlib import Path
from unittest.mock import patch
from openpyxl import Workbook
from app.graph_custom_volcano import read_custom_volcano,custom_thresholds
from app.proteomics import PipelineError,PREPROCESS_FILES
from app.preflight import check_dataset_graphs
from app import graphs

class CustomVolcanoTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
    def file(self,text,name='custom.csv'):
        p=self.root/name;p.write_text(text,encoding='utf-8-sig');return p
    def test_fc_and_log2fc_are_distinct_and_zero_p_is_retained(self):
        p=self.file('gene,log2FC,P-value\nA,2,0\nB,-2,0.01\nC,0,0.5\n')
        result=read_custom_volcano(p,'protein')
        self.assertEqual(result['fc_scale'],'log2FC')
        self.assertEqual([r['fc'] for r in result['data']],[4,.25,1])
        self.assertEqual(result['data'][0]['p_value'],0)
        self.assertEqual(read_custom_volcano(p,'protein',{'fc_scale':'FC'})['data'][0]['fc'],2)
    def test_xlsx_custom_sheet_header_and_explicit_columns(self):
        p=self.root/'data.xlsx';b=Workbook();s=b.active;s.title='results';s.append(('title',));s.append(('Name','Effect','Probability'));s.append(('A',-1,.01));b.save(p)
        before=p.read_bytes();parsed=read_custom_volcano(p,'protein',{'input_sheet':'results','header_row':'2','gene_column':'Name','fc_column':'Effect','p_column':'Probability','fc_scale':'log2FC'})
        self.assertEqual(parsed['data'][0]['fc'],.5);self.assertEqual(parsed['data'][0]['input_excel_row'],3);self.assertEqual(before,p.read_bytes())
    def test_acetyl_prefers_corrected_fc_and_p(self):
        p=self.file('Gene name,FC,P-value,FC (Corrected),P-value (Corrected)\nA,9,0.9,0.5,0.01\n')
        r=read_custom_volcano(p,'acetyl');self.assertEqual(r['data'][0]['fc'],.5);self.assertEqual(r['data'][0]['p_value'],.01)
    def test_missing_and_nonpositive_fc_are_audited(self):
        p=self.file('FC,P-value\n2,0.01\n0,0.01\n-1,0.01\nN/A,0.01\n1,N/A\n')
        r=read_custom_volcano(p,'protein');self.assertEqual(len(r['data']),1);self.assertEqual(len(r['audit']),5)
        self.assertEqual(r['data'][0]['gene'],'row_2')
    def test_invalid_probability_or_numeric_text_is_rejected(self):
        for value in ('-0.1','1.1','inf','oops'):
            with self.subTest(value=value):
                p=self.file('FC,P-value\n2,'+value+'\n')
                with self.assertRaises(PipelineError):read_custom_volcano(p,'protein')
    def test_ambiguous_fc_columns_require_explicit_choice(self):
        p=self.file('FC (A/B),FC (C/D),P-value\n2,3,0.01\n')
        with self.assertRaisesRegex(PipelineError,'唯一识别'):read_custom_volcano(p,'protein')
        self.assertEqual(read_custom_volcano(p,'protein',{'fc_column':'FC (C/D)'})['data'][0]['fc'],3)
    def test_duplicate_headers_and_missing_sheet_fail(self):
        p=self.file('FC,FC,P-value\n2,3,.01\n')
        with self.assertRaisesRegex(PipelineError,'重复列名'):read_custom_volcano(p,'protein')
        p=self.root/'book.xlsx';b=Workbook();b.save(p)
        with self.assertRaisesRegex(PipelineError,'不存在'):read_custom_volcano(p,'protein',{'input_sheet':'absent'})
    def test_empty_or_all_unplottable_input_fails(self):
        p=self.file('FC,P-value\n0,0.05\n')
        with self.assertRaisesRegex(PipelineError,'没有可绘制'):read_custom_volcano(p,'protein')
    def test_preflight_accepts_fc_table_only_for_volcano(self):
        p=self.file('FC,P-value\n2,0.01\n')
        good=check_dataset_graphs('protein',('volcano',),str(p));self.assertFalse(good.errors)
        self.assertEqual(good.metrics['可绘制条目'],1)
        self.assertTrue(check_dataset_graphs('protein',('volcano','pca'),str(p)).errors)
    def test_cancel_before_render_and_threshold_constraints(self):
        p=self.file('FC,P-value\n2,.01\n');event=threading.Event();event.set()
        with self.assertRaisesRegex(PipelineError,'取消'):read_custom_volcano(p,'protein',cancel_event=event)
        for bad in ({'custom_up_fc':'nan'},{'custom_down_fc':'2'},{'custom_p_threshold':'1'}):
            with self.assertRaises(PipelineError):custom_thresholds(bad)
    def test_preprocess_public_outputs_do_not_include_volcano_input(self):
        self.assertEqual(set(PREPROCESS_FILES.values()),{'pro_DE.xlsx','pro_centered.xlsx'})

class CustomVolcanoUITests(unittest.TestCase):
    def test_volcano_file_picker_preserves_other_chart_inputs_and_preprocess_has_no_legacy_button(self):
        from app import main
        with tempfile.TemporaryDirectory() as temp,patch.object(main,'RUNS_DIR',Path(temp)/'runs'):
            app=main.ProMSApp();app.withdraw()
            try:
                app._show_page('preprocess');self.assertNotIn('火山图输入数据',app.output_buttons)
                app._show_page('gallery');panel=app.graph_panel
                panel.select_dataset('protein',chart_keys=('volcano','pca'))
                previous=panel._chart_source('pca')
                with patch('app.graph_ui.filedialog.askopenfilename',return_value=str(Path(temp)/'custom.csv')):
                    panel.custom_volcano_button.invoke()
                self.assertEqual(tuple(k for k,v in panel.chart_vars.items() if v.get()),('volcano','pca'))
                self.assertTrue(panel._chart_source('volcano').endswith('custom.csv'))
                self.assertEqual(panel._chart_source('pca'),previous)
                self.assertIn('fc_column',panel.parameter_vars)
            finally:app.destroy()

if __name__=='__main__':unittest.main()
