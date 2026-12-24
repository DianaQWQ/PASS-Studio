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
            self.assertEqual(task['varMods'],3 if ptm else 2)
            self.assertEqual(gen[gen.index('--max-pep-len')+1],'40')
            self.assertEqual(search[search.index('--window')+1],'6')
            if task['id']=='phospho':
                self.assertEqual(gen[gen.index('--min-pr-charge')+1],'2')
                self.assertEqual(gen[gen.index('--max-pr-charge')+1],'4')

    def test_custom_peptide_length_and_scan_window(self):
        self.cfg['tasks'][0]['maxPepLen']=35
        self.cfg['window']=8
        cfg=e.prepare(self.cfg)
        for task,wanted in zip(cfg['tasks'],[35,40,40,40,40,40]):
            gen,search,_=e.commands(cfg,task,[self.raw],self.raw.parent)
            self.assertEqual(gen[gen.index('--max-pep-len')+1],str(wanted))
            self.assertEqual(search[search.index('--window')+1],'8')

    def test_tasks_use_independent_search_options(self):
        second=self.raw.with_name('b.mzML')
        second.write_bytes(self.raw.read_bytes())
        (self.raw.parent/'camprotR-test-cRAP.fasta').write_text('>cRAP-test\nPEPTIDE\n',encoding='ascii')
        self.cfg['tasks']=[
            dict(id='global',raw=[str(self.raw),str(second)],maxPepLen=35,
                 options=dict(window=4,ms1=11,ms2=12,fdr=0.5,low=350,high=900,mbr=False,oxidation=False,cam=False)),
            dict(id='phospho',raw=[str(self.raw),str(second)],maxPepLen=45,
                 options=dict(window=8,ms1=21,ms2=22,fdr=2,low=450,high=1100,mbr=True,nAc=False,contaminants=True))]
        cfg=e.prepare(self.cfg)
        def args(command,*flags):return [command[command.index(flag)+1] for flag in flags]
        a,b=cfg['tasks']
        pred_a,run_a,_=e.commands(cfg,a,[self.raw,second],self.raw.parent/'global')
        pred_b,run_b,_=e.commands(cfg,b,[self.raw,second],self.raw.parent/'phospho')
        self.assertEqual(args(pred_a,'--max-pep-len','--min-pr-mz','--max-pr-mz'),['35','350.0','900.0'])
        self.assertEqual(args(pred_b,'--max-pep-len','--min-pr-mz','--max-pr-mz'),['45','450.0','1100.0'])
        self.assertEqual(args(run_a,'--window','--mass-acc-ms1','--mass-acc','--qvalue'),['4','11.0','12.0','0.005'])
        self.assertEqual(args(run_b,'--window','--mass-acc-ms1','--mass-acc','--qvalue'),['8','21.0','22.0','0.02'])
        self.assertNotIn('--reanalyse',run_a)
        self.assertIn('--reanalyse',run_b)
        self.assertNotIn('--fixed-mod',pred_a)
        self.assertNotIn('UniMod:35,15.994915,M',pred_a)
        self.assertIn('UniMod:1,42.010565,*n',pred_a)
        self.assertIn('UniMod:35,15.994915,M',pred_b)
        self.assertNotIn('UniMod:1,42.010565,*n',pred_b)
        self.assertNotIn('--cont-quant-exclude',run_a)
        self.assertIn('--cont-quant-exclude',run_b)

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

    def test_batch_parameters_preserve_historical_and_partial_records(self):
        root=self.raw.parent/'batch';root.mkdir();cfg=e.prepare(self.cfg)
        e.save(root/'config.json',cfg)
        task=root/'phospho';(task/'prediction').mkdir(parents=True)
        cmd=['diann.exe','--threads','1','--var-mod','UniMod:21,79.966331,STY']
        e.save(task/'prediction'/'command.json',cmd)
        e.save(root/'versions.json',{'program':'0.4.1','fastaSHA256':'fixture'})
        saved=e.batch_parameters(root)
        self.assertEqual(saved['config'],cfg)
        self.assertEqual(saved['tasks']['phospho']['predictionCommand'],cmd)
        self.assertIsNone(saved['tasks']['phospho']['searchCommand'])
        self.assertIsNone(saved['tasks']['phospho']['searchObservations'])
        self.assertEqual(saved['versions']['program'],'0.4.1')
        self.assertIsNone(e.batch_parameters(root/'missing')['config'])
        (task/'search').mkdir()
        (task/'search'/'engine.log').write_text('Calibrating with mass accuracies 22 (MS1), 25 (MS2)\nScan window radius set to 5\nScan window radius set to 5\nScan window radius set to 6\nTraining neural networks on 123 target and 45 decoy PSMs\nAssembling protein groups\n',encoding='ascii')
        observed=e.batch_parameters(root)['tasks']['phospho']['searchObservations']
        self.assertEqual(observed,{'calibration':[['22','25']],'scanWindow':['5','6'],'neuralNetworks':True,'proteinInference':True})

    def test_batch_database_metadata_validates_primary_fasta(self):
        root=self.raw.parent
        primary=root/'human.fasta'
        primary.write_text('>sp|P12345|DEMO_HUMAN OS=Homo sapiens OX=9606 GN=DEMO\nPEPTIDEK\n',encoding='ascii')
        contaminants=root/'crap.fasta'
        contaminants.write_text('>cRAP-1\nPEPTIDEK\n>cRAP-2\nPEPTIDER\n',encoding='ascii')
        e.save(root/'config.json',{'fasta':str(primary),'contaminants':str(contaminants)})
        e.save(root/'versions.json',{'fastaSHA256':e.digest(primary)})
        databases=e.batch_parameters(root)['databases']
        self.assertEqual(databases['primary']['verification'],'verified')
        self.assertEqual(databases['primary']['source'],'UniProtKB/Swiss-Prot (reviewed)')
        self.assertEqual(databases['primary']['species'],[{'name':'Homo sapiens','taxon':'9606','entries':1}])
        self.assertEqual(databases['primary']['entries'],1)
        self.assertEqual(databases['contaminants']['entries'],2)
        primary.write_text('>replacement\nPEPTIDER\n',encoding='ascii')
        self.assertEqual(e.batch_parameters(root)['databases']['primary'],{'verification':'changed'})
        primary.unlink()
        self.assertIsNone(e.batch_parameters(root)['databases']['primary'])


if __name__=='__main__':
    unittest.main()
