import csv
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from app.paper_style import current,resolve,size,style_scope,r_environment,apply_mpl,attach_export_record
from app.pca_style import render_pca_style
from app.proteomics import PipelineError,RunResult


class PaperStyleTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)

    def test_separate_roles_inheritance_and_thread_isolation(self):
        with style_scope({'font_size':'10','title_size':'16','legend_size':'7'}):
            self.assertEqual(size('title',0),16);self.assertEqual(size('axis',0),10)
            self.assertEqual(size('legend',0),7)
            values=[];thread=threading.Thread(target=lambda:values.append(current()));thread.start();thread.join()
            self.assertEqual(values,[None])
        self.assertIsNone(current())

    def test_legacy_mode_and_subprocess_environment_do_not_leak(self):
        env={'PROMS_FIG_TITLE_SIZE':'99','PATH':'fixture'}
        with style_scope({'paper_style':'原有样式'}):self.assertEqual(r_environment(env),{'PATH':'fixture'})
        with style_scope({'title_size':'14'}):self.assertEqual(r_environment(env)['PROMS_FIG_TITLE_SIZE'],'14.0')
        self.assertEqual(env['PROMS_FIG_TITLE_SIZE'],'99')

    def test_invalid_shared_settings_rejected_before_runner(self):
        from app.graphs import run_graph,GraphSource
        with patch('app.graphs._run_graph_impl') as runner:
            with self.assertRaises(ValueError):run_graph('go_bubble',GraphSource(),{'title_size':'nan'})
            runner.assert_not_called()

    def test_mpl_roles_change_independently_without_changing_points(self):
        from matplotlib.figure import Figure
        figure=Figure();axes=figure.subplots();line,=axes.plot([1,2],[3,4]);axes.set_title('Title');axes.set_xlabel('Axis')
        axes.text(1,3,'Annotation');axes.legend(['Legend'])
        with style_scope({'font_size':'9','title_size':'15','axis_size':'11','label_size':'7','legend_size':'8'}):apply_mpl(figure)
        self.assertEqual(axes.title.get_fontsize(),15);self.assertEqual(axes.xaxis.label.get_fontsize(),11)
        self.assertEqual(axes.texts[0].get_fontsize(),7)
        self.assertEqual(list(line.get_ydata()),[3,4])
        figure.clear()

    def scores(self):
        path=self.root/'scores.csv'
        with path.open('w',newline='',encoding='utf-8') as handle:
            writer=csv.writer(handle);writer.writerow(('sample','group','PC1','PC2'))
            writer.writerows((f'{g}{i}',g,sign*(i+1),i-1) for g,sign in [('case',1),('control',-1)] for i in range(3))
        return path

    def test_pca_pdf_is_vector_and_physical_text_size_independent_of_dpi(self):
        source=self.scores();before=source.read_bytes()
        for dpi in (72,300):
            with style_scope({'font_size':'9','title_size':'12'}):
                outputs=render_pca_style(source,self.root/str(dpi),title='PCA',dpi=dpi,width_in=4,height_in=3)
            pdf=outputs['pdf'].read_bytes();self.assertNotIn(b'/Subtype /Image',pdf)
            self.assertIn(b'/FontFile2',pdf)
            self.assertIn(b'/MediaBox [ 0 0 288 216 ]',pdf)
            svg=outputs['svg'].read_text(encoding='utf-8')
            self.assertIn(f'font-size:{12*dpi/72:g}px',svg)
            self.assertNotIn('<image',svg)
        self.assertEqual(source.read_bytes(),before)

    def test_export_record_has_real_dimensions_and_unique_formats(self):
        image=self.root/'graph.png';Image.new('RGB',(600,300)).save(image,dpi=(300,300))
        (self.root/'run_info.tsv').write_text('key\tvalue\nstatus\tcomplete\n')
        (self.root/'graph.svg').write_text('<svg/>')
        result=RunResult(self.root,{}, {'PNG':image,'SVG':self.root/'graph.svg'},'')
        result=attach_export_record(result,{'font_size':'9'})
        data=json.loads(result.files['图形样式与导出记录'].read_text(encoding='utf-8'))
        png=next(item for item in data['exports'] if item['file']=='graph.png')
        self.assertEqual(png['pixels'],[600,300]);self.assertAlmostEqual(png['size_mm'][0],50.8,places=1)
        self.assertEqual(len([p for p in result.files.values() if p.suffix=='.svg']),1)

    def test_vector_layers_cover_grid_with_legend_background(self):
        from app.pca_vector import pdf_from_svg
        from matplotlib.figure import Figure
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        svg='<svg xmlns="http://www.w3.org/2000/svg"><line x1="0" y1="72" x2="144" y2="72" stroke="black" stroke-width="6"/><rect x="36" y="36" width="72" height="72" fill="white"/></svg>'
        original=Figure.savefig;pixels=[]
        def capture(figure,*args,**kwargs):
            figure.set_dpi(72);canvas=FigureCanvasAgg(figure);canvas.draw()
            import numpy as np; pixels.append(tuple(np.asarray(canvas.buffer_rgba())[72,72]))
            return original(figure,*args,**kwargs)
        with patch.object(Figure,'savefig',capture): pdf=pdf_from_svg(svg,2,2,72)
        self.assertEqual(pixels[0][:3],(255,255,255))
        self.assertNotIn(b'/Subtype /Image',pdf)


class PaperStyleUITests(unittest.TestCase):
    def test_dialog_applies_single_column_and_separate_fonts(self):
        import tkinter as tk
        from app.paper_style import STYLE_FIELDS
        from app.paper_style_ui import edit_style
        root=tk.Tk();root.withdraw();self.addCleanup(root.destroy)
        variables={field.key:tk.StringVar(root,value=field.default) for field in STYLE_FIELDS}
        for key,value in [('font_size','11'),('width_in','5'),('height_in','4'),('dpi','300')]:variables[key]=tk.StringVar(root,value=value)
        dialog=edit_style(root,variables);dialog.update()
        def children(widget):
            for child in widget.winfo_children():yield child;yield from children(child)
        buttons={widget.cget('text'):widget for widget in children(dialog) if widget.winfo_class()=='TButton'}
        buttons['单栏85mm'].invoke();buttons['应用到当前图形'].invoke()
        self.assertAlmostEqual(float(variables['width_in'].get())*25.4,85,places=2)
        self.assertEqual(variables['dpi'].get(),'600');self.assertEqual(variables['font_size'].get(),'9')
