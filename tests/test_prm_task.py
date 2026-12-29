import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from core.business import Business
from core.prm_task import preset_options, summarize


class PrmTaskTests(unittest.TestCase):
    def test_history_settings(self):
        opts = preset_options(dict(template_ids=['oxt'], integration_algorithms={'ms1':{'id':'a'}},
                                   quantitation={'ms2_top':4, 'ms2_extraction':{'mode':'template'},
                                                 'ms2_ppm':10}))
        self.assertEqual(opts['algorithm_id'], {'ms1':'a'})
        self.assertEqual(opts['ion_ranks']['ms2_top'],4)
        self.assertNotIn('ms2_ppm', opts)

    def test_invalid_preset(self):
        for preset in [None, {}, {'template_ids':['a','b']}, {'template_id':'missing'}]:
            with self.assertRaises(ValueError):
                preset_options(preset)

    def test_native_task(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root/'run'
            folder.mkdir()
            job = dict(status='complete',total=1,quant_rows=2)
            (folder/'run.json').write_text(json.dumps(job))
            csv = folder/'quantification.csv'
            csv.write_text('sample,sequence,qc\nA,ABC,未触发规则\nA,DEF,待复核 · 峰截断\n',encoding='utf8')
            business = Business(root,root,None)
            business.roots = lambda:[root]
            catalog = business.catalog()
            task = catalog['tasks'][0]
            self.assertEqual(task['kind'],'prm')
            result = business.detail(task['id'],'results',catalog)
            self.assertEqual(result['prm_summary']['review'],1)
            self.assertEqual(result['prm_summary']['samples'],1)
            csv.write_text('sample,qc\nA,ok\n')
            with self.assertRaises(ValueError):
                summarize(root,dict(folder=str(folder),status='complete'))
