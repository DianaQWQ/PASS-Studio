import dataclasses,json,threading,unittest
from pathlib import Path
from unittest.mock import patch
from app import presets
from app.proteomics import PipelineError
import test_resume_ui as fixture

class ReplotStartupTests(unittest.TestCase):
 def setUp(self):
  self.fx=fixture.ResumeUITests();self.fx.setUp();self.addCleanup(self.fx.doCleanups)
  self.app=self.fx.app;self.app._show_page('presets');self.panel=self.app.preset_panel
 def saved(self):
  preset=presets.WorkflowPreset('补图恢复',('volcano',),'',{}, {'title':'saved'})
  item=presets.BatchItem('original',preprocess_dir=str(self.fx.root))
  return preset,{'config':{'preset':dataclasses.asdict(preset),'items':[dataclasses.asdict(item)]},'replot_from':str(self.fx.root/'original/resume.json')}
 def test_resume_keeps_replot_source_through_selection_and_start(self):
  preset,saved=self.saved();captured=[]
  def start(*args):captured.append((args,self.panel._replot_from,self.panel._snapshot(preset.name).source_layout))
  with patch('app.resume_store.read_checkpoint',return_value=saved),patch.object(self.panel,'_start',side_effect=start):self.panel._resume('interrupted/resume.json')
  self.assertEqual(captured,[ (('interrupted/resume.json',preset),saved['replot_from'],preset.source_layout) ])
  self.assertEqual(next(iter(self.panel.rows.values()))['label'],'original')
 def test_start_clears_old_summary_and_log_then_failure_binds_new_log(self):
  preset,saved=self.saved()
  with patch('app.resume_store.read_checkpoint',return_value=saved),patch('app.preset_ui.threading.Thread'):
   self.panel.detail_var.set('OLD SUMMARY');self.panel._detail_log_path=self.fx.root/'old.log'
   self.panel._resume('interrupted/resume.json')
  self.assertNotIn('OLD',self.panel.detail_var.get());self.assertIsNone(self.panel._detail_log_path)
  self.assertEqual(str(self.panel.detail_log_button['state']),'disabled')
  error=PipelineError('输入、参数或软件版本已改变');error.batch_step='续跑引擎校验';error.batch_log_path=self.fx.root/'current.log';error.batch_log_path.write_text('controlled rejection',encoding='utf-8')
  with patch('app.preset_ui.messagebox.showinfo'):self.panel._finish_error(error)
  self.assertIn('续跑引擎校验',self.panel.detail_var.get());self.assertEqual(str(self.panel.detail_log_button['state']),'normal')
  with patch.object(self.app,'_open_raw_path') as opened:self.panel._open_detail_log();opened.assert_called_once_with(error.batch_log_path)
  self.assertIsNone(self.panel.batch_result)
 def test_cancel_and_missing_log_never_open_previous_log(self):
  self.app.cancel_event=threading.Event();self.app.cancel_event.set();self.panel.detail_var.set('OLD');self.panel._detail_log_path=self.fx.root/'old.log'
  with patch('app.preset_ui.messagebox.showinfo'):self.panel._finish_error(PipelineError('受控取消'))
  self.assertIn('已取消',self.panel.detail_var.get());self.assertNotIn('OLD',self.panel.detail_var.get());self.assertEqual(str(self.panel.detail_log_button['state']),'disabled')
