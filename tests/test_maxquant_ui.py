"""The real desktop entry, upstream-only handoff and project restoration."""
import tempfile,time,unittest,gc
from pathlib import Path
from unittest.mock import patch
import test_maxquant_import as fixtures
from app import main
from app.preparation import pipeline_outputs

class MaxQuantUITests(unittest.TestCase):
    def setUp(self):
        self.fixture=fixtures.MaxQuantTests('test_exact_output_schemas_numeric_raw_order_and_site_position');self.fixture.setUp();self.addCleanup(self.fixture.doCleanups)
        self.pref=patch.object(main,'RUNS_DIR',self.fixture.root/'preferences/runs');self.pref.start();self.addCleanup(self.pref.stop)
        self.app=main.ProMSApp();self.app.geometry('1180x760');self.app.update();self.addCleanup(self.app.destroy)
        self.app.analysis_flow_var.set('联合分析')
        self.app._show_page('maxquant');self.app.update();self.panel=self.app.maxquant_panel
        self.panel.source_var.set(str(self.fixture.txt));self.panel.option_vars['reference_file'].set(str(self.fixture.reference));self.panel.option_vars['fasta_file'].set(str(self.fixture.fasta));self.panel.inspect();self.app.update()
    def run_task(self):
        gc.collect();self.panel._start();deadline=time.monotonic()+20
        while self.app.running and time.monotonic()<deadline:self.app.update();time.sleep(.02)
        self.app.update();self.assertFalse(self.app.running);self.assertIsNotNone(self.panel.result,self.panel.status_var.get())
        return self.panel.result
    def test_sidebar_help_has_correct_scope_and_no_old_pro_reuse(self):
        names=list(self.app.nav_buttons);self.assertLess(names.index('maxquant'),names.index('preparation'))
        help=self.app._module_help_document().text();self.assertIn('不计算',help);self.assertIn('禁止使用旧',help)
        self.assertFalse(hasattr(self.panel,'_current_reference'))
        for width,height in ((1080,720),(1180,760)):
            self.app.geometry(f'{width}x{height}');self.app.update()
            self.assertGreater(self.panel.output_tree.winfo_height(),70)
            self.assertLess(self.panel.acetyl_button.winfo_rooty()+self.panel.acetyl_button.winfo_height(),self.app.winfo_rooty()+self.app.winfo_height())
    def test_real_worker_saves_only_selected_location_and_hands_off_without_processing(self):
        result=self.run_task();self.assertTrue(result.run_dir.is_relative_to(self.app.results_library.root));self.assertEqual(len(self.app.results_library.list_tasks()),1)
        self.assertIsNone(self.app.results['preprocess']);self.assertIsNone(self.app.results['acetyl'])
        self.app.protein_centered_var.set('previous result')
        self.panel.handoff('protein');self.app.update();self.assertEqual(self.app.current_page,'preprocess')
        self.assertEqual(self.app.input_var.get(),pipeline_outputs(result)['protein_file']);self.assertEqual(self.app.acetyl_input_var.get(),pipeline_outputs(result)['ace_file']);self.assertEqual(self.app.protein_centered_var.get(),'')
        self.app.protein_centered_var.set('newly processed centered table');self.panel.handoff('acetyl');self.app.update()
        self.assertEqual(self.app.current_page,'acetyl');self.assertEqual(self.app.protein_centered_var.get(),'newly processed centered table')
    def test_project_restores_module_settings_and_can_use_complete_new_snapshots(self):
        result=self.run_task();state=self.app.capture_workspace();self.assertIn('maxquant',state)
        self.assertEqual(state['maxquant']['result']['run_dir'],str(result.run_dir))
        source=self.fixture.root/'source';destination=self.fixture.root/'original-elsewhere'
        self.assertTrue(source.resolve().is_relative_to(self.fixture.root.resolve()));source.rename(destination)
        self.app.apply_workspace(state);self.app.update();panel=self.app.maxquant_panel
        self.assertIsNotNone(panel.result);self.assertEqual(panel.source_var.get(),str(Path(pipeline_outputs(result)['protein_file']).parent/'source'))
        self.assertTrue(Path(panel.source_var.get(),'proteinGroups.txt').is_file())
        self.assertTrue((Path(pipeline_outputs(result)['protein_file']).parent/'source/search_fasta.fasta').is_file())
    def test_preset_exposes_upstream_stage_and_generated_inputs_need_not_be_selected(self):
        self.app._show_page('presets');self.app.update();panel=self.app.preset_panel
        for key,var in panel.stage_vars.items():var.set(key in ('maxquant_import','preprocess','acetyl'))
        self.assertEqual(panel._required_input_fields(),('label','protein_maxquant_dir','acetyl_maxquant_dir'))
        panel.maxquant_settings={'localization_min':'0.9'}
        state=self.app.capture_workspace();self.assertEqual(state['presets']['maxquant_settings']['localization_min'],'0.9')
        self.app.apply_workspace(state);self.app.update();self.assertEqual(self.app.preset_panel.maxquant_settings['localization_min'],'0.9')

if __name__=='__main__':unittest.main()
