"""Protein-only MaxQuant projects stay independent of acetyl exports."""
import gc,time,unittest
from pathlib import Path
from unittest.mock import patch
import test_maxquant_import as fixtures
from app import main
from app.preparation_ui import PreparationPanel

class ProteinOnlyPreparationUITests(unittest.TestCase):
    def setUp(self):
        self.fixture=fixtures.MaxQuantTests('test_detects_nested_folder_and_ignores_multiplicity_channels')
        self.fixture.setUp();self.addCleanup(self.fixture.doCleanups)
        self.root=self.fixture.root
        (self.fixture.txt/'Acetyl (K)Sites.txt').unlink()
        p=patch.object(main,'RUNS_DIR',self.root/'preferences/runs');p.start();self.addCleanup(p.stop)
        self.app=main.ProMSApp();self.app.withdraw();self.addCleanup(self.app.destroy)
        self.app.results_library=self.fixture.library
        self.app._show_page('maxquant');self.app.maxquant_panel.destroy()
        self.panel=PreparationPanel(self.app.page_body,self.app);self.app.maxquant_panel=self.panel;self.panel.pack()
    def test_protein_only_detects_runs_and_hands_off_pro_and_design(self):
        panel=self.panel
        panel.source_var.set(str(self.fixture.txt))
        panel.inspect()
        self.assertTrue(panel.dataset_vars['protein'].get())
        self.assertFalse(panel.dataset_vars['acetyl'].get())
        self.assertEqual(str(panel.dataset_controls['acetyl'].cget('state')),'disabled')
        panel.source_option_vars['reference_file'].set(str(self.fixture.reference))
        panel.source_option_vars['fasta_file'].set(str(self.fixture.fasta))
        gc.collect();panel._start();deadline=time.monotonic()+20
        while self.app.running and time.monotonic()<deadline:self.app.update();time.sleep(.02)
        self.assertFalse(self.app.running)
        self.assertIsNotNone(panel.result);self.assertEqual(panel.result.metrics['status'],'complete')
        self.assertEqual(set(panel.handoff_buttons),{'protein'})
        from app.preparation import pipeline_outputs
        files=pipeline_outputs(panel.result)
        self.assertEqual(set(files),{'protein_file','design_file'})
        self.assertFalse(list(Path(panel.result.run_dir).rglob('ace.xlsx')))
        panel.handoff('protein')
        self.assertEqual(self.app.input_var.get(),files['protein_file'])
        self.assertEqual(self.app.design_var.get(),files['design_file'])
        self.assertEqual(self.app.current_page,'preprocess')

if __name__=='__main__':unittest.main()
