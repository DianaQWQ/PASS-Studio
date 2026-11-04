import json
from pathlib import Path
import tempfile
import unittest
from app.output_paths import scoped_run_root,comparison_scope,child_output,new_run_dir,record_run_dir,cli_run_dir


class DirectoryNamesTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)

    def test_actual_order_duplicate_comparisons_and_repeated_modules_never_overwrite(self):
        with scoped_run_root(self.root):
            with comparison_scope('比较一'):
                first=new_run_dir('preprocess');(first/'original.txt').write_text('kept')
                second=new_run_dir('preprocess');third=new_run_dir('nine_quadrant')
            with comparison_scope('比较一'):other=new_run_dir('acetyl')
        self.assertEqual([p.name for p in (first,second,third)],['01_蛋白组预处理','02_蛋白组预处理','03_九象限散点图'])
        self.assertEqual(first.parent.name,'比较一');self.assertEqual(other.parent.name,'比较一_2')
        self.assertEqual(other.name,'01_乙酰化矫正')
        self.assertEqual((first/'original.txt').read_text(),'kept')
        records=json.loads((first.parent/'运行目录.json').read_text(encoding='utf-8'))
        self.assertEqual(len({r['run_id'] for r in records}),3)
        self.assertEqual([r['execution_order'] for r in records],[1,2,3])

    def test_unexecuted_comparison_and_future_steps_create_no_directories(self):
        with scoped_run_root(self.root):
            with comparison_scope('未执行'):pass
            record_run_dir('批处理记录')
            with comparison_scope('比较'):
                path=new_run_dir('preprocess')
        self.assertFalse((self.root/'未执行').exists())
        self.assertEqual(path.name,'01_蛋白组预处理')
        self.assertFalse(any('乙酰化' in p.name for p in self.root.rglob('*')))

    def test_direction_outputs_stay_inside_the_enrichment_module(self):
        with scoped_run_root(self.root),comparison_scope('比较'):
            parent=new_run_dir('david',dataset='protein')
            with child_output(parent/'上调'/'列表检查'):probe=new_run_dir('david')
            with child_output(parent/'上调'):up=new_run_dir('david')
            (up/'chart.csv').write_text('kept')
            with child_output(parent/'上调'):repeat=new_run_dir('david')
            with child_output(parent/'下调'):down=new_run_dir('david')
        self.assertEqual(probe.parent,up);self.assertEqual(up.parent,parent)
        self.assertEqual([up.name,down.name,repeat.name],['上调','下调','上调_2'])
        self.assertEqual((up/'chart.csv').read_text(),'kept')

    def test_r_and_python_renderers_share_dataset_specific_labels(self):
        with scoped_run_root(self.root),comparison_scope('比较'):
            a=cli_run_dir('run_graph_matrix.R',['--kind','heatmap_up','--dataset','acetyl'],'graph_matrix')
            b=new_run_dir('go',dataset='acetyl')
            c=new_run_dir('go',dataset='乙酰化组')
        self.assertEqual(a.name,'01_乙酰化组上调热图')
        self.assertEqual(b.name,'02_乙酰化组GO气泡图');self.assertEqual(c.name,'03_乙酰化组GO气泡图')

    def test_invalid_filename_characters_and_reserved_comparison_names_are_safe(self):
        with scoped_run_root(self.root):
            with comparison_scope('a/b:*?'):one=new_run_dir('preprocess')
            with comparison_scope('CON'):two=new_run_dir('preprocess')
        self.assertEqual(one.parent.parent,self.root);self.assertNotIn('/',one.parent.name)
        self.assertTrue(two.parent.name.startswith('_CON'))
