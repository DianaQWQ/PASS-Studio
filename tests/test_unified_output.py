"""One authoritative output tree per task, across workers and imported roots."""
import csv,json,shutil,tempfile,threading,unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
from app.results_library import ResultsLibrary
from app.output_paths import RuntimeRunRoot,note_output_error,current_run_root
from app.proteomics import RunResult
from app import proteomics,preprocess_summary,david_analysis,data_workflow

class UnifiedOutputTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.library=ResultsLibrary(self.root/'chosen');self.proxy=RuntimeRunRoot(self.root/'software'/'runs')
    def result(self,root,name='module'):
        run=root/name;run.mkdir(parents=True)
        (run/'run_info.tsv').write_text('key\tvalue\nstatus\tcomplete\nstage\tpca\n',encoding='utf-8')
        (run/'graph.png').write_bytes(b'image');(run/'all_rows.csv').write_text('id,x\na,1\n',encoding='utf-8')
        source=run/'source';source.mkdir();(source/'original.xlsx').write_bytes(b'input-snapshot')
        (run/'extra-not-declared.xml').write_text('<audit/>',encoding='utf-8')
        return RunResult(run,{'status':'complete'}, {'PNG':run/'graph.png'},'full log')
    def test_all_imported_module_roots_follow_task_without_installation_writes(self):
        fallback=Path(proteomics.RUNS_DIR)
        with self.library.execution_scope(project='项目甲',dataset='protein',title='一次完整任务') as scope:
            for module in (proteomics,preprocess_summary,david_analysis,data_workflow):self.assertEqual(Path(module.RUNS_DIR),scope.run_root)
            result=self.result(self.proxy)
        self.assertEqual(Path(proteomics.RUNS_DIR),fallback)
        entry=self.library.list_tasks()[0]
        self.assertEqual(entry['storage_mode'],'direct');self.assertEqual(entry['source_dirs'],[str(result.run_dir)])
        self.assertFalse((self.root/'software/runs').exists())
    def test_native_windows_library_path_is_accepted_by_result_guard(self):
        with self.library.execution_scope(project='A',dataset='protein',title='path guard') as scope:
            result=self.result(scope.run_root)
            self.assertEqual(proteomics._inside_runs(str(result.run_dir)),Path(str(result.run_dir)).resolve())
            self.assertEqual(proteomics.RUNS_DIR.resolve(),Path(str(scope.run_root)).resolve())
    def test_unwritable_selected_root_aborts_before_backend_without_fallback(self):
        import queue
        from types import SimpleNamespace
        from app.output_paths import route_worker
        app=SimpleNamespace(results_library=self.library,events=queue.Queue(),active_project_name='A')
        called=[]
        @route_worker('main')
        def worker(owner,stage):called.append(stage)
        with patch.object(self.library,'execution_scope',side_effect=PermissionError('所选位置不可写')):
            worker(app,'preprocess')
        self.assertEqual(called,[])
        stage,kind,error=app.events.get_nowait()
        self.assertEqual((stage,kind),('preprocess','error'));self.assertIsInstance(error,PermissionError)
        self.assertFalse((self.root/'software/runs').exists())
    def test_complete_tree_is_indexed_in_place_without_copying_or_renaming(self):
        with self.library.execution_scope(project='项目甲',dataset='protein',title='complete') as scope:result=self.result(scope.run_root)
        with patch('app.results_library.shutil.copyfile',side_effect=AssertionError('Must not copy new results')):
            entry=self.library.archive_result(result,project='项目甲',dataset='protein',title='complete',task_key='one')
        self.assertEqual(len(self.library.list_tasks()),1)
        indexed={Path(f['path']).name for r in entry['records'] for f in r['files']}
        self.assertTrue({'graph.png','all_rows.csv','original.xlsx','extra-not-declared.xml','运行日志.log'}<=indexed)
        self.assertTrue(all(not f['copied'] and f['in_place'] for r in entry['records'] for f in r['files']))
        self.assertFalse((Path(entry['folder'])/'图片').exists())
    def test_two_roots_and_projects_do_not_share_worker_destinations(self):
        other=ResultsLibrary(self.root/'other');barrier=threading.Barrier(2)
        def work(library,project):
            with library.execution_scope(project=project,dataset='protein',title='same') as scope:
                barrier.wait();r=self.result(self.proxy);return r.run_dir
        with ThreadPoolExecutor(max_workers=2) as pool:
            a=pool.submit(work,self.library,'A');b=pool.submit(work,other,'B');pa,pb=a.result(),b.result()
        self.assertTrue(pa.is_relative_to(self.library.root));self.assertTrue(pb.is_relative_to(other.root));self.assertNotEqual(pa,pb)
    def test_switching_library_only_affects_future_tasks(self):
        with self.library.execution_scope(project='A',dataset='protein',title='first') as scope:r=self.result(scope.run_root)
        before={p.relative_to(r.run_dir):p.read_bytes() for p in r.run_dir.rglob('*') if p.is_file()}
        other=ResultsLibrary(self.root/'second')
        with other.execution_scope(project='B',dataset='acetyl',title='second') as scope:self.result(scope.run_root)
        self.assertEqual(before,{p.relative_to(r.run_dir):p.read_bytes() for p in r.run_dir.rglob('*') if p.is_file()})
    def test_complete_library_can_move_without_installation_runs(self):
        with self.library.execution_scope(project='A',dataset='protein',title='portable') as scope:self.result(scope.run_root)
        moved=self.root/'moved';shutil.copytree(self.library.root,moved);shutil.rmtree(self.library.root)
        entry=ResultsLibrary(moved).list_tasks()[0]
        self.assertTrue(all(Path(p).is_relative_to(moved) and Path(p).is_file() for p in entry['images']))
        self.assertTrue(all(Path(p).is_relative_to(moved) and Path(p).is_dir() for p in entry['source_dirs']))
        self.assertTrue(all(Path(f['path']).is_file() and Path(f['source']).is_relative_to(moved) for r in entry['records'] for f in r['files']))
    def test_failure_remains_in_selected_root_with_log_and_no_fallback(self):
        with self.assertRaisesRegex(ValueError,'failed'):
            with self.library.execution_scope(project='A',dataset='protein',title='failed'):
                raise ValueError('failed private@example.org')
        entry=self.library.list_tasks()[0];self.assertEqual(entry['status'],'failed')
        error=Path(entry['folder'])/'完整结果/错误日志.txt';self.assertTrue(error.is_file());self.assertNotIn('private@example.org',error.read_text(encoding='utf-8'))
        self.assertFalse((self.root/'software/runs').exists())
    def test_caught_worker_failure_is_not_marked_complete(self):
        with self.library.execution_scope(project='A',dataset='protein',title='caught'):
            note_output_error(ValueError('worker failed'))
        self.assertEqual(self.library.list_tasks()[0]['status'],'failed')
    def test_partial_task_preserves_completed_results(self):
        with self.library.execution_scope(project='A',dataset='protein',title='partial') as scope:
            result=self.result(scope.run_root);note_output_error(ValueError('second step failed'))
        entry=self.library.list_tasks()[0];self.assertEqual(entry['status'],'partial');self.assertTrue(result.files['PNG'].is_file())
    def test_legacy_external_run_still_uses_explicit_copy_import(self):
        result=self.result(self.root/'old-runs')
        entry=self.library.archive_result(result,project='A',dataset='protein',title='old')
        self.assertNotEqual(entry.get('storage_mode'),'direct');self.assertTrue(result.files['PNG'].is_file())
        self.assertTrue(any(f.get('copied') for r in entry['records'] for f in r['files']))
    def test_empty_injected_operation_does_not_create_history_entry(self):
        with self.library.execution_scope(project='A',dataset='other',title='empty'):pass
        self.assertEqual(self.library.list_tasks(),[])

if __name__=='__main__':unittest.main()
