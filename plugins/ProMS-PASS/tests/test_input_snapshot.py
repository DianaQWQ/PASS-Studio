"""Input-only dependency snapshots; synthetic fixtures, no online service."""
from pathlib import Path
from dataclasses import asdict
import json,os,tempfile,unittest
from unittest.mock import patch
from app import resume_store as r
from app.presets import WorkflowPreset,BatchItem,_validate_preset
from app.preparation import PreparationPlan
from app.output_paths import output_session,scoped_run_root,record_run_dir
from app.proteomics import PipelineError,RunResult

class InputSnapshotTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
  self.project=self.root/'mq';self.txt=self.project/'results/combined/txt';self.txt.mkdir(parents=True)
  for name in ('proteinGroups.txt','Acetyl (K)Sites.txt','evidence.txt','peptides.txt'):(self.txt/name).write_text('AAAA',encoding='utf-8')
  ref=self.project/'reference';ref.mkdir();self.fasta=ref/'db.fasta';self.fasta.write_text('>XP_1 GN=G\nAAAA\n')
  self.annot=self.root/'annotation.txt';self.annot.write_text('annotation')
  self.mqraw=self.project/'large-unused.raw';self.mqraw.write_text('unused')
 def recipe(self,datasets=('protein',),separate=True):
  plan=PreparationPlan('maxquant','',datasets,(),{'fasta_file':str(self.fasta),'reference_file':str(self.annot)},{})
  return _validate_preset(WorkflowPreset('snapshot',('maxquant_import',),'bundled:sample-design.csv',{}, {},preparation_settings=asdict(plan),source_layout='separate' if separate else 'legacy',workflow_mode='custom'))
 def row(self):return BatchItem(label='case',protein_maxquant_dir=str(self.project),acetyl_maxquant_dir=str(self.project),preparation_source=str(self.project))
 def run_snapshot(self,recipe=None,row=None,old=None):
  recipe=recipe or self.recipe()
  from app.workflow_config import active_row
  rows=[BatchItem(**active_row(recipe,row or self.row()))];config={'preset':asdict(recipe),'items':[asdict(x) for x in rows]}
  @output_session
  def task():
   folder=record_run_dir('snapshot');snapshot=r.batch_input_snapshot(recipe,rows,config,folder=folder)
   with patch.object(r,'engine_signature',return_value='fixed-engine'):
    check=r.Checkpoint(folder,'fixture',config,snapshot,old)
   return RunResult(folder,{'status':'complete'},{'checkpoint':check.path},'')
  with scoped_run_root(self.root/'runs'):return task()
 def test_modes_cover_used_tables_optional_details_and_references_not_raw(self):
  for datasets in (('protein',),('acetyl',),('protein','acetyl')):
   result=self.run_snapshot(self.recipe(datasets));data=json.loads((result.run_dir/'input-snapshot.json').read_text(encoding='utf-8'))
   for p in [*self.txt.iterdir(),self.fasta,self.annot]:self.assertIn(str(p.resolve()),data['files'])
   self.assertNotIn(str(self.mqraw),data['files'])
   self.assertIn(str((self.project/'proteinGroups.txt').resolve()),data['files'])
 def test_unrelated_change_allows_resume_but_same_size_mtime_content_change_blocks(self):
  first=self.run_snapshot();before={p:p.read_bytes() for p in first.run_dir.iterdir() if p.is_file()}
  self.mqraw.write_text('changed unrelated')
  second=self.run_snapshot(old=first.run_dir)
  path=self.txt/'proteinGroups.txt';stamp=path.stat();path.write_text('BBBB');os.utime(path,ns=(stamp.st_atime_ns,stamp.st_mtime_ns))
  with self.assertRaisesRegex(PipelineError,'输入、参数或软件版本已改变'):self.run_snapshot(old=second.run_dir)
  self.assertEqual(before,{p:p.read_bytes() for p in first.run_dir.iterdir() if p.is_file()})
 def test_optional_addition_missing_and_location_selection_changes_are_detected(self):
  (self.txt/'peptides.txt').unlink();first=self.run_snapshot()
  (self.txt/'peptides.txt').write_text('new optional')
  with self.assertRaises(PipelineError):self.run_snapshot(old=first.run_dir)
  second=self.run_snapshot();(self.project/'proteinGroups.txt').write_text('preferred location')
  with self.assertRaises(PipelineError):self.run_snapshot(old=second.run_dir)
  (self.project/'proteinGroups.txt').unlink();second=self.run_snapshot();self.annot.unlink()
  with self.assertRaises(PipelineError):self.run_snapshot(old=second.run_dir)
 def test_auto_fasta_candidate_selection_changes_and_source_manifest_are_tracked(self):
  first=self.run_snapshot();(self.project/'reference/second.faa').write_text('candidate')
  with self.assertRaises(PipelineError):self.run_snapshot(old=first.run_dir)
  second=self.run_snapshot();(self.project/'reference/source_manifest.json').write_text(json.dumps({'combined_fasta':'second.faa'}))
  with self.assertRaises(PipelineError):self.run_snapshot(old=second.run_dir)
 def test_task_cache_only_deduplicates_inputs_cross_task_rehashes_and_outputs_still_hash(self):
  counts=[];native=r.digest
  def measured(path):counts.append(str(Path(path).resolve()));return native(path)
  @output_session
  def task():
   record_run_dir('cache');a=r.input_snapshot({'one':str(self.fasta),'two':str(self.fasta)})
   b=r.input_snapshot(str(self.fasta));self.assertEqual(a,b)
  with patch.object(r,'digest',side_effect=measured):
   with scoped_run_root(self.root/'cache1'):task()
   self.assertEqual(counts.count(str(self.fasta)),1)
   with scoped_run_root(self.root/'cache2'):task()
   self.assertEqual(counts.count(str(self.fasta)),2)
   r.path_snapshot(self.fasta);r.path_snapshot(self.fasta)
   self.assertEqual(counts.count(str(self.fasta)),4)
 def test_reference_discovery_reuses_same_task_hash_and_file_change_invalidates_cache(self):
  from app.maxquant_reference import search_reference
  counts=[];native=r.digest
  def counted(path):counts.append(str(Path(path).resolve()));return native(path)
  @output_session
  def task():
   record_run_dir('reference');r.input_snapshot(str(self.fasta))
   search_reference(self.txt);search_reference(self.txt)
   self.assertEqual(counts.count(str(self.fasta)),1)
   self.fasta.write_text('changed reference')
   r.input_snapshot(str(self.fasta))
   self.assertEqual(counts.count(str(self.fasta)),2)
  with patch.object(r,'digest',side_effect=counted),scoped_run_root(self.root/'cache-ref'):task()

 def test_grouping_and_external_mapping_remain_snapshot_dependencies(self):
  from dataclasses import replace
  mapping=self.root/'mapping.csv';mapping.write_text('sample,protein')
  history=self.root/'history';history.mkdir();(history/'pro_centered.xlsx').write_text('external protein')
  recipe=replace(self.recipe(('acetyl',)),stages=('maxquant_import','acetyl'))
  row=BatchItem(label='acetyl',acetyl_maxquant_dir=str(self.project),protein_result_dir=str(history),sample_map_file=str(mapping))
  first=self.run_snapshot(recipe,row)
  files=json.loads((first.run_dir/'input-snapshot.json').read_text(encoding='utf-8'))['files']
  self.assertIn(str(mapping),files)
  mapping.write_text('changed,mapping')
  with self.assertRaises(PipelineError):self.run_snapshot(recipe,row,first.run_dir)

 def test_dependencies_are_selected_by_usage_not_extension(self):
  from dataclasses import replace
  recipe=self.recipe();plan=dict(recipe.preparation_settings);plan['source_options']={**plan['source_options'],'fasta_file':str(self.mqraw)}
  result=self.run_snapshot(replace(recipe,preparation_settings=plan))
  files=json.loads((result.run_dir/'input-snapshot.json').read_text(encoding='utf-8'))['files']
  self.assertIn(str(self.mqraw),files)

 def test_generic_directory_and_output_integrity_remain_full(self):
  a=r.input_snapshot(str(self.project));self.assertIn(str(self.mqraw),a)
  result=self.run_snapshot();record=r.result_record(result)
  (result.run_dir/'input-snapshot.json').write_text('tampered')
  with self.assertRaisesRegex(PipelineError,'缺失或已改变'):r.restore_result(record)
 def test_separate_sources_and_external_reference_paths_are_included(self):
  other=self.root/'acetyl-mq';other.mkdir();(other/'Acetyl (K)Sites.txt').write_text('ace')
  row=BatchItem(label='joint',protein_maxquant_dir=str(self.project),acetyl_maxquant_dir=str(other))
  result=self.run_snapshot(self.recipe(('protein','acetyl')),row)
  files=json.loads((result.run_dir/'input-snapshot.json').read_text(encoding='utf-8'))['files']
  self.assertIn(str(other/'Acetyl (K)Sites.txt'),files);self.assertIn(str(self.txt/'proteinGroups.txt'),files)

if __name__=='__main__':unittest.main()
