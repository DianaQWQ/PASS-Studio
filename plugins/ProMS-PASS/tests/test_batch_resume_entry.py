import json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
from app.resume_store import unfinished_batches
from app import presets
from app.proteomics import RunResult,PipelineError
from app.batch_feedback import details_text
from test_david_pair import PairedDavidTests
from test_david_background import PopulationClient

class BatchResumeEntryTests(unittest.TestCase):
 def test_completed_resume_supersedes_old_partial_without_editing_it(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);old=root/'old/resume.json';new=root/'new/resume.json';old.parent.mkdir();new.parent.mkdir()
   old.write_text(json.dumps(dict(schema_version=1,kind='batch',steps={})),encoding='utf-8');before=old.read_bytes()
   new.write_text(json.dumps(dict(schema_version=1,kind='batch',steps={},resumed_from=str(old))),encoding='utf-8')
   library=SimpleNamespace(list_tasks=lambda **kw:[dict(status=status,records=[dict(files=[dict(path=str(p))])]) for status,p in [('complete',new),('partial',old)]])
   self.assertEqual(unfinished_batches(library,'project'),[]);self.assertEqual(old.read_bytes(),before)
 def test_cancel_before_plot_is_not_reported_as_empty(self):
  import threading
  from app.david_pair import run_paired_graph
  from app.output_paths import scoped_run_root
  event=threading.Event();event.set()
  with tempfile.TemporaryDirectory() as tmp,scoped_run_root(Path(tmp)):
   result=run_paired_graph('go_bubble',RunResult(Path(tmp),{'dataset':'protein','species':'Siniperca chuatsi'},{},''),{},event)
   self.assertEqual(result.metrics['status'],'cancelled');self.assertEqual(result.metrics['outcome'],'cancelled')
 def test_index_limits_project_and_reads_original_checkpoint(self):
  with tempfile.TemporaryDirectory() as tmp:
   p=Path(tmp)/'resume.json';p.write_text(json.dumps(dict(schema_version=1,kind='batch',steps={},config={'items':[{'label':'original'}]})),encoding='utf-8')
   library=SimpleNamespace(list_tasks=lambda **kw: self.tasks(kw,p))
   found=unfinished_batches(library,'project');self.assertEqual(len(found),1);self.assertEqual(found[0]['path'],p)
 def tasks(self,kw,p):
  self.assertEqual(kw,{'project':'project'})
  return [dict(status='partial',title='original',created_at='2026',records=[dict(files=[{'path':str(p.parent/'检查点.json'),'source':str(p)}])])]
 def test_directional_batch_resume_does_not_submit_or_plot_down_twice(self):
  fx=PairedDavidTests();fx.setUp();self.addCleanup(fx.doCleanups)
  clients=[];plots=[]
  class Client(PopulationClient):
   def call(self,method,*args):
    if len(clients)==1 and method=='getCurrentSpecies':raise PipelineError('getCurrentSpecies 读取超时（受控故障）')
    return super().call(method,*args)
  def client():
   value=Client();clients.append(value);return value
  def graph(key,source,settings,event):
   from app.output_paths import new_run_dir
   folder=new_run_dir(key,root=fx.root/'runs');p=folder/'plot.csv';p.write_text(settings['direction'],encoding='utf-8');plots.append((key,settings['direction']))
   return RunResult(folder,{'status':'complete','outcome':'plots'},{'实际绘图数据':p},'')
  preset=presets.WorkflowPreset('resume',('david_enrichment','go_bubble','kegg_bubble'),'',{},{},david_settings={'species':'Siniperca chuatsi','id_type':'REFSEQ_PROTEIN','direction':'both','background_mode':'source'})
  items=[presets.BatchItem('original',preprocess_dir=str(fx.source))]
  with patch('app.david_analysis.DavidSOAPClient',side_effect=client),patch('app.graphs.run_graph',side_effect=graph):
   first=presets.run_batch(preset,items,david_email='test@example.invalid');self.assertEqual(first.status,'partial')
   second=presets.run_batch(preset,items,david_email='test@example.invalid',resume_from=first.run_dir/'resume.json')
  self.assertEqual(second.status,'complete',repr(second.items));self.assertEqual(len(clients),3)
  self.assertEqual(plots.count(('go_bubble','Down')),1);self.assertEqual(plots.count(('kegg_bubble','Down')),1)
  self.assertEqual(plots.count(('go_bubble','Up')),1)
  details=json.loads((first.run_dir/'batch-details.json').read_text('utf-8'));text=details_text(details)
  self.assertIn('getCurrentSpecies',text);self.assertIn('上调',text)
  self.assertTrue((first.run_dir/'resume.json').is_file())
  with patch('app.david_analysis.DavidSOAPClient') as network:
   with self.assertRaises(PipelineError):
    self.reject_changed(preset,items,first)
   network.assert_not_called()
 def reject_changed(self,preset,items,first):
  from dataclasses import replace
  return presets.run_batch(replace(preset,name='changed'),items,resume_from=first.run_dir/'resume.json')
