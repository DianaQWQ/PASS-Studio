"""Prove general adapters retain the reference renderers, not approximations."""
import csv
from pathlib import Path
import tempfile
import unittest
from PIL import Image, ImageChops
from app.output_paths import scoped_run_root
from app.generic_plots import run, defaults, prepare
from app.generic_plot_style import write_csv
from app.graph_custom_volcano import run_custom_volcano
from tests.test_generic_plots import fixtures


class ReferenceStyleTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)

    def same_pixels(self,a,b):
        with Image.open(a) as left,Image.open(b) as right:
            self.assertEqual(left.size,right.size)
            self.assertIsNone(ImageChops.difference(left.convert('RGB'),right.convert('RGB')).getbbox())

    def test_volcano_is_pixel_identical_to_existing_r_runner(self):
        f=fixtures(self.root/'inputs')
        s=defaults('generic_volcano',{'input_sheet':'Measurements','header_row':'2','id_column':'ID','label_column':'Label','fc_column':'Ratio','p_column':'Probability','title':'Reference volcano','width_in':'7','height_in':'5','dpi':'96'})
        from app.graphs import VOLCANO_FIELDS
        from app.graph_custom_volcano import CUSTOM_KEYS
        old={k:v for k,v in s.items() if k in {*CUSTOM_KEYS,*[x[0] for x in VOLCANO_FIELDS],'font_size'}}
        old['gene_column']=s['label_column']
        with scoped_run_root(self.root/'reference'): baseline=run_custom_volcano(f['matrix'],'protein',old)
        with scoped_run_root(self.root/'general'): actual=run('generic_volcano',{'external_file':f['matrix']},s)
        self.same_pixels(baseline.run_dir/'protein_volcano.png',actual.run_dir/'plot.png')
        self.assertEqual((baseline.run_dir/'volcano_data.csv').read_bytes(),(actual.run_dir/'volcano_data.csv').read_bytes())
        self.assertEqual(actual.metrics['style_renderer'],'R/run_custom_volcano.R')

    def test_original_python_templates_unchanged_for_two_groups(self):
        from app.pca_style import render_pca_style
        from app.rsd_style import render_rsd_style
        from app.pearson_style import render_pearson_style
        samples=[('A1','A',-2,1),('A2','A',-1,2),('B1','B',1,-1),('B2','B',2,-2)]
        pca=self.root/'pca.csv';write_csv(pca,['sample','group','PC1','PC2'],samples)
        rsd=self.root/'rsd.csv';write_csv(rsd,['feature_id','gene','group','RSD_percent'],[[i,'',g,2+i%7] for g in ('A','B') for i in range(1,20)])
        pearson=self.root/'pearson.csv';write_csv(pearson,['sample_y','sample_x','group_y','group_x','pearson_r','complete_pairs'],[[y[0],x[0],y[1],x[1],1 if i==j else .8,10] for i,y in enumerate(samples) for j,x in enumerate(samples)])
        for renderer,source in ((render_pca_style,pca),(render_rsd_style,rsd),(render_pearson_style,pearson)):
            opts={'case_group':'A','control_group':'B','title':'Reference','dpi':96}
            old=renderer(source,self.root/(renderer.__name__+'-old'),**opts)
            general=renderer(source,self.root/(renderer.__name__+'-general'),group_order=('A','B'),**opts)
            self.same_pixels(old['png'],general['png'])

    def test_mean_heatmap_zscore_requires_two_groups(self):
        import json
        from app.proteomics import PipelineError
        f=fixtures(self.root/'inputs');s=dict(f['settings']);samples=json.loads(s['samples'])
        for sample in samples:sample['group']='All'
        s.update(samples=json.dumps(samples),row_scale='Z-score')
        with self.assertRaisesRegex(PipelineError,'至少需要两个'):prepare('generic_mean_heatmap',{'external_file':f['matrix']},s)
