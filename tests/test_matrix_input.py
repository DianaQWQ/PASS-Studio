"""Independent matrices: explicit mapping, diagnostics and unchanged math."""
import copy
import csv
import json
import math
from pathlib import Path
import tempfile
import threading
import unittest
from openpyxl import Workbook
from app.matrix_input import load_matrix, preview, CUSTOM, KINDS
from app.proteomics import PipelineError
from app import presets
from app.workflow_config import compile_workflow, active_row


class MatrixInputTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.header=['编号任意','标签任意',*['数值'+str(i) for i in range(6)],'比值','显著性']
        self.rows=[[f'P{r}',f'中文基因{r}',*[(r+1)*(i+1)+(r%3+1)**i for i in range(6)],2 if r%2 else .4,.01] for r in range(8)]
        self.rules=dict(sheet='数据',header_row=3,id_column=self.header[0],label_column=self.header[1],scale='原始强度',case_group='Case',control_group='Control',samples=[dict(column=self.header[2+i],sample=f'S{i}',group='Case' if i<3 else 'Control',order=i+1) for i in range(6)],fc_column='比值',p_column='显著性',fc_scale='FC',comparison='Case/Control')
        self.file=self.root/'multi.xlsx';self.xlsx(self.file)

    def xlsx(self,path,header=None,rows=None):
        book=Workbook();book.active.title='说明';book.active.append(['不是数据'])
        sheet=book.create_sheet('数据');sheet.append(['title']);sheet.append(['note'])
        sheet.append(header or self.header)
        for row in (self.rows if rows is None else rows):sheet.append(row)
        book.save(path)

    def test_nonfirst_sheet_and_arbitrary_columns_explicitly_mapped(self):
        source=load_matrix(self.file,self.rules,'pca')
        self.assertEqual(source.sheet,'数据');self.assertEqual(source.row_numbers,list(range(4,12)))
        self.assertEqual(source.matrix.tolist(),[row[2:8] for row in self.rows])
        rule=copy.deepcopy(self.rules);rule['samples']=list(reversed(rule['samples']))
        self.assertEqual(load_matrix(self.file,rule,'rsd').matrix.tolist(),source.matrix.tolist())
        self.assertFalse((self.root/'run_info.tsv').exists())

    def test_csv_and_tsv_and_column_reordering_are_equivalent(self):
        permutation=[8,4,1,9,5,0,2,7,3,6]
        for extension,delimiter in [('csv',','),('tsv','\t')]:
            file=self.root/('table.'+extension)
            with file.open('w',encoding='utf-8-sig',newline='') as f:
                w=csv.writer(f,delimiter=delimiter);w.writerow(['notes']);w.writerow(['title'])
                w.writerow([self.header[i] for i in permutation])
                w.writerows([row[i] for i in permutation] for row in self.rows)
            source=load_matrix(file,self.rules,'pearson')
            self.assertEqual(source.matrix.tolist(),[row[2:8] for row in self.rows])

    def test_preview_reports_scale_groups_missing_and_true_rows(self):
        self.rows[0][2]=None;self.rows[1][3]=0;self.xlsx(self.file)
        data=preview(self.file,self.rules,'pca')
        self.assertEqual(data['source_rows'],'8');self.assertEqual(data['missing'],1);self.assertEqual(data['zero'],1)
        self.assertEqual(data['samples'],[f'S{i}' for i in range(6)])
        self.assertEqual(data['preview'][0][0],4);self.assertIn('log2',data['processing_rule'])

    def test_scale_is_explicit_and_no_double_log_for_heatmap(self):
        for kind in ('pca','rsd','pearson'):
            with self.assertRaisesRegex(PipelineError,'不接受log2'):
                load_matrix(self.file,{**self.rules,'scale':'log2值'},kind)
        self.rows[0][2]=-3;self.xlsx(self.file)
        source=load_matrix(self.file,{**self.rules,'scale':'log2值'},'heatmap_six')
        self.assertEqual(source.matrix[0,0],-3)
        with self.assertRaisesRegex(PipelineError,'明确选择数据尺度'):load_matrix(self.file,{**self.rules,'scale':''},'pca')

    def test_fc_scale_and_comparison_conversion_never_recomputes_p(self):
        self.rows[0][8]=-1;self.xlsx(self.file)
        source=load_matrix(self.file,{**self.rules,'fc_scale':'log2FC','comparison':'Control/Case'},'heatmap_mean')
        self.assertEqual(source.fc[0],2);self.assertEqual(source.p[0],.01)
        with self.assertRaisesRegex(PipelineError,'比较方向'):
            load_matrix(self.file,{**self.rules,'comparison':''},'heatmap_six')

    def test_invalid_numeric_diagnostic_has_file_sheet_column_original_row(self):
        for value in ('not numeric',True,float('inf'),-1):
            with self.subTest(value=value):
                self.rows[1][3]=value
                # XLSX cannot retain infinity as a numeric cell, so use a text literal.
                if value==float('inf'):self.rows[1][3]='inf'
                self.xlsx(self.file)
                with self.assertRaises(PipelineError) as error:load_matrix(self.file,self.rules,'pca')
                text=str(error.exception)
                for expected in (str(self.file),'数据','数值1','原始行 5'):self.assertIn(expected,text)

    def test_missing_duplicate_headers_and_mapping_conflicts_are_rejected(self):
        cases=[]
        rule=copy.deepcopy(self.rules);rule['samples'][1]['column']=rule['samples'][0]['column'];cases.append(rule)
        rule=copy.deepcopy(self.rules);rule['samples'][1]['order']=1;cases.append(rule)
        rule=copy.deepcopy(self.rules);rule['samples']=rule['samples'][:5];cases.append(rule)
        rule=copy.deepcopy(self.rules);rule['samples'][1]['group']='Other';cases.append(rule)
        rule=copy.deepcopy(self.rules);rule['id_column']='missing';cases.append(rule)
        for rule in cases:
            with self.assertRaises(PipelineError):load_matrix(self.file,rule,'pca')
        h=self.header.copy();h[3]=h[2];self.xlsx(self.file,h)
        with self.assertRaisesRegex(PipelineError,'重复列名'):load_matrix(self.file,self.rules,'pca')

    def test_empty_rows_or_identifiers_not_silently_removed_and_duplicates_retained(self):
        self.rows[1][0]=self.rows[0][0];self.xlsx(self.file)
        source=load_matrix(self.file,self.rules,'rsd');self.assertEqual(source.ids[:2],['P0','P0']);self.assertEqual(len(source.ids),8)
        self.rows[1]=[None]*10;self.xlsx(self.file)
        with self.assertRaisesRegex(PipelineError,'空数据行'):load_matrix(self.file,self.rules,'pca')
        self.rows[1][2]=1;self.xlsx(self.file)
        with self.assertRaisesRegex(PipelineError,'缺少特征编号'):load_matrix(self.file,self.rules,'pca')

    def test_cancellation_and_changed_file_verification(self):
        event=threading.Event();event.set()
        with self.assertRaisesRegex(PipelineError,'取消'):load_matrix(self.file,self.rules,'pca',event)
        source=load_matrix(self.file,self.rules,'pca');self.file.write_bytes(b'changed')
        with self.assertRaisesRegex(PipelineError,'发生变化'):source.verify()

    def test_presets_rules_and_batch_files_are_separate_and_old_defaults_remain(self):
        graph={f'protein_{k}':dict(matrix_source=CUSTOM,matrix_import=json.dumps(self.rules)) for k in KINDS}
        preset=presets.WorkflowPreset('matrix',tuple(graph),'bundled:sample-design.csv',{}, {},graph_settings=graph)
        self.assertEqual(compile_workflow(preset).required,('protein_matrix_file',))
        row=presets.BatchItem('one',protein_matrix_file=str(self.file),matrix_inputs=json.dumps({'protein_pca':self.rules}),preprocess_dir='unused')
        active=active_row(preset,row);self.assertNotIn('preprocess_dir',active);self.assertIn('matrix_inputs',active)
        from unittest.mock import patch
        with patch.object(presets,'PRESETS_DIR',self.root/'presets'):
            path=presets.save_preset(preset)
            loaded=next(p for p in presets.load_presets() if p.name=='matrix')
            self.assertEqual(json.loads(loaded.graph_settings['protein_pca']['matrix_import']),self.rules)
            self.assertNotIn(str(self.file),path.read_text(encoding='utf-8'))
        old=presets.WorkflowPreset('old',('protein_pca',),'bundled:sample-design.csv',{}, {})
        self.assertEqual(compile_workflow(old).required,('preprocess_dir',))

    def test_same_numerical_code_matches_native_sources_for_both_datasets(self):
        from tests import test_rsd_compute as reference
        from app.pca_compute import compute_pca_scores
        from app.pearson_compute import compute_pearson_data
        from app.rsd_compute import compute_rsd_data
        from openpyxl import load_workbook
        for dataset in ('protein','acetyl'):
            native=reference._source(self.root/dataset,dataset)
            file=native.run_dir/('pro_centered.xlsx' if dataset=='protein' else 'ace_pro_merged.xlsx')
            sheet='Normalized_FC_Pval' if dataset=='protein' else 'Merged_Data'
            if dataset=='acetyl':
                import hashlib
                book=load_workbook(file);del book['All_Filtered'];book.copy_worksheet(book['Merged_Data']).title='All_Filtered';book.save(file);book.close()
                native.metrics['workbook_md5']=hashlib.md5(file.read_bytes()).hexdigest()
            book=load_workbook(file,read_only=True,data_only=True);rows=list(book[sheet].values);book.close()
            header=rows[0];cols=list(header[2:8]);samples=[c.removeprefix('LFQ intensity ').removesuffix('_sum') for c in cols]
            rules={**self.rules,'header_row':1,'sheet':sheet,'id_column':header[0],'label_column':'Gene name','case_group':'SCRaV','control_group':'Con','samples':[dict(column=c,sample=s,group='SCRaV' if s.startswith('SCRaV') else 'Con',order=i+1) for i,(c,s) in enumerate(zip(cols,samples))]}
            for kind,runner in [('pca',compute_pca_scores),('pearson',compute_pearson_data),('rsd',compute_rsd_data)]:
                a=self.root/(dataset+'-'+kind+'-native');b=self.root/(dataset+'-'+kind+'-custom');a.mkdir();b.mkdir()
                source=load_matrix(file,rules,kind)
                old,_=runner(native,dataset,a);new,_=runner(source,dataset,b)
                self.assertEqual(old.read_bytes(),new.read_bytes(),(dataset,kind))

if __name__=='__main__':unittest.main()
