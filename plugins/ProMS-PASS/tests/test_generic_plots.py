"""General plotting contracts with non-biological, synthetic tables only."""
from dataclasses import replace
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

import numpy as np
from openpyxl import Workbook
from app.generic_plots import catalog, digest, prepare, preview, run
from app.desktop_api import DesktopState
from app.desktop_custom import module_catalog
from app.output_paths import scoped_run_root
from app.proteomics import PipelineError
from app import presets


def fixtures(folder):
    folder=Path(folder);folder.mkdir(exist_ok=True,parents=True)
    p=folder/'通用 数值.xlsx';book=Workbook();book.active.title='说明';book.active.append(['SYNTHETIC ONLY'])
    t=book.create_sheet('Measurements');t.append(['Synthetic instrument measurements']);t.append(['ID','Label',*[f'S{i}' for i in range(1,9)],'Ratio','Probability'])
    for n in range(1,21): t.append([f'item-{n}',f'Test {n}',*[10+n*(i+1)+(n%4)*i*.7 for i in range(1,9)],2 if n%2 else .4,.01 if n%3 else .5])
    book.save(p)
    a=folder/'集合 A.csv';a.write_text('ID\na\nA\na\nitem-1;item-2\n',encoding='utf-8')
    b=folder/'集合 B.csv';b.write_text('ID\na\nB\nitem-1\n',encoding='utf-8')
    xy=folder/'普通 表.csv';xy.write_text('Category,X,Y,Label\nOne,1,2,first\nTwo,2,5,second\nThree,3,4,third\n',encoding='utf-8')
    sample=[{'column':f'S{i}','sample':f'Sample {i}','group':('A' if i<=3 else 'B' if i<=6 else 'C'),'order':i} for i in range(1,9)]
    s={'input_sheet':'Measurements','header_row':'2','id_column':'ID','label_column':'Label','samples':json.dumps(sample),'dpi':'80','width_in':'5','height_in':'4'}
    return {'matrix':str(p),'a':str(a),'b':str(b),'xy':str(xy),'settings':s}


class GeneralPlotTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
        self.f=fixtures(self.root/'inputs');self.inputs={'external_file':self.f['matrix']};self.s=self.f['settings']

    def test_general_catalog_has_no_omics_and_old_catalog_retained(self):
        text=json.dumps(module_catalog('general'),ensure_ascii=False)
        for word in ('蛋白','乙酰','DAVID','GO','KEGG','LFQ','SCRaV','Con'): self.assertNotIn(word,text)
        self.assertEqual(len(module_catalog('general')),9)
        omics = {module['key'] for module in module_catalog('omics')}
        self.assertEqual(len(omics), 30)
        for dataset in ('protein', 'acetyl'):
            self.assertIn(f'{dataset}_intensity_boxplot', omics)
            self.assertIn(f'{dataset}_sample_detection', omics)

    def test_arbitrary_sample_counts_groups_order_and_scores(self):
        for count in (4,8):
            sample=json.loads(self.s['samples'])[:count]
            s={**self.s,'samples':json.dumps(sample)}
            _,d,_=prepare('generic_pca',self.inputs,s)
            self.assertEqual(d['plot'].shape,(count,2));self.assertEqual(len(d['samples']),count)
            self.assertGreater(d['variance'][0],0)
        _,d,_=prepare('generic_mean_heatmap',self.inputs,self.s)
        self.assertEqual(d['plot'].shape,(20,3));self.assertEqual(d['plot_columns'],['A','B','C'])
        # This is the direct arithmetic mean, without any hidden differential filter.
        np.testing.assert_allclose(d['plot'][:,0],d['matrix'][:,:3].mean(axis=1))

    def test_signed_values_heatmap_needs_no_fc_and_explicit_errors(self):
        p=self.root/'signed.csv';p.write_text('ID,L,S1,S2,S3,S4\na,a,-3,-2,0,2\nb,b,5,4,2,0\nc,c,7,1,6,3\n',encoding='utf-8')
        samples=[{'column':f'S{i}','sample':str(i),'group':'Any','order':i} for i in range(1,5)]
        s={'id_column':'ID','label_column':'L','samples':json.dumps(samples)}
        _,d,_=prepare('generic_heatmap',{'external_file':str(p)},s)
        self.assertEqual(d['plot'].shape,(3,4));self.assertEqual(d['plot'][0,0],-3)
        prepare('generic_pearson',{'external_file':str(p)},s)
        with self.assertRaisesRegex(PipelineError,'非正数'):prepare('generic_heatmap',{'external_file':str(p)},{**s,'transform':'log2'})
        with self.assertRaisesRegex(PipelineError,'未知|无法转换'):prepare('generic_pca',self.inputs,{**self.s,'matrix_source':'old'})

    def test_venn_preserves_arbitrary_identifiers(self):
        _,d,_=prepare('generic_venn',{'external_file':self.f['a'],'external_file_2':self.f['b']},{'column_a':'ID','column_b':'ID'})
        self.assertEqual(d['sets'][0],{'a','A','item-1;item-2'})
        self.assertEqual(d['sets'][0]&d['sets'][1],{'a'})
        self.assertEqual(d['counts']['a']['duplicates'],1)

    def test_volcano_optional_columns_do_not_infer_biological_fields(self):
        p=self.root/'ordinary.csv';p.write_text('Protein accession,Gene name,FC,P\nABC,XYZ,2,0.01\n',encoding='utf-8')
        _,d,_=prepare('generic_volcano',{'external_file':str(p)},{'fc_column':'FC','p_column':'P'})
        self.assertEqual(d['rows'][0][1:3],['row_2','row_2'])

    def test_all_modules_actually_render_register_hashes_and_neutral_metadata(self):
        before={str(p):digest(p) for p in (self.root/'inputs').iterdir()}
        for g in catalog():
            inputs=self.inputs;s=self.s if g.key in {'generic_pca','generic_pearson','generic_rsd','generic_heatmap','generic_mean_heatmap'} else {'dpi':'80','width_in':'5','height_in':'4'}
            if g.key=='generic_volcano':s.update({k:self.s[k] for k in ('input_sheet','header_row','id_column','label_column')});s.update(fc_column='Ratio',p_column='Probability')
            if g.key=='generic_venn':inputs={'external_file':self.f['a'],'external_file_2':self.f['b']};s.update(column_a='ID',column_b='ID')
            if g.key in {'generic_scatter','generic_bar'}:inputs={'external_file':self.f['xy']};s.update(x_column='X' if g.key=='generic_scatter' else 'Category',y_column='Y')
            with scoped_run_root(self.root/'results'): result=run(g.key,inputs,s)
            self.assertTrue(all(p.is_file() for p in result.files.values()), (g.key,result.files))
            for ext in ('png','pdf','svg'): self.assertGreater((result.run_dir/('plot.'+ext)).stat().st_size,100)
            self.assertEqual(result.metrics['dataset'],'general')
            from app.result_figures import describe_metrics
            self.assertEqual(describe_metrics(result.metrics)['dataset'],'general')
        self.assertEqual(before,{p:digest(p) for p in before})

    def test_three_draft_spaces_restore_independently_and_preserve_old_file(self):
        state=DesktopState(self.root/'preferences.json');state.settings={'project':'Test','results_root':str(self.root/'results'),'rscript':''}
        omics={'schema_version':1,'module':'protein_pca','modules':{}}
        general={'schema_version':1,'module':'generic_heatmap','modules':{'generic_heatmap':{'inputs':self.inputs,'settings':self.s}}}
        state.custom.save({'workspace':state.settings,'scope':'omics','config':omics})
        original=state.custom.path('omics').read_bytes()
        state.custom.save({'workspace':state.settings,'scope':'general','config':general})
        self.assertEqual(state.custom.catalog({'scope':'general'})['draft'],general)
        self.assertEqual(state.custom.catalog({'scope':'omics'})['draft'],omics)
        self.assertEqual(state.custom.path('omics').read_bytes(),original)
        with self.assertRaises(PipelineError):state.custom.save({'workspace':state.settings,'scope':'general','config':omics})

    def test_batch_failure_resume_replot_per_graph_and_cancel(self):
        from app.presets import WorkflowPreset, BatchItem
        own={key:{'inputs':self.inputs,'settings':self.s} for key in ('generic_pca','generic_rsd')}
        row=BatchItem('General',graph_inputs=json.dumps(own))
        preset=WorkflowPreset('General',('generic_pca','generic_rsd'),presets.DEFAULT_DESIGN,{}, {})
        spec=presets.STAGES['generic_pca']
        with scoped_run_root(self.root/'batch'):
            with patch.dict(presets.STAGES,{'generic_pca':replace(spec,executor=lambda c:(_ for _ in ()).throw(PipelineError('Synthetic failure')))}):
                failed=presets.run_batch(preset,[row])
            self.assertEqual(failed.status,'partial')
            resumed=presets.run_batch(preset,[row],resume_from=failed.run_dir)
            self.assertEqual(resumed.status,'complete')
            changed=json.loads(row.graph_inputs);changed['generic_pca']['settings']['title']='Changed'
            replot=presets.run_batch(preset,[replace(row,graph_inputs=json.dumps(changed))],replot_from=resumed.run_dir)
            self.assertEqual(replot.status,'complete')
            event=threading.Event();event.set()
            cancelled=presets.run_batch(preset,[row],cancel_event=event)
            self.assertEqual(cancelled.status,'cancelled')
