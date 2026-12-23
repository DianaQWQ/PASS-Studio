"""Offline checks for command planning. No engine, spectra or external data required."""
from pathlib import Path
import tempfile
import unittest
import zipfile

import engine as e


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        exe = base/'diann.exe'
        exe.touch()
        fasta = base/'fixture.fasta'
        fasta.write_text('>fixture\nPEPTIDEK\n', encoding='ascii')
        self.raw = base/'a.mzML'
        self.raw.write_text('<mzML/>',encoding='ascii')
        self.cfg = dict(engine=str(exe),fasta=str(fasta),destination=str(Path.cwd().anchor+'results'),
                        name='Example',threads=1,jobs=1,low=400,high=1000,contaminants=False,
                        tasks=[dict(id=k,raw=[str(self.raw)]) for k in e.PRESETS])

    def test_profiles(self):
        cfg=e.prepare(self.cfg)
        self.assertEqual(len(cfg['tasks']),6)
        for task in cfg['tasks']:
            gen,search,lib=e.commands(cfg,task,[self.raw],self.raw.parent)
            ptm=task['id']!='global'
            self.assertIn('--predictor',gen)
            self.assertNotIn('--f',gen)
            self.assertEqual(search[search.index('--lib')+1],str(lib))
            self.assertEqual('--proteoforms' in search,ptm)
            self.assertEqual(task['scoring'],'Proteoforms' if ptm else 'Generic')
            self.assertNotIn('--reanalyse',search)
            self.assertEqual(task['varMods'],3 if ptm else 0)

    def test_mbr(self):
        second=self.raw.with_name('b.mzML')
        second.write_bytes(self.raw.read_bytes())
        self.cfg['tasks'][0]['raw'].append(str(second))
        cfg=e.prepare(self.cfg)
        task=cfg['tasks'][0]
        _,search,_=e.commands(cfg,task,[self.raw,second],self.raw.parent)
        self.assertIn('--reanalyse',search)
        self.assertEqual(search.count('--f'),2)

    def test_duplicate(self):
        with self.assertRaises(ValueError):
            e.inputs([str(self.raw)]*2)

    def test_output_path(self):
        self.cfg['destination']=str(self.raw.parent/'结果')
        with self.assertRaisesRegex(ValueError,'中文'):
            e.prepare(self.cfg)

    def test_zip_choice(self):
        z=self.raw.with_suffix('.zip')
        with zipfile.ZipFile(z,'w') as archive:
            for run in ('A.d','B.d'):
                for name in ('analysis.tdf','analysis.tdf_bin'):
                    archive.writestr(run+'/'+name,b'fixture')
        self.assertEqual(e.archive_runs(z),['A.d','B.d'])
        with self.assertRaises(ValueError):
            e.inputs([str(z)])
        self.assertEqual(e.inputs([str(z)+'::A.d']),[str(z)+'::A.d'])

    def test_parallel_limit(self):
        self.cfg['jobs']=5
        with self.assertRaises(ValueError):
            e.prepare(self.cfg)


if __name__=='__main__':
    unittest.main()
