"""Register another omics type/source; the common desktop UI adapts itself."""
import gc,time,unittest
from pathlib import Path
from unittest.mock import patch
import test_preparation_registry as fixtures
from app import main
from app.preparation import PreparationSource,PreparationRunner,PreparationDataset,PreparedOutput,SampleRule,PreparationPlan
from app.preparation_ui import PreparationPanel

class GenericPreparationUITests(unittest.TestCase):
    def setUp(self):
        self.fixture=fixtures.PreparationRegistryTests('test_new_dataset_inspection_and_runner_are_independent');self.fixture.setUp();self.addCleanup(self.fixture.doCleanups)
        self.registry=self.fixture.registry;self.root=self.fixture.root
        self.pref=patch.object(main,'RUNS_DIR',self.root/'preferences/runs');self.pref.start();self.addCleanup(self.pref.stop)
        self.app=main.ProMSApp();self.app.geometry('1180x760');self.app.update();self.addCleanup(self.app.destroy)
        self.app._show_page('maxquant');self.app.maxquant_panel.destroy()
        self.panel=PreparationPanel(self.app.page_body,self.app,registry=self.registry);self.app.maxquant_panel=self.panel;self.panel.pack(fill='both',expand=True);self.app.update()
    def test_added_dataset_gets_its_own_controls_and_no_wrong_handoff(self):
        panel=self.panel;self.assertIn('custom',panel.dataset_vars)
        panel.source_var.set(str(self.fixture.fixture.txt));panel.inspect()
        for key,var in panel.dataset_vars.items():var.set(key=='custom')
        panel._toggle_dataset();self.app.update();self.assertFalse(panel.advanced_box.winfo_ismapped())
        panel.advanced_button.invoke();self.app.update();self.assertTrue(panel.dataset_frames['custom'].winfo_ismapped());self.assertFalse(panel.dataset_frames['acetyl'].winfo_ismapped())
        panel.dataset_option_vars['custom']['localization_min'].set('0.61')
        self.assertEqual(panel.current_plan().dataset_options['custom'],{'localization_min':'0.61'})
        self.assertEqual(panel.handoff_buttons,{})
        gc.collect();panel._start();deadline=time.monotonic()+20
        while self.app.running and time.monotonic()<deadline:self.app.update();time.sleep(.02)
        self.app.update();self.assertFalse(self.app.running);self.assertEqual(panel.result.metrics['status'],'complete')
        self.assertEqual([p.name for p in panel.output_paths.values()],['custom.csv'])
        self.assertIn('后续分析入口尚未接入',panel.next_step_var.get())
        self.assertIsNone(self.app.results['preprocess']);self.assertIsNone(self.app.results['acetyl'])
    def test_source_switch_preserves_separate_source_and_dataset_settings(self):
        file=self.root/'another.csv';file.write_text('id,A,B\ng,1,2\n',encoding='utf-8')
        self.registry.register_source(PreparationSource('another','另一来源',lambda path,profiles:Path(path),suggest_group=lambda n:'case' if n=='A' else 'control',input_kind='file'))
        self.registry.register_runner(PreparationRunner('format','another',('matrix',),self.fixture.custom))
        self.registry.register_dataset(PreparationDataset('matrix','another','另一矩阵',('another.csv',),lambda root:{'available':True,'samples':['A','B']},'format',(PreparedOutput('table','矩阵','custom.csv','matrix_input'),),samples=SampleRule(minimum=(('case',1),('control',1)))))
        # A newly opened form takes all registered sources; no UI code is changed.
        self.panel.destroy();self.panel=PreparationPanel(self.app.page_body,self.app,registry=self.registry);self.app.maxquant_panel=self.panel;self.panel.pack(fill='both',expand=True)
        panel=self.panel;panel.source_var.set(str(self.fixture.fixture.txt));panel.inspect();panel.dataset_option_vars['custom']['localization_min'].set('0.84')
        panel.provider_var.set('另一来源');panel._switch_source();panel.source_var.set(str(file));panel.inspect();self.app.update()
        self.assertEqual(set(panel.dataset_vars),{'matrix'});self.assertEqual(panel.source_option_vars,{})
        self.assertNotIn('FASTA',panel.help_document().text())
        panel.provider_var.set('MaxQuant');panel._switch_source();self.app.update()
        self.assertEqual(panel.dataset_option_vars['custom']['localization_min'].get(),'0.84')
        self.assertEqual(panel.source_var.get(),str(self.fixture.fixture.txt))
    def test_generic_project_state_roundtrips_provider_and_type_specific_parameters(self):
        panel=self.panel
        for key,var in panel.dataset_vars.items():var.set(key in ('acetyl','custom'))
        panel.dataset_option_vars['acetyl']['localization_min'].set('0.76');panel.dataset_option_vars['custom']['localization_min'].set('0.93')
        state=panel.state();plan=PreparationPlan.from_dict(state['plan'])
        self.assertEqual(plan.dataset_options['acetyl']['localization_min'],'0.76');self.assertEqual(plan.dataset_options['custom']['localization_min'],'0.93')
        self.app.maxquant_state=state;panel.destroy();other=PreparationPanel(self.app.page_body,self.app,registry=self.registry);self.app.maxquant_panel=other;other.pack();self.app.update()
        self.assertEqual(other.current_plan().to_dict(),plan.to_dict())

if __name__=='__main__':unittest.main()
