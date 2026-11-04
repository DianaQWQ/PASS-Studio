import csv
from pathlib import Path
import tempfile
import unittest
from openpyxl import load_workbook
from app.graph_joint import _write_gene_list, GENE_LIST_COLUMNS, QUADRANT_ORDER, GENE_LIST_NAME
from app.result_figures import figure_catalog, materialize_figures


class NineQuadrantListTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.csv=self.root/'plot_data.csv'
        self.rows=[]
        for quadrant in reversed(QUADRANT_ORDER):
            self.rows.append(dict(gene='=GENE',quadrant=quadrant,pro_accession='NP_001.2',ace_accession='XP_002.3',
                pro_fc='2',pro_p='0.8',ace_fc='0.5',ace_p='',log2_pro_fc='123.45',log2_ace_fc='-9'))
        self.rows.append(dict(self.rows[0],gene='=GENE',pro_p='1e-30'))
        self.rows.append(dict(self.rows[0],pro_p='Inf'))
        with self.csv.open('w',encoding='utf-8',newline='') as f:
            writer=csv.DictWriter(f,fieldnames=tuple(self.rows[0]));writer.writeheader();writer.writerows(self.rows)
        self.output=self.root/GENE_LIST_NAME

    def test_one_sheet_all_rows_grouped_no_extra_filter_or_recalculation(self):
        before=self.csv.read_bytes();_write_gene_list(self.csv,self.output)
        book=load_workbook(self.output);self.addCleanup(book.close)
        self.assertEqual(book.sheetnames,['全部绘图基因'])
        rows=list(book.active.values)
        self.assertEqual(rows[0],tuple(title for title,key in GENE_LIST_COLUMNS))
        self.assertEqual(len(rows)-1,len(self.rows))
        self.assertEqual([row[0] for row in rows[1:]],sorted([r['quadrant'] for r in self.rows],key=QUADRANT_ORDER.index))
        for row in rows[1:]:
            self.assertEqual(row[1:5],('=GENE','NP_001.2','XP_002.3',2))
            self.assertIsNone(row[7]);self.assertEqual(row[8:],(123.45,-9))
        self.assertEqual(book.active['B2'].data_type,'s')
        self.assertIn('Inf',[row[5] for row in rows[1:]])
        self.assertEqual(before,self.csv.read_bytes())

    def test_export_never_overwrites_an_existing_workbook(self):
        self.output.write_bytes(b'original')
        with self.assertRaises(FileExistsError):_write_gene_list(self.csv,self.output)
        self.assertEqual(self.output.read_bytes(),b'original')

    def test_workbook_is_beside_display_images_and_refresh_reuses_it(self):
        _write_gene_list(self.csv,self.output)
        image=self.root/'graph.png';image.write_bytes(b'png')
        task=dict(folder=str(self.root),images=[str(image)],records=[dict(source_dir=str(self.root),
            metrics=dict(stage='graph_joint',kind='nine_quadrant'),files=[
                dict(label='图形 PNG',source=str(image),path=str(image)),
                dict(label='九象限基因列表 Excel',source=str(self.output),path=str(self.output))])])
        figures=figure_catalog(task)
        exported=materialize_figures(figures,self.root/'图表')
        path=Path(exported[0]['gene_list'])
        self.assertEqual(path.name,GENE_LIST_NAME)
        self.assertEqual(path.parent,Path(exported[0]['files']['.png']).parent)
        self.assertEqual(path.read_bytes(),self.output.read_bytes())
        again=materialize_figures(figures,self.root/'图表',previous=exported)
        self.assertEqual(again[0]['gene_list'],str(path))
        self.assertEqual(len(list((self.root/'图表').rglob('*.xlsx'))),1)
